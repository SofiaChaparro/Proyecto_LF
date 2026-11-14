
from pathlib import Path
from afd import AFD
from conversor_afd import latex_table_to_afd

TABLE = Path("../UTILS/lexer/WS.tex").read_text()   # o el string inline
Q, F, q0, sigma, delta = latex_table_to_afd(TABLE.replace("\n", " "))

# ── Universo de caracteres permitidos ──
UNIVERSE = set(chr(c) for c in range(0x20, 0x7F))   # ASCII imprimible
UNIVERSE |= {"\t", "\n", "\r"}                      # + WS no imprimible

# ── Alfabetos ──
WS     = {" ", "\t", "\n", "\r"}
O_WS   = UNIVERSE - WS

alfabetos = {"ws": WS, "o_ws": O_WS}

# ── Sanity check ──
assert WS.isdisjoint(O_WS), "ws y o_ws se solapan"
assert WS | O_WS == UNIVERSE, "ws ∪ o_ws no cubre el universo"

afd = AFD(Q, sigma, delta, q0, F, alfabetos)
afd.guardar_json("../UTILS/lexer/WS_lexer.json")
print("sigma:", afd.sigma)
print("alfabetos:", {k: len(v) for k, v in afd.alfabetos.items()})
