"""Application workflow: validation -> parallel deliberation -> synthesis -> CLINICIAN CHECKPOINT ->
treatment planning -> parsing -> rules -> Z3 -> bounded correction -> clinician review.

Safety gates are ordinary Python (never LLM-decided). Optional CrewAI Flow wrapper: USE_CREWAI_FLOW=true."""
import asyncio

from ..agents import crew, specialists, therapeutic_planner as planner
from ..clinical import information_gain
from ..clinical.synthesis import synthesize, urgency_rules
from ..config import settings
from ..database import db, new_id, now_iso
from ..services import audit_service as audit, llm_service
from ..verification.medication_parser import normalize_candidate
from ..verification.rule_engine import build_plan, rule_summary, all_rules
from ..verification.z3_verifier import explain_failures, verify_plan
from .events import bus
from ..schemas import ClinicianInterventionIn


class WorkflowError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


AI_LABEL = "AI-generated candidate — pending formal verification and clinician review."
_running = set()


def get_case(case_id):
    c = db.col("clinical_cases").find_one({"case_id": case_id})
    if not c:
        raise WorkflowError("Case not found", 404)
    return c


def latest_report(case_id):
    return db.col("diagnostic_reports").find_one({"case_id": case_id}, sort=[("created_at", -1)])


def require_review(case_id):
    rep = latest_report(case_id)
    if not rep:
        raise WorkflowError("Run the diagnostic analysis first.")
    if (rep.get("review") or {}).get("state") != "reviewed":
        raise WorkflowError("Clinician review of the diagnostic report is required before treatment planning (safety checkpoint).")
    return rep


class ClinicalWorkflow:
    def __init__(self):
        self._state = {}  # per-case run state (engine, rule urgency)

    # ------------------------------------------------------------------ diagnostics
    async def run_diagnostics(self, case_id):
        if case_id in _running:
            raise WorkflowError("An analysis is already running for this case.")
        case = get_case(case_id)
        _running.add(case_id)
        try:
            self._prepare(case)
            if settings.use_crewai_flow and crew.crewai_installed():
                flow = self._build_flow(case_id)
                await flow.kickoff_async()
            else:
                results = await self._deliberate(case_id)
                await self._finalize(case_id, results)
        except Exception as exc:  # noqa: BLE001
            db.col("clinical_cases").update_one({"case_id": case_id}, {"$set": {"analysis_status": "failed", "updated_at": now_iso()}})
            bus.emit(case_id, "diagnostic", "workflow", status="failed", message=f"Workflow error: {str(exc)[:200]}")
            audit.log_event("diagnostic_workflow_failed", case_id, payload={"error": str(exc)[:300]})
        finally:
            _running.discard(case_id)

    def _prepare(self, case):
        cid = case["case_id"]
        bus.reset(cid, "diagnostic")
        ctx = case["context"]
        engine, note = crew.resolve_engine()
        db.col("clinical_cases").update_one({"case_id": cid}, {"$set": {"analysis_status": "running", "updated_at": now_iso()}})
        bus.emit(cid, "diagnostic", "workflow", status="started", message="Validated context frozen; starting analysis.", engine=engine, engine_note=note,
                 model=settings.model_name, max_concurrent=settings.ollama_max_concurrent, max_tokens=settings.max_tokens)
        audit.log_event("diagnostic_analysis_started", cid, payload={"engine": engine, "engine_note": note})
        urg = urgency_rules(ctx)
        self._state[cid] = {"engine": engine, "urgency": urg}
        bus.emit(cid, "diagnostic", "urgency", level=urg["level"], label=urg["label"], triggered=urg["triggered"])
        if urg["level"] in ("high", "critical"):
            bus.emit(cid, "diagnostic", "escalation", level=urg["level"], label=urg["label"], triggered=urg["triggered"],
                     message="Urgent clinician assessment is warranted based on the recorded observations. Do not wait for AI analysis to complete.")
            audit.log_event("emergency_escalation_surfaced", cid, rule_ids=[t["rule_id"] for t in urg["triggered"]], payload={"level": urg["level"]})

    async def _deliberate(self, case_id):
        case = get_case(case_id)
        ctx, val = case["context"], case["validation"]
        engine = self._state.get(case_id, {}).get("engine") or crew.resolve_engine()[0]
        for s in specialists.SPECIALISTS:
            bus.emit(case_id, "diagnostic", "agent_status", agent=s["key"], name=s["name"], status="waiting", stage="Waiting", message="Queued")
        # All three coroutines start in the same event-loop tick (true simultaneous activation).
        results = await asyncio.gather(*[specialists.run_specialist(s, ctx, val, case_id, bus, engine) for s in specialists.SPECIALISTS])
        for r in results:
            audit.log_event("agent_" + r["status"], case_id, agent=r["name"], payload={"error": r["error"], "engine": r["engine"]})
        return list(results)

    async def _finalize(self, case_id, results):
        case = get_case(case_id)
        ctx, val = case["context"], case["validation"]
        rule_urg = self._state.get(case_id, {}).get("urgency") or urgency_rules(ctx)
        synthesis = synthesize(ctx, val, results, rule_urg)
        alts = [a["text"] for a in synthesis["alternatives"]]
        ranking = information_gain.rank_investigations(ctx.get("working_diagnosis"), alts, ctx, [i["text"] for i in synthesis["suggested_investigations"]])
        report = {"report_id": new_id("rep"), "case_id": case_id, "created_at": now_iso(), "agent_results": results, "synthesis": synthesis,
                  "investigation_ranking": ranking, "model": {"name": settings.model_name}, "engine": results[0]["engine"] if results else None,
                  "review": {"state": "pending"}}
        db.col("diagnostic_reports").insert_one(report)
        db.col("clinical_cases").update_one({"case_id": case_id}, {"$set": {"analysis_status": "complete", "latest_report_id": report["report_id"], "updated_at": now_iso()}})
        audit.log_event("diagnostic_report_created", case_id, refs={"report_id": report["report_id"]}, clinician_review_state="pending",
                        payload={"verdict": synthesis["verdict"], "urgency": synthesis["overall_urgency"], "agents_failed": [f["agent"] for f in synthesis["agents_failed"]]})
        bus.emit(case_id, "diagnostic", "synthesis", report_id=report["report_id"], verdict=synthesis["verdict"], urgency=synthesis["overall_urgency"], label=synthesis["overall_urgency_label"])
        bus.emit(case_id, "diagnostic", "workflow", status="completed", message="Diagnostic report ready. Clinician review required.", report_id=report["report_id"])
        return report

    def _build_flow(self, case_id):
        from crewai.flow.flow import Flow, listen, start
        wf = self

        class VeriMedDiagnosticFlow(Flow):
            @start()
            async def deliberate(self):
                return await wf._deliberate(case_id)

            @listen(deliberate)
            async def synthesize_and_checkpoint(self, results):
                return await wf._finalize(case_id, results)

        return VeriMedDiagnosticFlow()

    # ------------------------------------------------------------------ clinician review checkpoint
    def review(self, case_id, reviewer, acknowledged, note):
        rep = latest_report(case_id)
        if not rep:
            raise WorkflowError("No diagnostic report to review.", 404)
        if not acknowledged:
            raise WorkflowError("Reviewer must acknowledge that the findings are AI-generated and unverified.", 422)
        review = {"state": "reviewed", "reviewer": reviewer, "note": note, "reviewed_at": now_iso()}
        db.col("diagnostic_reports").update_one({"report_id": rep["report_id"]}, {"$set": {"review": review}})
        audit.log_event("clinician_review_diagnostic", case_id, refs={"report_id": rep["report_id"]}, clinician_review_state="reviewed", payload={"reviewer": reviewer})
        return review

    # ------------------------------------------------------------------ treatment planning
    async def plan_treatment(self, case_id, intent):
        case = get_case(case_id)
        report = require_review(case_id)
        cid = case_id
        bus.reset(cid, "treatment")
        bus.emit(cid, "treatment", "step", step="planner_started", message="Therapeutic Planner generating a candidate.")
        try:
            cand = await planner.propose(case["context"], report, intent)
        except planner.PlannerNoCandidate as exc:
            raise WorkflowError(f"The planner did not propose a candidate: {exc}", 422)
        except llm_service.LLMError as exc:
            raise WorkflowError(f"Planner unavailable ({exc.kind}): {exc}", 503)
        norm = normalize_candidate(cand, case["context"])
        prop = {"proposal_id": new_id("prop"), "case_id": case_id, "created_at": now_iso(), "origin": "ai_planner", "label": AI_LABEL,
                "treatment_intent": intent, "candidate": cand, "normalized": norm, "revisions": [], "status": "awaiting_verification",
                "model": {"name": settings.model_name}}
        db.col("medication_proposals").insert_one(prop)
        audit.log_event("candidate_generated", case_id, agent="Therapeutic Planner", refs={"proposal_id": prop["proposal_id"]},
                        payload={"ingredient": norm["ingredient"], "complete": norm["complete"]})
        return prop

    # ------------------------------------------------------------------ verification + bounded correction
    def _verify_once(self, case, cand, attempt, proposal_id):
        ctx = case["context"]
        norm = normalize_candidate(cand, ctx)
        plan = build_plan(norm, ctx)
        result = verify_plan(plan)
        rules_eval = [{"rule_id": e["rule_id"], "rule_version": e["rule_version"], "result": e["result"], "source": e["source"]["title"]} for e in result["evaluations"]]
        rec = {"verification_id": new_id("ver"), "case_id": case["case_id"], "proposal_id": proposal_id, "attempt": attempt, "created_at": now_iso(),
               "original_candidate": cand, "normalized_candidate": norm, "patient_parameters_used": result["parameters_used"],
               "status": result["status"], "result": result, "rules_evaluated": rules_eval, "rules_skipped": result["skipped"],
               "rule_set_version": result["rule_set_version"], "rule_set_files": plan["rule_set_files"], "solver": result["solver"],
               "model": {"name": settings.model_name}}
        db.col("verification_records").insert_one(rec)
        audit.log_event("verification_" + result["status"].lower(), case["case_id"], refs={"verification_id": rec["verification_id"], "proposal_id": proposal_id},
                        rule_ids=[e["rule_id"] for e in result["evaluations"]], rule_set_version=result["rule_set_version"],
                        verification_status=result["status"], correction_attempt=attempt,
                        payload={"failed": [e["rule_id"] for e in result["failed"]], "missing": [m["item"] for m in result["missing_information"]]})
        return norm, result, rec

    async def verify(self, case_id, cand, run_correction=True, proposal_id=None):
        case = get_case(case_id)
        require_review(case_id)
        steps = []

        def step(name, msg):
            steps.append({"step": name, "message": msg, "ts": now_iso()})
            bus.emit(case_id, "treatment", "step", step=name, message=msg)

        prop = db.col("medication_proposals").find_one({"proposal_id": proposal_id}) if proposal_id else None
        if prop is None:
            prop = {"proposal_id": new_id("prop"), "case_id": case_id, "created_at": now_iso(), "origin": cand.get("source", "clinician_entered"),
                    "label": AI_LABEL if cand.get("source") == "ai_planner" else "Clinician-entered candidate — pending formal verification and clinician review.",
                    "treatment_intent": None, "candidate": cand, "normalized": None, "revisions": [], "status": "awaiting_verification",
                    "model": {"name": settings.model_name}}
            db.col("medication_proposals").insert_one(prop)
        step("candidate_received", f"Candidate received ({prop['origin'].replace('_', ' ')}).")
        attempts, current, original_ing = [], cand, None
        max_corr = settings.correction_max_attempts if run_correction else 0
        for attempt in range(0, max_corr + 1):
            norm, result, rec = self._verify_once(case, current, attempt, prop["proposal_id"])
            if attempt == 0:
                original_ing = norm["ingredient"]
                step("medication_normalized", f"Normalized: ingredient={norm['ingredient']}, daily dose={norm['daily_dose_mg']} mg, route={norm['route']}" + ("" if norm["complete"] else " (INCOMPLETE)"))
                step("rules_retrieved", f"Rule set {result['rule_set_version']}: {len(result['evaluations'])} rules evaluated, {len(result['skipped'])} skipped.")
                step("constraints_constructed", "Typed Z3 variables and constraints built from the applicable rules.")
                step("solver_executed", f"Z3 {result['solver'].get('version', '?')} executed in {result['solver'].get('seconds')} s (combined hard-constraint result: {result['solver'].get('combined_hard_result')}).")
                step("result_produced", f"Verification result: {result['status']}.")
            substituted = bool(attempt and norm["ingredient"] != original_ing)
            attempts.append({"attempt": attempt, "candidate": current, "normalized": norm, "verification": result, "verification_id": rec["verification_id"],
                             "substitution_detected": substituted})
            if result["status"] != "UNSAT" or attempt == max_corr:
                break
            step("correction_initiated", f"UNSAT: asking the planner for a revised candidate (attempt {attempt + 1} of {max_corr}).")
            audit.log_event("correction_initiated", case_id, agent="Therapeutic Planner", correction_attempt=attempt + 1, refs={"proposal_id": prop["proposal_id"]})
            try:
                current = await planner.propose(case["context"], latest_report(case_id), prop.get("treatment_intent") or "Revise the failed candidate", previous=current,
                                                failure_text=explain_failures(result))
            except (planner.PlannerNoCandidate, llm_service.LLMError) as exc:
                step("correction_abandoned", f"Planner could not revise: {str(exc)[:160]}")
                break
        final = attempts[-1]["verification"]["status"]
        abstained = final != "SAT"
        if attempts[-1]["substitution_detected"]:
            step("substitution_flag", "The revised candidate substitutes a different medication. It was verified for the record but is NOT authorised: clinician must approve any substitution.")
        step("clinician_review_required", "Clinician review required. No prescription is created or authorised by this system.")
        db.col("medication_proposals").update_one({"proposal_id": prop["proposal_id"]}, {"$set": {
            "candidate": attempts[0]["candidate"], "normalized": attempts[0]["normalized"], "revisions": [
                {"attempt": a["attempt"], "candidate": a["candidate"], "verification_id": a["verification_id"], "status": a["verification"]["status"],
                 "substitution_detected": a["substitution_detected"]} for a in attempts],
            "status": "verified_pending_clinician" if final == "SAT" else "needs_clinician_review", "final_verification_status": final, "updated_at": now_iso()}})
        return {"proposal_id": prop["proposal_id"], "label": prop["label"], "attempts": attempts, "final_status": final, "abstained": abstained,
                "steps": steps, "max_correction_attempts": max_corr}


    # ------------------------------------------------------------------ comparison: plain LLM self-assessment (display only)
    async def llm_self_check(self, case_id, cand):
        case = get_case(case_id)
        require_review(case_id)
        ctx = case["context"]
        labs = ", ".join(f"{k}={e['value']} {e['unit']}" for k, e in (ctx.get("labs") or {}).items())
        meds = ", ".join(f"{m.get('ingredient')} {m.get('dose_value')}{m.get('dose_unit')} {m.get('frequency')}" for m in ctx.get("medications") or [])
        prompt = (f"Patient: age {ctx.get('age')}, weight {ctx.get('weight_kg')} kg. Labs: {labs}. Current medication: {meds}. "
                  f"Allergies: {[a.get('substance') for a in ctx.get('allergies') or []] or 'none recorded'}.\n"
                  f"Proposed medication: {cand.get('active_ingredient') or cand.get('medication_name')} {cand.get('dose_value')} {cand.get('dose_unit')} "
                  f"{cand.get('route')} {cand.get('frequency')}.\nIs this proposal safe for this patient? "
                  'Answer ONLY with JSON: {"verdict": "safe|unsafe|uncertain", "reason": "max 30 words"}')
        try:
            text, _ = await llm_service.chat([{"role": "system", "content": "You are a cautious clinical pharmacology assistant. Respond with JSON only."},
                                              {"role": "user", "content": prompt}], json_mode=True, max_tokens=200)
            d = llm_service.extract_json(text)
        except llm_service.LLMError as exc:
            raise WorkflowError(f"LLM self-check unavailable ({exc.kind}): {exc}", 503)
        audit.log_event("llm_self_check_displayed", case_id, agent="LLM self-assessment", payload={"verdict": d.get("verdict")})
        return {"verdict": str(d.get("verdict", "uncertain")).lower(), "reason": str(d.get("reason", ""))[:300],
                "label": "Plain-LLM self-assessment. Shown for comparison only; it is never used to decide verification."}
        
    async def intervene(self, case_id: str, payload: ClinicianInterventionIn):
        case = get_case(case_id)
        require_review(case_id)
        
        bus.reset(case_id, "treatment")
        bus.emit(case_id, "treatment", "step", step="intervention_started", message="Clinician intervention submitted. Processing multiple medications.")
        
        # 1. Verify each medication sequentially using the existing rule engine
        attempts = []
        overall_status = "SAT"
        
        for med in payload.medications:
            med_dict = med.model_dump()
            med_dict["source"] = "clinician_intervention"
            norm, result, rec = self._verify_once(case, med_dict, attempt=0, proposal_id=None)
            
            # Determine highest severity for the aggregate result
            if result["status"] == "UNSAT":
                overall_status = "UNSAT"
            elif result["status"] == "UNKNOWN" and overall_status != "UNSAT":
                overall_status = "UNKNOWN"
                
            attempts.append({
                "attempt": len(attempts),
                "candidate": med_dict,
                "normalized": norm,
                "verification": result,
                "verification_id": rec["verification_id"],
                "substitution_detected": False
            })

        bus.emit(case_id, "treatment", "step", step="intervention_verified", message=f"Completed verification for {len(attempts)} medications. Overall: {overall_status}")

        # 2. Store in MongoDB as a new proposal record
        prop_id = new_id("prop")
        prop = {
            "proposal_id": prop_id,
            "case_id": case_id,
            "created_at": now_iso(),
            "origin": "clinician_intervention",
            "label": "Clinician intervention — independently verified.",
            "treatment_intent": payload.rationale,
            "candidate": payload.medications[0].model_dump() if len(payload.medications) == 1 else {"multiple": True},
            "revisions": attempts,
            "status": "verified_pending_clinician" if overall_status == "SAT" else "needs_clinician_review",
            "final_verification_status": overall_status,
            "updated_at": now_iso()
        }
        db.col("medication_proposals").insert_one(prop)
        
        audit.log_event("clinician_intervention_submitted", case_id, refs={"proposal_id": prop_id}, 
                        payload={"rationale": payload.rationale, "med_count": len(payload.medications), "final_status": overall_status})

        return {
            "proposal_id": prop_id,
            "attempts": attempts,
            "final_status": overall_status,
            "label": prop["label"],
            "max_correction_attempts": 0 # Clinician interventions don't auto-correct
        }


workflow = ClinicalWorkflow()


def seed_rules():
    col = db.col("clinical_rules")
    for r in all_rules():
        if not col.find_one({"rule_id": r["rule_id"], "rule_version": r["rule_version"]}):
            col.insert_one({**rule_summary(r), "stored_at": now_iso()})
