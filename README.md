# Cloud Infrastructure Coursework Assessment Validity

Computational harness, evaluation scripts, archived LLM prompts/replies, adjudication records, and structured outputs for studying layered automated assessment of cloud infrastructure coursework (policy-as-code, emulated probing, parameter binding, normalised similarity, and sampled oral defence).

## Structure

- `assess/`: Python modules for assignment specification (`spec.py`), deterministic corpus generation (`cohort.py`, `generator.py`, `build_corpus.py`, `single_defect.py`), static course policy pack (`static.py`), Moto-based deployment and probing (`live.py`, `run_live.py`), LLM evaluation harness (`llmsub.py`, `llm_eval.py`, `adjudication_log.py`), binding and similarity (`similarity.py`, `similarity_robustness.py`), scoring conventions and sensitivity (`outcome_oracle.py`, `gate_sensitivity.py`, `challenge_set.py`, `worldmodel_sensitivity.py`), decision scenario modelling (`decision.py`, `decision_uncertainty.py`, `decision_paired.py`, `decision_extra.py`), statistical intervals and protocol sizing (`intervals.py`, `protocol_sizing.py`), verification (`reproduce.py`, `diff_results.py`), and manuscript output generators (`make_tables.py`, `make_figures.py`).
- `results/`: Structured JSON/CSV outputs, adjudication logs, archived raw LLM prompts/replies (`results/llm/`, `results/ablation/`), and summary tables used to reproduce all figures and tables.
- `requirements.txt`: Python package dependencies.

## Installation

Python 3.11 is recommended:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

To re-run Checkov scans, install `checkov==3.4.3` in a separate virtual environment because it pins an older `boto3` release.

## Reproduction

Run all commands from the repository root. Steps 1–3 execute directly against the archived structured outputs in `results/`; full from-scratch recomputation (Steps 4–5 and `assess/reproduce.py`) first requires regenerating the synthetic CloudFormation corpus and re-running the Moto emulated probing pass (`results/live3/` and Checkov scans are omitted from the lightweight repository to stay compact):

1. **Verify summary metrics (2,142 values against archived `results/summary.json`):**
   ```bash
   python assess/diff_results.py
   ```
2. **Regenerate Figures 1–4 (`figs/` by default, override with `FIG_OUT`):**
   ```bash
   python assess/make_figures.py
   ```
3. **Regenerate LaTeX data tables (`ms/` by default, override with `TAB_OUT`):**
   ```bash
   python assess/make_tables.py
   ```
4. **Regenerate the synthetic corpus deterministically (seed `20261104`):**
   ```bash
   python assess/build_corpus.py
   python assess/single_defect.py generate
   ```
5. **Re-run Moto emulated probing on generated templates (required before full `assess/reproduce.py` recomputation):**
   ```bash
   python assess/run_live.py corpus/json results/live3 <i> 12   # i = 0..11
   ```

LLM stress-test and ablation outputs are reproducible from the archived raw replies in `results/llm/` and `results/ablation/`; live API calls sample at default temperature and are not re-executed by the offline scripts.

## Scope

No human participant or student data are included. All deployments and behavioural probes execute against the Moto emulator and deterministic world model described in the accompanying manuscript.

## License

MIT License (see `LICENSE`).
