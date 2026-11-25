"""Validaciones léxicas JSON que complementan el AFD del lexer.

El AFD reconoce la forma de los tokens, pero no decide dos cuestiones que el
runtime nativo C/Rust sí controla:

1. Surrogates aislados en escapes ``\\uXXXX`` (RFC 8259 §8.2).
2. Claves duplicadas dentro de un mismo objeto (RFC 8259 §4: `SHOULD` único;
   este compilador aplica política estricta y las rechaza).

Este módulo es usado por:

* ``compiler/f1_lexical/lexer.py`` (batch),
* ``compiler/f1_lexical/streaming_lexer.py`` (incremental),
* ``compiler/f4_dpda/automaton_report.py`` y ``api/services/compiler.py``
  (camino batch de validación de payload), para que los 5 backends coincidan.

No se usa en los lexers XSD.
"""

from __future__ import annotations

import json
import string
from typing import Any, Optional

_HEX = set(string.hexdigits)


def _token_kind(tok: Any) -> Optional[str]:
    if isinstance(tok, dict):
        return tok.get("token") or tok.get("tipo")
    return getattr(tok, "tipo", None) or getattr(tok, "token", None)


def _token_lexema(tok: Any) -> str:
    if isinstance(tok, dict):
        return str(tok.get("lexema", ""))
    return str(getattr(tok, "lexema", ""))


def check_surrogate_escapes(lexema: str) -> Optional[tuple[int, str]]:
    """Detecta surrogates aislados en un lexema de cadena JSON.

    Entrada: lexema completo de un token `STRING`, incluyendo las comillas.
    Salida: ``(offset_en_caracteres, mensaje)`` del primer problema, o ``None``.

    Acepta pares válidos ``\\uD83D\\uDE00`` y rechaza:

    * high surrogate sin low surrogate detrás;
    * low surrogate sin high surrogate previo;
    * ``\\u`` con menos de 4 dígitos hexadecimales.
    """
    if len(lexema) < 2 or not lexema.startswith('"') or not lexema.endswith('"'):
        return None

    end = len(lexema) - 1  # excluir comilla de cierre
    i = 1
    while i < end:
        ch = lexema[i]
        if ch != "\\":
            i += 1
            continue

        if i + 1 >= end:
            return i, "Escape incompleto al final de la cadena"

        esc = lexema[i + 1]
        if esc != "u":
            i += 2
            continue

        high_hex = lexema[i + 2 : i + 6]
        if len(high_hex) != 4 or any(c not in _HEX for c in high_hex):
            return i, "Escape \\u inválido (se esperaban 4 dígitos hexadecimales)"

        value = int(high_hex, 16)

        if 0xD800 <= value <= 0xDBFF:
            j = i + 6
            if j + 6 <= end and lexema[j] == "\\" and lexema[j + 1] == "u":
                low_hex = lexema[j + 2 : j + 6]
                if len(low_hex) != 4 or any(c not in _HEX for c in low_hex):
                    return j, "Escape \\u inválido en surrogate bajo"
                low = int(low_hex, 16)
                if 0xDC00 <= low <= 0xDFFF:
                    # Par válido: consumir ambos escapes.
                    i = j + 6
                    continue
                return j, "Surrogate bajo inválido"
            return i, "Surrogate alto sin surrogate bajo"

        if 0xDC00 <= value <= 0xDFFF:
            return i, "Surrogate bajo sin surrogate alto"

        i += 6

    return None


def find_duplicate_key(tokens: list[Any]) -> Optional[dict[str, Any]]:
    """Busca la primera clave repetida dentro de un mismo objeto JSON.

    Entrada: tokens del parser (sin WS), con claves ``token`` y ``lexema``.
    Salida: dict con ``token``, ``lexema``, ``fila``, ``col`` y ``byte_offset``
    del token duplicado, o ``None`` si no hay duplicados.

    Un `STRING` se considera clave solo si el token siguiente es `COLON`.
    Los arreglos no abren un ámbito de claves; los objetos sí.
    """
    scopes: list[set[Any]] = []

    for idx, tok in enumerate(tokens):
        kind = _token_kind(tok)

        if kind == "LBRACE":
            scopes.append(set())
            continue

        if kind == "RBRACE":
            if scopes:
                scopes.pop()
            continue

        if kind != "STRING" or not scopes:
            continue

        next_kind = _token_kind(tokens[idx + 1]) if idx + 1 < len(tokens) else None
        if next_kind != "COLON":
            continue

        lexema = _token_lexema(tok)
        try:
            key = json.loads(lexema)
        except (TypeError, ValueError):
            key = lexema

        if key in scopes[-1]:
            result: dict[str, Any] = {
                "token": lexema,
                "lexema": lexema,
                "fila": tok.get("fila") if isinstance(tok, dict) else getattr(tok, "fila", None),
                "col": tok.get("col") if isinstance(tok, dict) else getattr(tok, "col", None),
                "byte_offset": (
                    tok.get("byte_offset")
                    if isinstance(tok, dict)
                    else getattr(tok, "byte_offset", None)
                ),
            }
            return result

        scopes[-1].add(key)

    return None


__all__ = ["check_surrogate_escapes", "find_duplicate_key"]
