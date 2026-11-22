"""
Fase 4 (XSD): simulador del DPDA ponderado sobre el flujo de tokens de un payload XML.

Semántica de pesos (tropical): cada violación de valor/registro suma 1 y la ejecución continúa;
un error estructural (no existe transición) detiene la simulación con peso acumulado + 1.
El payload se acepta solo si el autómata alcanza el estado de aceptación con peso 0.
"""
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from compiler.f1_lexical.lexer_xsd import valor_atributo_xml, valor_texto_xml
from compiler.f4_dpda.dpda_model import MAX_RUNTIME_STACK_DEPTH, StackOp, Transition, WeightedDPDA
from compiler.f4_dpda.regex_afd import StaticDFA

_TZ = r"(Z|[+-]\d{2}:\d{2})?"
_RE_INT = re.compile(r"^[+-]?\d+$")
_RE_DEC = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_RE_DATE = re.compile(r"^(-?\d{4,})-(\d{2})-(\d{2})" + _TZ + "$")
_RE_TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2})(\.\d+)?" + _TZ + "$")
_RE_DATETIME = re.compile(r"^(-?\d{4,})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d+)?" + _TZ + "$")
_RE_NCNAME = re.compile(r"^[^\W\d][\w.\-]*$")
_RE_NAME = re.compile(r"^[^\W\d][\w.\-:]*$")
_RE_NMTOKEN = re.compile(r"^[\w.\-:]+$")
_RE_LANG = re.compile(r"^[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*$")

INT_RANGES: dict[str, tuple[Optional[int], Optional[int]]] = {
    "integer": (None, None),
    "long": (-(2**63), 2**63 - 1),
    "int": (-(2**31), 2**31 - 1),
    "short": (-(2**15), 2**15 - 1),
    "byte": (-128, 127),
    "nonNegativeInteger": (0, None),
    "positiveInteger": (1, None),
    "nonPositiveInteger": (None, 0),
    "negativeInteger": (None, -1),
    "unsignedLong": (0, 2**64 - 1),
    "unsignedInt": (0, 2**32 - 1),
    "unsignedShort": (0, 2**16 - 1),
    "unsignedByte": (0, 255),
}
_COLLAPSE_TYPES = {"normalizedString", "token", "language", "NMTOKEN", "Name", "NCName", "ID", "IDREF", "anyURI"}


def _collapse(v: str) -> str:
    return " ".join(v.split())


def _check_base(base: str, v: str) -> Optional[str]:
    """Valida la forma léxica de un tipo predefinido. Devuelve mensaje de error o None."""
    if base in ("string", "normalizedString", "token", "anyURI"):
        return None
    if base == "boolean":
        return None if v in ("true", "false", "1", "0") else f"{v!r} no es un xs:boolean válido"
    if base in INT_RANGES:
        if not _RE_INT.match(v):
            return f"{v!r} no es un xs:{base} válido"
        lo, hi = INT_RANGES[base]
        n = int(v)
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            return f"{v} fuera del rango de xs:{base}"
        return None
    if base == "decimal":
        return None if _RE_DEC.match(v) else f"{v!r} no es un xs:decimal válido"
    if base in ("float", "double"):
        if v in ("INF", "-INF", "NaN"):
            return None
        try:
            float(v)
            return None if re.match(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$", v) else f"{v!r} no es un xs:{base} válido"
        except ValueError:
            return f"{v!r} no es un xs:{base} válido"
    if base == "date":
        m = _RE_DATE.match(v)
        if not m:
            return f"{v!r} no es un xs:date válido (YYYY-MM-DD)"
        try:
            date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return f"{v!r} no es una fecha de calendario válida"
        return None
    if base == "time":
        m = _RE_TIME.match(v)
        if not m or int(m.group(1)) > 24 or int(m.group(2)) > 59 or int(m.group(3)) > 59:
            return f"{v!r} no es un xs:time válido (hh:mm:ss)"
        return None
    if base == "dateTime":
        m = _RE_DATETIME.match(v)
        if not m:
            return f"{v!r} no es un xs:dateTime válido (YYYY-MM-DDThh:mm:ss)"
        try:
            date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return f"{v!r} contiene una fecha de calendario inválida"
        if int(m.group(4)) > 24 or int(m.group(5)) > 59 or int(m.group(6)) > 59:
            return f"{v!r} contiene una hora inválida"
        return None
    if base in ("NCName", "ID", "IDREF"):
        return None if _RE_NCNAME.match(v) else f"{v!r} no es un xs:{base} válido"
    if base == "Name":
        return None if _RE_NAME.match(v) else f"{v!r} no es un xs:Name válido"
    if base == "NMTOKEN":
        return None if _RE_NMTOKEN.match(v) else f"{v!r} no es un xs:NMTOKEN válido"
    if base == "language":
        return None if _RE_LANG.match(v) else f"{v!r} no es un xs:language válido"
    return None


def check_simple_value(raw: str, spec: dict[str, Any], dfas: list[StaticDFA]) -> Optional[str]:
    """Valida un valor contra el tipo predefinido + facetas. Devuelve mensaje de violación o None."""
    base = spec["base"]
    v = _collapse(raw) if base in _COLLAPSE_TYPES else (raw if base == "string" else raw.strip())

    err = _check_base(base, v)
    if err:
        return err

    numeric = base in INT_RANGES or base in ("decimal", "float", "double")
    dec: Optional[Decimal] = None
    if numeric and v not in ("INF", "-INF", "NaN"):
        try:
            dec = Decimal(v)
        except InvalidOperation:
            dec = None

    if "fixed" in spec:
        fx = spec["fixed"]
        same = (dec is not None and Decimal(fx) == dec) if numeric and dec is not None else fx == v
        if not same:
            return f"el valor {v!r} difiere del valor fijo (fixed) {fx!r}"

    if "enumeration" in spec:
        ok = any(
            (dec is not None and Decimal(e) == dec) if numeric and dec is not None else e == v
            for e in spec["enumeration"]
        )
        if not ok:
            return f"{v!r} no pertenece a la enumeración {spec['enumeration']}"

    for group in spec.get("pattern_dfas", []):
        if not any(dfas[i].matches(v) for i in group):
            pats = " | ".join(dfas[i].pattern for i in group)
            return f"{v!r} no cumple el patrón '{pats}'"

    n = len(v)
    if "length" in spec and n != spec["length"]:
        return f"longitud {n} distinta de length({spec['length']})"
    if "min_length" in spec and n < spec["min_length"]:
        return f"longitud {n} < minLength({spec['min_length']})"
    if "max_length" in spec and n > spec["max_length"]:
        return f"longitud {n} > maxLength({spec['max_length']})"

    if dec is not None:
        for key, op, sym in (
            ("min_inclusive", lambda a, b: a >= b, "minInclusive"),
            ("max_inclusive", lambda a, b: a <= b, "maxInclusive"),
            ("min_exclusive", lambda a, b: a > b, "minExclusive"),
            ("max_exclusive", lambda a, b: a < b, "maxExclusive"),
        ):
            if key in spec and not op(dec, Decimal(spec[key])):
                return f"{v} incumple {sym}({spec[key]})"
        if "total_digits" in spec or "fraction_digits" in spec:
            t = dec.as_tuple()
            frac = max(-t.exponent, 0) if isinstance(t.exponent, int) else 0
            digits = len(t.digits) if isinstance(t.exponent, int) and t.exponent < 0 else len(t.digits)
            if "total_digits" in spec and digits > spec["total_digits"]:
                return f"{v} excede totalDigits({spec['total_digits']})"
            if "fraction_digits" in spec and frac > spec["fraction_digits"]:
                return f"{v} excede fractionDigits({spec['fraction_digits']})"
    return None


@dataclass
class XsdFrame:
    return_state: int
    name: str
    mask: int = 0        # atributos presentes (Tier B)
    all_mask: int = 0    # hijos de <all> presentes (Tier B)


def _path(stack: list[XsdFrame]) -> str:
    return "/" + "/".join(f.name for f in stack) if stack else "/"


def _select(candidates: list[Transition], lexema: str) -> Optional[Transition]:
    """Prioridad: nombre exacto, nombre local (sin prefijo), comodín 'prefijo*', sin clave."""
    local = lexema.split(":", 1)[-1]
    for c in candidates:
        if c.key_match is not None and c.key_match == lexema:
            return c
    for c in candidates:
        if c.key_match is not None and not c.key_match.endswith("*") and c.key_match == local:
            return c
    for c in candidates:
        if c.key_match is not None and c.key_match.endswith("*") and lexema.startswith(c.key_match[:-1]):
            return c
    for c in candidates:
        if c.key_match is None:
            return c
    return None


def _describe(tok: dict) -> str:
    return f"{tok['token']} ('{tok['lexema']}')" if tok["lexema"] else tok["token"]


def _expected(dpda_index: dict[tuple[int, str], list[Transition]], by_src: dict[int, list[Transition]], state: int) -> str:
    items: list[str] = []
    for t in by_src.get(state, []):
        items.append(f"{t.token}[{t.key_match}]" if t.key_match else t.token)
    return ", ".join(sorted(set(items)))


class XsdSimulator:
    """Simulador del DPDA de XSD que consume los tokens uno a uno (streaming).

    ``feed(token)`` procesa un token y devuelve ``False`` cuando hay un error estructural, tras lo
    cual se puede dejar de enviar tokens. ``finish()`` devuelve ``(aceptado, peso, mensaje)``.
    """

    def __init__(self, dpda: WeightedDPDA) -> None:
        self.dpda = dpda
        self.index: dict[tuple[int, str], list[Transition]] = {}
        self.by_src: dict[int, list[Transition]] = {}
        for t in dpda.transitions:
            self.index.setdefault((t.src, t.token), []).append(t)
            self.by_src.setdefault(t.src, []).append(t)
        self.state = dpda.initial_state
        self.stack: list[XsdFrame] = []
        self.weight = 0
        self.violations: list[str] = []
        self.failed = False
        self.failure_message = ""
        self.tokens_fed = 0
        self.max_depth = 0
        self.transitions_taken = 0

    def _violate(self, tok: dict, text: str) -> None:
        self.weight += 1
        self.violations.append(f"[{tok['fila']}:{tok['col']} en '{_path(self.stack)}'] {text}")

    def _fail(self, message: str) -> bool:
        self.weight += 1
        self.failed = True
        self.failure_message = message
        return False

    def feed(self, tok: dict) -> bool:
        if self.failed:
            return False
        dpda, stack = self.dpda, self.stack
        tok_type = tok["token"]
        self.tokens_fed += 1
        cands = self.index.get((self.state, tok_type), [])
        chosen = _select(cands, tok["lexema"]) if tok_type in ("NAME",) else (cands[0] if cands else None)

        if chosen is None:
            expected = _expected(self.index, self.by_src, self.state)
            msg = (
                f"Error estructural en {tok['fila']}:{tok['col']} ({_path(stack)}): "
                f"token inesperado {_describe(tok)}"
            )
            if expected:
                msg += f"; se esperaba alguno de: {expected}"
            return self._fail(msg)

        self.transitions_taken += 1
        top = stack[-1] if stack else None
        ctx_name = chosen.stack_arg.get("name") if isinstance(chosen.stack_arg, dict) else None
        violate = lambda text: self._violate(tok, text)  # noqa: E731

        for pred in chosen.predicates:
            kind, op = pred.kind, pred.operand
            if kind == "SIMPLE_TYPE":
                raw = valor_atributo_xml(tok["lexema"]) if tok_type == "STRING" else valor_texto_xml(tok["lexema"])
                err = check_simple_value(raw, op, dpda.compiled_dfas)
                if err:
                    violate((f"atributo @{ctx_name}: " if ctx_name else "valor: ") + err)
            elif kind == "SIMPLE_EMPTY":
                err = check_simple_value("", op, dpda.compiled_dfas)
                if err:
                    violate(f"contenido vacío no válido: {err}")
            elif kind == "CLOSE_NAME":
                if top is None or top.name != tok["lexema"]:
                    violate(
                        f"la etiqueta de cierre </{tok['lexema']}> no coincide con <{top.name if top else '?'}>"
                    )
            elif kind == "REQ_ATTRS":
                mask = top.mask if top else 0
                missing = [n for n, b in op["required"].items() if not (mask & b)]
                if missing:
                    violate("faltan atributos obligatorios: " + ", ".join(f"@{n}" for n in sorted(missing)))
            elif kind == "ALL_REQUIRED":
                mask = top.all_mask if top else 0
                if not (op.get("optional_if_empty") and mask == 0):
                    missing = [n for n, b in op["required"].items() if not (mask & b)]
                    if missing:
                        violate("faltan elementos obligatorios en <all>: " + ", ".join(f"<{n}>" for n in sorted(missing)))
            elif kind == "FAIL":
                violate(str(op))

        if chosen.stack_op == StackOp.PUSH:
            if len(stack) >= MAX_RUNTIME_STACK_DEPTH:
                return self._fail(
                    f"Error estructural en {tok['fila']}:{tok['col']}: profundidad máxima de pila "
                    f"({MAX_RUNTIME_STACK_DEPTH}) excedida"
                )
            arg = chosen.stack_arg
            bit = arg.get("all_bit")
            if bit and top is not None:
                if top.all_mask & bit:
                    violate(f"el elemento <{arg['name']}> aparece más de una vez dentro de <all>")
                top.all_mask |= bit
            stack.append(XsdFrame(return_state=arg["return_state"], name=tok["lexema"]))
            self.max_depth = max(self.max_depth, len(stack))
            self.state = chosen.dst
        elif chosen.stack_op == StackOp.POP:
            if not stack:
                return self._fail(f"Error estructural en {tok['fila']}:{tok['col']}: pila vacía")
            self.state = stack.pop().return_state
        elif chosen.stack_op == StackOp.UPDATE_MASK:
            bit = chosen.stack_arg["bit"]
            if top is not None:
                if top.mask & bit:
                    violate(f"atributo duplicado @{chosen.stack_arg['name']}")
                top.mask |= bit
            self.state = chosen.dst
        else:
            self.state = chosen.dst
        return True

    def finish(self) -> tuple[bool, int, str]:
        if self.failed:
            return False, self.weight, self.failure_message
        accepted = self.state == self.dpda.accept_state
        if not accepted:
            self.weight += 1
            self.violations.append("el documento terminó antes de alcanzar el estado de aceptación")
        return accepted, self.weight, "; ".join(self.violations)


def simulate_dpda_xsd(dpda: WeightedDPDA, tokens: list[dict]) -> tuple[bool, int, str]:
    sim = XsdSimulator(dpda)
    for tok in tokens:
        if not sim.feed(tok):
            break
    return sim.finish()
