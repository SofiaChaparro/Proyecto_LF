from contextlib import asynccontextmanager
import asyncio
import os
from pathlib import Path
import shutil
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware

from api.db import close_mongo_client, ping_database
from api.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    AutomatonRequest,
    CompareRequest,
    CompileRequest,
    GenerateCodeRequest,
    GeneratePayloadsRequest,
    NativeValidateRequest,
    PayloadValidateRequest,
    PayloadValidateResponse,
    PumpRequest,
    RunTestsRequest,
    StreamValidateRequest,
)
from api.repositories.case_repo import (
    TestCaseIn,
    delete_case,
    ensure_case_indexes,
    get_case,
    get_schema,
    list_cases,
    list_runs,
)
from api.repositories.test_suite_repo import (
    PayloadDocumentIn,
    SchemaDocumentIn,
    ensure_test_suite_indexes,
    list_test_suites,
    upsert_payload,
    upsert_schema,
)
from api.services.compiler import (
    SchemaCompilationError,
    compile_schema,
    compile_schema_text,
    compile_summary,
    generate_for_schema,
    validate_baseline,
    validate_native,
    validate_stream,
)
from api.services.code_bundles import binary_filename, build_source_zip
from api.services.pipeline import run_compilation_pipeline, validate_payload_pipeline
from api.services.test_runner import (
    compare_backends,
    get_summary,
    run_many,
    run_pump,
)
from compiler.f5_emitter.c_abi_runner import CCompilationError


@asynccontextmanager
async def lifespan(app: FastAPI):
    ok, detail = ping_database()
    print(f"[MongoDB Atlas] {'OK' if ok else 'WARN'}: {detail}")
    if ok:
        ensure_test_suite_indexes()
        ensure_case_indexes()
    yield
    close_mongo_client()


app = FastAPI(
    title="Compilador DPDA - API",
    version="0.7.0",
    description="Backend modular para análisis, DPDA, emisión C/Rust, streaming y banco de pruebas",
    lifespan=lifespan,
)

allowed_origins = os.getenv("CORS_ORIGINS", "*").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


def _resolve_schema_text(schema_text: Optional[str], schema_slug: Optional[str]) -> str:
    if schema_text:
        return schema_text
    if schema_slug:
        doc = get_schema(schema_slug)
        if not doc:
            raise HTTPException(status_code=404, detail=f"Esquema no encontrado: {schema_slug}")
        return doc["schema_text"]
    raise HTTPException(status_code=422, detail="Debes enviar schema_text o schema_slug")


def _resolve_schema(schema_text: Optional[str], schema_slug: Optional[str], mode: str = "json") -> tuple[str, str]:
    """(texto, formato): con `schema_slug` el formato sale de la base de datos."""
    if schema_text:
        return schema_text, mode
    if schema_slug:
        doc = get_schema(schema_slug)
        if not doc:
            raise HTTPException(status_code=404, detail=f"Esquema no encontrado: {schema_slug}")
        return doc["schema_text"], doc.get("format", "json")
    raise HTTPException(status_code=422, detail="Debes enviar schema_text o schema_slug")


def _compile_or_422(schema_text: str, mode: str = "json"):
    try:
        return compile_schema(schema_text, mode)
    except SchemaCompilationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"phase": exc.phase, "message": str(exc), "detail": exc.detail},
        ) from exc


@app.get("/api/health")
def health_check():
    db_ok, db_msg = ping_database()
    return {
        "status": "ok",
        "service": "dpda-schema-compiler",
        "version": "0.7.0",
        "database": {"connected": db_ok, "detail": db_msg},
    }


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_schema(req: AnalyzeRequest):
    return run_compilation_pipeline(req)


@app.post("/api/validate-payload", response_model=PayloadValidateResponse)
def validate_payload(req: PayloadValidateRequest):
    return validate_payload_pipeline(req)


@app.get("/api/test-suites")
def get_test_suites(format: Optional[str] = None):
    return {"suites": list_test_suites(fmt=format)}


@app.post("/api/test-suites/schemas")
def create_or_update_schema(doc: SchemaDocumentIn):
    return upsert_schema(doc)


@app.post("/api/test-suites/payloads")
def create_or_update_payload(doc: PayloadDocumentIn):
    try:
        return upsert_payload(doc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# --- Fase 5: compilación y código generado ---


@app.post("/api/compile")
def compile_endpoint(req: CompileRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    result: dict[str, Any] = compile_summary(compiled)
    result["requested_backend"] = req.backend
    result["backends"] = {}
    if req.backend in ("c", "all"):
        try:
            handle = compiled.c_handle()
            result["backends"]["c"] = {
                "available": True,
                "source_path": str(handle.source_path),
                "shared_object": str(handle.so_path),
                "compiler": handle.compiler,
                "source_bytes": len(handle.source.encode("utf-8")),
            }
        except CCompilationError as exc:
            result["backends"]["c"] = {
                "available": False,
                "error": str(exc),
                "compiler_stderr": exc.stderr[-4000:],
                "source_path": str(exc.source_path),
            }
    if req.backend in ("rust", "all"):
        from compiler.f5_emitter.rust_abi_runner import RustCompilationError

        try:
            handle = compiled.rust_handle()
            result["backends"]["rust"] = {
                "available": True,
                "source_path": str(handle.source_path),
                "shared_object": str(handle.so_path),
                "compiler": handle.compiler,
                "source_bytes": len(handle.source.encode("utf-8")),
            }
        except RustCompilationError as exc:
            result["backends"]["rust"] = {
                "available": False,
                "error": str(exc),
                "compiler_stderr": exc.stderr[-4000:],
                "source_path": str(exc.source_path) if exc.source_path else None,
            }
    if req.backend == "python":
        result["backends"]["python"] = {"available": True, "kind": "streaming-referencia"}
    return result


@app.post("/api/validate")
def validate_endpoint(req: NativeValidateRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    if req.backend == "all":
        return {
            "backends": {
                "c": validate_native(
                    compiled,
                    req.payload_text,
                    backend="c",
                    chunk_size=req.chunk_size,
                    max_stack=req.max_stack,
                    max_bytes=req.max_bytes,
                    max_micros=req.max_micros,
                ),
                "rust": validate_native(
                    compiled,
                    req.payload_text,
                    backend="rust",
                    chunk_size=req.chunk_size,
                    max_stack=req.max_stack,
                    max_bytes=req.max_bytes,
                    max_micros=req.max_micros,
                ),
                "python_stream": validate_stream(
                    compiled, req.payload_text, chunk_size=req.chunk_size, max_stack=req.max_stack
                ).to_dict(),
            }
        }
    if req.backend == "python":
        return validate_stream(
            compiled, req.payload_text, chunk_size=req.chunk_size, max_stack=req.max_stack
        ).to_dict()
    return validate_native(
        compiled,
        req.payload_text,
        backend=req.backend,
        chunk_size=req.chunk_size,
        max_stack=req.max_stack,
        max_bytes=req.max_bytes,
        max_micros=req.max_micros,
    )


@app.post("/api/validate/stream")
def validate_stream_endpoint(req: StreamValidateRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    return validate_stream(
        compiled, req.payload_text, chunk_size=req.chunk_size, max_stack=req.max_stack
    ).to_dict()


@app.post("/api/generate-code")
def generate_code_endpoint(req: GenerateCodeRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    is_xsd = getattr(compiled, "kind", "json") == "xsd"
    if req.target == "c":
        from compiler.f5_emitter.c_emitter import emit_c_source

        source = compiled.c_source() if is_xsd else emit_c_source(compiled.ldpda)
        out: dict[str, Any] = {
            "target": "c",
            "source": source,
            "source_bytes": len(source.encode("utf-8")),
            "compiled": False,
        }
        if req.compile:
            try:
                handle = compiled.c_handle()
                out.update(
                    {
                        "compiled": True,
                        "source_path": str(handle.source_path),
                        "shared_object": str(handle.so_path),
                        "compiler": handle.compiler,
                    }
                )
            except CCompilationError as exc:
                raise HTTPException(
                    status_code=500,
                    detail={
                        "message": "GCC/Clang rechazó el código generado",
                        "stderr": exc.stderr[-8000:],
                        "source_path": str(exc.source_path),
                    },
                ) from exc
        return out
    from compiler.f5_emitter.rust_emitter import emit_rust_source

    source = compiled.rust_source() if is_xsd else emit_rust_source(compiled.ldpda)
    out = {
        "target": "rust",
        "source": source,
        "source_bytes": len(source.encode("utf-8")),
        "compiled": False,
    }
    if req.compile:
        from compiler.f5_emitter.rust_abi_runner import RustCompilationError

        try:
            handle = compiled.rust_handle()
            out.update(
                {
                    "compiled": True,
                    "source_path": str(handle.source_path),
                    "shared_object": str(handle.so_path),
                    "compiler": handle.compiler,
                }
            )
        except RustCompilationError as exc:
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "rustc rechazó el código generado",
                    "stderr": exc.stderr[-8000:],
                    "source_path": str(exc.source_path) if exc.source_path else None,
                },
            ) from exc
    return out


@app.get("/api/generate-code/compilers")
def generate_code_compilers():
    """Disponibilidad real de compiladores para la interfaz."""
    cc = os.getenv("CC", "gcc")
    cc_path = shutil.which(cc)
    rustc_path = shutil.which("rustc")
    return {
        "c": {
            "available": cc_path is not None,
            "compiler": os.path.basename(cc) if cc_path else cc,
        },
        "rust": {
            "available": rustc_path is not None,
            "compiler": os.path.basename(rustc_path) if rustc_path else "rustc",
        },
    }


@app.post("/api/generate-code/source.zip")
def generate_code_source_zip(req: GenerateCodeRequest):
    """Empaqueta el fuente generado y sus archivos de integración."""
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    is_xsd = getattr(compiled, "kind", "json") == "xsd"

    if req.target == "c":
        from compiler.f5_emitter.c_emitter import emit_c_source

        try:
            source = compiled.c_source() if is_xsd else emit_c_source(compiled.ldpda)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        from compiler.f5_emitter.rust_emitter import emit_rust_source

        try:
            source = compiled.rust_source() if is_xsd else emit_rust_source(compiled.ldpda)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    content, filename = build_source_zip(req.target, source)
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/generate-code/binary")
def generate_code_binary(req: GenerateCodeRequest):
    """Compila y devuelve el artefacto binario, sin exponer rutas internas."""
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)

    if req.target == "c":
        cc = os.getenv("CC", "gcc")
        if shutil.which(cc) is None:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": f"El compilador C ({os.path.basename(cc)}) no está instalado en el servidor.",
                    "compiler": os.path.basename(cc),
                    "available": False,
                },
            )
        try:
            handle = compiled.c_handle()
        except CCompilationError as exc:
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "El compilador C rechazó el código generado.",
                    "stderr": exc.stderr[-8000:],
                },
            ) from exc
    else:
        if shutil.which("rustc") is None:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "El compilador Rust (rustc) no está instalado en el servidor.",
                    "compiler": "rustc",
                    "available": False,
                },
            )
        from compiler.f5_emitter.rust_abi_runner import RustCompilationError

        try:
            handle = compiled.rust_handle()
        except RustCompilationError as exc:
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "rustc rechazó el código generado.",
                    "stderr": exc.stderr[-8000:],
                },
            ) from exc

    artifact = Path(handle.so_path)
    if not artifact.is_file():
        raise HTTPException(
            status_code=500,
            detail={"message": "El compilador no produjo el artefacto esperado."},
        )

    filename = binary_filename(req.target, artifact.suffix)
    return Response(
        content=artifact.read_bytes(),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/generate-payloads")
def generate_payloads_endpoint(req: GeneratePayloadsRequest):
    text, schema_format = _resolve_schema(req.schema_text, req.schema_slug, req.schema_format)
    compiled = _compile_or_422(text, schema_format)
    payloads = generate_for_schema(
        compiled,
        count=req.count,
        seed=req.seed,
        mode=req.mode,
        max_depth=req.max_depth,
    )
    return {
        "seed": req.seed,
        "mode": req.mode,
        "count": len(payloads),
        "payloads": [p.to_dict() for p in payloads],
    }


@app.post("/api/automaton")
def automaton_endpoint(req: AutomatonRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    compiled = _compile_or_422(text, mode)
    report = compiled.report
    out = {
        "summary": compile_summary(compiled),
        "graph": report.get("graph"),
        "dot": report.get("dot"),
        "metrics": report.get("metrics"),
        "compiled_dfas": report.get("compiled_dfas"),
    }
    if req.include_lowered_tables and getattr(compiled, "kind", "json") == "xsd":
        ld = compiled.ldpda
        out["lowered"] = {
            "num_states": ld.num_states,
            "initial_state": ld.initial_state,
            "accept_state": ld.accept_state,
            "transitions": len(ld.transitions),
            "predicates": len(ld.predicates),
            "strings": len(ld.strings),
            "simple_type_specs": len(ld.specs),
            "dfas": len(ld.dfas),
            "static_table_bytes": compiled.table_bytes,
        }
    elif req.include_lowered_tables:
        ld = compiled.ldpda
        out["lowered"] = {
            "num_states": ld.num_states,
            "initial_state": ld.initial_state,
            "accept_state": ld.accept_state,
            "state_labels": ld.state_labels,
            "transitions": len(ld.transitions),
            "predicates": len(ld.predicates),
            "strings": len(ld.string_pool),
            "scalars": len(ld.scalar_pool),
            "floats": len(ld.float_pool),
            "dfas": len(ld.dfas),
            "static_table_bytes": compiled.table_bytes,
        }
    return out


@app.post("/api/compare")
def compare_endpoint(req: CompareRequest):
    text, mode = _resolve_schema(req.schema_text, req.schema_slug, req.mode)
    try:
        return compare_backends(
            schema_text=text,
            mode=mode,
            payload_text=req.payload_text,
            chunk_size=req.chunk_size,
            max_stack=req.max_stack,
        )
    except SchemaCompilationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- Fase 7: banco de pruebas ---


@app.get("/api/tests/cases")
def tests_cases(
    schema_slug: Optional[str] = None,
    category: Optional[str] = None,
    format: Optional[str] = None,
    backend: Optional[str] = None,
    limit: int = 500,
):
    return {
        "cases": list_cases(
            schema_slug=schema_slug,
            category=category,
            format=format,
            backend=backend,
            limit=limit,
        )
    }


@app.post("/api/tests/cases")
def upsert_test_case(doc: TestCaseIn):
    from api.repositories.case_repo import upsert_case

    return upsert_case(doc)


@app.get("/api/tests/cases/{schema_slug}/{slug}")
def get_test_case(schema_slug: str, slug: str):
    case = get_case(schema_slug, slug)
    if not case:
        raise HTTPException(status_code=404, detail="Caso no encontrado")
    return case


@app.delete("/api/tests/cases/{schema_slug}/{slug}")
def remove_test_case(schema_slug: str, slug: str):
    if not delete_case(schema_slug, slug):
        raise HTTPException(status_code=404, detail="Caso no encontrado")
    return {"deleted": True, "schema_slug": schema_slug, "slug": slug}


@app.post("/api/tests/run")
def tests_run(req: RunTestsRequest):
    try:
        return run_many(
            schema_slug=req.schema_slug,
            case_slug=req.case_slug,
            category=req.category,
            format=req.format,
            backend=req.backend,
            limit=req.limit,
            chunk_size=req.chunk_size,
            max_stack=req.max_stack,
            max_bytes=req.max_bytes,
            max_micros=req.max_micros,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/tests/pump")
def tests_pump(req: PumpRequest):
    try:
        return run_pump(
            schema_slug=req.schema_slug,
            k=req.k,
            backend=req.backend,
            chunk_size=req.chunk_size,
            max_stack=req.max_stack,
            max_micros=req.max_micros,
            persist_case=req.persist_case,
        )
    except (ValueError, LookupError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/tests/runs")
def tests_runs(
    schema_slug: Optional[str] = None,
    case_slug: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    backend: Optional[str] = None,
    limit: int = 100,
):
    return {
        "runs": list_runs(
            schema_slug=schema_slug,
            case_slug=case_slug,
            category=category,
            status=status,
            backend=backend,
            limit=limit,
        )
    }


@app.get("/api/tests/summary")
def tests_summary(schema_slug: Optional[str] = None):
    return get_summary(schema_slug=schema_slug)


# --- WebSocket: progreso real de suites y validación ---


@app.websocket("/ws/tests")
async def tests_websocket(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            payload = await ws.receive_json()
            action = payload.get("action", "run")
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            def progress(event: dict[str, Any], _loop=loop, _queue=queue) -> None:
                _loop.call_soon_threadsafe(_queue.put_nowait, event)

            def work() -> dict[str, Any]:
                try:
                    if action == "pump":
                        return run_pump(
                            schema_slug=payload.get("schema_slug", "bombeo-u-v-k-x-y-k-z"),
                            k=int(payload.get("k", 16)),
                            backend=payload.get("backend", "c"),
                            chunk_size=int(payload.get("chunk_size", 8192)),
                            max_stack=int(payload.get("max_stack", 512)),
                            max_micros=int(payload.get("max_micros", 60_000_000)),
                            progress=progress,
                        )
                    return run_many(
                        schema_slug=payload.get("schema_slug"),
                        case_slug=payload.get("case_slug"),
                        category=payload.get("category"),
                        format=payload.get("format"),
                        backend=payload.get("backend"),
                        limit=int(payload.get("limit", 500)),
                        chunk_size=int(payload.get("chunk_size", 8192)),
                        max_stack=int(payload.get("max_stack", 512)),
                        max_bytes=int(payload.get("max_bytes", 64 * 1024 * 1024)),
                        max_micros=int(payload.get("max_micros", 30_000_000)),
                        progress=progress,
                    )
                except Exception as exc:  # se informa al cliente, no se oculta
                    return {"error": str(exc), "action": action}

            task = asyncio.create_task(asyncio.to_thread(work))
            while True:
                if task.done() and queue.empty():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.2)
                except asyncio.TimeoutError:
                    continue
                await ws.send_json(jsonable_encoder(event))
            result = await task
            await ws.send_json(jsonable_encoder({"event": "result", "data": result}))
    except WebSocketDisconnect:
        return


@app.websocket("/ws/validate")
async def validate_websocket(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            payload = await ws.receive_json()
            try:
                text, mode = _resolve_schema(
                    payload.get("schema_text"), payload.get("schema_slug"), payload.get("mode", "json")
                )
                compiled = _compile_or_422(text, mode)
            except HTTPException as exc:
                await ws.send_json({"event": "error", "detail": exc.detail})
                continue
            backend = payload.get("backend", "c")
            payload_text = payload.get("payload_text", "")
            chunk_size = int(payload.get("chunk_size", 4096))
            max_stack = int(payload.get("max_stack", 512))
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            def emit(event: dict[str, Any], _loop=loop, _queue=queue) -> None:
                _loop.call_soon_threadsafe(_queue.put_nowait, event)

            def work() -> dict[str, Any]:
                try:
                    if backend == "python":
                        emit({"event": "compile_start", "backend": "python-stream"})
                        result = validate_stream(
                            compiled, payload_text, chunk_size=chunk_size, max_stack=max_stack
                        )
                        emit({"event": "compiled", "backend": "python-stream"})
                        return result.to_dict()
                    emit({"event": "compile_start", "backend": backend})
                    if backend == "rust":
                        handle = compiled.rust_handle()
                        emit(
                            {
                                "event": "compiled",
                                "backend": "rust",
                                "source_path": str(handle.source_path),
                                "shared_object": str(handle.so_path),
                                "compiler": handle.compiler,
                            }
                        )
                        return handle.validate_bytes(
                            payload_text,
                            max_stack=max_stack,
                            max_bytes=int(payload.get("max_bytes", 64 * 1024 * 1024)),
                            max_micros=int(payload.get("max_micros", 30_000_000)),
                        ).to_dict()
                    handle = compiled.c_handle()
                    emit(
                        {
                            "event": "compiled",
                            "backend": "c",
                            "source_path": str(handle.source_path),
                            "shared_object": str(handle.so_path),
                            "compiler": handle.compiler,
                        }
                    )

                    def on_progress(done: int, total: int) -> None:
                        emit(
                            {
                                "event": "progress",
                                "backend": "c",
                                "bytes_done": done,
                                "bytes_total": total,
                                "percent": (done / total * 100.0) if total else 100.0,
                            }
                        )

                    return handle.validate_bytes(
                        payload_text,
                        chunk_size=chunk_size,
                        max_stack=max_stack,
                        on_progress=on_progress,
                    ).to_dict()
                except Exception as exc:
                    return {"error": str(exc), "backend": backend}

            task = asyncio.create_task(asyncio.to_thread(work))
            while True:
                if task.done() and queue.empty():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.2)
                except asyncio.TimeoutError:
                    continue
                await ws.send_json(jsonable_encoder(event))
            result = await task
            await ws.send_json(jsonable_encoder({"event": "result", "data": result}))
    except WebSocketDisconnect:
        return
