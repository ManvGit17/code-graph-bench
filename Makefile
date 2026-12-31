# make track-a LANG=python|typescript|java|all: score the stored answers. No tool is run.
# `all` includes Java once its queries are drawn (Phase 3b).
PY ?= D:/cgb-data/venvs/fixture/Scripts/python.exe
LANGS = $(if $(filter all,$(LANG)),python typescript $(if $(wildcard track_a/queries/java.jsonl),java),$(LANG))
RUN = PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 $(PY)

.PHONY: track-a test
track-a:
	set -e; for language in $(LANGS); do $(RUN) track_a/table.py $$language; done
	$(if $(filter python,$(LANGS)),$(RUN) track_a/classify.py)
	set -e; for language in $(LANGS); do $(RUN) track_a/invariance.py $$language; done
	$(if $(filter typescript,$(LANGS)),$(RUN) track_a/calibrate_hono.py)
	$(if $(filter typescript,$(LANGS)),$(RUN) track_a/classify_lines.py typescript)
	$(if $(filter java,$(LANGS)),$(RUN) track_a/classify_lines.py java)
	$(if $(filter java,$(LANGS)),$(RUN) track_a/calibrate_petclinic.py)
	$(if $(filter all,$(LANG)),$(RUN) track_a/serena_notes.py)
	$(if $(filter all,$(LANG)),$(RUN) track_a/summary.py)

test:
	PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 $(PY) -m pytest truth/python truth/typescript truth/java track_a track_b adapters -q -p no:cacheprovider
