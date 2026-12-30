# `make check` is the gate: run it before every push.
PYTHON ?= python3
VENV := .venv
BIN := $(VENV)/bin

.PHONY: check lint test demo run publish-site

check: lint test demo ## Lint, tests, then the whole pipeline on a generated corpus
	@echo "make check: all passed"

$(BIN)/claims-pipeline: pyproject.toml
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --editable . "pytest>=8" "ruff>=0.12"
	@touch $@

lint: $(BIN)/claims-pipeline
	$(BIN)/ruff check .

test: $(BIN)/claims-pipeline
	$(BIN)/pytest

demo: $(BIN)/claims-pipeline
	$(BIN)/claims-pipeline demo

run: $(BIN)/claims-pipeline ## Full CMS corpus: downloads 360 MB on the first run
	$(BIN)/claims-pipeline run

# The site is served from the gh-pages branch, whose content is the committed
# reports/ folder. This adds one commit there; the working tree is not touched.
# The push runs only if the commit was made: pushing an empty name would delete the branch.
publish-site:
	git fetch origin gh-pages
	commit=$$(git commit-tree HEAD:reports -p FETCH_HEAD -m "Publish reports from $$(git rev-parse --short HEAD)") \
		&& test -n "$$commit" \
		&& git push origin "$$commit:refs/heads/gh-pages"
