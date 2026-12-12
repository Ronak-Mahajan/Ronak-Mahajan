PY     ?= python3
BUDGET ?= 300
SEED   ?= 0
OUT    ?= results
# further null worlds on which both searches are re-run (permutation calibration); 0 switches it off
NULLS  ?= 20
RUN     = $(PY) experiments/run_experiment.py --budget $(BUDGET) --seed $(SEED) --null-draws $(NULLS) --out $(OUT)

.PHONY: help test real synthetic experiment smoke replot

help:
	@echo "make test        - run the test suite"
	@echo "make real        - three search arms + null control on the real S&P 500 panel"
	@echo "make synthetic   - same on the synthetic panel with one planted signal"
	@echo "make experiment  - real, then synthetic (time scales with BUDGET x (6 + 2 x NULLS) searches; see README)"
	@echo "make smoke       - short end-to-end run on a small synthetic panel (3 null draws)"
	@echo "make replot      - redraw the figures of the last run without recomputing"
	@echo "variables: BUDGET=$(BUDGET) trials per arm, SEED=$(SEED), NULLS=$(NULLS) null draws, OUT=$(OUT), PY=$(PY)"

test:
	$(PY) -m pytest tests

real:
	$(RUN) --source real

synthetic:
	$(RUN) --source synthetic

# one after the other; each run uses 4 worker processes for its six independent loops
experiment: real synthetic

smoke:
	$(PY) experiments/run_experiment.py --source synthetic --budget 40 --seed $(SEED) --n-assets 80 --n-days 800 \
		--n-boot 200 --null-draws 3 --tag smoke --out $(OUT)/smoke

replot:
	$(PY) experiments/run_experiment.py --replot $(OUT)/real_seed$(SEED)_results.json --out $(OUT)
	$(PY) experiments/run_experiment.py --replot $(OUT)/synthetic_seed$(SEED)_results.json --out $(OUT)
