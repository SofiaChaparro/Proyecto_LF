"""Validación DPDA incremental y streaming real (Fase 6).

Mantiene lexer, estado, pila, posición absoluta y contexto de error entre
bloques. No reconstruye el documento ni reinicia el autómata en cada chunk.
"""

from __future__ import annotations

import json
import time
import tracemalloc
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from compiler.f1_lexical.streaming_lexer import StreamingLexer
from compiler.f4_dpda.dpda_model import MAX_RUNTIME_STACK_DEPTH, StackOp, WeightedDPDA
from compiler.f4_dpda.dpda_simulator import (
    IncrementalItemHasher,
    StackFrame,
    _eval_predicate,
    _format_json_pointer,
    _record_consumed_token_for_unique_tracking,
)


@dataclass
class ValidationIssue:
    code: str
    stage: str
    message: str
    byte_offset: Optional[int] = None
    fila: Optional[int] = None
    col: Optional[int] = None
    pointer: Optional[str] = None
    token: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "stage": self.stage,
            "message": self.message,
            "byte_offset": self.byte_offset,
            "fila": self.fila,
            "col": self.col,
            "json_pointer": self.pointer,
            "token": self.token,
        }


@dataclass
class StreamingValidationResult:
    accepted: bool
    tropical_weight: int
    stage: str
    message: str
    issues: list[ValidationIssue] = field(default_factory=list)
    tokens_evaluated: int = 0
    transitions: int = 0
    max_stack: int = 0
    states_visited: int = 0
    bytes: int = 0
    chunks: int = 0
    elapsed_ns: int = 0
    peak_memory_bytes: Optional[int] = None
    ns_per_byte: Optional[float] = None
    mb_per_s: Optional[float] = None
    backend: str = "python-stream"

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "tropical_weight": self.tropical_weight,
            "stage": self.stage,
            "message": self.message,
            "issues": [i.to_dict() for i in self.issues],
            "tokens_evaluated": self.tokens_evaluated,
            "transitions": self.transitions,
            "max_stack": self.max_stack,
            "states_visited": self.states_visited,
            "backend": self.backend,
            "metrics": {
                "elapsed_ns": self.elapsed_ns,
                "bytes": self.bytes,
                "chunks": self.chunks,
                "ns_per_byte": self.ns_per_byte,
                "mb_per_s": self.mb_per_s,
                "peak_memory_bytes": self.peak_memory_bytes,
                "allocations": None,
                "tokens": self.tokens_evaluated,
                "transitions": self.transitions,
                "max_stack": self.max_stack,
                "states_visited": self.states_visited,
            },
        }


class IncrementalDPDA:
    """Paso a paso del simulador DPDA sin acumular tokens."""

    def __init__(self, dpda: WeightedDPDA, *, max_stack: int = MAX_RUNTIME_STACK_DEPTH):
        if max_stack <= 0:
            raise ValueError("max_stack debe ser > 0")
        self.dpda = dpda
        self.max_stack_limit = max_stack
        self.state = dpda.initial_state
        self.stack: list[StackFrame] = [StackFrame(return_state=dpda.accept_state)]
        self.weight = 0
        self.violations: list[str] = []
        self.tokens = 0
        self.transitions = 0
        self.states_visited = 1
        self.max_stack_seen = 1
        self.error: Optional[ValidationIssue] = None
        self.finished = False

    def _fail(
        self,
        code: str,
        stage: str,
        message: str,
        tok: Optional[dict[str, Any]],
        *,
        pointer: Optional[str] = None,
    ) -> None:
        if self.error is not None:
            return
        self.error = ValidationIssue(
            code=code,
            stage=stage,
            message=message,
            byte_offset=tok.get("byte_offset") if tok else None,
            fila=tok.get("fila") if tok else None,
            col=tok.get("col") if tok else None,
            pointer=pointer,
            token=tok.get("token") if tok else None,
        )

    def step(self, tok: dict[str, Any]) -> bool:
        """Procesa un token. Retorna False si ya hay un error fatal."""
        if self.error is not None or self.finished:
            return False
        self.tokens += 1
        guard = 0
        while guard < 128:
            guard += 1
            ptr_now = _format_json_pointer(self.stack)
            tok_type = tok["token"]
            candidates = [
                t
                for t in self.dpda.transitions
                if t.src == self.state and t.token == tok_type
            ]
            chosen = None
            if tok_type == "STRING":
                raw_key = json.loads(tok["lexema"])
                for c in candidates:
                    if c.key_match == raw_key:
                        chosen = c
                        break
            if chosen is None:
                for c in candidates:
                    if c.key_match is None:
                        chosen = c
                        break
            if chosen is None:
                self.weight += 1
                self._fail(
                    "structural",
                    "dpda",
                    f"Error estructural en {tok.get('fila')}:{tok.get('col')} "
                    f"({ptr_now}): token inesperado {tok_type} ('{tok.get('lexema', '')}')",
                    tok,
                    pointer=ptr_now,
                )
                return False
            if chosen.base_weight > 0:
                self.weight += chosen.base_weight
                self.violations.append(
                    f"[{tok.get('fila')}:{tok.get('col')} en '{ptr_now}'] propiedad adicional "
                    f"no permitida o esquema false ({tok_type} {tok.get('lexema', '')})"
                )
            top = self.stack[-1] if self.stack else None
            if top is not None and chosen.kill_by_comb:
                for cid, kmask in chosen.kill_by_comb.items():
                    top.comb_alive[cid] = top.get_alive(cid) & ~kmask
            for pred in chosen.predicates:
                ok_pred, msg_pred = _eval_predicate(pred, tok, top)
                if not ok_pred:
                    if (
                        pred.kind.startswith("COMB_")
                        and pred.parent_comb_id >= 0
                        and top is not None
                    ):
                        top.kill_branch(pred.parent_comb_id, pred.parent_branch_idx)
                        top.comb_child_failures[
                            (pred.parent_comb_id, pred.parent_branch_idx)
                        ] = msg_pred
                    elif pred.comb_id >= 0 and pred.branch_idx >= 0 and top is not None:
                        top.kill_branch(pred.comb_id, pred.branch_idx)
                    else:
                        self.weight += pred.violation_weight
                        self.violations.append(
                            f"[{tok.get('fila')}:{tok.get('col')} en '{ptr_now}'] {msg_pred}"
                        )
            if chosen.consume:
                _record_consumed_token_for_unique_tracking(self.stack, tok)
            if (
                top is not None
                and tok_type == "STRING"
                and chosen.stack_op not in (StackOp.POP, StackOp.PUSH, StackOp.INC_AND_PUSH)
                and (
                    chosen.stack_op in (StackOp.UPDATE_MASK, StackOp.RECORD_KEY)
                    or "COLON" in self.dpda.states.get(chosen.dst, "")
                )
            ):
                top.pending_key = json.loads(tok["lexema"])
            self.transitions += 1
            if chosen.stack_op in (StackOp.UPDATE_MASK, StackOp.RECORD_KEY):
                if top is None:
                    self._fail("stack", "dpda", "Error de pila en UPDATE_MASK", tok, pointer=ptr_now)
                    return False
                if tok_type == "STRING":
                    top.present_keys.add(json.loads(tok["lexema"]))
                if chosen.stack_op == StackOp.UPDATE_MASK:
                    if isinstance(chosen.stack_arg, dict):
                        for cid, bmap in chosen.stack_arg.items():
                            masks = top.get_branch_masks(cid)
                            for b_idx, bit in bmap.items():
                                masks[b_idx] |= int(bit)
                    else:
                        top.reg_mask |= int(chosen.stack_arg)
                self.state = chosen.dst
            elif chosen.stack_op == StackOp.PUSH:
                if len(self.stack) >= self.max_stack_limit:
                    self._fail(
                        "stack_overflow",
                        "resource",
                        f"Desbordamiento de pila en {tok.get('fila')}:{tok.get('col')} "
                        f"({ptr_now}): límite {self.max_stack_limit} niveles",
                        tok,
                        pointer=ptr_now,
                    )
                    return False
                is_intra_comb = (
                    ":PROD_" in self.dpda.states.get(chosen.src, "")
                    and ":PROD_" in self.dpda.states.get(chosen.dst, "")
                )
                inherited_alive = dict(top.comb_alive) if (top and is_intra_comb) else {}
                child_seg = top.pending_key if top else None
                if top is not None:
                    top.pending_key = None
                self.stack.append(
                    StackFrame(
                        return_state=chosen.stack_arg,
                        path_segment=child_seg,
                        comb_alive=inherited_alive,
                        share_comb_with_parent=is_intra_comb,
                    )
                )
                self.state = chosen.dst
            elif chosen.stack_op == StackOp.INC_AND_PUSH:
                if top is None:
                    self._fail("stack", "dpda", "Error de pila en INC_AND_PUSH", tok, pointer=ptr_now)
                    return False
                if len(self.stack) >= self.max_stack_limit:
                    self._fail(
                        "stack_overflow",
                        "resource",
                        f"Desbordamiento de pila en {tok.get('fila')}:{tok.get('col')} "
                        f"({ptr_now}): límite {self.max_stack_limit} niveles",
                        tok,
                        pointer=ptr_now,
                    )
                    return False
                item_idx = top.reg_count
                top.reg_count += 1
                if isinstance(chosen.stack_arg, dict):
                    ret_state = chosen.stack_arg["return_state"]
                    is_tracked = bool(chosen.stack_arg.get("track_unique", False))
                else:
                    ret_state = chosen.stack_arg
                    is_tracked = bool(top.track_unique)
                is_intra_comb = (
                    ":PROD_" in self.dpda.states.get(chosen.src, "")
                    and ":PROD_" in self.dpda.states.get(chosen.dst, "")
                )
                inherited_alive = dict(top.comb_alive) if is_intra_comb else {}
                self.stack.append(
                    StackFrame(
                        return_state=ret_state,
                        is_array_item=True,
                        array_index=item_idx,
                        comb_alive=inherited_alive,
                        share_comb_with_parent=is_intra_comb,
                        is_tracked_item=is_tracked,
                        item_hasher=IncrementalItemHasher() if is_tracked else None,
                    )
                )
                self.state = chosen.dst
            elif chosen.stack_op == StackOp.POP:
                if not self.stack:
                    self._fail("stack", "dpda", "Cierre inesperado", tok, pointer=ptr_now)
                    return False
                popped = self.stack.pop()
                if self.stack:
                    parent = self.stack[-1]
                    if popped.share_comb_with_parent:
                        for cid, child_mask in popped.comb_alive.items():
                            if cid in parent.comb_alive:
                                parent.comb_alive[cid] &= child_mask
                    if popped.is_tracked_item and popped.item_hasher is not None:
                        item_hash = popped.item_hasher.completed_hash
                        if item_hash is not None:
                            if item_hash in parent.seen_hashes:
                                parent.has_duplicate_item = True
                            elif len(parent.seen_hashes) >= 256:
                                parent.unique_slots_overflow = True
                            else:
                                parent.seen_hashes.append(item_hash)
                self.state = popped.return_state
            else:
                self.state = chosen.dst
            self.max_stack_seen = max(self.max_stack_seen, len(self.stack))
            self.states_visited += 1
            if chosen.consume:
                return True
        self._fail("internal", "dpda", "Bucle de transición sin consumo", tok)
        return False

    def finish(self, eof_tok: Optional[dict[str, Any]] = None) -> StreamingValidationResult:
        if self.error is None and not self.finished:
            tok = eof_tok or {"token": "EOF", "lexema": "", "fila": None, "col": None}
            self.step(tok)
        self.finished = True
        accepted = self.error is None and self.state == self.dpda.accept_state and self.weight == 0
        if self.error is not None:
            stage = self.error.stage
            message = self.error.message
        elif self.weight > 0:
            stage = "dpda"
            message = (
                f"Payload rechazado por el DPDA (violaciones acumuladas = {self.weight}). | "
                + " | ".join(self.violations)
            )
        elif self.state != self.dpda.accept_state:
            stage = "dpda"
            message = "El DPDA no alcanzó el estado de aceptación"
        else:
            stage = "dpda"
            message = "Payload conforme con el esquema (peso tropical = 0)."
        return StreamingValidationResult(
            accepted=accepted,
            tropical_weight=self.weight,
            stage=stage,
            message=message,
            issues=[self.error] if self.error else [],
            tokens_evaluated=self.tokens,
            transitions=self.transitions,
            max_stack=self.max_stack_seen,
            states_visited=self.states_visited,
            backend="python-stream",
        )


class StreamingValidator:
    """Lexer incremental + DPDA incremental + detección de claves duplicadas."""

    def __init__(
        self,
        dpda: WeightedDPDA,
        *,
        max_stack: int = MAX_RUNTIME_STACK_DEPTH,
        max_token_bytes: int = 65536,
    ):
        self.dpda = dpda
        self.max_stack = max_stack
        self.max_token_bytes = max_token_bytes

    def validate_chunks(self, chunks: Iterable[bytes]) -> StreamingValidationResult:
        lexer = StreamingLexer(max_token_bytes=self.max_token_bytes)
        engine = IncrementalDPDA(self.dpda, max_stack=self.max_stack)
        scopes: list[set[str]] = []
        prev_was_key = False
        prev_key = ""
        bytes_total = 0
        chunk_count = 0
        issue: Optional[ValidationIssue] = None
        tracemalloc.start()
        start = time.perf_counter_ns()
        try:
            for chunk in chunks:
                chunk_count += 1
                bytes_total += len(chunk)
                tokens, lex_errors = lexer.feed(chunk)
                if lex_errors:
                    err = lex_errors[0]
                    issue = ValidationIssue(
                        code="lexical",
                        stage="lexical",
                        message=err.mensaje,
                        fila=err.fila,
                        col=err.col,
                        byte_offset=None,
                        token=err.lexema[:64],
                    )
                    break
                for tok in tokens:
                    if tok["token"] == "LBRACE":
                        scopes.append(set())
                    elif tok["token"] == "LBRACKET":
                        scopes.append(set())
                    elif tok["token"] in ("RBRACE", "RBRACKET"):
                        if scopes:
                            scopes.pop()
                    elif tok["token"] == "COLON" and prev_was_key and scopes:
                        key = prev_key
                        if key in scopes[-1]:
                            issue = ValidationIssue(
                                code="duplicate_key",
                                stage="lexical",
                                message=f"Clave duplicada '{key}' en objeto JSON",
                                byte_offset=tok.get("byte_offset"),
                                fila=tok.get("fila"),
                                col=tok.get("col"),
                                pointer=_format_json_pointer(engine.stack),
                                token=key,
                            )
                            break
                        scopes[-1].add(key)
                    prev_was_key = tok["token"] == "STRING"
                    if prev_was_key:
                        try:
                            prev_key = json.loads(tok["lexema"])
                        except (TypeError, ValueError):
                            prev_key = tok["lexema"]
                    if not engine.step(tok):
                        break
                if issue is not None or engine.error is not None:
                    break
            if issue is None and engine.error is None:
                end_tokens, end_errors = lexer.finish()
                if end_errors:
                    err = end_errors[0]
                    issue = ValidationIssue(
                        code="utf8" if "UTF-8" in err.mensaje else "lexical",
                        stage="lexical",
                        message=err.mensaje,
                        fila=err.fila,
                        col=err.col,
                        token=err.lexema[:64],
                    )
                eof_tok = None
                for tok in end_tokens:
                    if tok["token"] == "EOF":
                        eof_tok = tok
                        break
                    if not engine.step(tok):
                        break
                else:
                    eof_tok = None
        finally:
            elapsed = time.perf_counter_ns() - start
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        if issue is not None:
            result = engine.finish()
            result.accepted = False
            result.tropical_weight = max(engine.weight, 1)
            result.stage = issue.stage
            result.message = issue.message
            result.issues = [issue]
        else:
            result = engine.finish(eof_tok)
        result.bytes = bytes_total
        result.chunks = chunk_count
        result.elapsed_ns = elapsed
        result.peak_memory_bytes = peak
        result.ns_per_byte = (elapsed / bytes_total) if bytes_total else None
        result.mb_per_s = (
            (bytes_total / 1_000_000.0) / (elapsed / 1_000_000_000.0)
            if elapsed > 0 and bytes_total
            else None
        )
        return result

    def validate_text(self, text: str | bytes, *, chunk_size: int = 8192) -> StreamingValidationResult:
        raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)
        if chunk_size <= 0:
            raise ValueError("chunk_size debe ser > 0")
        return self.validate_chunks(
            raw[i : i + chunk_size] for i in range(0, len(raw), chunk_size)
        )


__all__ = [
    "IncrementalDPDA",
    "StreamingValidationResult",
    "StreamingValidator",
    "ValidationIssue",
]
