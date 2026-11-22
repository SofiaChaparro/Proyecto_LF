"""
Fase 3 (XSD): validación contra el meta-esquema de XML Schema, tabla de símbolos,
resolución de referencias (type= / ref=), detección de ciclos no productivos y
construcción de la representación intermedia (IR) que consume la Fase 4.

Subconjunto soportado de XSD 1.0:
  schema, element, complexType, simpleType, sequence, choice, all, attribute,
  restriction (+ facetas), annotation/documentation/appinfo.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Optional, Union

from compiler.f2_syntactic.ast_builder_xsd import XmlElement, XmlText
# (f4 primero: evita el import circular histórico f3.semantic <-> f4.dpda_builder)
from compiler.f4_dpda.regex_afd import RegexCompilationError, validate_regex_subset
from compiler.f3_semantic.semantic import SemanticError

XSD_NS = "http://www.w3.org/2001/XMLSchema"
MAX_REQUIRED_BITS = 64

STRING_TYPES = {"string", "normalizedString", "token", "anyURI", "language", "NMTOKEN", "Name", "NCName", "ID", "IDREF"}
INTEGER_TYPES = {
    "integer", "long", "int", "short", "byte", "nonNegativeInteger", "positiveInteger",
    "nonPositiveInteger", "negativeInteger", "unsignedLong", "unsignedInt", "unsignedShort", "unsignedByte",
}
NUMERIC_TYPES = INTEGER_TYPES | {"decimal", "float", "double"}
DATE_TYPES = {"date", "dateTime", "time"}
BUILTIN_TYPES: dict[str, str] = {
    **{n: "string" for n in STRING_TYPES},
    **{n: "numeric" for n in NUMERIC_TYPES},
    "boolean": "boolean",
    **{n: "date" for n in DATE_TYPES},
}

FACETS_BY_CATEGORY = {
    "string": {"enumeration", "pattern", "length", "minLength", "maxLength"},
    "numeric": {"enumeration", "pattern", "minInclusive", "maxInclusive", "minExclusive", "maxExclusive",
                "totalDigits", "fractionDigits"},
    "boolean": {"enumeration", "pattern"},
    "date": {"enumeration", "pattern"},
}
ALL_FACETS = {
    "enumeration", "pattern", "length", "minLength", "maxLength", "minInclusive", "maxInclusive",
    "minExclusive", "maxExclusive", "totalDigits", "fractionDigits",
}

# Meta-esquema: atributos y elementos hijos permitidos por cada construcción XSD.
_COMMON_ATTRS = {"id"}
META_ATTRS: dict[str, set[str]] = {
    "schema": {"targetNamespace", "elementFormDefault", "attributeFormDefault", "version"} | _COMMON_ATTRS,
    "element": {"name", "ref", "type", "minOccurs", "maxOccurs", "default", "fixed"} | _COMMON_ATTRS,
    "complexType": {"name"} | _COMMON_ATTRS,
    "simpleType": {"name"} | _COMMON_ATTRS,
    "sequence": {"minOccurs", "maxOccurs"} | _COMMON_ATTRS,
    "choice": {"minOccurs", "maxOccurs"} | _COMMON_ATTRS,
    "all": {"minOccurs", "maxOccurs"} | _COMMON_ATTRS,
    "attribute": {"name", "type", "use", "default", "fixed"} | _COMMON_ATTRS,
    "restriction": {"base"} | _COMMON_ATTRS,
    "annotation": set(_COMMON_ATTRS),
    "documentation": {"source"},
    "appinfo": {"source"},
    **{f: {"value", "fixed"} | _COMMON_ATTRS for f in ALL_FACETS},
}
META_CHILDREN: dict[str, set[str]] = {
    "schema": {"annotation", "element", "complexType", "simpleType"},
    "element": {"annotation", "complexType", "simpleType"},
    "complexType": {"annotation", "sequence", "choice", "all", "attribute"},
    "simpleType": {"annotation", "restriction"},
    "sequence": {"annotation", "element", "sequence", "choice"},
    "choice": {"annotation", "element", "sequence", "choice"},
    "all": {"annotation", "element"},
    "attribute": {"annotation", "simpleType"},
    "restriction": {"annotation"} | ALL_FACETS,
    "annotation": {"documentation", "appinfo"},
    "documentation": set(),
    "appinfo": set(),
    **{f: {"annotation"} for f in ALL_FACETS},
}


# ----------------------------------------------------------------------------------------------
# IR
# ----------------------------------------------------------------------------------------------
@dataclass
class XsdSimpleType:
    pointer: str
    fila: int = 0
    col: int = 0
    name: Optional[str] = None
    base: str = "string"                       # tipo predefinido raíz de la cadena de restricciones
    base_raw: str = ""
    enumeration: Optional[list[str]] = None
    pattern_groups: list[list[str]] = field(default_factory=list)   # grupos AND; patrones dentro del grupo OR
    length: Optional[int] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    min_inclusive: Optional[str] = None
    max_inclusive: Optional[str] = None
    min_exclusive: Optional[str] = None
    max_exclusive: Optional[str] = None
    total_digits: Optional[int] = None
    fraction_digits: Optional[int] = None
    keywords_used: list[str] = field(default_factory=list)

    @property
    def category(self) -> str:
        return BUILTIN_TYPES[self.base]

    @property
    def display_name(self) -> str:
        return self.name or (f"xs:{self.base}" if not self.has_facets() else f"restriction({self.base})")

    def has_facets(self) -> bool:
        return bool(
            self.enumeration is not None or self.pattern_groups or self.length is not None
            or self.min_length is not None or self.max_length is not None
            or self.min_inclusive is not None or self.max_inclusive is not None
            or self.min_exclusive is not None or self.max_exclusive is not None
            or self.total_digits is not None or self.fraction_digits is not None
        )


@dataclass
class XsdAttributeDecl:
    pointer: str
    name: str
    type: XsdSimpleType
    use: str = "optional"
    default: Optional[str] = None
    fixed: Optional[str] = None
    fila: int = 0
    col: int = 0
    type_raw: str = ""


@dataclass
class XsdParticle:
    pointer: str
    kind: str                                   # 'element' | 'sequence' | 'choice' | 'all'
    min_occurs: int = 1
    max_occurs: Optional[int] = 1               # None = unbounded
    element: Optional["XsdElementDecl"] = None
    children: list["XsdParticle"] = field(default_factory=list)
    fila: int = 0
    col: int = 0


@dataclass
class XsdComplexType:
    pointer: str
    name: Optional[str] = None
    particle: Optional[XsdParticle] = None
    attributes: list[XsdAttributeDecl] = field(default_factory=list)
    fila: int = 0
    col: int = 0

    @property
    def display_name(self) -> str:
        return self.name or "complexType (anónimo)"


@dataclass
class XsdElementDecl:
    pointer: str
    name: str
    type: Union[XsdSimpleType, XsdComplexType, None] = None
    default: Optional[str] = None
    fixed: Optional[str] = None
    min_occurs: int = 1
    max_occurs: Optional[int] = 1
    is_global: bool = False
    ref_raw: Optional[str] = None
    type_raw: Optional[str] = None
    fila: int = 0
    col: int = 0


@dataclass
class XsdSchemaIR:
    pointer: str = "#"
    fila: int = 0
    col: int = 0
    annotations: dict[str, Any] = field(default_factory=dict)
    keywords_used: list[str] = field(default_factory=list)
    global_elements: dict[str, XsdElementDecl] = field(default_factory=dict)
    complex_types: list[XsdComplexType] = field(default_factory=list)
    simple_types: list[XsdSimpleType] = field(default_factory=list)


class XsdSymbolTable:
    def __init__(self) -> None:
        self.nodes_by_pointer: dict[str, Any] = {}
        self.roles_by_pointer: dict[str, str] = {}
        self.resolved_refs: list[dict[str, str]] = []
        self.ref_raw_by_pointer: dict[str, str] = {}

    def register(self, pointer: str, node: Any, role: str) -> None:
        self.nodes_by_pointer[pointer] = node
        self.roles_by_pointer[pointer] = role

    def add_ref(self, source: str, target: str, raw: str) -> None:
        self.resolved_refs.append({"source": source, "target": target})
        self.ref_raw_by_pointer[source] = raw


# ----------------------------------------------------------------------------------------------
# Compilador XSD -> IR
# ----------------------------------------------------------------------------------------------
def _enum_key(value: str, category: str) -> Any:
    """Forma canónica de un valor de enumeración, para detectar duplicados lógicos.

    En tipos numéricos ``1``, ``1.0`` y ``+1`` son el mismo valor; en ``boolean``, ``1`` y ``true``
    también (la misma idea que la comparación canónica de enumeraciones de JSON Schema).
    """
    if category == "numeric":
        try:
            return ("n", Decimal(value).normalize())
        except InvalidOperation:
            return ("s", value.strip())
    if category == "boolean":
        v = value.strip()
        return ("b", {"1": "true", "0": "false"}.get(v, v))
    return ("s", value)


def _split_qname(qname: str) -> tuple[str, str]:
    if ":" in qname:
        pfx, local = qname.split(":", 1)
        return pfx, local
    return "", qname


class _XsdCompiler:
    def __init__(self, symtab: XsdSymbolTable) -> None:
        self.symtab = symtab
        self.schema = XsdSchemaIR()
        self.xs_prefixes: set[str] = set()
        self.global_nodes: dict[str, dict[str, XmlElement]] = {"element": {}, "complexType": {}, "simpleType": {}}
        self.simple_cache: dict[str, XsdSimpleType] = {}
        self.simple_in_progress: set[str] = set()
        self.complex_cache: dict[str, XsdComplexType] = {}
        self.element_cache: dict[str, XsdElementDecl] = {}
        self.builtin_cache: dict[str, XsdSimpleType] = {}
        self.audited: set[str] = set()

    def unique_pointer(self, pointer: str) -> str:
        """Evita colisiones de punteros entre hermanos con el mismo nombre (p. ej. a, b, a)."""
        if pointer not in self.symtab.nodes_by_pointer:
            return pointer
        n = 1
        while f"{pointer}#{n}" in self.symtab.nodes_by_pointer:
            n += 1
        return f"{pointer}#{n}"

    # ----- utilidades de meta-esquema -----
    def _err(self, msg: str, node: Union[XmlElement, XmlText], pointer: str) -> SemanticError:
        return SemanticError(msg, node.fila, node.col, pointer)

    def local(self, node: XmlElement, pointer: str) -> str:
        pfx, loc = _split_qname(node.nombre)
        if pfx not in self.xs_prefixes:
            raise self._err(
                f"Elemento '{node.nombre}' fuera del espacio de nombres XSD ({XSD_NS})", node, pointer
            )
        return loc

    def check_node(self, node: XmlElement, kind: str, pointer: str) -> list[XmlElement]:
        """Valida atributos y estructura de hijos de 'node' contra el meta-esquema y devuelve sus hijos."""
        if kind not in META_ATTRS:
            raise self._err(f"Construcción no soportada por el meta-esquema XSD: '{node.nombre}'", node, pointer)
        self.audited.add(kind)
        allowed = META_ATTRS[kind]
        for aname, attr in node.atributos.items():
            if aname == "xmlns" or aname.startswith("xmlns:") or aname.startswith("xml:"):
                continue
            if aname not in allowed:
                raise SemanticError(
                    f"Atributo no reconocido por el meta-esquema en <{node.nombre}>: '{aname}'",
                    attr.fila, attr.col, pointer,
                )
            self.audited.add(f"@{aname}")
        children: list[XmlElement] = []
        for h in node.hijos:
            if isinstance(h, XmlText):
                if kind in ("documentation", "appinfo"):
                    continue
                raise self._err(f"Texto no permitido dentro de <{node.nombre}>: {h.valor.strip()!r}", h, pointer)
            loc = self.local(h, pointer)
            if kind in ("documentation", "appinfo"):
                continue
            if loc not in META_CHILDREN[kind]:
                raise self._err(
                    f"Elemento <{h.nombre}> no permitido dentro de <{node.nombre}> según el meta-esquema",
                    h, pointer,
                )
            children.append(h)
        return children

    def attr_value(self, node: XmlElement, name: str) -> Optional[str]:
        a = node.atributos.get(name)
        return a.valor if a else None

    def parse_occurs(self, node: XmlElement, pointer: str) -> tuple[int, Optional[int]]:
        min_o, max_o = 1, 1
        a = node.atributos.get("minOccurs")
        if a is not None:
            if not a.valor.isdigit():
                raise SemanticError("'minOccurs' debe ser un entero >= 0", a.valor_fila, a.valor_col, pointer)
            min_o = int(a.valor)
        b = node.atributos.get("maxOccurs")
        if b is not None:
            if b.valor == "unbounded":
                max_o = None
            elif b.valor.isdigit():
                max_o = int(b.valor)
            else:
                raise SemanticError(
                    "'maxOccurs' debe ser un entero >= 0 o 'unbounded'", b.valor_fila, b.valor_col, pointer
                )
        if max_o is not None and min_o > max_o:
            raise SemanticError(
                f"Rango insatisfacible: 'minOccurs' ({min_o}) es mayor que 'maxOccurs' ({max_o})",
                (a or b).fila, (a or b).col, pointer,
            )
        return min_o, max_o

    def collect_annotation(self, node: XmlElement, children: list[XmlElement], pointer: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for ch in children:
            if self.local(ch, pointer) != "annotation":
                continue
            for doc in self.check_node(ch, "annotation", pointer):
                kind = self.local(doc, pointer)
                self.check_node(doc, kind, pointer)
                text = "".join(h.valor for h in doc.hijos if isinstance(h, XmlText)).strip()
                if text:
                    out[kind] = text
        return out

    # ----- referencias a tipos -----
    def builtin(self, local: str) -> XsdSimpleType:
        if local not in self.builtin_cache:
            self.builtin_cache[local] = XsdSimpleType(pointer=f"xs:{local}", name=f"xs:{local}", base=local, base_raw=f"xs:{local}")
        return self.builtin_cache[local]

    def resolve_type(self, raw: str, node: XmlElement, attr_node, pointer: str, source_pointer: str):
        """Resuelve type="..." a un tipo simple, complejo o predefinido."""
        pfx, loc = _split_qname(raw)
        fila = attr_node.valor_fila if attr_node else node.fila
        col = attr_node.valor_col if attr_node else node.col
        if pfx in self.xs_prefixes and (pfx != "" or loc not in self.global_nodes["simpleType"]):
            if loc in BUILTIN_TYPES:
                return self.builtin(loc)
            if loc == "anyType" or loc == "anySimpleType":
                raise SemanticError(f"Tipo predefinido no soportado: '{raw}'", fila, col, pointer)
            if pfx != "":
                raise SemanticError(f"Tipo predefinido desconocido: '{raw}'", fila, col, pointer)
        if loc in self.global_nodes["simpleType"]:
            st = self.get_simple(loc)
            self.symtab.add_ref(source_pointer, st.pointer, raw)
            return st
        if loc in self.global_nodes["complexType"]:
            ct = self.get_complex(loc)
            self.symtab.add_ref(source_pointer, ct.pointer, raw)
            return ct
        raise SemanticError(f"Referencia no resuelta: el tipo '{raw}' no existe en la tabla de símbolos", fila, col, pointer)

    # ----- simpleType -----
    def get_simple(self, name: str) -> XsdSimpleType:
        if name in self.simple_cache:
            return self.simple_cache[name]
        node = self.global_nodes["simpleType"][name]
        if name in self.simple_in_progress:
            raise self._err(f"Restricción cíclica en el tipo simple '{name}'", node, f"#/simpleType[{name}]")
        self.simple_in_progress.add(name)
        st = self.compile_simple(node, f"#/simpleType[{name}]", name)
        self.simple_in_progress.discard(name)
        self.simple_cache[name] = st
        return st

    def compile_simple(self, node: XmlElement, pointer: str, name: Optional[str]) -> XsdSimpleType:
        children = self.check_node(node, "simpleType", pointer)
        restrictions = [c for c in children if self.local(c, pointer) == "restriction"]
        if len(restrictions) != 1:
            raise self._err("<simpleType> debe contener exactamente una <restriction>", node, pointer)
        rnode = restrictions[0]
        rptr = f"{pointer}/restriction"
        rchildren = self.check_node(rnode, "restriction", rptr)
        base_attr = rnode.atributos.get("base")
        if base_attr is None:
            raise self._err("<restriction> requiere el atributo 'base'", rnode, rptr)

        base_type = self.resolve_type(base_attr.valor, rnode, base_attr, rptr, pointer)
        if not isinstance(base_type, XsdSimpleType):
            raise SemanticError(
                f"La base '{base_attr.valor}' de la restricción debe ser un tipo simple",
                base_attr.valor_fila, base_attr.valor_col, rptr,
            )

        st = XsdSimpleType(
            pointer=pointer, fila=node.fila, col=node.col, name=name,
            base=base_type.base, base_raw=base_attr.valor,
            enumeration=list(base_type.enumeration) if base_type.enumeration is not None else None,
            pattern_groups=[list(g) for g in base_type.pattern_groups],
            length=base_type.length, min_length=base_type.min_length, max_length=base_type.max_length,
            min_inclusive=base_type.min_inclusive, max_inclusive=base_type.max_inclusive,
            min_exclusive=base_type.min_exclusive, max_exclusive=base_type.max_exclusive,
            total_digits=base_type.total_digits, fraction_digits=base_type.fraction_digits,
        )
        category = BUILTIN_TYPES[st.base]
        allowed_facets = FACETS_BY_CATEGORY[category]

        enum_values: list[str] = []
        enum_node: Optional[XmlElement] = None
        enum_keys: dict[Any, str] = {}
        pattern_group: list[str] = []
        for fnode in rchildren:
            facet = self.local(fnode, rptr)
            if facet == "annotation":
                continue
            self.check_node(fnode, facet, rptr)
            if facet not in allowed_facets:
                raise self._err(
                    f"La faceta '{facet}' no es aplicable al tipo base 'xs:{st.base}' ({category})", fnode, rptr
                )
            vattr = fnode.atributos.get("value")
            if vattr is None:
                raise self._err(f"La faceta '{facet}' requiere el atributo 'value'", fnode, rptr)
            val = vattr.valor
            st.keywords_used.append(facet)
            if facet == "enumeration":
                enum_node = enum_node or fnode
                if category == "numeric":
                    self._decimal(val, vattr, rptr)
                key = _enum_key(val, category)
                if key in enum_keys:
                    same = enum_keys[key]
                    detail = f" (equivale a {same!r})" if same != val else ""
                    raise SemanticError(
                        f"La enumeración contiene valores duplicados: {val!r}{detail}",
                        vattr.valor_fila, vattr.valor_col, rptr,
                    )
                enum_keys[key] = val
                enum_values.append(val)
            elif facet == "pattern":
                self._validate_pattern(val, vattr, rptr)
                pattern_group.append(val)
            elif facet in ("length", "minLength", "maxLength", "totalDigits", "fractionDigits"):
                if not val.isdigit():
                    raise SemanticError(f"'{facet}' debe ser un entero >= 0", vattr.valor_fila, vattr.valor_col, rptr)
                attr = {"length": "length", "minLength": "min_length", "maxLength": "max_length",
                        "totalDigits": "total_digits", "fractionDigits": "fraction_digits"}[facet]
                setattr(st, attr, int(val))
            else:
                self._decimal(val, vattr, rptr)
                setattr(st, {"minInclusive": "min_inclusive", "maxInclusive": "max_inclusive",
                             "minExclusive": "min_exclusive", "maxExclusive": "max_exclusive"}[facet], val)
        if enum_values:
            st.enumeration = enum_values
        if pattern_group:
            st.pattern_groups.append(pattern_group)

        self._check_facet_consistency(st, rnode, rptr)
        self.schema.simple_types.append(st)
        self.symtab.register(pointer, st, "Tipo simple" if name else "Tipo simple anónimo")
        return st

    def _decimal(self, val: str, attr, pointer: str) -> Decimal:
        try:
            return Decimal(val)
        except InvalidOperation:
            raise SemanticError(f"Valor numérico inválido en faceta: {val!r}", attr.valor_fila, attr.valor_col, pointer)

    def _validate_pattern(self, pat: str, attr, pointer: str) -> None:
        try:
            validate_regex_subset("^(" + pat + ")$")
        except RegexCompilationError as exc:
            raise SemanticError(
                f"Patrón regex inválido o fuera del lenguaje regular en 'pattern': {exc}",
                attr.valor_fila, attr.valor_col, pointer,
            )

    def _check_facet_consistency(self, st: XsdSimpleType, node: XmlElement, pointer: str) -> None:
        def bad(msg: str) -> SemanticError:
            return SemanticError(msg, node.fila, node.col, pointer)

        if st.length is not None and (st.min_length is not None or st.max_length is not None):
            if (st.min_length is not None and st.length < st.min_length) or (
                st.max_length is not None and st.length > st.max_length
            ):
                raise bad("Rango insatisfacible: 'length' contradice 'minLength'/'maxLength'")
        if st.min_length is not None and st.max_length is not None and st.min_length > st.max_length:
            raise bad(f"Rango insatisfacible: 'minLength' ({st.min_length}) es mayor que 'maxLength' ({st.max_length})")
        d = lambda v: Decimal(v) if v is not None else None  # noqa: E731
        lo_i, hi_i, lo_e, hi_e = d(st.min_inclusive), d(st.max_inclusive), d(st.min_exclusive), d(st.max_exclusive)
        if lo_i is not None and hi_i is not None and lo_i > hi_i:
            raise bad(f"Rango insatisfacible: 'minInclusive' ({lo_i}) es mayor que 'maxInclusive' ({hi_i})")
        for a, b, na, nb in ((lo_e, hi_e, "minExclusive", "maxExclusive"), (lo_e, hi_i, "minExclusive", "maxInclusive"),
                             (lo_i, hi_e, "minInclusive", "maxExclusive")):
            if a is not None and b is not None and a >= b:
                raise bad(f"Intervalo numérico vacío entre '{na}' ({a}) y '{nb}' ({b})")
        if st.total_digits is not None and st.fraction_digits is not None and st.fraction_digits > st.total_digits:
            raise bad("'fractionDigits' no puede exceder 'totalDigits'")

    # ----- valores por defecto y fijos -----
    @staticmethod
    def _value_violation(value: str, st: XsdSimpleType) -> Optional[str]:
        """Comprueba un valor contra el tipo y las facetas con el mismo verificador que usa el validador."""
        # Importación diferida: f4 importa este módulo, así que no puede importarse al cargarlo.
        from compiler.f4_dpda.dpda_builder_xsd import XsdDPDABuilder
        from compiler.f4_dpda.dpda_simulator_xsd import check_simple_value

        builder = XsdDPDABuilder()
        spec = builder._simple_spec(st)
        return check_simple_value(value, spec, builder.compiled_dfas)

    def check_default_fixed(
        self, node: XmlElement, pointer: str, type_: Any, attribute_use: Optional[str] = None
    ) -> None:
        """``default`` y ``fixed``: no coexisten, solo en tipos simples y con un valor válido para el tipo."""
        d = node.atributos.get("default")
        f = node.atributos.get("fixed")
        if d is None and f is None:
            return
        if d is not None and f is not None:
            raise SemanticError("No pueden declararse 'default' y 'fixed' a la vez", d.fila, d.col, pointer)
        attr = d if d is not None else f
        kw = "default" if d is not None else "fixed"
        if attribute_use is not None and kw == "default" and attribute_use != "optional":
            raise SemanticError("'default' solo se permite con use=\"optional\"", attr.fila, attr.col, pointer)
        if not isinstance(type_, XsdSimpleType):
            raise SemanticError(f"'{kw}' solo se permite en elementos de tipo simple", attr.fila, attr.col, pointer)
        err = self._value_violation(attr.valor, type_)
        if err:
            raise SemanticError(
                f"El valor de '{kw}' no es válido para el tipo {type_.display_name}: {err}",
                attr.valor_fila, attr.valor_col, pointer,
            )

    # ----- atributos -----
    def compile_attribute(self, node: XmlElement, parent_ptr: str) -> XsdAttributeDecl:
        name_a = node.atributos.get("name")
        if name_a is None:
            raise self._err("<attribute> requiere el atributo 'name'", node, parent_ptr)
        pointer = f"{parent_ptr}/attribute[{name_a.valor}]"
        children = self.check_node(node, "attribute", pointer)
        use = self.attr_value(node, "use") or "optional"
        if use not in ("optional", "required", "prohibited"):
            a = node.atributos["use"]
            raise SemanticError("'use' debe ser optional, required o prohibited", a.valor_fila, a.valor_col, pointer)
        anon = [c for c in children if self.local(c, pointer) == "simpleType"]
        type_a = node.atributos.get("type")
        if type_a and anon:
            raise self._err("<attribute> no puede tener 'type' y <simpleType> anónimo a la vez", node, pointer)
        if type_a:
            t = self.resolve_type(type_a.valor, node, type_a, pointer, pointer)
            if not isinstance(t, XsdSimpleType):
                raise SemanticError("El tipo de un atributo debe ser simple", type_a.valor_fila, type_a.valor_col, pointer)
        elif anon:
            t = self.compile_simple(anon[0], f"{pointer}/simpleType", None)
        else:
            t = self.builtin("string")
        self.check_default_fixed(node, pointer, t, attribute_use=use)
        decl = XsdAttributeDecl(
            pointer=pointer, name=name_a.valor, type=t, use=use,
            default=self.attr_value(node, "default"), fixed=self.attr_value(node, "fixed"),
            fila=node.fila, col=node.col, type_raw=type_a.valor if type_a else "",
        )
        self.symtab.register(pointer, decl, "Atributo")
        return decl

    # ----- tipos complejos y partículas -----
    def get_complex(self, name: str) -> XsdComplexType:
        if name in self.complex_cache:
            return self.complex_cache[name]
        node = self.global_nodes["complexType"][name]
        ct = XsdComplexType(pointer=f"#/complexType[{name}]", name=name, fila=node.fila, col=node.col)
        self.complex_cache[name] = ct           # registrar antes de compilar: permite recursión
        self.fill_complex(ct, node)
        return ct

    def compile_anonymous_complex(self, node: XmlElement, pointer: str) -> XsdComplexType:
        ct = XsdComplexType(pointer=pointer, name=None, fila=node.fila, col=node.col)
        self.fill_complex(ct, node)
        return ct

    def fill_complex(self, ct: XsdComplexType, node: XmlElement) -> None:
        pointer = ct.pointer
        self.symtab.register(pointer, ct, "Tipo complejo" if ct.name else "Tipo complejo anónimo")
        self.schema.complex_types.append(ct)
        children = self.check_node(node, "complexType", pointer)
        content = [c for c in children if self.local(c, pointer) in ("sequence", "choice", "all")]
        if len(content) > 1:
            raise self._err("<complexType> admite un único modelo de contenido (sequence, choice o all)", content[1], pointer)
        if content:
            ct.particle = self.compile_particle(content[0], pointer, in_all=False)
        seen: set[str] = set()
        req = 0
        for ch in children:
            if self.local(ch, pointer) != "attribute":
                continue
            attr = self.compile_attribute(ch, pointer)
            if attr.name in seen:
                raise self._err(f"Atributo duplicado '{attr.name}' en el tipo complejo", ch, pointer)
            seen.add(attr.name)
            if attr.use == "prohibited":
                continue
            if attr.use == "required":
                req += 1
            ct.attributes.append(attr)
        if req > MAX_REQUIRED_BITS:
            raise self._err("Más de 64 atributos obligatorios: excede el límite de la máscara de bits", node, pointer)

    def compile_particle(self, node: XmlElement, parent_ptr: str, in_all: bool) -> XsdParticle:
        kind = self.local(node, parent_ptr)
        pointer = self.unique_pointer(f"{parent_ptr}/{kind}")
        children = self.check_node(node, kind, pointer)
        min_o, max_o = self.parse_occurs(node, pointer)
        p = XsdParticle(pointer=pointer, kind=kind, min_occurs=min_o, max_occurs=max_o, fila=node.fila, col=node.col)
        self.symtab.register(pointer, p, f"Modelo de contenido ({kind})")
        if kind == "all" and (min_o > 1 or (max_o is not None and max_o > 1)):
            raise self._err("<all> solo admite minOccurs/maxOccurs en {0,1}", node, pointer)
        names: set[str] = set()
        for ch in children:
            loc = self.local(ch, pointer)
            if loc == "annotation":
                continue
            if loc == "element":
                decl = self.compile_element(ch, pointer, is_global=False)
                if kind == "all":
                    if decl.max_occurs is None or decl.max_occurs > 1:
                        raise self._err(f"En <all>, el elemento '{decl.name}' solo admite maxOccurs <= 1", ch, pointer)
                    if decl.name in names:
                        raise self._err(f"Elemento duplicado '{decl.name}' dentro de <all>", ch, pointer)
                names.add(decl.name)
                p.children.append(XsdParticle(
                    pointer=decl.pointer, kind="element", min_occurs=decl.min_occurs, max_occurs=decl.max_occurs,
                    element=decl, fila=ch.fila, col=ch.col,
                ))
            else:
                p.children.append(self.compile_particle(ch, pointer, in_all=False))
        if kind == "all" and len(p.children) > MAX_REQUIRED_BITS:
            raise self._err(
                f"Más de {MAX_REQUIRED_BITS} elementos en <all>: excede el límite de la máscara de bits", node, pointer
            )
        return p

    # ----- elementos -----
    def compile_element(self, node: XmlElement, parent_ptr: str, is_global: bool) -> XsdElementDecl:
        name_a = node.atributos.get("name")
        ref_a = node.atributos.get("ref")
        label = name_a.valor if name_a else (f"ref:{ref_a.valor}" if ref_a else "?")
        pointer = self.unique_pointer(f"#/element[{label}]" if is_global else f"{parent_ptr}/element[{label}]")
        children = self.check_node(node, "element", pointer)
        if is_global and name_a is None:
            raise self._err("Un <element> global requiere el atributo 'name'", node, pointer)
        if name_a is None and ref_a is None:
            raise self._err("<element> requiere 'name' o 'ref'", node, pointer)
        if name_a is not None and ref_a is not None:
            raise self._err("<element> no puede tener 'name' y 'ref' a la vez", node, pointer)

        min_o, max_o = (1, 1) if is_global else self.parse_occurs(node, pointer)
        if is_global:
            for forbidden in ("minOccurs", "maxOccurs"):
                if forbidden in node.atributos:
                    a = node.atributos[forbidden]
                    raise SemanticError(f"'{forbidden}' no se permite en elementos globales", a.fila, a.col, pointer)

        if ref_a is not None:
            _, loc = _split_qname(ref_a.valor)
            if loc not in self.global_nodes["element"]:
                raise SemanticError(
                    f"Referencia no resuelta: el elemento '{ref_a.valor}' no existe en la tabla de símbolos",
                    ref_a.valor_fila, ref_a.valor_col, pointer,
                )
            target = self.get_global_element(loc)
            self.symtab.add_ref(pointer, target.pointer, ref_a.valor)
            decl = XsdElementDecl(
                pointer=pointer, name=target.name, type=target.type, default=target.default, fixed=target.fixed,
                min_occurs=min_o, max_occurs=max_o, ref_raw=ref_a.valor, fila=node.fila, col=node.col,
            )
            self.symtab.register(pointer, decl, "Referencia a elemento")
            return decl

        anon_c = [c for c in children if self.local(c, pointer) == "complexType"]
        anon_s = [c for c in children if self.local(c, pointer) == "simpleType"]
        type_a = node.atributos.get("type")
        if sum(map(bool, (type_a, anon_c, anon_s))) > 1:
            raise self._err("<element> admite solo una definición de tipo (type, complexType o simpleType)", node, pointer)

        decl = XsdElementDecl(
            pointer=pointer, name=name_a.valor, default=self.attr_value(node, "default"),
            fixed=self.attr_value(node, "fixed"), min_occurs=min_o, max_occurs=max_o,
            is_global=is_global, type_raw=type_a.valor if type_a else None, fila=node.fila, col=node.col,
        )
        self.symtab.register(pointer, decl, "Elemento global" if is_global else "Elemento")
        if type_a:
            decl.type = self.resolve_type(type_a.valor, node, type_a, pointer, pointer)
        elif anon_c:
            decl.type = self.compile_anonymous_complex(anon_c[0], f"{pointer}/complexType")
        elif anon_s:
            decl.type = self.compile_simple(anon_s[0], f"{pointer}/simpleType", None)
        else:
            raise self._err(
                f"El elemento '{decl.name}' no define su tipo (use 'type' o una definición anónima)", node, pointer
            )
        self.check_default_fixed(node, pointer, decl.type)
        return decl

    def get_global_element(self, name: str) -> XsdElementDecl:
        if name in self.element_cache:
            return self.element_cache[name]
        node = self.global_nodes["element"][name]
        decl = self.compile_element(node, "#", is_global=True)
        self.element_cache[name] = decl
        return decl

    # ----- raíz -----
    def compile_root(self, root: XmlElement) -> XsdSchemaIR:
        for aname, attr in root.atributos.items():
            if (aname == "xmlns" or aname.startswith("xmlns:")) and attr.valor == XSD_NS:
                self.xs_prefixes.add("" if aname == "xmlns" else aname.split(":", 1)[1])
        if not self.xs_prefixes:
            raise self._err(
                f"Falta declarar el espacio de nombres XSD ({XSD_NS}) con xmlns:xs en la raíz", root, "#"
            )
        if self.local(root, "#") != "schema":
            raise self._err(f"La raíz de un esquema XSD debe ser <schema>, se encontró <{root.nombre}>", root, "#")

        self.schema.fila, self.schema.col = root.fila, root.col
        children = self.check_node(root, "schema", "#")
        self.symtab.register("#", self.schema, "Esquema Raíz")
        self.schema.annotations = self.collect_annotation(root, children, "#")
        for key in ("targetNamespace", "elementFormDefault", "attributeFormDefault", "version"):
            if key in root.atributos:
                self.schema.annotations[key] = root.atributos[key].valor

        for ch in children:
            loc = self.local(ch, "#")
            if loc == "annotation":
                continue
            name_a = ch.atributos.get("name")
            if name_a is None:
                raise self._err(f"<{ch.nombre}> global requiere el atributo 'name'", ch, "#")
            if name_a.valor in self.global_nodes[loc]:
                raise SemanticError(
                    f"Declaración global duplicada de {loc} '{name_a.valor}'", name_a.valor_fila, name_a.valor_col, "#"
                )
            self.global_nodes[loc][name_a.valor] = ch
        if not self.global_nodes["element"]:
            raise self._err("El esquema debe declarar al menos un <element> global (raíz de documento)", root, "#")

        for name in self.global_nodes["simpleType"]:
            self.get_simple(name)
        for name in self.global_nodes["complexType"]:
            self.get_complex(name)
        for name in self.global_nodes["element"]:
            self.schema.global_elements[name] = self.get_global_element(name)

        self.schema.keywords_used = sorted(self.audited)
        return self.schema


def compile_schema_xsd(root: XmlElement, symtab: XsdSymbolTable) -> XsdSchemaIR:
    return _XsdCompiler(symtab).compile_root(root)


# ----------------------------------------------------------------------------------------------
# Productividad y ciclos
# ----------------------------------------------------------------------------------------------
def _particle_types(p: Optional[XsdParticle]) -> list[XsdComplexType]:
    if p is None:
        return []
    if p.kind == "element":
        return [p.element.type] if isinstance(p.element.type, XsdComplexType) else []
    out: list[XsdComplexType] = []
    for c in p.children:
        out.extend(_particle_types(c))
    return out


def detect_unproductive_cycles_xsd(schema: XsdSchemaIR) -> list[dict[str, str]]:
    """
    Lanza SemanticError si existe un tipo cuyo contenido obligatorio se contiene a sí mismo sin salida
    (ningún documento finito lo satisface). Devuelve los ciclos productivos (recursión opcional).
    """
    productive: set[int] = set()

    def ok(p: Optional[XsdParticle]) -> bool:
        if p is None or p.min_occurs == 0:
            return True
        if p.kind == "element":
            t = p.element.type
            return not isinstance(t, XsdComplexType) or id(t) in productive
        if p.kind == "choice":
            return not p.children or any(ok(c) for c in p.children)
        return all(ok(c) for c in p.children)

    changed = True
    while changed:
        changed = False
        for ct in schema.complex_types:
            if id(ct) not in productive and ok(ct.particle):
                productive.add(id(ct))
                changed = True
    for ct in schema.complex_types:
        if id(ct) not in productive:
            raise SemanticError(
                f"Ciclo no productivo detectado: el tipo '{ct.display_name}' exige recursivamente su propio "
                f"contenido sin alternativa finita (minOccurs >= 1)",
                ct.fila, ct.col, ct.pointer,
            )

    cycles: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    state: dict[int, int] = {}

    def dfs(ct: XsdComplexType, path: list[XsdComplexType]) -> None:
        state[id(ct)] = 1
        for nxt in _particle_types(ct.particle):
            if state.get(id(nxt)) == 1:
                edge = (ct.pointer, nxt.pointer)
                if edge not in seen_edges:
                    seen_edges.add(edge)
                    cycles.append({"from": ct.pointer, "to": nxt.pointer})
            elif id(nxt) not in state:
                dfs(nxt, path + [nxt])
        state[id(ct)] = 2

    for decl in schema.global_elements.values():
        if isinstance(decl.type, XsdComplexType) and id(decl.type) not in state:
            dfs(decl.type, [decl.type])
    for ct in schema.complex_types:
        if id(ct) not in state:
            dfs(ct, [ct])
    return cycles
