PY     ?= python3
BUDGET ?= 300
SEED   ?= 0
OUT    ?= results

.PHONY: help test real synthetic experiment smoke replot

help:
	@echo "make test        - run the test suite"
	@echo "make real        - three search arms + null control on the real S&P 500 panel"
	@echo "make synthetic   - same on the synthetic panel with one planted signal"
	@echo "make experiment  - real, then synthetic (about 6 minutes on 4 cores at BUDGET=300)"
	@echo "make smoke       - 20-second end-to-end run on a small synthetic panel"
	@echo "variables: BUDGET=$(BUDGET) trials per arm, SEED=$(SEED), OUT=$(OUT), PY=$(PY)"

test:
	$(PY) -m pytest tests -q

real:
	$(PY) experiments/run_experiment.py --source real --budget $(BUDGET) --seed $(SEED) --out $(OUT)

synthetic:
	$(PY) experiments/run_experiment.py --source synthetic --budget $(BUDGET) --seed $(SEED) --out $(OUT)

experiment: real synthetic

smoke:
	$(PY) experiments/run_experiment.py --source synthetic --budget 40 --n-assets 80 --n-days 800 \
		--n-boot 200 --tag smoke --out $(OUT)/smoke

# redraw the figures of an existing run without recomputing anything
replot:
	$(PY) experiments/run_experiment.py --replot $(OUT)/real_seed$(SEED)_results.json --out $(OUT)
	$(PY) experiments/run_experiment.py --replot $(OUT)/synthetic_seed$(SEED)_results.json --out $(OUT)
