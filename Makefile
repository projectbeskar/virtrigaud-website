# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0

include tools/tool-versions.env

VERSION := $(shell cat VIRTRIGAUD_VERSION)
SOURCE ?= virtrigaud
PORT ?= 8000
VENV := .venv
GOBIN := $(shell go env GOPATH 2>/dev/null || echo $$HOME/go)/bin
export PATH := $(CURDIR)/$(VENV)/bin:$(GOBIN):$(PATH)

.PHONY: help serve build check preview generate release source tools clean

help: ## Show this list
	@grep -hE '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 12

$(VENV)/ok: requirements.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --quiet --requirement requirements.txt
	touch $@

serve: $(VENV)/ok ## Serve the site on http://127.0.0.1:8000 and reload on change
	mkdocs serve --dev-addr 127.0.0.1:$(PORT)

build: $(VENV)/ok ## Build the site into site/, and stop on any warning
	mkdocs build --strict
	python tools/check_site.py site

check: build source ## Build, then check every manifest against the release's CRDs
	python tools/check_examples.py $(SOURCE)

preview: $(VENV)/ok ## Build preview/, which opens from disk or any static host
	VR_DIRECTORY_URLS=false mkdocs build --strict --site-dir preview

generate: source tools ## Regenerate the two reference pages from the release
	tools/generate.sh $(SOURCE)

release: ## Move the site to another release: make release TAG=v1.2.3
	tools/set-release.sh "$(TAG)"
	$(MAKE) generate check

source: ## Check out VirtRigaud at the tag in VIRTRIGAUD_VERSION
	@test "$$(git -C $(SOURCE) describe --tags --exact-match --match 'v*' 2>/dev/null)" = "$(VERSION)" || { \
	  rm -rf $(SOURCE); \
	  git clone --quiet --depth 1 --branch $(VERSION) https://github.com/VirtRigaud/virtrigaud.git $(SOURCE); }

tools: ## Install the pinned reference generators (needs Go)
	@command -v go >/dev/null || { echo "Install Go first."; exit 1; }
	go install github.com/elastic/crd-ref-docs@$(CRD_REF_DOCS_VERSION)
	go install github.com/bufbuild/buf/cmd/buf@$(BUF_VERSION)
	go install github.com/pseudomuto/protoc-gen-doc/cmd/protoc-gen-doc@$(PROTOC_GEN_DOC_VERSION)

clean: ## Remove what the other targets made
	rm -rf site preview $(VENV) virtrigaud
