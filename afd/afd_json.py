import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from afd import AFD

EOF_CHAR = "\x04"

MARKERS = {
    "<TAB>":     "\t",
    "<NEWLINE>": "\n",
    "<RETURN>":  "\r",
    "<SPACE>":   " ",
    "<EOF>":     EOF_CHAR,
}

AFD_DEF_DIR   = Path(__file__).resolve().parent.parent / "UTILS/lexer/AFD_Def"
ORDEN_TABLAS  = ["WS", "TRUE", "FALSE", "NULL", "NUMBER", "STRING", "EOF"]
PUNCT         = {
    "{": "LBRACE", "}": "RBRACE",
    "[": "LBRACKET", "]": "RBRACKET",
    ",": "COMMA", ":": "COLON",
}


@dataclass(frozen=True)
class Token:
    tipo: str
    lexema: str
    pos: int = -1

    def __str__(self):
        return f"{self.tipo}({self.lexema!r})"


def _decode_markers(s: str) -> str:
    for k, v in MARKERS.items():
        s = s.replace(k, v)
    return s


def token_literal(ch: str, nombre: str) -> AFD:
    """AFD mínimo: q0 --ch--> q1*, emite 'nombre'."""
    return AFD(
        Q={"q0", "q1"},
        sigma={ch},
        delta={("q0", ch): "q1"},
        q0="q0",
        F={"q1"},
        finales_a_token={"q1": nombre},
    )


def _cargar_afds_tablas() -> list[AFD]:
    faltan = [n for n in ORDEN_TABLAS
              if not (AFD_DEF_DIR / f"{n}_lexer.json").is_file()]
    if faltan:
        raise FileNotFoundError(f"Faltan AFDs en {AFD_DEF_DIR}: {faltan}")
    return [AFD.cargar_json(AFD_DEF_DIR / f"{n}_lexer.json") for n in ORDEN_TABLAS]


def construir_afds() -> tuple[AFD, AFD]:
    """Devuelve (union_afd para tokenizar, kleene_afd para validar secuencias)."""
    afds    = _cargar_afds_tablas()
    puncts  = [token_literal(ch, n) for ch, n in PUNCT.items()]
    todos   = afds + puncts
    nombres = ORDEN_TABLAS + list(PUNCT.values())

    union_afd  = AFD.union(*todos, nombres=nombres)
    kleene_afd = AFD.lexer(*todos, nombres=nombres)
    return union_afd, kleene_afd


def tokenizar(afd: AFD, entrada: str) -> list[Token]:
    """Maximal munch: consume todo lo posible, retrocede al último F alcanzado."""
    tokens, pos = [], 0
    while pos < len(entrada):
        estado = afd.q0
        ultimo_accept, ultimo_tipo = None, None
        i = pos
        while i < len(entrada):
            c = entrada[i]
            if (estado, c) not in afd.delta:
                break
            estado = afd.delta[(estado, c)]
            i += 1
            if estado in afd.F:
                tipo = afd.clasificar(estado)
                if tipo is not None:
                    ultimo_accept, ultimo_tipo = i, tipo
            if estado == "q_e":
                break
        if ultimo_accept is None:
            raise SyntaxError(
                f"carácter inesperado {entrada[pos]!r} en pos {pos}"
            )
        tokens.append(Token(ultimo_tipo, entrada[pos:ultimo_accept], pos=pos))
        pos = ultimo_accept
    return tokens


def parse_seq_line(line: str) -> tuple[str, list | str] | None:
    """'\"...\" | TOK1, TOK2' → (entrada, [TOK1, TOK2]) o 'ERROR'."""
    line = line.rstrip("\n")
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    if "|" not in line:
        raise ValueError(f"línea sin '|': {line!r}")

    left, right = (x.strip() for x in line.rsplit("|", 1))
    if not (left[:1] in "\"'" and left[-1:] == left[:1] and len(left) >= 2):
        raise ValueError(f"entrada debe ser literal Python: {left!r}")

    entrada = _decode_markers(ast.literal_eval(left))
    if not isinstance(entrada, str):
        raise ValueError(f"literal no es str: {left!r}")

    if right.upper() == "ERROR":
        esperado = "ERROR"
    else:
        esperado = [t.strip() for t in right.split(",") if t.strip()]
    return entrada, esperado


def cargar_casos_seq(path: Path) -> list[tuple[str, list | str]]:
    casos = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            c = parse_seq_line(line)
            if c is not None:
                casos.append(c)
        except Exception as e:
            print(f"[WARN] {path.name}:{n}: {e}", file=sys.stderr)
    return casos


def cargar_casos_json(path: Path) -> list[dict]:
    datos = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(datos, list):
        raise ValueError(f"{path.name}: se esperaba una lista JSON")
    casos = []
    for i, obj in enumerate(datos, 1):
        if not isinstance(obj, dict):
            raise ValueError(f"{path.name}[{i}]: no es objeto")
        casos.append({
            "descripcion": obj.get("descripcion", f"caso {i}"),
            "entrada":     _decode_markers(obj.get("entrada", "")),
            "tokens":      obj.get("tokens"),
            "acepta":      obj.get("acepta"),
        })
    return casos

def run_seq(afd: AFD, path: Path, verbose: bool = True,
            show_tokens: bool = False) -> int:
    casos, errores = cargar_casos_seq(path), 0
    print(f"\n═══ {path.name} (secuencias) ═══")
    for i, (entrada, esperado) in enumerate(casos, 1):
        try:
            toks  = tokenizar(afd, entrada)
            tipos = [t.tipo for t in toks]

            if esperado == "ERROR":
                print(f"[FALLO] {i}: {entrada!r} → se esperaba ERROR, hubo {tipos}")
                errores += 1
            elif tipos != esperado:
                print(f"[FALLO] {i}: {entrada!r}")
                print(f"    esperado: {esperado}")
                print(f"    obtenido: {_fmt_tokens(toks) if show_tokens else tipos}")
                errores += 1
            else:
                if show_tokens:
                    print(f"[OK] {i}: {entrada!r} → {_fmt_tokens(toks)}")
                elif verbose:
                    print(f"[OK] {i}: {entrada!r} → {tipos}")
        except SyntaxError as e:
            if esperado == "ERROR":
                if verbose:
                    print(f"[OK] {i}: {entrada!r} → ERROR")
            else:
                print(f"[FALLO] {i}: {entrada!r} → {e}")
                errores += 1
    print(f"── {len(casos)-errores}/{len(casos)} OK")
    return errores

def _fmt_tokens(tokens: list[Token]) -> str:
    """LBRACE('{') STRING('"a"') COLON(':') NUMBER('1') …"""
    return " ".join(f"{t.tipo}({t.lexema!r})" for t in tokens)

def run_json(union_afd: AFD, kleene_afd: AFD, path: Path,
             verbose: bool = True, show_tokens: bool = False) -> int:
    casos, errores = cargar_casos_json(path), 0
    print(f"\n═══ {path.name} (documentos) ═══")
    for i, c in enumerate(casos, 1):
        desc, entrada = c["descripcion"], c["entrada"]

        # Tokenizar una vez (para display y para la comprobación de tokens)
        toks, tok_err = None, None
        try:
            toks = tokenizar(union_afd, entrada)
        except SyntaxError as e:
            tok_err = e

        # ── Display (si se pidió) ──
        if show_tokens:
            print(f"\n[{i}] {desc}")
            print(f"    entrada: {entrada!r}")
            if tok_err is not None:
                print(f"    tokens:  <ERROR: {tok_err}>")
            else:
                print(f"    tokens:  {_fmt_tokens(toks)}")

        # ── Comprobar tokens ──
        if c["tokens"] is not None:
            if tok_err is not None:
                print(f"[FALLO] {i} ({desc}): {tok_err}")
                errores += 1
            elif [t.tipo for t in toks] != c["tokens"]:
                print(f"[FALLO] {i} ({desc}): tokens")
                print(f"    esperado: {c['tokens']}")
                if not show_tokens:
                    print(f"    obtenido: {[t.tipo for t in toks]}")
                errores += 1
            elif verbose and not show_tokens:
                print(f"[OK] {i} ({desc}): tokens OK")

        # ── Comprobar aceptación léxica ──
        if c["acepta"] is not None:
            r = kleene_afd.acepta(entrada)
            if r != c["acepta"]:
                print(f"[FALLO] {i} ({desc}): acepta")
                print(f"    esperado: {c['acepta']}, obtenido: {r}")
                errores += 1
            elif verbose and not show_tokens:
                print(f"[OK] {i} ({desc}): acepta={r}")
    return errores

def run_json_raw(union_afd: AFD, kleene_afd: AFD, path: Path,
                 verbose: bool = True, ensure_eof: bool = True) -> int:
    """Tokeniza un archivo JSON real. Añade EOF al final si no lo tiene."""
    try:
        contenido = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        contenido = path.read_bytes().decode("utf-8", errors="replace")

    if ensure_eof and not contenido.endswith(EOF_CHAR):
        contenido += EOF_CHAR

    print(f"\n═══ {path.name} (documento JSON) ═══")
    print(f"  tamaño: {len(contenido)} chars (incluye EOF)")

    # Detección rápida: TAB/CR/LF visibles en la salida
    if any(c in contenido for c in "\t\r\n"):
        visibles = contenido.replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")
        print(f"  crudo:  {visibles!r}")

    try:
        toks = tokenizar(union_afd, contenido)
    except SyntaxError as e:
        print(f"[FALLO] no tokeniza: {e}")
        return 1

    if verbose:
        for i, t in enumerate(toks, 1):
            print(f"  {i:>3}. {t.tipo:<10} {t.lexema!r}")

    # Validación léxica global
    if kleene_afd.acepta(contenido):
        print(f"  ✓ secuencia válida ({len(toks)} tokens)")
        return 0
    print(f"secuencia inválida")
    return 1

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Arnés de pruebas del lexer JSON")
    p.add_argument("--seq", type=Path, action="append", default=None,
                   help="Archivo de secuencias (.seq/.txt). Repetible.")
    p.add_argument("--cases", type=Path, action="append", default=None,
                   help="Archivo JSON de casos de prueba "
                        "([{entrada, tokens?, acepta?}, …]). Repetible.")
    p.add_argument("--json", type=Path, action="append", default=None,
                   help="Archivo JSON real (documento). Se tokeniza y se muestran "
                        "los tokens; se añade EOF al final si falta. Repetible.")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="Solo muestra fallos.")
    p.add_argument("-t", "--tokens", action="store_true",
                   help="Muestra los tokens emitidos para --seq/--cases.")

    args = p.parse_args(argv)

    if not (args.seq or args.cases or args.json):
        p.print_help()
        return 1

    union_afd, kleene_afd = construir_afds()
    union_afd.
    errores = 0

    for path in args.seq or []:
        if not path.is_file():
            print(f"No existe: {path}", file=sys.stderr); errores += 1; continue
        errores += run_seq(union_afd, path,
                           verbose=not args.quiet, show_tokens=args.tokens)

    for path in args.cases or []:
        if not path.is_file():
            print(f"No existe: {path}", file=sys.stderr); errores += 1; continue
        errores += run_json(union_afd, kleene_afd, path,
                            verbose=not args.quiet, show_tokens=args.tokens)

    for path in args.json or []:
        if not path.is_file():
            print(f"No existe: {path}", file=sys.stderr); errores += 1; continue
        errores += run_json_raw(union_afd, kleene_afd, path,
                                verbose=not args.quiet)

    print(f"\n{'✗ ' + str(errores) + ' fallo(s)' if errores else '✓ OK'}")
    return 0 if errores == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
