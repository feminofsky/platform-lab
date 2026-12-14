.DEFAULT_GOAL := help
.PHONY: help validate plan up status down

help:
	@echo "make validate | plan | up | status | down"

validate plan up status down:
	@bash scripts/cluster.sh $@
