# Entrega Fases 5-7 — Generación C/Rust, Validación Nativa/Streaming y Banco de Pruebas

## 1. Generación C desde el DPDA real
- `compiler/f5_emitter/c_emitter.py` vuelca tablas reales (`TRANSITIONS`, `PREDICATES`, `STATE_TRANS_OFFSET`, DFAs, etc.).
- `compiler/f5_emitter/c_runtime.c` implementa lexer, DPDA, pila, predicados, hash y scopes sin asignación dinámica.
- `compiler/f5_emitter/c_abi_runner.py` compila una vez por autómata con GCC/Clang, cache por hash, `ctypes`, errores reales y timeouts.

## 2. Generación Rust secundaria
- `compiler/f5_emitter/rust_emitter.py` + `rust_runtime.rs` + `rust_abi_runner.py`.
- Tablas estáticas, pila acotada (`DPDA_MAX_STACK`), validación de slice completo, FFI `dpda_validate`, `rustc -O`.
- WASM no compilado en MVP; el crate es `cdylib` y puede reutilizarse para WASM documentado.

## 3. Generador de payloads reproducible
- `compiler/f6_runtime/payload_generator.py`: objetos, arrays, strings, números, booleanos, null, enum, const, required, properties, additionalProperties, type, combinadores y `$ref/$defs`.
- Semilla reproducible (`random.Random(seed)`), notas `pattern_unsupported`, validación con `jsonschema`.

## 4. Streaming real
- `compiler/f6_runtime/streaming_validator.py`: lexer incremental + DPDA incremental, pila, posición absoluta, claves duplicadas, UTF-8 y límites sin acumular el documento completo.

## 5. Errores estructurados
- Aceptado/rechazado, código, mensaje, JSON Pointer, byte de error, línea/columna, token y motivo.
- Cubre JSON malformado, escapes incompletos, profundidad, tamaño, tiempo y overflow de pila.

## 6. Métricas reales vs estimadas
- `elapsed_ns`, bytes, throughput, tokens, transiciones, pila y estados medidos.
- Memoria pico del backend C se marca `not_available` (sin asignación dinámica); baseline DOM mide pico con `tracemalloc`.
- `measurement_kind` documenta qué es medido y qué no.

## 7. Baseline DOM honesto
- `compiler/f6_runtime/baseline.py`: `json.loads` + `jsonschema.Draft202012Validator`, mismo payload exacto.
- `compare_native_vs_dom` no equipara subconjuntos distintos y documenta alcance.

## 8. Persistencia NoSQL
- MongoDB Atlas: colecciones `schemas`, `test_payloads`, `test_cases`, `test_runs`.
- `api/repositories/case_repo.py` y `test_suite_repo.py`.

## 9. Categorías A-F y ejecutor
- `api/services/test_runner.py`: `run_case`, `run_many`, `run_pump`, filtros, clasificación `passed/failed/unsupported/resource-limit/error`, semillas y persistencia.

## 10. API REST
- `/api/compile`, `/api/validate`, `/api/validate/stream`, `/api/generate-code`, `/api/generate-payloads`, `/api/automaton`, `/api/health`, CRUD/ejecución de tests, resultados y resumen.

## 11. WebSocket
- `/ws/tests` y `/ws/validate` con eventos reales de progreso y resultado.

## 12. Web
- Vue 3 + Vite con pestañas: Esquema, Léxico, Sintáctico, Semántico, Validador, Visualización del autómata, Comparación de rendimiento y Banco de pruebas.

## 13. Seguridad MVP local
- Temporales aislados en cache con permisos 0700, límites de tiempo/tamaño/tokens, sin concatenar comandos con input, sin rutas arbitrarias.
- No es sandbox de producción.

## 14. Caso integrador recursivo
- Payload obligatorio aceptado por Python, C, Rust y streaming.
- Variantes inválidas (enum, required, additionalProperties, profundidad) rechazadas con el mismo código de salida.

## 15. Pruebas automatizadas
- `tests/test_c99_emitter.py`, `tests/test_rust_backend.py`, `tests/test_streaming_lexer.py`, `tests/test_f6_runtime.py`.
- `pytest`: 16 passed, 20 subtests.

## 16. Build frontend
- `npm run build` correcto (Vite).

## 17. Limitaciones reales
- `if/then/else`, `not` completo, `format`, `contains`, `propertyNames` y memoria nativa fuera del subconjunto DPDA.
- XSD: soportado en C, Rust, Python (streaming), comparación, generación de código y de payloads y banco de pruebas, con el alcance de las fases 1 a 4. El backend nativo valida el documento completo (no por bloques). Ver `docs/fase5_7_xsd.md`.
- Rust no expone streaming incremental; valida slice completo.
- `multipleOf` usa aritmética `f64` con tolerancia.
- WASM opcional y no compilado en este MVP.
- El backend C no asigna memoria dinámica; no se reporta RSS pico.
PY