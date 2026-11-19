import re


def get_first_of_sequence(sequence: list[str], first: dict[str, set], non_terminals: set[str]) -> set[str]:
    first_seq = set()
    if not sequence:
        return {"ε"}

    for symbol in sequence:
        if symbol not in non_terminals:
            first_seq.add(symbol)
            break
        first_seq.update(first[symbol] - {"ε"})
        if "ε" not in first[symbol]:
            break
    else:
        first_seq.add("ε")

    return first_seq


def read_glc(input_glc: str) -> dict[str, list[list[str]]]:
    pattern = re.compile(
        r"^\s*([a-zA-Z_]\w*)\s*->\s*([^\s|]+(?:\s+[^\s|]+)*)(?:\s*\|\s*[^\s|]+(?:\s+[^\s|]+)*)*\s*$"
    )
    glc: dict[str, list[list[str]]] = {}
    for i, raw_line in enumerate(input_glc.strip().split("\n"), 1):
        rule = raw_line.strip()
        if not rule:
            continue
        if not pattern.match(rule):
            raise ValueError(f"Regla BNF inválida en línea {i}: '{rule}'")
        lhs, rhs = rule.split("->", 1)
        alternatives = [alt.split() or ["ε"] for alt in rhs.split("|")]
        glc[lhs.strip()] = alternatives
    return glc


def compute_sets(grammar: dict[str, list[list[str]]], start_symbol: str):
    non_terminals = set(grammar.keys())
    nullable = {nt: False for nt in non_terminals}

    changed = True
    while changed:
        changed = False
        for nt, rules in grammar.items():
            if nullable[nt]:
                continue
            for rule in rules:
                if rule == ["ε"] or (rule and all(s in non_terminals and nullable[s] for s in rule)):
                    nullable[nt] = True
                    changed = True
                    break

    first: dict[str, set[str]] = {nt: set() for nt in non_terminals}
    changed = True
    while changed:
        changed = False
        for nt, rules in grammar.items():
            for rule in rules:
                seq_first = get_first_of_sequence(rule, first, non_terminals)
                if not seq_first.issubset(first[nt]):
                    first[nt].update(seq_first)
                    changed = True

    follow: dict[str, set[str]] = {nt: set() for nt in non_terminals}
    follow[start_symbol].add("$")
    changed = True
    while changed:
        changed = False
        for nt, rules in grammar.items():
            for rule in rules:
                if rule == ["ε"]:
                    continue
                for i, symbol in enumerate(rule):
                    if symbol not in non_terminals:
                        continue
                    first_rest = get_first_of_sequence(rule[i + 1 :], first, non_terminals)
                    to_add = first_rest - {"ε"}
                    if not to_add.issubset(follow[symbol]):
                        follow[symbol].update(to_add)
                        changed = True
                    if "ε" in first_rest and not follow[nt].issubset(follow[symbol]):
                        follow[symbol].update(follow[nt])
                        changed = True

    return nullable, first, follow


def build_parsing_table(grammar: dict[str, list[list[str]]], first: dict[str, set[str]], follow: dict[str, set[str]]):
    non_terminals = set(grammar.keys())
    table: dict[str, dict[str, str]] = {nt: {} for nt in non_terminals}
    conflicts = []

    for nt, rules in grammar.items():
        for rule in rules:
            first_rule = get_first_of_sequence(rule, first, non_terminals)
            rule_str = f"{nt} -> {' '.join(rule)}"

            targets = set(first_rule - {"ε"})
            if "ε" in first_rule:
                targets.update(follow[nt])

            for terminal in targets:
                if terminal in table[nt] and table[nt][terminal] != rule_str:
                    conflicts.append((nt, terminal, table[nt][terminal], rule_str))
                else:
                    table[nt][terminal] = rule_str

    return table, conflicts
