.DEFAULT_GOAL := help
.PHONY: help validate plan up status smoke image-test argocd argocd-ui self-heal policy-test team-test net-policy hubble-ui sre-test grafana-ui runtime-install runtime-test runtime-watch vendor-scan vendor-promote vendor-test down hooks

help:
	@echo "Separate management cluster: make management-up | management-ui | management-status | management-test | management-down"
	@echo "make validate | plan | up | status | smoke | image-test | argocd | argocd-ui | self-heal | policy-test | team-test | net-policy | hubble-ui | sre-test | grafana-ui | runtime-install | runtime-test | runtime-watch | vendor-scan | vendor-promote | vendor-test | down | hooks"

up:
	@bash scripts/cluster.sh apply

down:
	@bash scripts/argocd.sh destroy
	@bash scripts/cluster.sh destroy

plan status smoke image-test:
	@bash scripts/cluster.sh $@

hooks:
	@current=$$(git config --get core.hooksPath || true); \
	if [ -n "$$current" ] && [ "$$current" != .githooks ] || [ -x "$$(git rev-parse --git-dir)/hooks/pre-commit" ]; then \
		echo "Existing hooks detected. Chain .githooks/pre-commit from your hook."; exit 1; \
	fi
	git config --local core.hooksPath .githooks

validate:
	@bash scripts/cluster.sh validate
	@bash scripts/argocd.sh validate

argocd:
	@bash scripts/argocd.sh install

argocd-ui:
	@bash scripts/argocd.sh ui

self-heal:
	@bash scripts/self-heal.sh

policy-test:
	@python3 -u scripts/policy-test.py "$$(sed -n 's/^  validationActions: \[\([A-Za-z]*\)\]$$/\1/p' policies/kyverno/no-privileged.yaml)"

net-policy:
	@bash scripts/cilium.sh prove

hubble-ui:
	@bash scripts/cilium.sh ui

team-test:
	@python3 -u scripts/team-test.py

sre-test:
	@bash scripts/observability.sh test

grafana-ui:
	@bash scripts/observability.sh ui

runtime-install:
	@bash scripts/runtime-install.sh

runtime-test:
	@python3 -u scripts/runtime.py test

runtime-watch:
	@python3 -u scripts/runtime.py watch

vendor-scan:
	@python3 -u scripts/intake.py scan

vendor-promote:
	@bash scripts/cluster.sh vendor-promote

vendor-test:
	@python3 -u scripts/vendor-test.py

.PHONY: management-up management-down management-ui management-test
management-up management-down management-ui:
	@bash scripts/management.sh $(patsubst management-%,%,$@)

management-test:
	@bash tests/openriti/live.sh

.PHONY: management-status
management-status:
	@python3 scripts/management_status.py --publish
