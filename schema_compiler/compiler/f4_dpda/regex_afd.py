from dataclasses import dataclass, field
from typing import Optional

# Límites de seguridad contra ReDoS en compilación y desbordamiento de pila
MAX_QUANTIFIER_REPEAT = 256
MAX_NFA_STATES = 2048
MAX_DFA_STATES = 1024
MAX_REGEX_DEPTH = 64


class RegexCompilationError(ValueError):
    """Error controlado durante el análisis o determinización de una expresión regular."""


@dataclass(frozen=True)
class StaticDFA:
    """AFD determinista listo para volcarse como tabla constante en C/Rust."""
    pattern: str
    num_states: int
    initial_state: int
    accept_states: frozenset[int]
    ascii_to_class: tuple[int, ...]          # 128 entradas (ASCII 0..127 -> clase)
    unicode_class: int                       # Clase por defecto para puntos de código >= 128
    num_classes: int
    transitions: tuple[tuple[int, ...], ...] # transitions[estado][clase] -> sig_estado (-1 = trampa)
    extra_unicode_classes: tuple[tuple[int, int], ...] = ()
    _unicode_map: dict[int, int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_unicode_map", dict(self.extra_unicode_classes))

    def matches(self, text: str) -> bool:
        state = self.initial_state
        for ch in text:
            code = ord(ch)
            if code < 128:
                cls = self.ascii_to_class[code]
            else:
                cls = self._unicode_map.get(code, self.unicode_class)
            state = self.transitions[state][cls]
            if state == -1:
                return False
        return state in self.accept_states


@dataclass(frozen=True)
class _CharMatcher:
    allowed_ascii: frozenset[int]
    allow_other_unicode: bool
    included_unicode: frozenset[int] = frozenset()
    excluded_unicode: frozenset[int] = frozenset()

    def accepts(self, code: int) -> bool:
        if code < 128:
            return code in self.allowed_ascii
        if self.allow_other_unicode:
            return code not in self.excluded_unicode
        return code in self.included_unicode


_ALL_ASCII = frozenset(range(128))
_DOT_ASCII = frozenset(c for c in range(128) if c != ord("\n"))
_DIGITS = frozenset(range(ord("0"), ord("9") + 1))
_WORD = frozenset(
    list(range(ord("a"), ord("z") + 1))
    + list(range(ord("A"), ord("Z") + 1))
    + list(_DIGITS)
    + [ord("_")]
)
_SPACE = frozenset(ord(c) for c in " \t\n\r\x0b\x0c")

_UNSUPPORTED_ESCAPES = frozenset("bBAZzG123456789kguxcpP")
_LITERAL_ESCAPES = frozenset("^$.*+?()[]{}|\\/-:_ \"'@#%&=<>,;!~`")
_CONTROL_ESCAPES: dict[str, int] = {
    "n": ord("\n"),
    "r": ord("\r"),
    "t": ord("\t"),
    "f": ord("\f"),
    "v": ord("\v"),
    "0": 0,
}


def _escape_matcher(ch: str) -> tuple[_CharMatcher, bool]:
    """
    Resuelve una secuencia de escape '\\ch'.
    Retorna (matcher, es_clase_multiple).
    """
    if ch in _UNSUPPORTED_ESCAPES:
        raise RegexCompilationError(
            f"Secuencia de escape o aserción '\\{ch}' no soportada por AFD estático"
        )
    if ch == "d":
        return _CharMatcher(_DIGITS, False), True
    if ch == "D":
        return _CharMatcher(_ALL_ASCII - _DIGITS, True), True
    if ch == "w":
        return _CharMatcher(_WORD, False), True
    if ch == "W":
        return _CharMatcher(_ALL_ASCII - _WORD, True), True
    if ch == "s":
        return _CharMatcher(_SPACE, False), True
    if ch == "S":
        return _CharMatcher(_ALL_ASCII - _SPACE, True), True
    if ch in _CONTROL_ESCAPES:
        return _CharMatcher(frozenset([_CONTROL_ESCAPES[ch]]), False), False
    if ch in _LITERAL_ESCAPES:
        code = ord(ch)
        return _CharMatcher(frozenset([code]), False), False

    raise RegexCompilationError(
        f"Secuencia de escape o aserción '\\{ch}' no soportada por AFD estático"
    )


class _ThompsonNFA:
    def __init__(self, max_states: int = MAX_NFA_STATES):
        self.max_states = max_states
        self.num_states = 0
        self.eps: dict[int, list[int]] = {}
        self.trans: dict[int, list[tuple[_CharMatcher, int]]] = {}

    def new_state(self) -> int:
        if self.num_states >= self.max_states:
            raise RegexCompilationError(
                f"La expresión regular excede el límite de {self.max_states} estados NFA (mitigación ReDoS)"
            )
        s = self.num_states
        self.num_states += 1
        self.eps[s] = []
        self.trans[s] = []
        return s

    def add_eps(self, src: int, dst: int) -> None:
        self.eps[src].append(dst)

    def add_char(self, src: int, matcher: _CharMatcher, dst: int) -> None:
        self.trans[src].append((matcher, dst))

    def clone_fragment(self, start: int, end: int) -> tuple[int, int]:
        """Clona el subgrafo alcanzable desde start para cuantificadores {m,n}."""
        mapping: dict[int, int] = {}
        stack = [start]
        while stack:
            u = stack.pop()
            if u not in mapping:
                mapping[u] = self.new_state()
                for v in self.eps[u]:
                    if v not in mapping:
                        stack.append(v)
                for _, v in self.trans[u]:
                    if v not in mapping:
                        stack.append(v)

        for old_u, new_u in mapping.items():
            for old_v in self.eps[old_u]:
                self.add_eps(new_u, mapping[old_v])
            for m, old_v in self.trans[old_u]:
                self.add_char(new_u, m, mapping[old_v])

        return mapping[start], mapping[end]


class _RegexParser:
    def __init__(self, pattern: str, nfa: _ThompsonNFA, max_depth: int = MAX_REGEX_DEPTH):
        self.pat = pattern
        self.pos = 0
        self.nfa = nfa
        self.max_depth = max_depth

    def parse(self) -> tuple[int, int]:
        frag = self._parse_expr(depth=0)
        if self.pos != len(self.pat):
            raise RegexCompilationError(
                f"Carácter inesperado '{self.pat[self.pos]}' en regex '{self.pat}'"
            )
        return frag

    def _parse_expr(self, depth: int) -> tuple[int, int]:
        if depth > self.max_depth:
            raise RegexCompilationError(
                f"Anidamiento de grupos excede el máximo de {self.max_depth} niveles "
                f"(mitigación desbordamiento de pila)"
            )
        left = self._parse_term(depth)
        while self.pos < len(self.pat) and self.pat[self.pos] == "|":
            self.pos += 1
            right = self._parse_term(depth)
            s, e = self.nfa.new_state(), self.nfa.new_state()
            self.nfa.add_eps(s, left[0])
            self.nfa.add_eps(s, right[0])
            self.nfa.add_eps(left[1], e)
            self.nfa.add_eps(right[1], e)
            left = (s, e)
        return left

    def _parse_term(self, depth: int) -> tuple[int, int]:
        factors: list[tuple[int, int]] = []
        while self.pos < len(self.pat) and self.pat[self.pos] not in ("|", ")"):
            factors.append(self._parse_factor(depth))

        if not factors:
            s, e = self.nfa.new_state(), self.nfa.new_state()
            self.nfa.add_eps(s, e)
            return (s, e)

        cur_s, cur_e = factors[0]
        for nxt_s, nxt_e in factors[1:]:
            self.nfa.add_eps(cur_e, nxt_s)
            cur_e = nxt_e
        return (cur_s, cur_e)

    def _parse_factor(self, depth: int) -> tuple[int, int]:
        atom_s, atom_e = self._parse_atom(depth)
        if self.pos >= len(self.pat):
            return (atom_s, atom_e)

        ch = self.pat[self.pos]
        if ch in ("*", "+", "?"):
            self.pos += 1
            self._reject_lazy_or_possessive()
            s, e = self.nfa.new_state(), self.nfa.new_state()
            self.nfa.add_eps(s, atom_s)
            if ch in ("*", "?"):
                self.nfa.add_eps(s, e)
            if ch in ("*", "+"):
                self.nfa.add_eps(atom_e, atom_s)
            self.nfa.add_eps(atom_e, e)
            return (s, e)

        if ch == "{":
            m, n = self._parse_brace_quantifier()
            self._reject_lazy_or_possessive()
            parts: list[tuple[int, int]] = []
            for _ in range(m):
                parts.append(self.nfa.clone_fragment(atom_s, atom_e))
            if n is None:
                loop_s, loop_e = self.nfa.clone_fragment(atom_s, atom_e)
                s, e = self.nfa.new_state(), self.nfa.new_state()
                self.nfa.add_eps(s, loop_s)
                self.nfa.add_eps(s, e)
                self.nfa.add_eps(loop_e, loop_s)
                self.nfa.add_eps(loop_e, e)
                parts.append((s, e))
            else:
                for _ in range(n - m):
                    opt_s, opt_e = self.nfa.clone_fragment(atom_s, atom_e)
                    s, e = self.nfa.new_state(), self.nfa.new_state()
                    self.nfa.add_eps(s, opt_s)
                    self.nfa.add_eps(s, e)
                    self.nfa.add_eps(opt_e, e)
                    parts.append((s, e))

            if not parts:
                s, e = self.nfa.new_state(), self.nfa.new_state()
                self.nfa.add_eps(s, e)
                return (s, e)
            cur_s, cur_e = parts[0]
            for ps, pe in parts[1:]:
                self.nfa.add_eps(cur_e, ps)
                cur_e = pe
            return (cur_s, cur_e)

        return (atom_s, atom_e)

    def _reject_lazy_or_possessive(self) -> None:
        if self.pos < len(self.pat) and self.pat[self.pos] in ("?", "+"):
            mod = self.pat[self.pos]
            raise RegexCompilationError(
                f"Cuantificadores no codiciosos/posesivos ('{mod}') no están soportados en AFD estático"
            )

    def _parse_brace_quantifier(self) -> tuple[int, Optional[int]]:
        self.pos += 1  # consumir '{'
        start_m = self.pos
        while self.pos < len(self.pat) and self.pat[self.pos].isdigit():
            self.pos += 1
        m_str = self.pat[start_m:self.pos]

        has_comma = False
        n_str = ""
        if self.pos < len(self.pat) and self.pat[self.pos] == ",":
            has_comma = True
            self.pos += 1
            start_n = self.pos
            while self.pos < len(self.pat) and self.pat[self.pos].isdigit():
                self.pos += 1
            n_str = self.pat[start_n:self.pos]

        if self.pos >= len(self.pat) or self.pat[self.pos] != "}":
            raise RegexCompilationError(f"Cuantificador '{{...}}' mal formado en '{self.pat}'")
        self.pos += 1  # consumir '}'

        if not m_str:
            raise RegexCompilationError(
                f"Rango de cuantificador inválido '{{{m_str},{n_str}}}' (el mínimo supera al máximo)"
            )

        m = int(m_str)
        if not has_comma:
            n: Optional[int] = m
        elif not n_str:
            n = None
        else:
            n = int(n_str)

        if n is not None and m > n:
            raise RegexCompilationError(
                f"Rango de cuantificador inválido '{{{m},{n}}}' (el mínimo supera al máximo)"
            )

        if m > MAX_QUANTIFIER_REPEAT or (n is not None and n > MAX_QUANTIFIER_REPEAT):
            n_disp = "" if n is None else str(n)
            raise RegexCompilationError(
                f"Cuantificador '{{{m},{n_disp}}}' excede el límite máximo de "
                f"{MAX_QUANTIFIER_REPEAT} repeticiones (mitigación ReDoS)"
            )

        return m, n

    def _parse_atom(self, depth: int) -> tuple[int, int]:
        ch = self.pat[self.pos]

        if ch in ("*", "+", "?", "{"):
            raise RegexCompilationError(
                f"Cuantificador '{ch}' sin expresión precedente en regex '{self.pat}'"
            )

        if ch in ("^", "$"):
            raise RegexCompilationError(
                f"Ancla '{ch}' fuera de los extremos de la expresión no soportada en AFD estático"
            )

        if ch == "(":
            self.pos += 1
            if self.pat[self.pos : self.pos + 2] == "?:":
                self.pos += 2
            elif self.pos < len(self.pat) and self.pat[self.pos] == "?":
                ext = self.pat[self.pos : self.pos + 3]
                raise RegexCompilationError(
                    f"Extensión de grupo '({ext}' no soportada por AFD estático"
                )
            inner = self._parse_expr(depth + 1)
            if self.pos >= len(self.pat) or self.pat[self.pos] != ")":
                raise RegexCompilationError(f"Paréntesis sin cerrar en '{self.pat}'")
            self.pos += 1
            return inner

        if ch == "[":
            matcher = self._parse_char_class()
        elif ch == ".":
            self.pos += 1
            matcher = _CharMatcher(_DOT_ASCII, True)
        elif ch == "\\":
            self.pos += 1
            if self.pos >= len(self.pat):
                raise RegexCompilationError(f"Escape incompleto al final de '{self.pat}'")
            matcher, _ = _escape_matcher(self.pat[self.pos])
            self.pos += 1
        else:
            self.pos += 1
            code = ord(ch)
            if code < 128:
                matcher = _CharMatcher(frozenset([code]), False)
            else:
                matcher = _CharMatcher(frozenset(), False, included_unicode=frozenset([code]))

        s, e = self.nfa.new_state(), self.nfa.new_state()
        self.nfa.add_char(s, matcher, e)
        return (s, e)

    def _read_char_class_atom(self) -> tuple[Optional[int], _CharMatcher, bool]:
        """
        Lee un elemento dentro de '[...]'.
        Retorna (codigo_unico_o_None, matcher, es_clase_multiple).
        """
        if self.pat[self.pos] == "\\":
            self.pos += 1
            if self.pos >= len(self.pat):
                raise RegexCompilationError(f"Escape incompleto al final de '{self.pat}'")
            esc_ch = self.pat[self.pos]
            self.pos += 1
            matcher, is_multi = _escape_matcher(esc_ch)
            if is_multi:
                return None, matcher, True
            single_code = (
                next(iter(matcher.allowed_ascii))
                if matcher.allowed_ascii
                else next(iter(matcher.included_unicode))
            )
            return single_code, matcher, False

        code = ord(self.pat[self.pos])
        self.pos += 1
        if code < 128:
            return code, _CharMatcher(frozenset([code]), False), False
        return code, _CharMatcher(frozenset(), False, included_unicode=frozenset([code])), False

    def _parse_char_class(self) -> _CharMatcher:
        self.pos += 1  # consumir '['
        negated = False
        if self.pos < len(self.pat) and self.pat[self.pos] == "^":
            negated = True
            self.pos += 1

        ascii_codes: set[int] = set()
        unicode_codes: set[int] = set()
        allow_other_uni_from_shorthand = False

        # Según ECMA-262, ']' inmediatamente tras '[' o '[^' es un carácter literal
        if self.pos < len(self.pat) and self.pat[self.pos] == "]":
            ascii_codes.add(ord("]"))
            self.pos += 1

        while self.pos < len(self.pat) and self.pat[self.pos] != "]":
            c1, m1, is_multi1 = self._read_char_class_atom()

            if (
                self.pos + 1 < len(self.pat)
                and self.pat[self.pos] == "-"
                and self.pat[self.pos + 1] != "]"
            ):
                self.pos += 1  # consumir '-'
                c2, _, is_multi2 = self._read_char_class_atom()
                if is_multi1 or is_multi2 or c1 is None or c2 is None:
                    raise RegexCompilationError(
                        f"Rango de caracteres inválido dentro de clase '[...]' en '{self.pat}'"
                    )
                if c1 > c2:
                    raise RegexCompilationError(
                        f"Rango de caracteres invertido '{chr(c1)}-{chr(c2)}' en clase '[...]'"
                    )
                for code in range(c1, c2 + 1):
                    if code < 128:
                        ascii_codes.add(code)
                    else:
                        unicode_codes.add(code)
            else:
                if is_multi1:
                    ascii_codes.update(m1.allowed_ascii)
                    unicode_codes.update(m1.included_unicode)
                    if m1.allow_other_unicode:
                        allow_other_uni_from_shorthand = True
                elif c1 is not None:
                    if c1 < 128:
                        ascii_codes.add(c1)
                    else:
                        unicode_codes.add(c1)

        if self.pos >= len(self.pat) or self.pat[self.pos] != "]":
            raise RegexCompilationError(f"Clase de caracteres '[...]' sin cerrar en '{self.pat}'")
        self.pos += 1  # consumir ']'

        frozen_ascii = frozenset(ascii_codes)
        frozen_uni = frozenset(unicode_codes)

        if negated:
            if allow_other_uni_from_shorthand:
                # Negación de \D/\W/\S equivale a la clase positiva correspondiente
                return _CharMatcher(
                    allowed_ascii=_ALL_ASCII - frozen_ascii,
                    allow_other_unicode=False,
                    included_unicode=frozen_uni,
                )
            return _CharMatcher(
                allowed_ascii=_ALL_ASCII - frozen_ascii,
                allow_other_unicode=True,
                excluded_unicode=frozen_uni,
            )

        return _CharMatcher(
            allowed_ascii=frozen_ascii,
            allow_other_unicode=allow_other_uni_from_shorthand,
            included_unicode=frozen_uni,
        )


def _has_unescaped_trailing_dollar(text: str) -> bool:
    """Verifica si el '$' final no está precedido por un número impar de '\\'."""
    if not text.endswith("$"):
        return False
    backslashes = 0
    idx = len(text) - 2
    while idx >= 0 and text[idx] == "\\":
        backslashes += 1
        idx -= 1
    return (backslashes % 2) == 0


def compile_regex_to_dfa(pattern: str) -> StaticDFA:
    """Compila una expresión regular de JSON Schema a un AFD determinista comprimido."""
    raw = pattern
    anchored_start = raw.startswith("^")
    if anchored_start:
        raw = raw[1:]

    anchored_end = _has_unescaped_trailing_dollar(raw)
    if anchored_end:
        raw = raw[:-1]

    nfa = _ThompsonNFA(max_states=MAX_NFA_STATES)
    core_s, core_e = _RegexParser(raw, nfa, max_depth=MAX_REGEX_DEPTH).parse()

    any_matcher = _CharMatcher(_ALL_ASCII, True)

    # En JSON Schema, pattern es búsqueda no anclada salvo que tenga ^ o $
    if not anchored_start:
        pre_s = nfa.new_state()
        nfa.add_char(pre_s, any_matcher, pre_s)
        nfa.add_eps(pre_s, core_s)
        start_state = pre_s
    else:
        start_state = core_s

    if not anchored_end:
        post_e = nfa.new_state()
        nfa.add_eps(core_e, post_e)
        nfa.add_char(post_e, any_matcher, post_e)
        accept_nfa_state = post_e
    else:
        accept_nfa_state = core_e

    # 1. Comprimir alfabeto ASCII + Unicode explícito + Unicode genérico en clases de equivalencia
    all_matchers = [m for edges in nfa.trans.values() for m, _ in edges]
    sig_to_class: dict[tuple[bool, ...], int] = {}
    ascii_to_class = [0] * 128

    for code in range(128):
        sig = tuple(m.accepts(code) for m in all_matchers)
        if sig not in sig_to_class:
            sig_to_class[sig] = len(sig_to_class)
        ascii_to_class[code] = sig_to_class[sig]

    explicit_unicode_codes = sorted(
        {
            code
            for m in all_matchers
            for code in (m.included_unicode | m.excluded_unicode)
            if code >= 128
        }
    )
    extra_unicode_pairs: list[tuple[int, int]] = []
    for code in explicit_unicode_codes:
        sig = tuple(m.accepts(code) for m in all_matchers)
        if sig not in sig_to_class:
            sig_to_class[sig] = len(sig_to_class)
        extra_unicode_pairs.append((code, sig_to_class[sig]))

    uni_sig = tuple(m.allow_other_unicode for m in all_matchers)
    if uni_sig not in sig_to_class:
        sig_to_class[uni_sig] = len(sig_to_class)
    unicode_class = sig_to_class[uni_sig]
    num_classes = len(sig_to_class)

    # Representante de cada clase para evaluar transiciones
    explicit_set = set(explicit_unicode_codes)
    generic_unicode_rep = 128
    while generic_unicode_rep in explicit_set:
        generic_unicode_rep += 1

    class_rep: dict[int, int] = {unicode_class: generic_unicode_rep}
    for code, cls in enumerate(ascii_to_class):
        if cls not in class_rep:
            class_rep[cls] = code
    for code, cls in extra_unicode_pairs:
        if cls not in class_rep:
            class_rep[cls] = code

    # 2. Construcción de subconjuntos (NFA -> DFA) acotada contra explosión exponencial
    def eps_closure(states: frozenset[int]) -> frozenset[int]:
        res = set(states)
        stack = list(states)
        while stack:
            u = stack.pop()
            for v in nfa.eps[u]:
                if v not in res:
                    res.add(v)
                    stack.append(v)
        return frozenset(res)

    q0_set = eps_closure(frozenset([start_state]))
    dfa_states: dict[frozenset[int], int] = {q0_set: 0}
    dfa_trans: list[list[int]] = []
    accept_dfa: set[int] = set()
    queue = [q0_set]

    while queue:
        curr_set = queue.pop(0)
        curr_id = dfa_states[curr_set]
        if accept_nfa_state in curr_set:
            accept_dfa.add(curr_id)

        row = [-1] * num_classes
        for cls in range(num_classes):
            rep_code = class_rep[cls]
            moved: set[int] = set()
            for u in curr_set:
                for matcher, v in nfa.trans[u]:
                    if matcher.accepts(rep_code):
                        moved.add(v)
            if moved:
                nxt_set = eps_closure(frozenset(moved))
                if nxt_set not in dfa_states:
                    if len(dfa_states) >= MAX_DFA_STATES:
                        raise RegexCompilationError(
                            f"La expresión regular excede el límite de {MAX_DFA_STATES} "
                            f"estados deterministas (mitigación ReDoS)"
                        )
                    dfa_states[nxt_set] = len(dfa_states)
                    queue.append(nxt_set)
                row[cls] = dfa_states[nxt_set]
        dfa_trans.append(row)

    return StaticDFA(
        pattern=pattern,
        num_states=len(dfa_states),
        initial_state=0,
        accept_states=frozenset(accept_dfa),
        ascii_to_class=tuple(ascii_to_class),
        unicode_class=unicode_class,
        num_classes=num_classes,
        transitions=tuple(tuple(r) for r in dfa_trans),
        extra_unicode_classes=tuple(extra_unicode_pairs),
    )


def validate_regex_subset(pattern: str) -> None:
    """Valida sintaxis, pertenencia al subconjunto regular y cuotas de seguridad en Fase 3."""
    compile_regex_to_dfa(pattern)
