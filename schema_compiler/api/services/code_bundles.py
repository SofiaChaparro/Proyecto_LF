"""Empaquetado de código generado para descarga desde la interfaz.

Este módulo no compila nada: solo construye archivos de acompañamiento
(encabezado C, Cargo.toml, ejemplos y README) y el ZIP en memoria que el
endpoint de descarga entrega al navegador.
"""

from __future__ import annotations

import io
import zipfile


_C_HEADER = r"""/*
 * Cabecera pública del validador DPDA generado.
 *
 * El archivo schema_validator.c es autocontenido: incluye tablas, lexer y
 * runtime. Compílalo junto a tu aplicación e incluye esta cabecera en el
 * resto de tus unidades de traducción.
 */
#ifndef DPDA_SCHEMA_VALIDATOR_H
#define DPDA_SCHEMA_VALIDATOR_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DPDA_MSG_MAX 512
#define DPDA_PTR_MAX 256

/* Contexto opaco: su tamaño y layout viven en schema_validator.c. */
typedef struct dpda_ctx dpda_ctx_t;

typedef struct {
    int32_t accepted;
    int32_t code;
    int32_t stage;
    int32_t weight;
    uint64_t bytes_consumed;
    uint64_t token_count;
    uint64_t transition_count;
    uint64_t max_stack;
    uint64_t states_visited;
    uint64_t error_offset;
    uint32_t error_line;
    uint32_t error_col;
    char message[DPDA_MSG_MAX];
    char pointer[DPDA_PTR_MAX];
    char token[64];
} dpda_result_t;

uint32_t dpda_abi_version(void);

/* Crea/reinicia el contexto estático del autómata. No reserva heap. */
dpda_ctx_t *dpda_create(uint32_t max_stack,
                        uint64_t max_bytes,
                        uint64_t max_tokens,
                        uint64_t max_micros);

void dpda_destroy(dpda_ctx_t *ctx);

/* Alimenta un bloque arbitrario de bytes. Devuelve 0 mientras no haya error. */
int dpda_feed(dpda_ctx_t *ctx, const uint8_t *data, uint32_t len);

/* Cierra el flujo (emite EOF) y consolida el resultado. */
int dpda_finish(dpda_ctx_t *ctx);

/* Copia el resultado consolidado a *out. */
void dpda_get_result(const dpda_ctx_t *ctx, dpda_result_t *out);

/* Alias de conveniencia sobre dpda_create. El contexto es estático (BSS):
 * no se reserva memoria en el stack ni en el heap. */
static inline dpda_ctx_t *dpda_init(uint32_t max_stack,
                                    uint64_t max_bytes,
                                    uint64_t max_tokens,
                                    uint64_t max_micros) {
    return dpda_create(max_stack, max_bytes, max_tokens, max_micros);
}

/* Puntero JSON asociado al resultado (cadena vacía si no aplica). */
static inline const char *dpda_format_pointer(const dpda_result_t *result) {
    return result != NULL ? result->pointer : "";
}

#ifdef __cplusplus
}
#endif

#endif /* DPDA_SCHEMA_VALIDATOR_H */
"""


_C_EXAMPLE = r"""/*
 * Ejemplo completo de integración en C99.
 *
 * Compilación:
 *   gcc -std=c99 -O3 -D_POSIX_C_SOURCE=200809L schema_validator.c example.c -o validator -lm
 *
 * Ejecución:
 *   ./validator
 */
#include <stdio.h>
#include <string.h>

#include "schema_validator.h"

int main(void) {
    static const char payload[] =
        "{\"contract_id\":\"CTR-2026-001\",\"amount\":1250.5,"
        "\"currency\":\"USD\",\"active\":true}";

    dpda_ctx_t *ctx = dpda_init(512u,
                                64u * 1024u * 1024u,
                                10000000u,
                                30000000u);
    if (ctx == NULL) {
        fprintf(stderr, "No se pudo crear el contexto DPDA\n");
        return 1;
    }

    const size_t total = strlen(payload);
    size_t offset = 0;
    int rc = 0;

    /* Streaming real: bloques de 7 bytes para demostrar que el lexer
       conserva el token en curso entre llamadas. */
    while (offset < total) {
        size_t remaining = total - offset;
        uint32_t chunk = (uint32_t)(remaining > 7u ? 7u : remaining);
        rc = dpda_feed(ctx, (const uint8_t *)payload + offset, chunk);
        if (rc != 0) {
            break;
        }
        offset += chunk;
    }

    if (rc == 0) {
        rc = dpda_finish(ctx);
    }

    dpda_result_t result;
    dpda_get_result(ctx, &result);

    printf("accepted=%d\n", result.accepted);
    printf("tropical_weight=%d\n", result.weight);
    printf("error_code=%d\n", result.code);
    printf("error_byte_offset=%llu\n", (unsigned long long)result.error_offset);
    printf("json_pointer=%s\n", dpda_format_pointer(&result));
    printf("message=%s\n", result.message);

    dpda_destroy(ctx);
    return result.accepted ? 0 : 1;
}
"""


_C_README = r"""# Validador DPDA generado para C99

Archivos:

- `schema_validator.c`: tablas, lexer y runtime autocontenidos.
- `schema_validator.h`: cabecera pública (contexto opaco y resultado).
- `example.c`: ejemplo funcional con alimentación por chunks.

## Compilación

Biblioteca compartida:

```sh
gcc -std=c99 -O3 -D_POSIX_C_SOURCE=200809L -shared -fPIC schema_validator.c -o libvalidator.so -lm
```

Enlazado estático con tu aplicación:

```sh
gcc -std=c99 -O3 -D_POSIX_C_SOURCE=200809L schema_validator.c example.c -o validator -lm
```

## API

1. `dpda_init(max_stack, max_bytes, max_tokens, max_micros)` (alias de
   `dpda_create`) crea/reinicia el contexto estático. No usa `malloc`/`free`.
2. `dpda_feed(ctx, data, len)` alimenta bloques arbitrarios de bytes.
3. `dpda_finish(ctx)` cierra el flujo y consolida el resultado.
4. `dpda_get_result(ctx, &result)` copia `dpda_result_t`.
5. `dpda_format_pointer(&result)` devuelve el puntero JSON del error.

Campos relevantes del resultado:

- `accepted`: `1` si el payload es válido.
- `weight`: peso tropical acumulado (0 en aceptación).
- `code`: código de error numérico.
- `error_offset`: offset de byte del primer error.
- `pointer`: puntero JSON del error (`#`, `/campo/...`).
- `message`: descripción legible.

El contexto es estático y no es reentrante: usa una instancia por hilo o
serializa el acceso.
"""


_RUST_CARGO = r"""[package]
name = "dpda_validator"
version = "0.1.0"
edition = "2021"
description = "Validador DPDA generado a partir de un JSON Schema"

[lib]
name = "dpda_validator"
crate-type = ["cdylib", "rlib"]
path = "src/lib.rs"

[profile.release]
opt-level = 3
lto = true
"""


_RUST_EXAMPLE = r"""//! Ejemplo completo de integración con el validador Rust generado.
//!
//! Compilación directa:
//!   rustc --edition 2021 examples/validate.rs -o validate
//!
//! Con Cargo:
//!   cargo run --release --example validate
#[path = "../src/lib.rs"]
mod validator;

use std::ffi::CStr;

fn main() {
    let payload = br#"{"contract_id":"CTR-2026-001","amount":1250.5,"currency":"USD","active":true}"#;

    // El runtime actual valida un slice completo y escribe el resultado en
    // una estructura repr(C). Para streaming, acumula los chunks y llama a
    // dpda_validate una sola vez al cerrar el flujo.
    let mut out: validator::DpdaResult = unsafe { std::mem::zeroed() };
    let rc = unsafe {
        validator::dpda_validate(
            payload.as_ptr(),
            payload.len(),
            512,
            64 * 1024 * 1024,
            10_000_000,
            30_000_000,
            &mut out,
        )
    };

    let pointer = unsafe {
        CStr::from_ptr(out.pointer.as_ptr() as *const std::os::raw::c_char)
    }
    .to_string_lossy();

    println!("rc={rc}");
    println!("accepted={}", out.accepted);
    println!("tropical_weight={}", out.weight);
    println!("error_code={}", out.code);
    println!("error_byte_offset={}", out.error_offset);
    println!("json_pointer={pointer}");
}
"""


_RUST_README = r"""# Validador DPDA generado para Rust

Archivos:

- `src/lib.rs`: tablas y runtime autocontenidos.
- `Cargo.toml`: configuración `cdylib` + `rlib`.
- `examples/validate.rs`: ejemplo funcional sobre un slice.

## Compilación

Biblioteca compartida con Cargo:

```sh
cargo build --release
# target/release/libdpda_validator.so
```

Compilación directa con rustc:

```sh
rustc --edition 2021 --crate-type cdylib -O src/lib.rs -o libdpda_validator.so
```

Ejemplo:

```sh
cargo run --release --example validate
```

## API

La ABI exportada es:

```rust
pub unsafe extern "C" fn dpda_validate(
    data: *const u8,
    len: usize,
    max_stack: u32,
    max_bytes: u64,
    max_tokens: u64,
    max_micros: u64,
    out: *mut DpdaResult,
) -> i32;
```

`DpdaResult` es `#[repr(C)]` e incluye `accepted`, `code`, `stage`, `weight`,
`bytes_consumed`, `token_count`, `transition_count`, `max_stack`,
`states_visited`, `error_offset`, `error_line`, `error_col`, `message`,
`pointer` y `token`.

El runtime actual usa `std` (por `catch_unwind`) y valida un slice completo;
no es `#![no_std]` ni expone `feed`/`finish` incrementales. Si necesitas
streaming, acumula los chunks en tu capa de integración y llama a
`dpda_validate` al finalizar.
"""


def build_source_zip(target: str, source: str) -> tuple[bytes, str]:
    """Devuelve ``(contenido_zip, nombre_archivo)`` para el backend indicado."""
    buffer = io.BytesIO()
    if target == "c":
        files = {
            "schema_validator.c": source,
            "schema_validator.h": _C_HEADER,
            "example.c": _C_EXAMPLE,
            "README.md": _C_README,
        }
        filename = "schema_validator_c.zip"
    elif target == "rust":
        files = {
            "src/lib.rs": source,
            "Cargo.toml": _RUST_CARGO,
            "examples/validate.rs": _RUST_EXAMPLE,
            "README.md": _RUST_README,
        }
        filename = "dpda_validator_rust.zip"
    else:
        raise ValueError(f"Target no soportado: {target}")

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)

    return buffer.getvalue(), filename


def binary_filename(target: str, suffix: str) -> str:
    suffix = suffix or ".so"
    if target == "c":
        return f"libschema_validator{suffix}"
    return f"libdpda_validator{suffix}"


__all__ = ["build_source_zip", "binary_filename"]
