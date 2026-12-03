PY ?= python
VENV ?= .venv

.PHONY: help install test lint run doctor init demo figures lab-up lab-token lab-test lab-vm stress soak mic voice desktop-check docker-build docker-init docker-up docker-check pilot replay shadow apply redteam cost privacy ui assist onboard clean

help:
	@echo "make install   create .venv and install Steward (with voice extras)"
	@echo "make test      run the test suite"
	@echo "make onboard   walk the documented first run, as a stranger"
	@echo "make lint      ruff check"
	@echo "make figures   regenerate the README diagrams from the code"
	@echo "make lab-up    start real Home Assistant + Ollama in Docker (free, local)"
	@echo "make lab-test  real-stack integration suite against them (needs Xvfb)"
	@echo "make stress    load-test a running daemon"
	@echo "make lab-vm    run the whole lab on this (VM) machine, end to end"
	@echo "make soak      soak a running daemon (RSS, fds, WAL, p95) for an hour"
	@echo "make mic       record through a virtual microphone and verify the audio"
	@echo "make voice     separate three synthesised voices with the real model"
	@echo "make desktop-check  prove this OS's browser/session/app paths"
	@echo "make init      guided setup (model, hub, Hermes profiles)"
	@echo "make docker-build  build the container image locally"
	@echo "make docker-init   first-run setup inside the container (writes var/)"
	@echo "make docker-up     start the daemon in Docker (all platforms)"
	@echo "make docker-check  doctor + healthz + 401 against the running container"
	@echo "make demo      90-second demo, no hardware needed"
	@echo "make run       start the identity daemon"
	@echo "make doctor    verify this install"
	@echo "make pilot     the five numbers to quote a client"
	@echo "make replay    re-decide the last week with different thresholds"
	@echo "make shadow    run observe-only and report what it would do"
	@echo "make apply     reconcile profiles with steward.yaml"
	@echo "make redteam   run the adversarial corpus"
	@echo "make cost      model spend, latency and the monthly cap"
	@echo "make privacy   export / delete / retention policy"
	@echo "make ui        serve the daemon and open the local UI"
	@echo "make assist    Home Assistant Assist bridge on 8791"

install:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/python -m pip install -U pip
	$(VENV)/bin/python -m pip install -e ".[dev,voice]"

test:
	$(VENV)/bin/python -m pytest -q

lint:
	$(VENV)/bin/python -m ruff check src tests tools scripts

figures:
	$(VENV)/bin/python tools/make_figures.py

init:
	$(VENV)/bin/steward init

demo:
	$(VENV)/bin/steward demo

run:
	$(VENV)/bin/steward run

doctor:
	$(VENV)/bin/steward doctor --voice

lab-up:
	docker compose -f deploy/lab/docker-compose.yml --profile llm up -d --wait homeassistant ollama
	docker compose -f deploy/lab/docker-compose.yml --profile llm run --rm ollama-pull

lab-token:
	$(VENV)/bin/python scripts/ha_bootstrap.py

lab-test:
	STEWARD_INTEGRATION=1 $(VENV)/bin/python -m pytest tests/integration -q -ra

stress:
	$(VENV)/bin/python scripts/stress.py --concurrency 24 --requests 2400 --max-p95 400

# For a throwaway VM or a cloud box, not a developer laptop: installs packages.
lab-vm:
	bash scripts/lab_vm.sh

soak:
	$(VENV)/bin/python scripts/soak.py --minutes 60

mic:
	$(VENV)/bin/python scripts/mic_check.py

voice:
	$(VENV)/bin/python scripts/voice_liveness.py

desktop-check:
	$(VENV)/bin/python scripts/desktop_check.py

docker-build:
	docker build -t ghcr.io/rdxhemadri/steward:latest .

docker-init:
	mkdir -p var
	docker compose run --rm -it steward steward init

docker-up:
	docker compose up -d --wait

pilot:
	$(VENV)/bin/steward pilot --days 7 --out pilot.md

replay:
	$(VENV)/bin/steward replay --days 7

shadow:
	$(VENV)/bin/steward shadow --minutes 60 --out shadow.md

apply:
	$(VENV)/bin/steward apply --plan

redteam:
	$(VENV)/bin/steward redteam

cost:
	$(VENV)/bin/steward cost

privacy:
	$(VENV)/bin/steward privacy policy --out retention.md

ui:
	$(VENV)/bin/steward ui

assist:
	$(VENV)/bin/steward assist

onboard:
	PATH="$(PWD)/$(VENV)/bin:$$PATH" $(VENV)/bin/python tools/onboard_check.py

docker-check:
	docker compose exec steward steward doctor || true
	curl -fsS http://127.0.0.1:8790/healthz
	@code=$$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/v1/identity); \
	  echo "unauthenticated /v1/identity -> $$code"; test "$$code" = 401

clean:
	rm -rf .pytest_cache .ruff_cache build dist src/*.egg-info
