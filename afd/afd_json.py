"""Construye el AFD concatenado a partir de todos los *_lexer.json."""
from __future__ import annotations
import json
import warnings
from pathlib import Path
from afd import AFD

LEXER_DIR = Path("UTILS/lexer")
ORDEN = ["ws", "true", "false", "null", "number", "string", "eof"]

def cargar(nombre: str) -> AFD:
    path = LEXER_DIR / f"{nombre.upper()}_lexer.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    return AFD.cargar_json(path)

def renombrar_alfabetos(afd: AFD, prefijo: str) -> AFD:
    """
    Devuelve una copia del AFD con:
      - alfabetos prefijados: 'ws' -> 'PREFIJO_ws'
      - sigma y delta renombrados en consecuencia
      - estados prefijados con 'PREFIJO_' (para evitar colisiones)
    """
    nuevos_alf = {f"{prefijo}_{k}": set(v) for k, v in afd.alfabetos.items()}
    mapa_sym = {k: f"{prefijo}_{k}" for k in afd.alfabetos}

    nuevas_sigma = {mapa_sym.get(s, s) for s in afd.sigma}
    nuevos_delta = {
        (f"{prefijo}_{q}", mapa_sym.get(s, s)): f"{prefijo}_{d}"
        for (q, s), d in afd.delta.items()
    }
    nuevos_Q = {f"{prefijo}_{q}" for q in afd.Q}
    nuevos_F = {f"{prefijo}_{q}" for q in afd.F}
    nuevo_q0 = f"{prefijo}_{afd.q0}"

    return AFD(nuevos_Q, nuevas_sigma, nuevos_delta, nuevo_q0, nuevos_F,
               alfabetos=nuevos_alf or None)


def main() -> int:
    afds = []
    for nombre in ORDEN:
        afd = cargar(nombre)
        afd_r = renombrar_alfabetos(afd, nombre.upper())
        afds.append(afd_r)
        print(f"[OK] {nombre:<8} |Q|={len(afd.Q):>3} |Σ|={len(afd.sigma)} "
              f"alfabetos={list(afd.alfabetos)}")

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        concat = AFD.concatenacion(*afds, renombrar=False)  # ya renombrados
        for warning in w:
            print(f"[WARN] {warning.message}")

    print("\n=== AFD concatenado ===")
    print(f"|Q|={len(concat.Q)}  |Σ|={len(concat.sigma)}  |F|={len(concat.F)}")
    print(f"q0={concat.q0}")
    print(f"alfabetos={list(concat.alfabetos or {})}")

    out = LEXER_DIR / "ALL_concat_lexer.json"
    concat.guardar_json(out)
    print(f"\nExportado a {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
