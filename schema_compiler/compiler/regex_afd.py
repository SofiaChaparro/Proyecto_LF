from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class StaticDFA:
    """AFD determinista listo para volcarse como tabla constante en C/Rust."""
    pattern: str
    num_states: int
    initial_state: int
    accept_states: frozenset[int]
    ascii_to_class: tuple[int, ...]   # 128 entradas (ASCII 0..127 -> clase)
    unicode_class: int                # Clase para bytes >= 128
    num_classes: int
    transitions: tuple[tuple[int, ...], ...]  # transitions[estado][clase] -> sig_estado (-1 = trampa)

    def matches(self, text: str) -> bool:
        state = self.initial_state
        for ch in text:
            code = ord(ch)
            cls = self.ascii_to_class[code] if code < 128 else self.unicode_class
            state = self.transitions[state][cls]
            if state == -1:
                return False
        return state in self.accept_states


# Representación interna de conjuntos de caracteres para el NFA
@dataclass(frozen=True)
class _CharMatcher:
    allowed_ascii: frozenset[int]
    allow_unicode: bool

    def accepts(self, code: int) -> bool:
        if code < 128:
            return code in self.allowed_ascii
        return self.allow_unicode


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


def _escape_matcher(ch: str) -> _CharMatcher:
    if ch == "d":
        return _CharMatcher(_DIGITS, False)
    if ch == "D":
        return _CharMatcher(_ALL_ASCII - _DIGITS, True)
    if ch == "w":
        return _CharMatcher(_WORD, False)
    if ch == "W":
        return _CharMatcher(_ALL_ASCII - _WORD, True)
    if ch == "s":
        return _CharMatcher(_SPACE, False)
    if ch == "S":
        return _CharMatcher(_ALL_ASCII - _SPACE, True)
    if ch == "n":
        return _CharMatcher(frozenset([ord("\n")]), False)
    if ch == "r":
        return _CharMatcher(frozenset([ord("\r")]), False)
    if ch == "t":
        return _CharMatcher(frozenset([ord("\t")]), False)
    code = ord(ch)
    return _CharMatcher(frozenset([code]), code >= 128)


class _ThompsonNFA:
    def __init__(self):
        self.num_states = 0
        self.eps: dict[int, list[int]] = {}
        self.trans: dict[int, list[tuple[_CharMatcher, int]]] = {}

    def new_state(self) -> int:
        s = self.num_states
        self.num_states += 1
        self.eps[s] = []
        self.trans[s] = []
        return s

    def add_eps(self, src: int, dst: int):
        self.eps[src].append(dst)

    def add_char(self, src: int, matcher: _CharMatcher, dst: int):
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
    def __init__(self, pattern: str, nfa: _ThompsonNFA):
        self.pat = pattern
        self.pos = 0
        self.nfa = nfa

    def parse(self) -> tuple[int, int]:
        frag = self._parse_expr()
        if self.pos != len(self.pat):
            raise ValueError(f"Carácter inesperado '{self.pat[self.pos]}' en regex '{self.pat}'")
        return frag

    def _parse_expr(self) -> tuple[int, int]:
        left = self._parse_term()
        while self.pos < len(self.pat) and self.pat[self.pos] == "|":
            self.pos += 1
            right = self._parse_term()
            s, e = self.nfa.new_state(), self.nfa.new_state()
            self.nfa.add_eps(s, left[0])
            self.nfa.add_eps(s, right[0])
            self.nfa.add_eps(left[1], e)
            self.nfa.add_eps(right[1], e)
            left = (s, e)
        return left

    def _parse_term(self) -> tuple[int, int]:
        factors: list[tuple[int, int]] = []
        while self.pos < len(self.pat) and self.pat[self.pos] not in ("|", ")"):
            factors.append(self._parse_factor())

        if not factors:
            s, e = self.nfa.new_state(), self.nfa.new_state()
            self.nfa.add_eps(s, e)
            return (s, e)

        cur_s, cur_e = factors[0]
        for nxt_s, nxt_e in factors[1:]:
            self.nfa.add_eps(cur_e, nxt_s)
            cur_e = nxt_e
        return (cur_s, cur_e)

    def _parse_factor(self) -> tuple[int, int]:
        atom_s, atom_e = self._parse_atom()
        if self.pos >= len(self.pat):
            return (atom_s, atom_e)

        ch = self.pat[self.pos]
        if ch in ("*", "+", "?"):
            self.pos += 1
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
            parts: list[tuple[int, int]] = []
            for _ in range(m):
                parts.append(self.nfa.clone_fragment(atom_s, atom_e))
            if n is None:
                # {m,} -> m copias obligatorias + bucle *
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

    def _parse_brace_quantifier(self) -> tuple[int, Optional[int]]:
        self.pos += 1  # consumir '{'
        start = self.pos
        while self.pos < len(self.pat) and self.pat[self.pos].isdigit():
            self.pos += 1
        m = int(self.pat[start:self.pos])
        n: Optional[int] = m
        if self.pos < len(self.pat) and self.pat[self.pos] == ",":
            self.pos += 1
            if self.pos < len(self.pat) and self.pat[self.pos] == "}":
                n = None
            else:
                start2 = self.pos
                while self.pos < len(self.pat) and self.pat[self.pos].isdigit():
                    self.pos += 1
                n = int(self.pat[start2:self.pos])
        if self.pos >= len(self.pat) or self.pat[self.pos] != "}":
            raise ValueError(f"Cuantificador '{{...}}' mal formado en '{self.pat}'")
        self.pos += 1
        return m, n

    def _parse_atom(self) -> tuple[int, int]:
        ch = self.pat[self.pos]
        if ch == "(":
            self.pos += 1
            if self.pat[self.pos:self.pos + 2] == "?:":
                self.pos += 2
            inner = self._parse_expr()
            if self.pos >= len(self.pat) or self.pat[self.pos] != ")":
                raise ValueError(f"Paréntesis sin cerrar en '{self.pat}'")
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
                raise ValueError(f"Escape incompleto al final de '{self.pat}'")
            matcher = _escape_matcher(self.pat[self.pos])
            self.pos += 1
        else:
            self.pos += 1
            code = ord(ch)
            matcher = _CharMatcher(frozenset([code]), code >= 128)

        s, e = self.nfa.new_state(), self.nfa.new_state()
        self.nfa.add_char(s, matcher, e)
        return (s, e)

    def _parse_char_class(self) -> _CharMatcher:
        self.pos += 1  # consumir '['
        negated = False
        if self.pos < len(self.pat) and self.pat[self.pos] == "^":
            negated = True
            self.pos += 1

        codes: set[int] = set()
        while self.pos < len(self.pat) and self.pat[self.pos] != "]":
            if self.pat[self.pos] == "\\":
                self.pos += 1
                esc = _escape_matcher(self.pat[self.pos])
                codes.update(esc.allowed_ascii)
                self.pos += 1
            else:
                c1 = ord(self.pat[self.pos])
                self.pos += 1
                if self.pos + 1 < len(self.pat) and self.pat[self.pos] == "-" and self.pat[self.pos + 1] != "]":
                    self.pos += 1  # consumir '-'
                    c2 = ord(self.pat[self.pos])
                    self.pos += 1
                    codes.update(range(c1, c2 + 1))
                else:
                    codes.add(c1)

        if self.pos >= len(self.pat) or self.pat[self.pos] != "]":
            raise ValueError(f"Clase de caracteres '[...]' sin cerrar en '{self.pat}'")
        self.pos += 1

        ascii_codes = frozenset(c for c in codes if c < 128)
        if negated:
            return _CharMatcher(_ALL_ASCII - ascii_codes, True)
        return _CharMatcher(ascii_codes, False)


def compile_regex_to_dfa(pattern: str) -> StaticDFA:
    """Compila una expresión regular de JSON Schema a un AFD determinista comprimido."""
    raw = pattern
    anchored_start = raw.startswith("^")
    if anchored_start:
        raw = raw[1:]

    anchored_end = raw.endswith("$") and not raw.endswith("\\$")
    if anchored_end:
        raw = raw[:-1]

    nfa = _ThompsonNFA()
    core_s, core_e = _RegexParser(raw, nfa).parse()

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

    # 1. Comprimir alfabeto ASCII + Unicode en clases de equivalencia
    all_matchers = [m for edges in nfa.trans.values() for m, _ in edges]
    sig_to_class: dict[tuple[bool, ...], int] = {}
    ascii_to_class = [0] * 128

    for code in range(128):
        sig = tuple(m.accepts(code) for m in all_matchers)
        if sig not in sig_to_class:
            sig_to_class[sig] = len(sig_to_class)
        ascii_to_class[code] = sig_to_class[sig]

    uni_sig = tuple(m.allow_unicode for m in all_matchers)
    if uni_sig not in sig_to_class:
        sig_to_class[uni_sig] = len(sig_to_class)
    unicode_class = sig_to_class[uni_sig]
    num_classes = len(sig_to_class)

    # Representante de cada clase para evaluar transiciones
    class_rep: dict[int, int] = {unicode_class: 128}
    for code, cls in enumerate(ascii_to_class):
        if cls not in class_rep:
            class_rep[cls] = code

    # 2. Construcción de subconjuntos (NFA -> DFA)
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
    )
