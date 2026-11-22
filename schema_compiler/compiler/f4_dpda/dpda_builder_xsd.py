"""
Fase 4 (XSD): construcción del DPDA ponderado a partir de la IR del esquema XSD.

Alfabeto de entrada: tokens del lexer XML (PI, LT, LT_SLASH, GT, SLASH_GT, NAME, EQ, STRING, TEXT, EOF).

Diseño (análogo al DPDA de JSON Schema):
  * Estados   -> posiciones del modelo de contenido (autómata de posiciones de Glushkov por tipo complejo).
  * Pila      -> un marco por elemento abierto: {return_state, name, registros}. Permite la recursión por
                 referencia a tipos y la verificación de la etiqueta de cierre.
  * Registros -> máscara de atributos obligatorios (Tier B) y máscara de hijos de <all> (Tier B).
  * minOccurs/maxOccurs se compilan por desenrollado acotado de posiciones (Tier B, contadores).
  * Predicados-> verificación de valores (tipos predefinidos, facetas, pattern por AFD estático) (Tier A/C).
"""
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Union

from compiler.f3_semantic.semantic_xsd import (
    XsdAttributeDecl,
    XsdComplexType,
    XsdElementDecl,
    XsdParticle,
    XsdSchemaIR,
    XsdSimpleType,
)
from compiler.f4_dpda.dpda_model import (
    MAX_DPDA_STATES,
    DPDACompilationError,
    Predicate,
    StackOp,
    Transition,
    WeightedDPDA,
)
from compiler.f4_dpda.regex_afd import StaticDFA, compile_regex_to_dfa

MAX_CONTENT_POSITIONS = 512          # límite del desenrollado de minOccurs/maxOccurs por tipo complejo
IGNORABLE_ATTRS = ("xmlns*", "xsi:*", "xml:*")


# ---------------------------------------------------------------------------------------------
# Árbol de expresión regular de contenido + autómata de posiciones (Glushkov)
# ---------------------------------------------------------------------------------------------
@dataclass
class _RNode:
    kind: str                                    # 'sym' | 'cat' | 'alt' | 'star' | 'opt' | 'eps'
    pos: int = -1
    items: list["_RNode"] = field(default_factory=list)


class _ContentModel:
    """Compila una partícula (sequence/choice) en posiciones, first, follow y last."""

    def __init__(self, particle: XsdParticle):
        self.positions: list[XsdElementDecl] = []
        self.follow: dict[int, set[int]] = {}
        root = self._expand(particle)
        self.nullable, self.first, self.last = self._analyze(root)

    def _new_pos(self, decl: XsdElementDecl) -> int:
        if len(self.positions) >= MAX_CONTENT_POSITIONS:
            raise DPDACompilationError(
                f"El modelo de contenido excede {MAX_CONTENT_POSITIONS} posiciones tras desenrollar "
                f"minOccurs/maxOccurs (mitigación de recursos)"
            )
        self.positions.append(decl)
        self.follow[len(self.positions) - 1] = set()
        return len(self.positions) - 1

    def _body(self, p: XsdParticle) -> _RNode:
        if p.kind == "element":
            return _RNode("sym", pos=self._new_pos(p.element))
        items = [self._expand(c) for c in p.children]
        if not items:
            return _RNode("eps")
        return _RNode("cat" if p.kind == "sequence" else "alt", items=items)

    def _expand(self, p: XsdParticle) -> _RNode:
        m, n = p.min_occurs, p.max_occurs
        if n == 0:
            return _RNode("eps")
        parts = [self._body(p) for _ in range(m)]
        if n is None:
            parts.append(_RNode("star", items=[self._body(p)]))
        elif n > m:
            tail: Optional[_RNode] = None
            for _ in range(n - m):
                inner = [self._body(p)] + ([tail] if tail is not None else [])
                tail = _RNode("opt", items=[_RNode("cat", items=inner) if len(inner) > 1 else inner[0]])
            parts.append(tail)
        if not parts:
            return _RNode("eps")
        return parts[0] if len(parts) == 1 else _RNode("cat", items=parts)

    def _analyze(self, node: _RNode) -> tuple[bool, set[int], set[int]]:
        if node.kind == "sym":
            return False, {node.pos}, {node.pos}
        if node.kind == "eps":
            return True, set(), set()
        if node.kind == "alt":
            nullable, first, last = False, set(), set()
            for child in node.items:
                n, f, l = self._analyze(child)
                nullable, first, last = nullable or n, first | f, last | l
            return nullable, first, last
        if node.kind == "cat":
            acc_null, acc_first, acc_last = True, set(), set()
            for child in node.items:
                n, f, l = self._analyze(child)
                for x in acc_last:
                    self.follow[x] |= f
                if acc_null:
                    acc_first = acc_first | f
                acc_last = l | (acc_last if n else set())
                acc_null = acc_null and n
            return acc_null, acc_first, acc_last
        n, f, l = self._analyze(node.items[0])
        if node.kind == "star":
            for x in l:
                self.follow[x] |= f
        return True, f, l


# ---------------------------------------------------------------------------------------------
# Constructor del DPDA
# ---------------------------------------------------------------------------------------------
class XsdDPDABuilder:
    def __init__(self) -> None:
        self._next_id = 0
        self.states: dict[int, str] = {}
        self.transitions: list[Transition] = []
        self.compiled_dfas: list[StaticDFA] = []
        self.entries: dict[str, int] = {}
        self._complex_entry: dict[int, int] = {}
        self._simple_entry: dict[tuple[int, Optional[str]], int] = {}
        self.accept_state = self._new_state("S_ACCEPT")
        self.q_close_name = self._new_state("CLOSE_NAME")
        self.q_close_gt = self._new_state("CLOSE_GT")
        self._add_trans(self.accept_state, "EOF", self.accept_state)
        self._add_trans(
            self.q_close_name, "NAME", self.q_close_gt,
            predicates=[Predicate("CLOSE_NAME", None, cost=1)],
        )
        self._add_trans(self.q_close_gt, "GT", stack_op=StackOp.POP)

    # ----- infraestructura -----
    def _new_state(self, label: str) -> int:
        if len(self.states) >= MAX_DPDA_STATES:
            raise DPDACompilationError(
                f"El autómata excede el límite de {MAX_DPDA_STATES} estados (mitigación de recursos)"
            )
        sid = self._next_id
        self._next_id += 1
        self.states[sid] = f"q{sid}:{label}"
        return sid

    def _add_trans(
        self, src: int, token: str, dst: int = -1, *, key_match: Optional[str] = None,
        predicates: Optional[list[Predicate]] = None, stack_op: StackOp = StackOp.NONE, stack_arg: Any = None,
    ) -> None:
        self.transitions.append(Transition(
            src=src, token=token, key_match=key_match, consume=True,
            predicates=sorted(predicates or [], key=lambda p: p.cost),
            dst=dst, stack_op=stack_op, stack_arg=stack_arg,
        ))

    def _register_dfa(self, pattern: str) -> int:
        full = "^(" + pattern + ")$"
        for idx, existing in enumerate(self.compiled_dfas):
            if existing.pattern == pattern:
                return idx
        self.compiled_dfas.append(replace(compile_regex_to_dfa(full), pattern=pattern))
        return len(self.compiled_dfas) - 1

    def _simple_spec(self, st: XsdSimpleType, fixed: Optional[str] = None) -> dict[str, Any]:
        spec: dict[str, Any] = {"base": st.base}
        if st.enumeration is not None:
            spec["enumeration"] = list(st.enumeration)
        if st.pattern_groups:
            spec["pattern_dfas"] = [[self._register_dfa(p) for p in g] for g in st.pattern_groups]
        for key in ("length", "min_length", "max_length", "min_inclusive", "max_inclusive",
                    "min_exclusive", "max_exclusive", "total_digits", "fraction_digits"):
            val = getattr(st, key)
            if val is not None:
                spec[key] = val
        if fixed is not None:
            spec["fixed"] = fixed
        return spec

    # ----- entradas por tipo -----
    def _entry_for(self, decl: XsdElementDecl) -> int:
        t = decl.type
        if isinstance(t, XsdComplexType):
            return self._compile_complex(t)
        return self._compile_simple_element(t, decl.fixed)

    def _add_ignorable_attrs(self, entry: int, label: str) -> None:
        q_eq = self._new_state(f"{label}:ATTR_EQ_*")
        q_val = self._new_state(f"{label}:ATTR_VAL_*")
        for key in IGNORABLE_ATTRS:
            self._add_trans(entry, "NAME", q_eq, key_match=key)
        self._add_trans(q_eq, "EQ", q_val)
        self._add_trans(q_val, "STRING", entry)

    def _compile_simple_element(self, st: XsdSimpleType, fixed: Optional[str]) -> int:
        key = (id(st), fixed)
        if key in self._simple_entry:
            return self._simple_entry[key]
        label = st.pointer
        entry = self._new_state(f"{label}:SIMPLE_ATTRS")
        self._simple_entry[key] = entry
        self._add_ignorable_attrs(entry, label)
        spec = self._simple_spec(st, fixed)

        q_text = self._new_state(f"{label}:SIMPLE_TEXT")
        q_after = self._new_state(f"{label}:SIMPLE_AFTER_TEXT")
        self._add_trans(entry, "GT", q_text)
        self._add_trans(entry, "SLASH_GT", stack_op=StackOp.POP, predicates=[Predicate("SIMPLE_EMPTY", spec, cost=10)])
        self._add_trans(q_text, "TEXT", q_after, predicates=[Predicate("SIMPLE_TYPE", spec, cost=10)])
        self._add_trans(q_text, "LT_SLASH", self.q_close_name, predicates=[Predicate("SIMPLE_EMPTY", spec, cost=10)])
        self._add_trans(q_after, "LT_SLASH", self.q_close_name)
        return entry

    def _compile_complex(self, ct: XsdComplexType) -> int:
        if id(ct) in self._complex_entry:
            return self._complex_entry[id(ct)]
        label = ct.pointer
        entry = self._new_state(f"{label}:ATTRS")
        self._complex_entry[id(ct)] = entry          # antes de recursar: soporta tipos recursivos
        self.entries[ct.pointer] = entry

        required: dict[str, int] = {}
        for i, a in enumerate(ct.attributes):
            bit = 1 << i
            if a.use == "required":
                required[a.name] = bit
            q_eq = self._new_state(f"{label}:ATTR_EQ_{a.name}")
            q_val = self._new_state(f"{label}:ATTR_VAL_{a.name}")
            self._add_trans(entry, "NAME", q_eq, key_match=a.name)
            self._add_trans(q_eq, "EQ", q_val)
            self._add_trans(
                q_val, "STRING", entry,
                predicates=[Predicate("SIMPLE_TYPE", self._simple_spec(a.type, a.fixed), cost=10)],
                stack_op=StackOp.UPDATE_MASK, stack_arg={"bit": bit, "name": a.name},
            )
        self._add_ignorable_attrs(entry, label)

        start, nullable = self._compile_content(ct)
        req_pred = [Predicate("REQ_ATTRS", {"required": required}, cost=1)] if required else []
        self._add_trans(entry, "GT", start, predicates=list(req_pred))
        empty_preds = list(req_pred)
        if not nullable:
            empty_preds.append(Predicate(
                "FAIL", f"elemento vacío pero el tipo '{ct.display_name}' exige contenido", cost=0,
            ))
        self._add_trans(entry, "SLASH_GT", stack_op=StackOp.POP, predicates=empty_preds)
        return entry

    def _compile_content(self, ct: XsdComplexType) -> tuple[int, bool]:
        """Devuelve (estado inicial del contenido, ¿admite contenido vacío?)."""
        label = ct.pointer
        p = ct.particle
        if p is None:
            s0 = self._new_state(f"{label}:EMPTY")
            self._add_trans(s0, "LT_SLASH", self.q_close_name)
            return s0, True
        if p.kind == "all":
            return self._compile_all(ct, p)

        cm = _ContentModel(p)
        s0 = self._new_state(f"{label}:S0")
        pos_state = {i: self._new_state(f"{label}:{d.name}#{i}") for i, d in enumerate(cm.positions)}

        def wire(state: int, follow_set: set[int], accepting: bool) -> None:
            if follow_set:
                names: dict[str, int] = {}
                for pos in follow_set:
                    nm = cm.positions[pos].name
                    if nm in names:
                        raise DPDACompilationError(
                            f"Violación de UPA (Unique Particle Attribution) en '{label}': "
                            f"el elemento '{nm}' es ambiguo en el modelo de contenido"
                        )
                    names[nm] = pos
                q_name = self._new_state(f"{label}:NAME_AFTER_{self.states[state].split(':', 1)[1]}")
                self._add_trans(state, "LT", q_name)
                for nm, pos in names.items():
                    decl = cm.positions[pos]
                    self._add_trans(
                        q_name, "NAME", self._entry_for(decl), key_match=nm,
                        stack_op=StackOp.PUSH, stack_arg={"return_state": pos_state[pos], "name": nm},
                    )
            if accepting:
                self._add_trans(state, "LT_SLASH", self.q_close_name)
            else:
                expected = ", ".join(sorted({f"<{cm.positions[x].name}>" for x in follow_set}))
                self._add_trans(
                    state, "LT_SLASH", self.q_close_name,
                    predicates=[Predicate("FAIL", f"contenido incompleto: se esperaba {expected}", cost=0)],
                )

        wire(s0, cm.first, cm.nullable)
        for i in range(len(cm.positions)):
            wire(pos_state[i], cm.follow[i], i in cm.last)
        return s0, cm.nullable

    def _compile_all(self, ct: XsdComplexType, p: XsdParticle) -> tuple[int, bool]:
        label = ct.pointer
        children = [c.element for c in p.children if c.element is not None]
        req_map = {c.element.name: 1 << i for i, c in enumerate(p.children) if c.element and c.min_occurs >= 1}
        s_all = self._new_state(f"{label}:ALL")
        if children:
            q_name = self._new_state(f"{label}:ALL_NAME")
            self._add_trans(s_all, "LT", q_name)
            for i, decl in enumerate(children):
                self._add_trans(
                    q_name, "NAME", self._entry_for(decl), key_match=decl.name,
                    stack_op=StackOp.PUSH,
                    stack_arg={"return_state": s_all, "name": decl.name, "all_bit": 1 << i},
                )
        preds = []
        if req_map:
            preds.append(Predicate(
                "ALL_REQUIRED", {"required": req_map, "optional_if_empty": p.min_occurs == 0}, cost=1,
            ))
        self._add_trans(s_all, "LT_SLASH", self.q_close_name, predicates=preds)
        return s_all, (not req_map) or p.min_occurs == 0

    # ----- raíz -----
    def build(self, schema: XsdSchemaIR) -> WeightedDPDA:
        q0 = self._new_state("q0")
        q_prolog = self._new_state("PROLOG")
        q_root_name = self._new_state("ROOT_NAME")
        q_end = self._new_state("END")
        self._add_trans(q0, "PI", q_prolog)
        self._add_trans(q0, "LT", q_root_name)
        self._add_trans(q_prolog, "LT", q_root_name)
        for name, decl in schema.global_elements.items():
            entry = self._entry_for(decl)
            self.entries[decl.pointer] = entry
            self._add_trans(
                q_root_name, "NAME", entry, key_match=name,
                stack_op=StackOp.PUSH, stack_arg={"return_state": q_end, "name": name},
            )
        self._add_trans(q_end, "EOF", self.accept_state)
        return WeightedDPDA(
            states=self.states,
            initial_state=q0,
            accept_state=self.accept_state,
            transitions=self.transitions,
            pointer_to_entry=dict(self.entries),
            compiled_dfas=list(self.compiled_dfas),
        )
