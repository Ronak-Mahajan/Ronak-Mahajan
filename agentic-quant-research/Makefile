PY     ?= python3
BUDGET ?= 300
SEED   ?= 0
OUT    ?= results
RUN     = $(PY) experiments/run_experiment.py --budget $(BUDGET) --seed $(SEED) --out $(OUT)

.PHONY: help test real synthetic experiment smoke replot

help:
	@echo "make test        - run the test suite"
	@echo "make real        - three search arms + null control on the real S&P 500 panel"
	@echo "make synthetic   - same on the synthetic panel with one planted signal"
	@echo "make experiment  - real and synthetic side by side (about 6 minutes on 4 cores at BUDGET=300)"
	@echo "make smoke       - 10-second end-to-end run on a small synthetic panel"
	@echo "make replot      - redraw the figures of the last run without recomputing"
	@echo "variables: BUDGET=$(BUDGET) trials per arm, SEED=$(SEED), OUT=$(OUT), PY=$(PY)"

test:
	$(PY) -m pytest tests -q

real:
	$(RUN) --source real

synthetic:
	$(RUN) --source synthetic

# Each run has six independent loops.  Two runs with two workers each keep four
# cores busy the whole time; one run with four workers leaves two idle for half of it.
experiment:
	@mkdir -p $(OUT)
	$(RUN) --source real --jobs 2 > $(OUT)/real_seed$(SEED).log 2>&1 & \
	$(RUN) --source synthetic --jobs 2 > $(OUT)/synthetic_seed$(SEED).log 2>&1 & \
	wait
	@cat $(OUT)/real_seed$(SEED)_summary.txt
	@echo
	@cat $(OUT)/synthetic_seed$(SEED)_summary.txt

smoke:
	$(RUN) --source synthetic --budget 40 --n-assets 80 --n-days 800 --n-boot 200 --tag smoke --out $(OUT)/smoke

replot:
	$(PY) experiments/run_experiment.py --replot $(OUT)/real_seed$(SEED)_results.json --out $(OUT)
	$(PY) experiments/run_experiment.py --replot $(OUT)/synthetic_seed$(SEED)_results.json --out $(OUT)
