# VeriMed-AI — *Challenge the Diagnosis. Verify the Treatment.*

An experimental, clinician-supervised clinical decision-support **research prototype** with two safety engines:

1. **Diagnostic Falsification Engine** – three specialist "skeptic" agents (Cardiology, Toxicology/Metabolic, Infectious Disease) receive the same validated case and are launched simultaneously to challenge the working diagnosis. Findings stream live to the browser (SSE) and are consolidated by a *deterministic* synthesis step.
2. **Neuro-Symbolic Treatment Verification Engine** – a planner proposes a structured medication *candidate*; an independent Python rule engine turns sourced, versioned rules into **Microsoft Z3** constraints; SAT / UNSAT / UNKNOWN are handled fail-closed, with a bounded correction loop (max 2) and mandatory clinician review.

> **AI proposes and challenges. Deterministic systems verify configured constraints. Clinicians retain decision-making authority.**
> Not a medical device. Synthetic data only. SAT never means "clinically safe".

---

## 1. What you need

| Component | Version | Notes |
|---|---|---|
| Python | 3.10 – 3.12 | 3.11/3.12 recommended |
| MongoDB Community | 6+ | optional for a first run (see below) |
| Ollama | recent | local inference only |
| MedGemma 1.5 4B (Q4_K_M) | – | ~3 GB; fits a 6 GB RTX 4050 |
| Internet (first load only) | – | the UI loads Tailwind + Chart.js from CDNs |

> **MongoDB fallback is explicit, never silent.** If MongoDB is unreachable the app starts with *in-memory* storage and shows a yellow "degraded" badge on the dashboard (data is lost on restart). Set `ALLOW_MEMORY_FALLBACK=false` to forbid this.

## 2. Setup (Windows PowerShell; Linux/macOS notes in comments)

```powershell
cd verimed-ai
python -m venv .venv
.venv\Scripts\Activate.ps1            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt       # if crewai fails to install: pip install -r requirements-core.txt
copy .env.example .env                # Linux/macOS: cp .env.example .env
```

### Start MongoDB
Install MongoDB Community Edition and make sure the service is running on `localhost:27017`
(Windows: it installs as a service; or run `mongod`).

### Get the local model
Ollama must be running (`ollama serve`, or the tray app). Then get MedGemma 1.5 4B Q4_K_M. Ways to do it:

```powershell
# A) If the model is in the Ollama library or a Hugging Face GGUF repo you have access to:
ollama pull hf.co/<repo-owner>/<medgemma-1.5-4b-it-GGUF>:Q4_K_M
# B) If you downloaded the .gguf manually: edit Modelfile.example, then
ollama create medgemma1.5:4b -f Modelfile.example
ollama list                           # note the exact name
```
Then set `MODEL_NAME=` in `.env` to **exactly** the name `ollama list` shows.
(I could not verify a specific repository name from the build environment; MedGemma weights are gated on Hugging Face and need you to accept Google's terms.)

### Pre-flight check
```powershell
python scripts/check_env.py
```
It tells you precisely what is missing (packages, Z3, MongoDB, Ollama, model, rule files).

## 3. Run

```powershell
run.bat                               # Linux/macOS: ./run.sh
# or: python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** (API docs: http://127.0.0.1:8000/docs).

## 4. Five-minute demo script

1. Dashboard → check the four status cards (model, MongoDB, agent engine, rule set).
2. Click **▶ Run synthetic demo case** (58-year-old, epigastric discomfort, "acute gastritis", HR 112, BP 92/60, diaphoresis, metformin, creatinine 2.1, eGFR 32, ECG & serial troponin *not available*).
3. **Live deliberation**: a red escalation banner appears immediately (configured screening rules, *before* any model output). Three agent panels fill in independently. With the default single inference slot the model serves agents one at a time, so some panels show "Initializing" while queued — that is real, not simulated.
4. **Diagnostic report**: verdict (expected: *unresolved* — gastritis is **not** declared false), urgency basis, alternatives, missing investigations (kept visibly missing), experimental information-gain ranking, then **record clinician review** (this unlocks treatment).
5. **Treatment planning**: enter an intent (e.g. *"Review ongoing metformin therapy for this patient"*) → **Generate AI candidate**, or click **Load clinician-entered test candidate (metformin 1000 mg BID)** to see a deterministic **UNSAT** (2000 mg/day with eGFR 32 violates `MET-RENAL-002`).
6. **Formal verification**: step sequence, correction history (failed attempts stay visible), rule table with sources/versions, unsat core. Try a revised 500 mg BID candidate for **SAT** (note the warning that SAT ≠ safe), or clear the dose for **UNKNOWN**.
7. **Audit & case history**: reopen any record, view rule versions, click **Verify hash chain**.

## 5. Architecture

```
Browser (HTML + Tailwind + vanilla JS modules, SSE)
   │  REST + Server-Sent Events
FastAPI (backend/main.py, api/routes.py, api/streaming.py)
   │
Context validation (clinical/context_validator.py)  ── states: available | missing | stale | conflicting | invalid
   │
Workflow (workflows/clinical_flow.py; optional CrewAI Flow wrapper)
   ├─ Configured urgency rules → immediate escalation event (plain Python)
   ├─ 3 specialist agents, asyncio.gather (agents/specialists.py; CrewAI Crews via agents/crew.py, or direct Ollama)
   ├─ Deterministic synthesis + grounding check (clinical/synthesis.py) → verdict, urgency, disagreements
   ├─ Information-gain ranking (clinical/information_gain.py)  [experimental, assumed placeholder likelihoods]
   ├─ ── CLINICIAN REVIEW CHECKPOINT (Python gate) ──
   ├─ Therapeutic Planner (agents/therapeutic_planner.py) → candidate only
   ├─ Normalization (verification/medication_parser.py)
   ├─ Rule engine (verification/rule_engine.py + clinical_rules/*.json)
   ├─ Z3 verifier (verification/z3_verifier.py)  SAT / UNSAT (+unsat core) / UNKNOWN
   └─ Bounded correction loop (max 2) → clinician review
MongoDB: patients, clinical_cases, diagnostic_reports, medication_proposals, clinical_rules, verification_records, audit_logs
```

**Fail-closed semantics** (`z3_verifier.py`): any violated *hard* rule → UNSAT. Otherwise missing data, un-evaluable rules, no encoded rules for the drug, incomplete candidate, solver `unknown`, or any solver exception → UNKNOWN. SAT requires every applicable rule evaluated and no hard violation; *soft* rule failures (interactions, class allergy, duplicates, hepatic caution) are listed as warnings needing clinician review rather than turned into prohibitions.

**Safety gates in ordinary Python**: treatment planning and verification return HTTP 409 until a clinician records review of the diagnostic report; LLM output is never used to decide permissions, urgency escalation, or verification status.

## 6. Clinical rule set — READ THIS

`clinical_rules/*.json` holds a deliberately tiny rule set (metformin, acetaminophen, ibuprofen, warfarin/aspirin/ibuprofen interactions, allergy and duplicate checks). Every rule carries source, jurisdiction, population, version, effective date, and last-review date, and **every rule is stamped `UNVERIFIED_DRAFT`**: they were encoded from the cited sources' *general* content and **must be checked against the current source text and a clinical pharmacist before any use beyond a demo.** Source publication dates are `null` because they were not verified. The rule engine does not cover all medication risks. Add rules by following the JSON format; the loader validates them at start-up.

The information-gain model (`clinical_rules/investigation_model.json`) uses **illustrative placeholder likelihoods and a uniform prior**; the UI says so. Do not present its ranking as a validated test-ordering algorithm.

## 7. Tests

```powershell
python -m pytest -q
```
`tests/mock_ollama.py` is a **test fixture** (fake Ollama server) so the pipeline can be exercised without a GPU; the app itself never uses it. Coverage: normalization & units, ambiguity handling, SAT/UNSAT/UNKNOWN, unsat cores, fail-closed behaviour, solver-failure handling, rule-file validity, simultaneous agent start, agent-failure isolation, review gate, bounded correction, audit hash-chain tamper detection, API error handling. No clinical accuracy is claimed — the tests check software behaviour, not clinical validity.

## 8. Configuration highlights (`.env`)

`OLLAMA_MAX_CONCURRENT=1` (one request at a time; raise cautiously), `MAX_TOKENS=512` (raise to 768 if JSON truncates), `AGENT_TIMEOUT_S`, `AGENT_ENGINE=auto|crewai|direct`, `CORRECTION_MAX_ATTEMPTS=2`, `Z3_TIMEOUT_MS`, stale-data thresholds, information-gain weights, optional `API_KEY`. The server binds to `127.0.0.1` by default; CrewAI telemetry is disabled in code.

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| Dashboard "Model: Not ready" | `ollama serve`; `ollama list`; set `MODEL_NAME` to the exact listed name |
| Agent shows *Failed – cannot reach Ollama* | Same as above; nothing is faked when inference is unavailable |
| Agent *Failed – malformed output* | Raise `MAX_TOKENS` to 768; keep `TEMPERATURE` ≤ 0.2; retry |
| Agent *Timed out* | Raise `AGENT_TIMEOUT_S`; close GPU-hungry apps; keep `OLLAMA_MAX_CONCURRENT=1` |
| Yellow "degraded" MongoDB badge | Start MongoDB / fix `MONGODB_URI`; restart the app |
| `pip install crewai` fails | Use `requirements-core.txt`; the app falls back to the direct Ollama client and says so |
| UI unstyled | The page needs internet once for the Tailwind/Chart.js CDNs |
| Everything is UNKNOWN | Expected when data is missing: set allergy / medication status, eGFR, hepatic status, new-start flag |
| 401 errors | `API_KEY` is set; the UI prompts for it once |

## 10. Known limitations (honest status)

* **Build-environment testing:** the code was written in a sandbox without network access, so FastAPI, Pydantic, Z3, MongoDB, Ollama and CrewAI were **not installed there**. What was executed: Python syntax checks of every module; JavaScript syntax checks of every UI module; the parser, validator, rule engine, synthesis, urgency and information-gain code; the Ollama client against the mock server; and the verification test-suite against a *stand-in* for Z3 (plumbing only, not the real solver). **Run `python scripts/check_env.py` and `python -m pytest -q` on your machine first**; if a test fails, that is a real bug to fix, not noise.
* The CrewAI integration (`agents/crew.py`, optional Flow wrapper) is written against the public CrewAI API but is untested; with `AGENT_ENGINE=direct` the same prompts/schemas run through Ollama directly.
* Models are small (4B): expect uneven agent output; schema validation, a retry, and explicit "failed" states handle bad output but cannot improve its quality.
* Single-user, local prototype: no authentication beyond an optional API key.

## 11. Project layout:

```
frontend/            index.html, assets/js/{api,app,case,deliberation,report,treatment,verification,audit}.js, assets/css/app.css
backend/             main.py config.py database.py schemas.py
  agents/            crew.py specialists.py therapeutic_planner.py
  workflows/         clinical_flow.py events.py
  clinical/          context_validator.py synthesis.py information_gain.py
  verification/      medication_parser.py rule_engine.py z3_verifier.py
  services/          llm_service.py audit_service.py
  api/               routes.py streaming.py
clinical_rules/      renal_rules.json dose_rules.json interaction_rules.json allergy_rules.json investigation_model.json
data/demo_case.json  tests/  scripts/check_env.py  run.bat run.sh  .env.example  requirements*.txt
```
