# syntax=docker/dockerfile:1
# SOPRA app (Streamlit). Follows the Agroscope GitLab template (general/app-name):
# built by .gitlab-ci.yml (main -> :latest, develop -> :devel), listens on 3838.
# Local build: make build   Local run: make run   (see README, "Deploy with Docker")
ARG PYTHON_VERSION=3.12

# b-data images (not Docker Hub, to avoid its pull rate limit)
FROM glcr.b-data.ch/python/ver:${PYTHON_VERSION}

ARG IMAGE_LICENSE="CC-BY-NC-SA-4.0"
ARG IMAGE_SOURCE="https://gitlab.agsad.admin.ch/f80821784/sopra-app"
ARG IMAGE_VENDOR="Agroscope"
ARG IMAGE_AUTHORS="Matthieu Wilhelm <matthieu.wilhelm@agroscope.admin.ch>, Olivier Benz <olivier.benz@b-data.ch>"

LABEL org.opencontainers.image.licenses="$IMAGE_LICENSE" \
      org.opencontainers.image.source="$IMAGE_SOURCE" \
      org.opencontainers.image.vendor="$IMAGE_VENDOR" \
      org.opencontainers.image.authors="$IMAGE_AUTHORS"

ARG DEBIAN_FRONTEND=noninteractive

ARG FTP_PROXY
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG NO_PROXY
ARG CORS_ALLOWED_ORIGINS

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

# requests uses certifi by default; point it at the system bundle so the certificates
# installed above are honoured at runtime (it still holds the public CAs).
ENV CORS_ALLOWED_ORIGINS=${CORS_ALLOWED_ORIGINS} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SOPRA_APP_CACHE=/app/cache

WORKDIR /app
COPY requirements.txt .

RUN export PIP_BREAK_SYSTEM_PACKAGES=1 \
  && pip install -r requirements.txt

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

# Proxies are bypassed explicitly: a proxy set in the environment (HTTP_PROXY without
# NO_PROXY=localhost) must not intercept this local request.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import sys, urllib.request as u; sys.exit(u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:3838/_stcore/health', timeout=4).read() != b'ok')" || exit 1

# localhost, 127.0.0.1 and 0.0.0.0 are always allowed by Streamlit.
CMD ["streamlit", "run", "app.py", \
     "--server.address=0.0.0.0", "--server.port=3838", "--server.headless=true", \
     "--server.corsAllowedOrigins=$CORS_ALLOWED_ORIGINS"]
