# Imagem única da API e da interface do EvidencIA Saúde (issue #21).
# A base vetorial e o modelo de embeddings são gerados no build, a partir dos
# PDFs oficiais versionados em data/raw: a imagem sobe pronta, sem download.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app
WORKDIR /app
# /mlflow guarda o banco e os artefatos do serviço mlflow do compose (#20).
RUN mkdir /mlflow && chown app:app /app /mlflow
USER app

# Dependências antes do código: mudar o código não reinstala as bibliotecas.
COPY --chown=app:app pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

COPY --chown=app:app . .

# Gera data/vectorstore e baixa o modelo para data/modelos (passo demorado).
RUN python -m src.rag.ingestao --verificar-aprovacao

EXPOSE 8000 8501

# O Challenge 1 respeitava o $PORT da plataforma; aqui também.
CMD ["sh", "-c", "uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
