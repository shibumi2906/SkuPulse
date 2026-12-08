FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY alembic.ini .
COPY migrations migrations
COPY app app
RUN useradd --system --uid 10001 --no-create-home skupulse \
    && install -d -o skupulse -g skupulse -m 0700 /state \
    && install -o skupulse -g skupulse -m 0600 /dev/null /state/.initialized
USER 10001

FROM base AS test
USER root
COPY requirements-check.txt .
RUN pip install --no-cache-dir -r requirements-check.txt
USER 10001
COPY pyproject.toml .
COPY tests tests
CMD ["python", "-m", "pytest", "-q", "tests/integration"]

FROM base AS runtime
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--no-access-log"]
