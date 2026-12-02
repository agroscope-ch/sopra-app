# Docker helpers. Override e.g.: make push IMAGE=ghcr.io/agroscope-ch/sopra-app TAG=0.1.0
IMAGE ?= sopra-app
TAG   ?= latest
PORT  ?= 8501

.PHONY: build run push test sync prefetch

build:            ## build the image
	docker build -t $(IMAGE):$(TAG) .

run:              ## run on http://localhost:$(PORT); downloads persist in the volume sopra-app-cache
	docker run --rm -p $(PORT):8501 -v sopra-app-cache:/app/cache $(IMAGE):$(TAG)

push:             ## push to a registry (log in first)
	docker push $(IMAGE):$(TAG)

test:             ## run the tests locally
	python -m pytest -q tests

sync:             ## refresh the vendored SOPRA core from ../SOPRA (or SOPRA_REPO=...)
	python scripts/sync_core.py

prefetch:         ## rebuild the shipped data (SOPRA stations, 2020..current year)
	python scripts/prefetch.py
