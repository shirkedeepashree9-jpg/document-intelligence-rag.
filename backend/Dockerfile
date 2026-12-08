FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false

WORKDIR /app/backend
COPY backend/requirements.lock.txt /app/backend/requirements.lock.txt
RUN python -m pip install --no-cache-dir --no-deps --index-url https://download.pytorch.org/whl/cpu 'torch==2.8.0+cpu' \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.lock.txt \
    && python -m pip check \
    && groupadd --gid 10001 nova \
    && useradd --uid 10001 --gid 10001 --home-dir /home/nova --create-home nova \
    && install -d -o nova -g nova /app/data/local /models /reports
COPY backend/nova_docintel /app/backend/nova_docintel
COPY data/synthetic /app/data/synthetic

USER 10001:10001
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=20s --timeout=12s --start-period=25s --retries=4 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=10).close()"]
CMD ["python", "-m", "uvicorn", "nova_docintel.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log", "--no-proxy-headers", "--timeout-graceful-shutdown", "90"]
