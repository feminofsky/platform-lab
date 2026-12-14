.DEFAULT_GOAL := help
.PHONY: help validate plan up status down

help:
	@echo "make validate | plan | up | status | down"

up:
	@bash scripts/cluster.sh apply

down:
	@bash scripts/cluster.sh destroy

validate plan status:
	@bash scripts/cluster.sh $@
