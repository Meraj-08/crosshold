FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.168.0 uvicorn==0.56.0
COPY backend/__init__.py backend/app.py backend/store.py backend/engine.py backend/demo.py backend/demo.json backend/
COPY engine/__init__.py engine/
COPY engine/generation/__init__.py engine/generation/context.py engine/generation/
ENV CROSSHOLD_DEMO=1 PYTHONDONTWRITEBYTECODE=1
USER 65534
CMD ["sh", "-c", "test \"$CROSSHOLD_DEMO\" = 1 && exec uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
