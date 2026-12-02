# syntax=docker/dockerfile:1
# SOPRA app — Streamlit. Build: make build   Run: make run   (see README, "Deploy with Docker")
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SOPRA_APP_CACHE=/app/cache

WORKDIR /app
COPY requirements.txt .
# Optional CA bundle for networks that intercept TLS (e.g. corporate proxy):
#   docker build --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt .
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install -r requirements.txt

COPY .streamlit .streamlit
COPY sopra sopra
COPY sopra_app sopra_app
COPY models models
COPY data data
COPY app.py .

RUN useradd --create-home --uid 1000 sopra && mkdir -p /app/cache && chown sopra /app/cache
USER sopra
VOLUME ["/app/cache"]
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
