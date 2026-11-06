FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY backend/requirements-runtime.txt backend/constraints.txt ./backend/
# Use the audited core source directly; thesis evaluation/UI packages are not runtime dependencies.
RUN python -m pip install --no-cache-dir -c backend/constraints.txt -r backend/requirements-runtime.txt && python -m pip check
RUN groupadd --gid 10001 arm && useradd --uid 10001 --gid arm --create-home arm
COPY --chown=arm:arm config/ ./config/
COPY --chown=arm:arm backend/ ./backend/
RUN mkdir -p /app/backend/.local-postgres && chown -R arm:arm /app/backend/.local-postgres
WORKDIR /app/backend
USER 10001:10001
ENTRYPOINT ["python", "-m", "scripts.container_entrypoint"]
CMD ["python", "-m", "uvicorn", "arm_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
