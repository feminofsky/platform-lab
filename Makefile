.DEFAULT_GOAL := help
.PHONY: help validate plan up status smoke down hooks

help:
	@echo "make validate | plan | up | status | smoke | down | hooks"

up:
	@bash scripts/cluster.sh apply

down:
	@bash scripts/cluster.sh destroy

validate plan status smoke:
	@bash scripts/cluster.sh $@

hooks:
	@current=$$(git config --get core.hooksPath || true); \
	if [ -n "$$current" ] && [ "$$current" != .githooks ] || [ -x "$$(git rev-parse --git-dir)/hooks/pre-commit" ]; then \
		echo "Existing hooks detected. Chain .githooks/pre-commit from your hook."; exit 1; \
	fi
	git config --local core.hooksPath .githooks
