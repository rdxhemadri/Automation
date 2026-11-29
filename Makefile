PY ?= python
VENV ?= .venv

.PHONY: help install test lint run doctor init demo clean

help:
	@echo "make install   create .venv and install Steward (with voice extras)"
	@echo "make test      run the test suite"
	@echo "make lint      ruff check"
	@echo "make init      guided setup (model, hub, Hermes profiles)"
	@echo "make demo      90-second demo, no hardware needed"
	@echo "make run       start the identity daemon"
	@echo "make doctor    verify this install"

install:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/python -m pip install -U pip
	$(VENV)/bin/python -m pip install -e ".[dev,voice]"

test:
	$(VENV)/bin/python -m pytest -q

lint:
	$(VENV)/bin/python -m ruff check src tests

init:
	$(VENV)/bin/steward init

demo:
	$(VENV)/bin/steward demo

run:
	$(VENV)/bin/steward run

doctor:
	$(VENV)/bin/steward doctor --voice

clean:
	rm -rf .pytest_cache .ruff_cache build dist src/*.egg-info
