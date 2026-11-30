PY ?= python
VENV ?= .venv

.PHONY: help install test lint run doctor init demo figures clean

help:
	@echo "make install   create .venv and install Steward (with voice extras)"
	@echo "make test      run the test suite"
	@echo "make lint      ruff check"
	@echo "make figures   regenerate the README diagrams from the code"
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
	$(VENV)/bin/python -m ruff check src tests tools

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

clean:
	rm -rf .pytest_cache .ruff_cache build dist src/*.egg-info
