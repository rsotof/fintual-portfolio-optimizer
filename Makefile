.PHONY: help install lint format typecheck test check run docker-build docker-run

help:            ## Lista los comandos disponibles
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install:         ## Instala dependencias de desarrollo y hooks de git
	pip install -r requirements-dev.txt
	pre-commit install --hook-type pre-commit --hook-type commit-msg

lint:            ## Revisa estilo y errores comunes
	ruff check app tests
	ruff format --check app tests

format:          ## Formatea el código
	ruff check --fix app tests
	ruff format app tests

typecheck:       ## Chequeo de tipos
	mypy app

test:            ## Tests con cobertura (mínimo 85%)
	pytest --cov --cov-report=term-missing

check: lint typecheck test  ## Todo lo que corre la CI

run:             ## Levanta la API en modo desarrollo
	uvicorn app.main:app --reload

docker-build:    ## Construye la imagen
	docker build -t portfolio-optimizer .

docker-run:      ## Corre la imagen en el puerto 8000
	docker run --rm -p 8000:8000 portfolio-optimizer
