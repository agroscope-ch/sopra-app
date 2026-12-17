# Docker helpers. Override e.g.: make push IMAGE=ghcr.io/agroscope-ch/sopra-app TAG=0.1.0
IMAGE ?= sopra-app
TAG   ?= latest
PORT  ?= 3838
# NO_PROXY used by run/prefetch. data.geo.admin.ch must go through the proxy, but a
# site-wide NO_PROXY=.admin.ch would send it direct (unreachable on the Agroscope network).
# Harmless where no proxy is set.
NO_PROXY_RUN ?= localhost,127.0.0.1
PROXY_ENV    := NO_PROXY=$(NO_PROXY_RUN) no_proxy=$(NO_PROXY_RUN)

.PHONY: build run push test sync prefetch

build:            ## build the image
	docker build -t $(IMAGE):$(TAG) .

run:              ## run on http://localhost:$(PORT); downloads persist in the volume sopra-app-cache
	docker run --rm -p $(PORT):3838 -e NO_PROXY=$(NO_PROXY_RUN) -e no_proxy=$(NO_PROXY_RUN) -v sopra-app-cache:/app/cache $(IMAGE):$(TAG)

push:             ## push to a registry (log in first)
	docker push $(IMAGE):$(TAG)

test:             ## run the tests locally
	python -m pytest -q tests

sync:             ## refresh the vendored SOPRA core from ../SOPRA (or SOPRA_REPO=...)
	python scripts/sync_core.py

prefetch:         ## rebuild the shipped data (SOPRA stations, 2020..current year)
	$(PROXY_ENV) python scripts/prefetch.py
