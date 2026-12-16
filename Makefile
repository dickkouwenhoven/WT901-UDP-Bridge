.PHONY: install test lint typecheck check format docker-build clean

## Install editable, with dev dependencies
install:
	pip install -e ".[dev]"

## Run tests
test:
	pytest -q

## Run tests with coverage report
coverage:
	pytest --cov=wt901_udp_bridge --cov-report=term-missing

## Ruff check
lint:
	ruff check .

## Ruff auto-fix + format
format:
	ruff check --fix .
	ruff format .

## Mypy (strict) — source and tests
typecheck:
	mypy wt901_udp_bridge tests

## Everything CI runs, in one go
check: lint typecheck test

## Build the Docker image
docker-build:
	docker build -t wt901-udp-bridge .

## Remove caches and build artifacts
clean:
	find . -type d \( -name '__pycache__' -o -name '*.egg-info' \
		-o -name '.pytest_cache' -o -name '.ruff_cache' -o -name '.mypy_cache' \) \
		-exec rm -rf {} +
