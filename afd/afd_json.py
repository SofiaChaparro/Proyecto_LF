from afd import AFD
from pathlib import Path

D = Path("UTILS/lexer/AFD_Def")
tokens = ["WS", "TRUE", "FALSE", "NULL", "NUMBER", "STRING", "EOF"]
afds = [AFD.cargar_json(D / f"{n}_lexer.json") for n in tokens]

# ── Super-AFD: acepta cualquier secuencia de tokens ──
super_afd = AFD.lexer(*afds)
super_afd.guardar_json(D / "ALL_lexer.json")
