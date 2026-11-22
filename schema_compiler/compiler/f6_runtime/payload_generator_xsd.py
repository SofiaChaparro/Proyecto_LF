"""Fase 6 (XSD): generador reproducible de payloads XML válidos e inválidos.

Recorre la IR del esquema (elementos, ``sequence``/``choice``/``all``, ``minOccurs``/``maxOccurs``,
atributos y tipos simples con sus facetas) para construir documentos válidos, y los muta para
obtener inválidos. El resultado de cada mutación se confirma con el simulador de referencia
(``oracle``), igual que el generador de JSON usa ``jsonschema``.
"""

from __future__ import annotations

import random
import re
import string
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable, Optional
from xml.sax.saxutils import escape, quoteattr

from compiler.f3_semantic.semantic_xsd import (
    XsdComplexType,
    XsdElementDecl,
    XsdParticle,
    XsdSchemaIR,
    XsdSimpleType,
)
from compiler.f4_dpda.dpda_simulator_xsd import INT_RANGES
from compiler.f6_runtime.payload_generator import GeneratedPayload

_HARD_DEPTH = 40
_STRING_BASES = {"string", "normalizedString", "token", "anyURI", "language", "NMTOKEN", "Name", "NCName", "ID", "IDREF"}


class XsdPayloadGenerator:
    def __init__(self, ir: XsdSchemaIR, dpda: Any, *, seed: int = 42, max_depth: int = 6) -> None:
        self.ir = ir
        self.rng = random.Random(seed)
        self.max_depth = max_depth
        self.dfas = {d.pattern: d for d in getattr(dpda, "compiled_dfas", [])}
        self.notes: list[str] = []

    # ------------------------------------------------------------------ valores simples
    def _letters(self, n: int) -> str:
        return "".join(self.rng.choice(string.ascii_lowercase) for _ in range(max(n, 0)))

    def _walk_dfa(self, dfa: Any) -> Optional[str]:
        """Cadena aceptada por el AFD, mediante un recorrido aleatorio dirigido al estado final."""
        n = dfa.num_states
        classes: dict[int, list[str]] = {}
        for code in range(32, 127):
            classes.setdefault(dfa.ascii_to_class[code], []).append(chr(code))
        trans = [
            [(c, dfa.transitions[s][c]) for c in range(dfa.num_classes) if dfa.transitions[s][c] >= 0 and classes.get(c)]
            for s in range(n)
        ]
        dist = {s: 0 for s in dfa.accept_states}
        changed = True
        while changed:
            changed = False
            for s in range(n):
                for _, t in trans[s]:
                    if t in dist and dist[t] + 1 < dist.get(s, 10**9):
                        dist[s] = dist[t] + 1
                        changed = True
        if dfa.initial_state not in dist:
            return None
        state, out = dfa.initial_state, []
        for step in range(40):
            if state in dfa.accept_states and (self.rng.random() < 0.35 or step >= 12):
                break
            options = [(c, t) for c, t in trans[state] if t in dist]
            if step >= 12:
                options = [o for o in options if dist[o[1]] < dist[state]] or options
            if not options:
                break
            c, state = self.rng.choice(options)
            out.append(self.rng.choice(classes[c]))
        text = "".join(out)
        return text if dfa.matches(text) else None

    def _facet_len(self, st: XsdSimpleType, text: str) -> str:
        if st.length is not None:
            return (text + self._letters(st.length))[: st.length]
        if st.min_length is not None and len(text) < st.min_length:
            text += self._letters(st.min_length - len(text))
        if st.max_length is not None and len(text) > st.max_length:
            text = text[: st.max_length]
        return text

    def _number(self, st: XsdSimpleType) -> str:
        base = st.base
        lo, hi = INT_RANGES.get(base, (None, None))
        is_int = base in INT_RANGES
        lower = Decimal(-100) if lo is None else Decimal(lo)
        upper = Decimal(100) if hi is None else Decimal(hi)
        if lo is None:
            lower = Decimal(-100)
        if hi is None:
            upper = Decimal(100)
        if lo is not None and hi is None:
            upper = lower + 100
        if hi is not None and lo is None:
            lower = upper - 100
        if st.fraction_digits is not None:
            frac = st.fraction_digits
        elif st.total_digits is not None:
            frac = min(2, max(st.total_digits - 1, 0))
        else:
            frac = 2
        quantum = Decimal(1) if is_int else Decimal(1).scaleb(-frac)
        if st.min_inclusive is not None:
            lower = max(lower, Decimal(st.min_inclusive))
        if st.min_exclusive is not None:
            lower = max(lower, Decimal(st.min_exclusive) + quantum)
        if st.max_inclusive is not None:
            upper = min(upper, Decimal(st.max_inclusive))
        if st.max_exclusive is not None:
            upper = min(upper, Decimal(st.max_exclusive) - quantum)
        if st.min_inclusive is not None and st.max_inclusive is None and st.max_exclusive is None:
            upper = max(upper, lower + 100) if lo is None or hi is None else upper
        if lower > upper:
            lower = upper
        span = int((upper - lower) / quantum)
        value = lower + quantum * self.rng.randint(0, max(span, 0))
        if st.total_digits is not None:
            limit = Decimal(10) ** (st.total_digits - (0 if is_int else frac))
            if abs(value) >= limit:
                value = Decimal(0) if lower <= 0 <= upper else lower
        if is_int:
            return str(int(value))
        return f"{value:.{frac}f}"

    def simple_value(self, st: XsdSimpleType, fixed: Optional[str] = None) -> str:
        if fixed is not None:
            return fixed
        if st.enumeration:
            return self.rng.choice(st.enumeration)
        base = st.base
        if base == "boolean":
            return self.rng.choice(["true", "false", "1", "0"])
        if base in INT_RANGES or base in ("decimal", "float", "double"):
            if base in ("float", "double") and st.min_inclusive is None and st.max_inclusive is None:
                return f"{self.rng.uniform(-100, 100):.3f}"
            return self._number(st)
        if base == "date":
            return (date(1990, 1, 1) + timedelta(days=self.rng.randint(0, 14000))).isoformat()
        if base == "time":
            return f"{self.rng.randint(0, 23):02d}:{self.rng.randint(0, 59):02d}:{self.rng.randint(0, 59):02d}"
        if base == "dateTime":
            d = (date(1990, 1, 1) + timedelta(days=self.rng.randint(0, 14000))).isoformat()
            return f"{d}T{self.rng.randint(0, 23):02d}:{self.rng.randint(0, 59):02d}:{self.rng.randint(0, 59):02d}"
        # cadenas y tipos léxicos
        if st.pattern_groups:
            for _ in range(30):
                candidate = None
                ok = True
                for group in st.pattern_groups:
                    pat = self.rng.choice(group)
                    dfa = self.dfas.get(pat)
                    text = self._walk_dfa(dfa) if dfa else None
                    if text is None:
                        ok = False
                        break
                    candidate = text if candidate is None else candidate
                if ok and candidate is not None:
                    fitted = self._facet_len(st, candidate)
                    if fitted == candidate:
                        return candidate
            self.notes.append("pattern_unsatisfied")
        if base == "language":
            return self.rng.choice(["es", "en", "es-CO", "en-US"])
        if base == "anyURI":
            return self._facet_len(st, "http://example.org/" + self._letters(4))
        if base in ("NCName", "Name", "ID", "IDREF", "NMTOKEN"):
            return self._facet_len(st, "n" + self._letters(self.rng.randint(2, 6)))
        return self._facet_len(st, self._letters(self.rng.randint(3, 8)))

    # ------------------------------------------------------------------ estructura
    def _count(self, min_o: int, max_o: Optional[int], depth: int) -> int:
        if depth >= self.max_depth:
            return min_o
        upper = min_o + 3 if max_o is None else min(max_o, min_o + 3)
        return self.rng.randint(min_o, max(upper, min_o))

    def element(self, decl: XsdElementDecl, depth: int) -> str:
        t = decl.type
        if isinstance(t, XsdComplexType):
            attrs, inner = self._complex(t, depth + 1)
            attr_text = "".join(f" {n}={quoteattr(v)}" for n, v in attrs)
            return f"<{decl.name}{attr_text}>{inner}</{decl.name}>" if inner else f"<{decl.name}{attr_text}/>"
        value = self.simple_value(t, decl.fixed) if t is not None else "x"
        return f"<{decl.name}>{escape(value)}</{decl.name}>"

    def _complex(self, ct: XsdComplexType, depth: int) -> tuple[list[tuple[str, str]], str]:
        attrs: list[tuple[str, str]] = []
        for a in ct.attributes:
            if a.use == "required" or self.rng.random() < 0.5:
                attrs.append((a.name, self.simple_value(a.type, a.fixed)))
        return attrs, self.particle(ct.particle, depth) if ct.particle is not None else ""

    def particle(self, p: XsdParticle, depth: int) -> str:
        if depth > _HARD_DEPTH:
            return ""
        times = self._count(p.min_occurs, p.max_occurs, depth)
        out: list[str] = []
        for _ in range(times):
            if p.kind == "element":
                out.append(self.element(p.element, depth))
            elif p.kind == "sequence":
                out.extend(self.particle(c, depth) for c in p.children)
            elif p.kind == "choice":
                if p.children:
                    out.append(self.particle(self.rng.choice(p.children), depth))
            elif p.kind == "all":
                kids = list(p.children)
                self.rng.shuffle(kids)
                for c in kids:
                    if c.min_occurs >= 1 or self.rng.random() < 0.5:
                        out.append(self.element(c.element, depth))
        return "".join(out)

    def document(self) -> str:
        roots = list(self.ir.global_elements.values())
        decl = self.rng.choice(roots)
        return '<?xml version="1.0" encoding="UTF-8"?>' + self.element(decl, 0)


# ---------------------------------------------------------------------------------------------
# Mutaciones de un documento válido
# ---------------------------------------------------------------------------------------------
def _mutations(rng: random.Random) -> list[Callable[[str], str]]:
    def drop_close(s: str) -> str:
        m = list(re.finditer(r"</[^>]+>", s))
        return s if not m else (lambda x: s[: x.start()] + s[x.end():])(rng.choice(m))

    def rename_close(s: str) -> str:
        m = list(re.finditer(r"</([^>]+)>", s))
        return s if not m else (lambda x: s[: x.start()] + f"</{x.group(1)}x>" + s[x.end():])(rng.choice(m))

    def corrupt_text(s: str) -> str:
        m = list(re.finditer(r">([^<>]+)<", s))
        if not m:
            return s
        x = rng.choice(m)
        return s[: x.start(1)] + rng.choice(["###", "99999999999", "-1", "x" * 80, ""]) + s[x.end(1):]

    def drop_attr(s: str) -> str:
        m = list(re.finditer(r' [A-Za-z_:][\w:.-]*="[^"]*"', s))
        return s if not m else (lambda x: s[: x.start()] + s[x.end():])(rng.choice(m))

    def dup_element(s: str) -> str:
        m = list(re.finditer(r"<([A-Za-z_:][\w:.-]*)[^<>]*>[^<>]*</\1>", s))
        return s if not m else (lambda x: s[: x.end()] + x.group(0) + s[x.end():])(rng.choice(m))

    def unknown_child(s: str) -> str:
        m = list(re.finditer(r"<[A-Za-z_:][\w:.-]*[^<>/]*>", s))
        return s if not m else (lambda x: s[: x.end()] + "<desconocido/>" + s[x.end():])(rng.choice(m))

    def truncate(s: str) -> str:
        return s[: rng.randint(1, max(len(s) - 1, 1))]

    def bad_entity(s: str) -> str:
        m = list(re.finditer(r">([^<>]+)<", s))
        return s if not m else (lambda x: s[: x.start(1)] + "&nbsp;" + s[x.start(1):])(rng.choice(m))

    return [drop_close, rename_close, corrupt_text, drop_attr, dup_element, unknown_child, truncate, bad_entity]


def generate_payloads_xsd(
    ir: XsdSchemaIR,
    dpda: Any,
    *,
    count: int = 10,
    seed: int = 42,
    mode: str = "mixed",
    max_depth: int = 6,
    oracle: Optional[Callable[[str], bool]] = None,
) -> list[GeneratedPayload]:
    if count <= 0:
        raise ValueError("count debe ser > 0")
    if mode not in ("valid", "invalid", "mixed"):
        raise ValueError("mode debe ser valid|invalid|mixed")
    generator = XsdPayloadGenerator(ir, dpda, seed=seed, max_depth=max_depth)
    mutations = _mutations(generator.rng)
    results: list[GeneratedPayload] = []
    for index in range(count):
        want_valid = mode == "valid" or (mode == "mixed" and index % 2 == 0)
        generator.notes = []
        text = generator.document()
        notes = list(dict.fromkeys(generator.notes))
        expected_valid = True
        if want_valid:
            if oracle is not None and not oracle(text):
                notes.append("generated_valid_rejected_by_reference")
                expected_valid = False
        else:
            expected_valid = False
            notes.append("mutacion_invalida")
            for _ in range(10):
                candidate = generator.rng.choice(mutations)(text)
                if candidate != text:
                    text = candidate
                    if oracle is None or not oracle(text):
                        break
            if oracle is not None and oracle(text):
                notes.append("mutation_still_valid")
                expected_valid = True
        results.append(
            GeneratedPayload(payload=text, payload_text=text, expected_valid=expected_valid, seed=seed, index=index, notes=notes)
        )
    return results


__all__ = ["XsdPayloadGenerator", "generate_payloads_xsd"]
