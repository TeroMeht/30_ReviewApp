# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Packages first, at ../../<name> relative to the backend folder
COPY --from=data_sources . /codebase/prod/data_sources
COPY --from=indicators   . /codebase/prod/indicators

WORKDIR /codebase/prod/30_ReviewApp/backend

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ .

ENV PATH="/codebase/prod/30_ReviewApp/backend/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]