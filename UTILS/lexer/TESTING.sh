#!/usr/bin/env bash
# Uso:
#   ./TESTING.sh             # fase 1 + fase 2 (estricto)
#   ./TESTING.sh --diag      # fase 1 + fase 2 en modo diagnóstico (sin comparar)
#   ./TESTING.sh --only-all  # solo fase 2
#   ./TESTING.sh --only-tok  # solo fase 1
#
# Comportamiento:
#   Fase 1: cada <X>_examples.txt contra su AFD_Def/<X>_lexer.json
#   Fase 2: todos los *_examples.txt contra AFD_Def/ALL_lexer.json
set -uo pipefail    # NO -e: queremos seguir aunque un test falle

# ─── Paths robustos (funciona desde cualquier cwd) ───
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AFD_BIN="$SCRIPT_DIR/../../afd/afd.py"
AFD_DEF="$SCRIPT_DIR/AFD_Def"
EXAMPLES_DIR="$SCRIPT_DIR"

for f in "$AFD_BIN" "$AFD_DEF/ALL_lexer2.json"; do
    [[ -f "$f" ]] || { echo "ERROR: falta $f" >&2; exit 1; }
done

# ─── Flags ───
MODE="full"
case "${1:-}" in
    --diag)     MODE="diag" ;;
    --only-all) MODE="only_all" ;;
    --only-tok) MODE="only_tok" ;;
    "")         ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
esac

# ─── Utilidades ───
banner() { printf '\n\033[1m%s\033[0m\n' "$*"; }
hrule()  { printf '%.0s─' {1..72}; echo; }

# Ejecuta un lexer con un archivo de ejemplos.
# $3 = "strict" | "diag"
run_examples() {
    local lexer="$1" examples="$2" modo="${3:-strict}"
    if [[ "$modo" == "diag" ]]; then
        # Quitar el "| ACEPTA/RECHAZA/1/0" para que el CLI no compare
        local tmp
        tmp="$(mktemp)"
        sed -E 's/[[:space:]]*\|[[:space:]]*(ACEPTA|RECHAZA|1|0)[[:space:]]*$//' \
            "$examples" > "$tmp"
        python3 "$AFD_BIN" -j "$lexer" -f "$tmp" || true
        rm -f "$tmp"
    else
        python3 "$AFD_BIN" -j "$lexer" -f "$examples" || true
    fi
}

# ─── FASE 1: cada lexer contra sus propios ejemplos ───
fase1() {
    banner "═══ FASE 1: cada lexer contra sus propios ejemplos ═══"
    local any=0
    for examples in "$EXAMPLES_DIR"/*_examples.txt; do
        [[ -f "$examples" ]] || continue
        local name upper lexer
        name="$(basename "$examples" _examples.txt)"
        upper="$(echo "$name" | tr '[:lower:]' '[:upper:]')"
        lexer="$AFD_DEF/${upper}_lexer.json"
        if [[ ! -f "$lexer" ]]; then
            echo "SKIP: $(basename "$examples") (falta $lexer)"
            continue
        fi
        any=1
        hrule
        echo "$upper  ⨯  $(basename "$examples")"
        hrule
        run_examples "$lexer" "$examples" strict
    done
    [[ $any -eq 1 ]] || echo "(no hay *_examples.txt)"
}

# ─── FASE 2: todos los ejemplos contra ALL_lexer ───
fase2() {
    banner "═══ FASE 2: TODOS los ejemplos contra ALL_lexer ═══"
    if [[ "$MODE" == "diag" ]]; then
        echo "Modo diagnóstico: se ignora '| ACEPTA/RECHAZA' — solo se muestra"
        echo "qué decide ALL_lexer."
    else
        echo "Modo estricto: se compara contra '| ACEPTA/RECHAZA' del .txt."
        echo "AVISO: muchas líneas marcarán [FALLO] con razón semántica."
        echo "       ALL = (WS ∪ TRUE ∪ … ∪ EOF)*  acepta cualquier secuencia."
        echo "       Un 'true' que en ws_examples.txt esperaba RECHAZA será"
        echo "       ACEPTADA aquí (es un token TRUE válido)."
        echo "       Usa --diag para ver sin comparar."
    fi

    for examples in "$EXAMPLES_DIR"/*_examples.txt; do
        [[ -f "$examples" ]] || continue
        hrule
        echo "ALL  ⨯  $(basename "$examples")"
        hrule
        run_examples "$AFD_DEF/ALL_lexer.json" "$examples" \
            "$([[ "$MODE" == "diag" ]] && echo diag || echo strict)"
    done
}

# ─── Main ───
case "$MODE" in
    full)     fase1; fase2 ;;
    diag)     fase1; fase2 ;;   # fase2 leerá MODE==diag
    only_tok) fase1 ;;
    only_all) fase2 ;;
esac

echo
echo "✓ Fin de TESTING.sh"
