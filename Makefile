.PHONY: ci
ci:
	uv run ruff format --check .
	uv run mypy .

.PHONY: fix
fix:
	uv run ruff format .
