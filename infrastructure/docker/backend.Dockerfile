# KnowSphere AI - backend API + Celery worker image
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf-cache

WORKDIR /app

# CPU-only PyTorch first (avoids pulling multi-GB CUDA wheels), then the rest.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# Bake the embedding model into the image so containers start offline.
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')"

COPY backend /app/backend
COPY database /app/database
COPY scripts /app/scripts
COPY sample_documents /app/sample_documents
COPY infrastructure/docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/backend-entrypoint \
    && chmod +x /usr/local/bin/backend-entrypoint \
    && useradd --create-home --uid 10001 knowsphere \
    && mkdir -p /app/storage \
    && chown -R knowsphere /app/storage /opt/hf-cache

USER knowsphere
WORKDIR /app/backend
EXPOSE 8000
ENTRYPOINT ["backend-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
