# Backend del compilador DPDA (FastAPI).
#
# El servidor compila el código C y Rust que genera para cada esquema, así que la imagen necesita
# gcc y rustc además de Python. Se instala rustc con rustup (perfil mínimo) para tener una versión reciente.
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    RUSTUP_HOME=/opt/rustup \
    CARGO_HOME=/opt/cargo \
    PATH=/opt/cargo/bin:$PATH \
    CC=gcc \
    DPDA_C_CACHE_DIR=/var/cache/dpda/c \
    DPDA_RUST_CACHE_DIR=/var/cache/dpda/rust

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev curl ca-certificates \
    && curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Usuario sin privilegios; los compiladores escriben solo en la caché.
RUN useradd --create-home --uid 10001 dpda \
    && mkdir -p /var/cache/dpda/c /var/cache/dpda/rust \
    && chown -R dpda:dpda /var/cache/dpda /app
USER dpda

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# WEB_CONCURRENCY = número de procesos. Cada proceso compila y guarda sus propias bibliotecas nativas.
CMD ["sh", "-c", "uvicorn api.server:app --host 0.0.0.0 --port 8000 --proxy-headers --workers ${WEB_CONCURRENCY:-2}"]
