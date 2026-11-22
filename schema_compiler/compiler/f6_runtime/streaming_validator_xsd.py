"""Fase 6 (XSD): validador en streaming de payloads XML contra el DPDA de XSD.

Lee el documento por bloques de bytes con ``StreamingXmlLexer`` (incluye bloques que cortan un
carácter UTF-8 o un token) y alimenta el simulador ``XsdSimulator`` token a token, sin construir un
DOM ni acumular los tokens. Si hay un error léxico en cualquier parte del documento (incluidas las
referencias a entidades inválidas) el resultado es de etapa ``lexical``, igual que en la validación
por lotes (``evaluate_payload_with_xsd``).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from compiler.f1_lexical.lexer import Token
from compiler.f1_lexical.lexer_xsd import errores_de_entidades
from compiler.f1_lexical.streaming_lexer_xsd import StreamingXmlLexer
from compiler.f4_dpda.dpda_model import WeightedDPDA
from compiler.f4_dpda.dpda_simulator_xsd import XsdSimulator


@dataclass
class XsdStreamResult:
    accepted: bool
    tropical_weight: int
    stage: str
    message: str
    fila: Optional[int] = None
    col: Optional[int] = None
    tokens_evaluated: int = 0
    transitions: int = 0
    max_stack: int = 0
    elapsed_ns: int = 0
    bytes: int = 0
    ns_per_byte: Optional[float] = None
    mb_per_s: Optional[float] = None
    backend: str = "python-stream"

    @property
    def code(self) -> int:
        if self.accepted:
            return 0
        return 1 if self.stage == "lexical" else 5

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "tropical_weight": self.tropical_weight,
            "stage": self.stage,
            "code": self.code,
            "message": self.message,
            "fila": self.fila,
            "col": self.col,
            "byte_offset": 0,
            "json_pointer": "",
            "token": "",
            "tokens_evaluated": self.tokens_evaluated,
            "transitions": self.transitions,
            "max_stack": self.max_stack,
            "states_visited": self.transitions,
            "backend": self.backend,
            "metrics": {
                "elapsed_ns": self.elapsed_ns,
                "bytes": self.bytes,
                "ns_per_byte": self.ns_per_byte,
                "mb_per_s": self.mb_per_s,
                "tokens": self.tokens_evaluated,
                "transitions": self.transitions,
                "max_stack": self.max_stack,
                "states_visited": self.transitions,
                "allocations": None,
                "peak_memory_bytes": None,
            },
        }


class XsdStreamingValidator:
    def __init__(self, dpda: WeightedDPDA, *, max_stack: int = 512) -> None:
        self.dpda = dpda
        self.max_stack = max_stack

    def validate_chunks(self, chunks: Iterable[bytes]) -> XsdStreamResult:
        start = time.perf_counter_ns()
        lexer = StreamingXmlLexer()
        sim = XsdSimulator(self.dpda)
        lex_errors: list[tuple[int, int, str]] = []
        total_bytes = 0
        last = {"fila": 1, "col": 1}

        def consume(tokens: list[dict], errors: list) -> None:
            for e in errors:
                lex_errors.append((e.fila, e.col, e.mensaje))
            for t in tokens:
                kind = t["token"]
                if kind in ("WS", "COMMENT", "EOF"):
                    continue
                if kind in ("TEXT", "STRING"):
                    tok = Token(kind, t["lexema"], t["fila"], t["col"], t.get("byte_offset", -1))
                    for e in errores_de_entidades([tok]):
                        lex_errors.append((e.fila, e.col, e.mensaje))
                if kind == "PI":
                    continue
                last["fila"], last["col"] = t["fila"], t["col"]
                sim.feed(t)

        for chunk in chunks:
            total_bytes += len(chunk)
            consume(*lexer.feed(chunk))
        consume(*lexer.finish())

        elapsed_holder: dict[str, int] = {}

        def finish(result: XsdStreamResult) -> XsdStreamResult:
            elapsed = time.perf_counter_ns() - start
            result.elapsed_ns = elapsed
            result.bytes = total_bytes
            result.ns_per_byte = (elapsed / total_bytes) if total_bytes else None
            result.mb_per_s = (
                (total_bytes / 1_000_000.0) / (elapsed / 1_000_000_000.0) if elapsed > 0 and total_bytes else None
            )
            result.transitions = sim.transitions_taken
            result.max_stack = sim.max_depth
            result.tokens_evaluated = sim.tokens_fed
            return result

        if lex_errors:
            fila, col, mensaje = sorted(lex_errors, key=lambda e: (e[0], e[1]))[0]
            return finish(XsdStreamResult(
                accepted=False, tropical_weight=1, stage="lexical",
                message=f"Error léxico en payload ({fila}:{col}): {mensaje}", fila=fila, col=col,
            ))

        sim.feed({"token": "EOF", "lexema": "", "fila": last["fila"], "col": last["col"]})
        # el EOF sintético no cuenta como token evaluado
        tokens_before_eof = sim.tokens_fed - 1
        accepted, weight, message = sim.finish()
        ok = accepted and weight == 0
        result = XsdStreamResult(
            accepted=ok,
            tropical_weight=weight,
            stage="dpda",
            message=(
                "Payload conforme con el esquema (peso tropical = 0)."
                if ok
                else f"Payload rechazado por el DPDA (violaciones acumuladas = {weight}). | {message}"
            ),
        )
        finished = finish(result)
        finished.tokens_evaluated = tokens_before_eof
        return finished

    def validate_text(self, text: str | bytes, *, chunk_size: int = 8192) -> XsdStreamResult:
        raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)
        step = max(1, chunk_size)
        return self.validate_chunks(raw[i : i + step] for i in range(0, len(raw), step))


__all__ = ["XsdStreamResult", "XsdStreamingValidator"]
