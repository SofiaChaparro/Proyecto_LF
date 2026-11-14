
from pathlib import Path
from afd import AFD
from conversor_afd import latex_table_to_afd

EOF_CHAR = "\x04"   # elige: '\x04' | '$' | '⊣' | '␄'
TABLE = Path("../UTILS/lexer/EOF.tex").read_text()
Q, F, q0, sigma, delta = latex_table_to_afd(TABLE.replace("\n", " "))

UNIVERSE = set(chr(c) for c in range(0x20, 0x7F))
UNIVERSE |= {"\t", "\n", "\r", EOF_CHAR}   # EOF_CHAR es un char más

EOF_SET = {EOF_CHAR}
O_EOF   = UNIVERSE - EOF_SET

alfabetos = {"EOF": EOF_SET, "o_eof": O_EOF}

assert EOF_SET.isdisjoint(O_EOF)
assert EOF_SET | O_EOF == UNIVERSE

afd = AFD(Q, sigma, delta, q0, F, alfabetos)
afd.guardar_json("../UTILS/lexer/EOF_lexer.json")
print("sigma:", afd.sigma)
print("EOF_CHAR:", repr(EOF_CHAR))
