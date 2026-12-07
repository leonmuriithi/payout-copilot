.PHONY: install test up down logs

install:
	pip install -r requirements-dev.txt

test:
	python -m unittest discover -s tests -t . -v

up:
	docker compose up -d --build

down:
	docker compose down -v

logs:
	docker compose logs -f api
