from dataclasses import dataclass, field
import json
import re
from typing import Any, Optional
from urllib.parse import unquote

from compiler.f2_syntactic.ast_builder import AstNode
from compiler.f4_dpda.regex_afd import RegexCompilationError, validate_regex_subset


class SemanticError(Exception):
    def __init__(self, message: str, fila: int, col: int, pointer: str = "#"):
        super().__init__(f"[Error Semántico {fila}:{col} en '{pointer}'] {message}")
        self.fila = fila
        self.col = col
        self.pointer = pointer


ANNOTATION_KEYWORDS = {
    "$schema", "$id", "$comment", "title", "description",
    "default", "examples", "deprecated", "readOnly", "writeOnly",
}

CORE_KEYWORDS = {
    "$defs", "$ref",
    "type", "const", "enum", "properties", "additionalProperties", "items",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength",
    "required", "minItems", "maxItems", "minProperties", "maxProperties",
    "allOf", "anyOf", "oneOf", "not", "pattern", "uniqueItems", "dependentRequired",
}

META_SCHEMA_KEYWORDS = ANNOTATION_KEYWORDS | CORE_KEYWORDS
VALID_TYPES = {"null", "boolean", "object", "array", "number", "string", "integer"}
MAX_REQUIRED_BITS = 64


@dataclass
class TierADirect:
    """(a) Reconocibles directamente por estados y pila del DPDA."""
    allowed_types: Optional[set[str]] = None
    const_value: tuple[bool, Any] = (False, None)
    enum_values: Optional[list[Any]] = None
    properties: dict[str, "SchemaIR"] = field(default_factory=dict)
    additional_properties: "bool | SchemaIR" = True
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
    fila: int = 0
    col: int = 0
    boolean_schema: Optional[bool] = None
    ref_raw: Optional[str] = None
    ref_target: Optional["SchemaIR"] = None
    annotations: dict[str, Any] = field(default_factory=dict)
    keywords_used: list[str] = field(default_factory=list)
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


def _canonical_json_key(val: Any) -> str:
    """Clave canónica según igualdad semántica de JSON Schema Draft 2020-12."""
    if isinstance(val, bool):
        return f"bool:{val}"
    if isinstance(val, (int, float)):
        num = int(val) if float(val).is_integer() else float(val)
        return f"num:{num}"
    if val is None:
        return "null"
    if isinstance(val, str):
        return f"str:{val}"
    if isinstance(val, list):
        return "arr:[" + ",".join(_canonical_json_key(x) for x in val) + "]"
    if isinstance(val, dict):
        items = sorted((k, _canonical_json_key(v)) for k, v in val.items())
        return "obj:{" + ",".join(f"{json.dumps(k)}:{v}" for k, v in items) + "}"
    return repr(val)

def _validate_regular_pattern(pattern: str, fila: int, col: int, pointer: str) -> None:
    """Verifica sintaxis regex, subconjunto regular y cotas anti-ReDoS usando el compilador AFD."""
    try:
        re.compile(pattern)
        validate_regex_subset(pattern)
    except (re.error, RegexCompilationError) as exc:
        raise SemanticError(
            f"Patrón regex inválido o fuera del lenguaje regular en 'pattern': {exc}",
            fila, col, pointer,
        )

def escape_json_pointer(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


class SymbolTable:
    def __init__(self):
        self.schemas_by_pointer: dict[str, SchemaIR] = {}
        self.pending_refs: list[tuple[SchemaIR, str, int, int]] = []
        self.resolved_refs: list[dict[str, str]] = []

    def register(self, pointer: str, ir: SchemaIR):
        self.schemas_by_pointer[pointer] = ir

    def add_pending_ref(self, ir: SchemaIR, ref_str: str, fila: int, col: int):
        ir.ref_raw = ref_str
        ir.fila = fila
        ir.col = col
        self.pending_refs.append((ir, ref_str, fila, col))

    def resolve_all_refs(self):
        self.resolved_refs.clear()
        for ir, ref_str, fila, col in self.pending_refs:
            if not ref_str.startswith("#"):
                raise SemanticError(
                    f"Solo se soportan referencias locales (#/...), recibido: '{ref_str}'",
                    fila, col, ir.pointer,
                )
            decoded_ref = "#" + unquote(ref_str[1:]) if len(ref_str) > 1 else "#"
            target = self.schemas_by_pointer.get(decoded_ref)
            if target is None:
                raise SemanticError(
                    f"Referencia no resuelta: '{ref_str}' no existe en la tabla de símbolos",
                    fila, col, ir.pointer,
                )
            ir.ref_target = target
            self.resolved_refs.append({"source": ir.pointer, "target": target.pointer})


def compile_schema_ast(ast: AstNode, pointer: str, symtab: SymbolTable) -> SchemaIR:
    if ast.tipo == "bool":
        ir = SchemaIR(pointer=pointer, fila=ast.fila, col=ast.col, boolean_schema=ast.valor)
        symtab.register(pointer, ir)
        return ir

    if ast.tipo != "object":
        raise SemanticError(
            f"Un esquema debe ser un objeto o booleano, se encontró '{ast.tipo}'",
            ast.fila, ast.col, pointer,
        )

    ir = SchemaIR(pointer=pointer, fila=ast.fila, col=ast.col)
    symtab.register(pointer, ir)
    props: dict[str, tuple[dict, AstNode]] = ast.valor

    # 1. Validación contra el meta-esquema y extracción de anotaciones
    for kw, (key_meta, val_node) in props.items():
        if kw not in META_SCHEMA_KEYWORDS:
            raise SemanticError(
                f"Palabra clave no reconocida por el meta-esquema: '{kw}'",
                key_meta.get("fila", ast.fila),
                key_meta.get("col", ast.col),
                pointer,
            )
        ir.keywords_used.append(kw)
        if kw in ANNOTATION_KEYWORDS:
            ir.annotations[kw] = _ast_to_python(val_node)

    # 2. $defs y $ref
    if "$defs" in props:
        _, defs_node = props["$defs"]
        if defs_node.tipo != "object":
            raise SemanticError("'$defs' debe ser un objeto", defs_node.fila, defs_node.col, pointer)
        for def_name, (_, def_ast) in defs_node.valor.items():
            compile_schema_ast(def_ast, f"{pointer}/$defs/{escape_json_pointer(def_name)}", symtab)

    if "$ref" in props:
        _, ref_node = props["$ref"]
        if ref_node.tipo != "string":
            raise SemanticError("'$ref' debe ser una cadena", ref_node.fila, ref_node.col, pointer)
        symtab.add_pending_ref(ir, ref_node.valor, ref_node.fila, ref_node.col)

    # 3. Tier A: directas en DPDA
    if "type" in props:
        _, t_node = props["type"]
        if t_node.tipo == "string" and t_node.valor in VALID_TYPES:
            ir.tier_a.allowed_types = {t_node.valor}
        elif t_node.tipo == "array" and t_node.valor and all(
            n.tipo == "string" and n.valor in VALID_TYPES for n in t_node.valor
        ):
            ir.tier_a.allowed_types = {n.valor for n in t_node.valor}
        else:
            raise SemanticError("'type' inválido según el meta-esquema", t_node.fila, t_node.col, pointer)

    if "const" in props:
        ir.tier_a.const_value = (True, _ast_to_python(props["const"][1]))

    if "enum" in props:
        _, e_node = props["enum"]
        if e_node.tipo != "array" or not e_node.valor:
            raise SemanticError("'enum' debe ser un arreglo no vacío", e_node.fila, e_node.col, pointer)
        seen_enum: set[str] = set()
        parsed_enum: list[Any] = []
        for item in e_node.valor:
            py_val = _ast_to_python(item)
            canon = _canonical_json_key(py_val)
            if canon in seen_enum:
                raise SemanticError(
                    f"El arreglo 'enum' contiene valores duplicados: {json.dumps(py_val, ensure_ascii=False)}",
                    item.fila, item.col, pointer,
                )
            seen_enum.add(canon)
            parsed_enum.append(py_val)
        ir.tier_a.enum_values = parsed_enum

    if "properties" in props:
        _, p_node = props["properties"]
        if p_node.tipo != "object":
            raise SemanticError("'properties' debe ser un objeto", p_node.fila, p_node.col, pointer)
        for prop_name, (_, sub_ast) in p_node.valor.items():
            ir.tier_a.properties[prop_name] = compile_schema_ast(
                sub_ast, f"{pointer}/properties/{escape_json_pointer(prop_name)}", symtab
            )

    if "additionalProperties" in props:
        _, ap_node = props["additionalProperties"]
        if ap_node.tipo == "bool":
            ir.tier_a.additional_properties = ap_node.valor
        elif ap_node.tipo == "object":
            ir.tier_a.additional_properties = compile_schema_ast(
                ap_node, f"{pointer}/additionalProperties", symtab
            )
        else:
            raise SemanticError("'additionalProperties' debe ser booleano u objeto", ap_node.fila, ap_node.col, pointer)

    if "items" in props:
        ir.tier_a.items = compile_schema_ast(props["items"][1], f"{pointer}/items", symtab)

    for num_kw, attr in [
        ("minimum", "minimum"), ("maximum", "maximum"),
        ("exclusiveMinimum", "exclusive_minimum"), ("exclusiveMaximum", "exclusive_maximum"),
        ("multipleOf", "multiple_of"),
    ]:
        if num_kw in props:
            _, n_node = props[num_kw]
            if n_node.tipo != "number":
                raise SemanticError(f"'{num_kw}' debe ser numérico", n_node.fila, n_node.col, pointer)
            if num_kw == "multipleOf" and n_node.valor <= 0:
                raise SemanticError("'multipleOf' debe ser > 0", n_node.fila, n_node.col, pointer)
            setattr(ir.tier_a, attr, float(n_node.valor))

    # 4. Tier B: registros y contadores
    if "required" in props:
        _, req_node = props["required"]
        if req_node.tipo != "array" or not all(n.tipo == "string" for n in req_node.valor):
            raise SemanticError("'required' debe ser un arreglo de cadenas", req_node.fila, req_node.col, pointer)
        if len(req_node.valor) > MAX_REQUIRED_BITS:
            raise SemanticError(
                "'required' excede el límite de 64 propiedades soportado por registros de máscara de bits",
                req_node.fila, req_node.col, pointer,
            )
        seen = set()
        for idx, item_node in enumerate(req_node.valor):
            fname = item_node.valor
            if fname in seen:
                raise SemanticError(f"Propiedad duplicada '{fname}' en 'required'", item_node.fila, item_node.col, pointer)
            seen.add(fname)
            bit = 1 << idx
            ir.tier_b.required_mask_map[fname] = bit
            ir.tier_b.required_target_mask |= bit

    for int_kw, attr in [
        ("minItems", "min_items"), ("maxItems", "max_items"),
        ("minLength", "min_length"), ("maxLength", "max_length"),
        ("minProperties", "min_properties"), ("maxProperties", "max_properties"),
    ]:
        if int_kw in props:
            _, i_node = props[int_kw]
            if i_node.tipo != "number" or not isinstance(i_node.valor, int) or i_node.valor < 0:
                raise SemanticError(f"'{int_kw}' debe ser un entero >= 0", i_node.fila, i_node.col, pointer)
            setattr(ir.tier_a if "Length" in int_kw else ir.tier_b, attr, i_node.valor)

    # Validación de consistencia de rangos e intervalos (Tier A y Tier B)
    bound_pairs = [
        ("minimum", ir.tier_a.minimum, "maximum", ir.tier_a.maximum),
        ("minLength", ir.tier_a.min_length, "maxLength", ir.tier_a.max_length),
        ("minItems", ir.tier_b.min_items, "maxItems", ir.tier_b.max_items),
        ("minProperties", ir.tier_b.min_properties, "maxProperties", ir.tier_b.max_properties),
    ]
    for kw_min, v_min, kw_max, v_max in bound_pairs:
        if v_min is not None and v_max is not None and v_min > v_max:
            _, min_node = props[kw_min]
            raise SemanticError(
                f"Rango insatisfacible: '{kw_min}' ({v_min}) es mayor que '{kw_max}' ({v_max})",
                min_node.fila, min_node.col, pointer,
            )

    strict_pairs = [
        ("exclusiveMinimum", ir.tier_a.exclusive_minimum, "exclusiveMaximum", ir.tier_a.exclusive_maximum),
        ("minimum", ir.tier_a.minimum, "exclusiveMaximum", ir.tier_a.exclusive_maximum),
        ("exclusiveMinimum", ir.tier_a.exclusive_minimum, "maximum", ir.tier_a.maximum),
    ]
    for kw_a, va, kw_b, vb in strict_pairs:
        if va is not None and vb is not None and va >= vb:
            _, node_a = props[kw_a]
            raise SemanticError(
                f"Intervalo numérico vacío entre '{kw_a}' ({va}) y '{kw_b}' ({vb})",
                node_a.fila, node_a.col, pointer,
            )

    # 5. Tier C: combinadores, pattern, uniqueItems, dependentRequired
    for comb_kw, attr in [("allOf", "all_of"), ("anyOf", "any_of"), ("oneOf", "one_of")]:
        if comb_kw in props:
            _, c_node = props[comb_kw]
            if c_node.tipo != "array" or not c_node.valor:
                raise SemanticError(f"'{comb_kw}' debe ser un arreglo no vacío", c_node.fila, c_node.col, pointer)
            setattr(
                ir.tier_c,
                attr,
                [compile_schema_ast(sub, f"{pointer}/{comb_kw}/{i}", symtab) for i, sub in enumerate(c_node.valor)],
            )

    if "not" in props:
        ir.tier_c.not_schema = compile_schema_ast(props["not"][1], f"{pointer}/not", symtab)

    if "pattern" in props:
        _, pat_node = props["pattern"]
        if pat_node.tipo != "string":
            raise SemanticError("'pattern' debe ser una cadena regex", pat_node.fila, pat_node.col, pointer)
        _validate_regular_pattern(pat_node.valor, pat_node.fila, pat_node.col, pointer)
        ir.tier_c.pattern = pat_node.valor

    if "uniqueItems" in props:
        _, u_node = props["uniqueItems"]
        if u_node.tipo != "bool":
            raise SemanticError("'uniqueItems' debe ser booleano", u_node.fila, u_node.col, pointer)
        ir.tier_c.unique_items = u_node.valor

    if "dependentRequired" in props:
        _, dep_node = props["dependentRequired"]
        if dep_node.tipo != "object":
            raise SemanticError("'dependentRequired' debe ser un objeto", dep_node.fila, dep_node.col, pointer)
        for k_prop, (_, req_arr) in dep_node.valor.items():
            if req_arr.tipo != "array" or not all(x.tipo == "string" for x in req_arr.valor):
                raise SemanticError(
                    f"'dependentRequired.{k_prop}' debe ser un arreglo de cadenas",
                    req_arr.fila, req_arr.col, pointer,
                )
            ir.tier_c.dependent_required[k_prop] = [x.valor for x in req_arr.valor]

    return ir


def detect_unproductive_cycles(
    root_ir: SchemaIR,
    symtab: Optional[SymbolTable] = None,
) -> list[dict[str, str]]:
    """
    Detecta ciclos no productivos (epsilon-ciclos infinitos -> lanza SemanticError)
    y retorna los ciclos productivos válidos (recursión que consume tokens).
    Si se pasa `symtab`, inspecciona también definiciones huérfanas en `$defs`.
    """
    epsilon_state: dict[str, int] = {}
    productive_cycles: list[dict[str, str]] = []
    seen_productive_edges: set[tuple[str, str]] = set()

    def register_productive(src_ptr: str, dst_ptr: str):
        edge = (src_ptr, dst_ptr)
        if edge not in seen_productive_edges:
            seen_productive_edges.add(edge)
            productive_cycles.append({"from": src_ptr, "to": dst_ptr})

    def dfs(node: SchemaIR, epsilon_path: list[str], full_ancestors: set[str]):
        if node.boolean_schema is not None:
            return

        st = epsilon_state.get(node.pointer, 0)
        if st == 1:
            ciclo_str = " -> ".join(epsilon_path + [node.pointer])
            raise SemanticError(
                f"Ciclo no productivo detectado (recursión sin consumir tokens): {ciclo_str}",
                node.fila, node.col, node.pointer,
            )
        if st == 2:
            return

        epsilon_state[node.pointer] = 1
        next_eps = epsilon_path + [node.pointer]
        next_ancestors = full_ancestors | {node.pointer}

        eps_neighbors: list[SchemaIR] = []
        if node.ref_target:
            eps_neighbors.append(node.ref_target)
        eps_neighbors.extend(node.tier_c.all_of)
        eps_neighbors.extend(node.tier_c.any_of)
        eps_neighbors.extend(node.tier_c.one_of)
        if node.tier_c.not_schema:
            eps_neighbors.append(node.tier_c.not_schema)

        for nb in eps_neighbors:
            if nb.pointer in full_ancestors and nb.pointer not in next_eps:
                register_productive(node.pointer, nb.pointer)
            else:
                dfs(nb, next_eps, next_ancestors)

        epsilon_state[node.pointer] = 2

        prod_children: list[SchemaIR] = list(node.tier_a.properties.values())
        if isinstance(node.tier_a.additional_properties, SchemaIR):
            prod_children.append(node.tier_a.additional_properties)
        if node.tier_a.items:
            prod_children.append(node.tier_a.items)

        for child in prod_children:
            if child.pointer in next_ancestors:
                register_productive(node.pointer, child.pointer)
            else:
                dfs(child, [], next_ancestors)

    dfs(root_ir, [], set())

    if symtab is not None:
        for ptr, ir_node in symtab.schemas_by_pointer.items():
            if epsilon_state.get(ptr, 0) == 0:
                dfs(ir_node, [], set())

    return productive_cycles
