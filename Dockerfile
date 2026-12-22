# The deployed unit (ADR 0007). It holds src/ and config/ only.
# Build:  docker build --build-arg VERSION=0.1.0 -t aml-agent:0.1.0 .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim
ARG VERSION=dev
LABEL org.opencontainers.image.title="aml-agent" org.opencontainers.image.version="${VERSION}"
ENV PATH="/opt/venv/bin:${PATH}" PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --uid 1000 --create-home aml && mkdir -p /app/runs && chown aml:aml /app/runs
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY src ./src
COPY config ./config
USER aml
# The journal, traces and submissions.json live here and outlive the container.
VOLUME /app/runs
ENTRYPOINT ["python", "-m", "aml_agent"]
CMD ["run"]
