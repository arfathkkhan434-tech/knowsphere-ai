# KnowSphere AI - Streamlit frontend image
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY frontend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt
COPY frontend /app/frontend
COPY .streamlit /app/.streamlit
RUN useradd --create-home --uid 10001 knowsphere
USER knowsphere
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')"
CMD ["streamlit", "run", "frontend/app.py", "--server.port=8501", "--server.address=0.0.0.0"]
