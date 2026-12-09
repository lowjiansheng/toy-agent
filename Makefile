.PHONY: install lint format typecheck test eval run-web run-server docker-build tf-validate tf-plan

PYTHON ?= python3

install:
	uv sync --extra dev --extra analytics

lint:
	uv run ruff check blog_writer_agent tests
	uv run ruff format --check blog_writer_agent tests

format:
	uv run ruff format blog_writer_agent tests
	uv run ruff check --fix blog_writer_agent tests

typecheck:
	uv run mypy blog_writer_agent

test:
	uv run pytest --cov=blog_writer_agent --cov-report=term-missing

eval:
	uv run adk eval blog_writer_agent tests/eval/evalsets/blog_writer.evalset.json \
		--config_file_path=tests/eval/eval_config.json \
		--print_detailed_results

run-web:
	uv run adk web . --port 8080

run-server:
	uv run uvicorn blog_writer_agent.server:app --host 0.0.0.0 --port 8080 --reload

docker-build:
	docker build -t automated-blog-writer-agent:local .

tf-validate:
	terraform -chdir=deployment/terraform fmt -check -recursive
	terraform -chdir=deployment/terraform init -backend=false
	terraform -chdir=deployment/terraform validate

tf-plan:
	terraform -chdir=deployment/terraform plan
