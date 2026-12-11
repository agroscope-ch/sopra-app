# syntax=docker/dockerfile:1
# SOPRA app (Streamlit). Follows the Agroscope GitLab template (general/app-name):
# built by .gitlab-ci.yml (main -> :latest, develop -> :devel), listens on 3838.
# Local build: make build   Local run: make run   (see README, "Deploy with Docker")
ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim

ARG IMAGE_LICENSE="CC-BY-NC-SA-4.0"
ARG IMAGE_SOURCE="https://gitlab.agsad.admin.ch/f80821784/sopra-app"
ARG IMAGE_VENDOR="Agroscope"
ARG IMAGE_AUTHORS="Agroscope"

LABEL org.opencontainers.image.licenses="$IMAGE_LICENSE" \
      org.opencontainers.image.source="$IMAGE_SOURCE" \
      org.opencontainers.image.vendor="$IMAGE_VENDOR" \
      org.opencontainers.image.authors="$IMAGE_AUTHORS"

ARG DEBIAN_FRONTEND=noninteractive

ARG FTP_PROXY
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG NO_PROXY

ARG DEPS="git openssh-client"

# Agroscope CA certificates (CI only: the secret is passed when
# CI_ENVIRONMENT_LOCATION_AGROSCOPE is set). Same block as the template.
RUN --mount=type=secret,id=CACERTS_SSH_PRIVATE_KEY \
  if [ -f "/run/secrets/CACERTS_SSH_PRIVATE_KEY" ]; then \
    apt-get update; \
    apt-get install -y --no-install-recommends $DEPS; \
    # Install CA certificates
    mkdir -p ~/.ssh; \
    chmod 700 ~/.ssh; \
    echo "$(cat /run/secrets/CACERTS_SSH_PRIVATE_KEY)" > ~/.ssh/id_rsa; \
    chmod 600 ~/.ssh/id_rsa; \
    echo "StrictHostKeyChecking no" > ~/.ssh/config; \
    cd /tmp || exit; \
    git clone git@gitlab.agsad.admin.ch:global/ca-certificates.git; \
    cp ca-certificates/*/*.crt /usr/local/share/ca-certificates; \
    update-ca-certificates --fresh > /dev/null; \
    # Clean up
    rm -rf /tmp/*; \
    rm -rf ~/.ssh; \
    apt-get remove --purge -y $DEPS; \
    apt-get autoremove -y; \
    rm -rf /var/lib/apt/lists/*; \
  fi

# pip and requests use certifi by default; point them at the system bundle so the
# certificates installed above are honoured (it still holds the public CAs).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SOPRA_APP_CACHE=/app/cache

WORKDIR /app
COPY requirements.txt .
# Optional CA bundle for local builds behind a TLS-intercepting proxy (make build):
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
EXPOSE 3838
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:3838/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.port=3838", "--server.address=0.0.0.0"]
