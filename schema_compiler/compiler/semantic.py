from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Optional

from .ast_builder import AstNode

VALID_TYPES = {"null", "boolean", "object", "array", "number", "string", "integer"}

class SemanticError(Exception):
    def __init__(self, message: str, fila: int, col: int):
        super().__init__(f"[Error Semántico {fila}:{col}] {message}")
        self.fila = fila
        self.col = col

@dataclass
class TierADirect:
    """(a) Reconocibles directamente por estados y pila del DPDA."""
    allowed_types: Optional[set[str]] = None
    const_value: tuple[bool, Any] = (False, None)
    enum_values: Optional[list[Any]] = None
    properties: dict[str, "SchemaIR"] = field(default_factory=dict)
    additional_properties: bool | SchemaIR = True
    items: Optional["SchemaIR"] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    exclusive_minimum: Optional[float] = None
    exclusive_maximum: Optional[float] = None
    multiple_of: Optional[float] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None


@dataclass
class TierBRegisters:
    """(b) Requieren registros o contadores acotados en el marco de pila."""
    required_mask_map: dict[str, int] = field(default_factory=dict)
    required_target_mask: int = 0
    min_items: Optional[int] = None
    max_items: Optional[int] = None
    min_properties: Optional[int] = None
    max_properties: Optional[int] = None

@dataclass
class TierCComplex:
    """(c) No deterministas o no libres de contexto."""
    all_of: list["SchemaIR"] = field(default_factory=list)
    any_of: list["SchemaIR"] = field(default_factory=list)
    one_of: list["SchemaIR"] = field(default_factory=list)
    not_schema: Optional["SchemaIR"] = None
    pattern: Optional[str] = None
    unique_items: bool = False
    dependent_required: dict[str, list[str]] = field(default_factory=dict)

@dataclass
class SchemaIR:
    pointer: str
    boolean_schema: Optional[bool] = None
    ref_target: Optional["SchemaIR"] = None
    tier_a: TierADirect = field(default_factory=TierADirect)
    tier_b: TierBRegisters = field(default_factory=TierBRegisters)
    tier_c: TierCComplex = field(default_factory=TierCComplex)

def _ast_to_python(node: AstNode) -> Any:
    if node.tipo in ("string", "number", "bool", "null"):
        return node.valor
    if node.tipo == "array":
        return [_ast_to_python(item) for item in node.valor]
    if node.tipo == "object":
        return {k: _ast_to_python(val_ast) for k, (_, val_ast) in node.valor.items()}
    return None

class SymbolTable:
    def __init__(self):
        self.schemas_by_pointer: dict[str, SchemaIR] = {}
        self.pending_refs: list[tuple[SchemaIR, str, int, int]] = []

    def register(self, pointer: str, ir: SchemaIR):
        self.schemas_by_pointer[pointer] = ir

    def add_pending_ref(self, ir: SchemaIR, ref_str: str, fila: int, col: int):
        self.pending_refs.append((ir, ref_str, fila, col))

    def resolve_all_refs(self):
        for ir, ref_str, fila, col in self.pending_refs:
            if not ref_str.startswith("#"):
                raise SemanticError(f"Solo se soportan referencias locales (#/...), recibido: '{ref_str}'", fila, col)
            target = self.schemas_by_pointer.get(ref_str)
            if target is None:
                raise SemanticError(f"Referencia no resuelta: '{ref_str}' no existe en el esquema", fila, col)
            ir.ref_target = target

def escape_json_pointer(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")

def compile_schema_ast(ast: AstNode, pointer: str, symtab: SymbolTable) -> SchemaIR:
    if ast.tipo == "bool":
        ir = SchemaIR(pointer=pointer, boolean_schema=ast.valor)
        symtab.register(pointer, ir)
        return ir

    if ast.tipo != "object":
        raise SemanticError(f"Un esquema debe ser un objeto o booleano, se encontró '{ast.tipo}'", ast.fila, ast.col)

    ir = SchemaIR(pointer=pointer)
    symtab.register(pointer, ir)
    props: dict[str, tuple[dict, AstNode]] = ast.valor

    # 1. $defs
    if "$defs" in props:
        _, defs_node = props["$defs"]
        if defs_node.tipo != "object":
            raise SemanticError("'$defs' debe ser un objeto", defs_node.fila, defs_node.col)
        for def_name, (_, def_ast) in defs_node.valor.items():
            def_ptr = f"{pointer}/$defs/{escape_json_pointer(def_name)}"
            compile_schema_ast(def_ast, def_ptr, symtab)

    # 2. $ref
    if "$ref" in props:
        _, ref_node = props["$ref"]
        if ref_node.tipo != "string":
            raise SemanticError("'$ref' debe ser una cadena", ref_node.fila, ref_node.col)
        symtab.add_pending_ref(ir, ref_node.valor, ref_node.fila, ref_node.col)

    # 3. Tier A: type, const, enum, properties, additionalProperties, items, límites
    if "type" in props:
        _, type_node = props["type"]
        if type_node.tipo == "string":
            if type_node.valor not in VALID_TYPES:
                raise SemanticError(f"Tipo inválido '{type_node.valor}'", type_node.fila, type_node.col)
            ir.tier_a.allowed_types = {type_node.valor}
        elif type_node.tipo == "array":
            if not type_node.valor or not all(n.tipo == "string" and n.valor in VALID_TYPES for n in type_node.valor):
                raise SemanticError("'type' como arreglo requiere tipos primitivos válidos no vacíos", type_node.fila, type_node.col)
            ir.tier_a.allowed_types = {n.valor for n in type_node.valor}
        else:
            raise SemanticError("'type' debe ser string o array de strings", type_node.fila, type_node.col)

    if "const" in props:
        _, const_node = props["const"]
        ir.tier_a.const_value = (True, _ast_to_python(const_node))

    if "enum" in props:
        _, enum_node = props["enum"]
        if enum_node.tipo != "array" or len(enum_node.valor) == 0:
            raise SemanticError("'enum' debe ser un arreglo no vacío", enum_node.fila, enum_node.col)
        ir.tier_a.enum_values = [_ast_to_python(item) for item in enum_node.valor]

    if "properties" in props:
        _, p_node = props["properties"]
        if p_node.tipo != "object":
            raise SemanticError("'properties' debe ser un objeto", p_node.fila, p_node.col)
        for prop_name, (_, sub_ast) in p_node.valor.items():
            sub_ptr = f"{pointer}/properties/{escape_json_pointer(prop_name)}"
            ir.tier_a.properties[prop_name] = compile_schema_ast(sub_ast, sub_ptr, symtab)

    if "additionalProperties" in props:
        _, ap_node = props["additionalProperties"]
        if ap_node.tipo == "bool":
            ir.tier_a.additional_properties = ap_node.valor
        elif ap_node.tipo == "object":
            ir.tier_a.additional_properties = compile_schema_ast(ap_node, f"{pointer}/additionalProperties", symtab)
        else:
            raise SemanticError("'additionalProperties' debe ser booleano u objeto", ap_node.fila, ap_node.col)

    if "items" in props:
        _, items_node = props["items"]
        ir.tier_a.items = compile_schema_ast(items_node, f"{pointer}/items", symtab)

    for num_kw, attr in [
        ("minimum", "minimum"),
        ("maximum", "maximum"),
        ("exclusiveMinimum", "exclusive_minimum"),
        ("exclusiveMaximum", "exclusive_maximum"),
        ("multipleOf", "multiple_of"),
    ]:
        if num_kw in props:
            _, n_node = props[num_kw]
            if n_node.tipo != "number":
                raise SemanticError(f"'{num_kw}' debe ser numérico", n_node.fila, n_node.col)
            if num_kw == "multipleOf" and n_node.valor <= 0:
                raise SemanticError("'multipleOf' debe ser estrictamente mayor que 0", n_node.fila, n_node.col)
            setattr(ir.tier_a, attr, float(n_node.valor))

    # 4. Tier B: required y contadores
    if "required" in props:
        _, req_node = props["required"]
        if req_node.tipo != "array" or not all(n.tipo == "string" for n in req_node.valor):
            raise SemanticError("'required' debe ser un arreglo de cadenas", req_node.fila, req_node.col)
        seen = set()
        for idx, item_node in enumerate(req_node.valor):
            field_name = item_node.valor
            if field_name in seen:
                raise SemanticError(f"Propiedad duplicada '{field_name}' en 'required'", item_node.fila, item_node.col)
            seen.add(field_name)
            bit = 1 << idx
            ir.tier_b.required_mask_map[field_name] = bit
            ir.tier_b.required_target_mask |= bit

    for int_kw, attr in [
        ("minItems", "min_items"),
        ("maxItems", "max_items"),
        ("minLength", "min_length"),
        ("maxLength", "max_length"),
        ("minProperties", "min_properties"),
        ("maxProperties", "max_properties"),
    ]:
        if int_kw in props:
            _, i_node = props[int_kw]
            if i_node.tipo != "number" or not isinstance(i_node.valor, int) or i_node.valor < 0:
                raise SemanticError(f"'{int_kw}' debe ser un entero >= 0", i_node.fila, i_node.col)
            target_tier = ir.tier_a if "Length" in int_kw else ir.tier_b
            setattr(target_tier, attr, i_node.valor)

    # 5. Tier C: combinadores, pattern, uniqueItems
    for comb_kw, attr in [("allOf", "all_of"), ("anyOf", "any_of"), ("oneOf", "one_of")]:
        if comb_kw in props:
            _, c_node = props[comb_kw]
            if c_node.tipo != "array" or len(c_node.valor) == 0:
                raise SemanticError(f"'{comb_kw}' debe ser un arreglo no vacío de esquemas", c_node.fila, c_node.col)
            sub_list = [
                compile_schema_ast(sub_ast, f"{pointer}/{comb_kw}/{i}", symtab)
                for i, sub_ast in enumerate(c_node.valor)
            ]
            setattr(ir.tier_c, attr, sub_list)

    if "not" in props:
        _, not_node = props["not"]
        ir.tier_c.not_schema = compile_schema_ast(not_node, f"{pointer}/not", symtab)

    if "pattern" in props:
        _, pat_node = props["pattern"]
        if pat_node.tipo != "string":
            raise SemanticError("'pattern' debe ser una cadena regex", pat_node.fila, pat_node.col)
        ir.tier_c.pattern = pat_node.valor

    if "uniqueItems" in props:
        _, u_node = props["uniqueItems"]
        if u_node.tipo != "bool":
            raise SemanticError("'uniqueItems' debe ser booleano", u_node.fila, u_node.col)
        ir.tier_c.unique_items = u_node.valor

    return ir


def detect_unproductive_cycles(root_ir: SchemaIR):
    epsilon_state: dict[str, int] = {}

    def dfs(node: SchemaIR, epsilon_path: list[str]):
        if node.boolean_schema is not None:
            return

        st = epsilon_state.get(node.pointer, 0)
        if st == 1:
            ciclo_str = " -> ".join(epsilon_path + [node.pointer])
            raise SemanticError(
                f"Ciclo no productivo (recursión infinita sin consumir tokens): {ciclo_str}",
                0,
                0,
            )
        if st == 2:
            return

        epsilon_state[node.pointer] = 1
        current_path = epsilon_path + [node.pointer]

        epsilon_neighbors: list[SchemaIR] = []
        if node.ref_target:
            epsilon_neighbors.append(node.ref_target)
        epsilon_neighbors.extend(node.tier_c.all_of)
        epsilon_neighbors.extend(node.tier_c.any_of)
        epsilon_neighbors.extend(node.tier_c.one_of)
        if node.tier_c.not_schema:
            epsilon_neighbors.append(node.tier_c.not_schema)

        for neighbor in epsilon_neighbors:
            dfs(neighbor, current_path)

        epsilon_state[node.pointer] = 2

        productive_children: list[SchemaIR] = list(node.tier_a.properties.values())
        if isinstance(node.tier_a.additional_properties, SchemaIR):
            productive_children.append(node.tier_a.additional_properties)
        if node.tier_a.items:
            productive_children.append(node.tier_a.items)

        for child in productive_children:
            dfs(child, [])

    dfs(root_ir, [])
