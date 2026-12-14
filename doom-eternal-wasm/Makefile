PYTHON ?= python3
NODE ?= node
WASM_CC ?= $(or $(wildcard .work/clang),clang)
PORT ?= 0
CHROME ?= google-chrome-stable
export PYTHONDONTWRITEBYTECODE := 1
.PHONY: status prepare verify check serve chrome-test platform

status:
	$(PYTHON) preflight.py

prepare:
	$(PYTHON) preflight.py --prepare

verify:
	$(PYTHON) preflight.py --require-install

.work/stream.wasm: probe/stream.c Makefile
	mkdir -p .work
	"$(WASM_CC)" --target=wasm64-unknown-unknown -O2 -std=c11 -Wall -Wextra -Werror \
	  -matomics -mbulk-memory -nostdlib -ffreestanding \
	  -Wl,--no-entry,--shared-memory,--export-memory,--initial-memory=1048576,--max-memory=1048576 \
	  -o $@ $<

check: .work/stream.wasm
	$(NODE) --test tests/ranges.mjs tests/worker.mjs
	$(PYTHON) -m unittest discover -v -s tests
	$(PYTHON) -m probe.server --test "$(NODE)"

chrome-test: .work/stream.wasm
	$(PYTHON) -m probe.server --chrome "$(CHROME)" $(if $(filter 1,$(VULKAN)),--vulkan) $(if $(filter 1,$(INSTALLED)),--installed) $(if $(CLIP),--record "$(CLIP)")

serve: .work/stream.wasm
	$(PYTHON) -m probe.server --port $(PORT)

platform:
	$(PYTHON) ../doom-2016-wasm/probe/serve.py --port $(PORT)
