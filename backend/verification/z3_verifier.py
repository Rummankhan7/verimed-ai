"""Microsoft Z3 formal verification of a candidate medication against the encoded rule set.

Result semantics (fail-closed):
  UNSAT    - at least one HARD encoded constraint is violated.
  UNKNOWN  - nothing hard was violated, but data was missing, a rule could not be evaluated, the drug has no
             encoded dose rules, the candidate was incomplete, or the solver returned unknown / failed.
  SAT      - every applicable encoded rule was evaluated and no HARD constraint is violated. Soft rules that
             failed are listed as warnings requiring clinician review. SAT is NOT a statement of clinical safety.
"""
import time
from fractions import Fraction

from ..config import settings

HEADLINES = {
    "SAT": "Configured formal constraints passed — candidate eligible for clinician review.",
    "UNSAT": "Verification failed — one or more configured constraints are violated.",
    "UNKNOWN": "Verification inconclusive — clinician review required.",
}
DISCLAIMER = ("SAT/pass only means the explicitly encoded constraints were satisfied. It does not establish clinical safety, "
              "effectiveness or suitability. All candidates require qualified clinician review.")


def _z3():
    import z3
    return z3


def _var(z3, name, val):
    if isinstance(val, bool):
        return z3.Bool(name)
    if isinstance(val, (int, float)):
        return z3.Real(name)
    return z3.String(name)


def _const(z3, val):
    if isinstance(val, bool):
        return z3.BoolVal(val)
    if isinstance(val, (int, float)):
        f = Fraction(str(val))
        return z3.Q(f.numerator, f.denominator)
    return z3.StringVal(str(val))


def _cmp(z3, var, op, const):
    return {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
            ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}[op](var, const)


def _conj(z3, vars_, conds):
    parts = [_cmp(z3, vars_[c["param"]], c["op"], _const(z3, c["value"])) for c in conds]
    if not parts:
        return z3.BoolVal(True)
    return parts[0] if len(parts) == 1 else z3.And(*parts)


def _fmt(c):
    return f"{c['param']} {c['op']} {c['value']}"


def _facts_text(params, names):
    return ", ".join(f"{n} = {params[n]}" for n in names)


def _evaluate_rule(z3, rule, params, timeout):
    names = rule["params_required"]
    vars_ = {n: _var(z3, n, params[n]) for n in names}
    s = z3.Solver()
    s.set("timeout", timeout)
    for n in names:
        s.add(vars_[n] == _const(z3, params[n]))
    applies, must = _conj(z3, vars_, rule["applies_if"]), _conj(z3, vars_, rule["must_hold"])
    s.push()
    s.add(applies)
    a = s.check()
    s.pop()
    if a == z3.unsat:
        return "not_applicable"
    if a == z3.unknown:
        return "inconclusive"
    s.push()
    s.add(must)
    m = s.check()
    s.pop()
    return "passed" if m == z3.sat else ("failed" if m == z3.unsat else "inconclusive")


def verify_plan(plan, timeout_ms=None):
    t0 = time.monotonic()
    timeout = timeout_ms or settings.z3_timeout_ms
    params, cand = plan["params"], plan["candidate"]
    out = {"status": "UNKNOWN", "headline": HEADLINES["UNKNOWN"], "disclaimer": DISCLAIMER,
           "rule_set_version": plan["rule_set_version"], "evaluations": [], "failed": [], "warnings": [], "passed": [],
           "not_applicable": [], "inconclusive": [], "skipped": plan["skipped"], "missing_information": plan["missing_information"],
           "coverage_gaps": plan["coverage_gaps"], "data_quality_warnings": plan.get("data_quality_warnings", []),
           "unsat_core": None, "smt2": None, "reasons": [], "solver": {"name": "z3", "timeout_ms": timeout}, "error": None,
           "parameters_used": {k: v for k, v in params.items() if v is not None}}
    try:
        z3 = _z3()
        out["solver"]["version"] = z3.get_version_string()
        for rule in plan["rules"]:
            res = _evaluate_rule(z3, rule, params, timeout)
            ev = {"rule_id": rule["rule_id"], "description": rule["description"], "constraint_type": rule["constraint_type"],
                  "severity": rule["severity"], "enforcement": rule["enforcement"], "result": res,
                  "applies_if": [_fmt(c) for c in rule["applies_if"]], "expected": " AND ".join(_fmt(c) for c in rule["must_hold"]),
                  "actual": _facts_text(params, rule["params_required"]), "candidate_value": cand.get("daily_dose_mg") if "dose" in rule["constraint_type"] else None,
                  "source": rule["source"], "rule_version": rule["rule_version"], "last_review_date": rule.get("last_review_date"),
                  "review_status": rule.get("review_status"), "jurisdiction": rule.get("jurisdiction"), "population": rule.get("population")}
            out["evaluations"].append(ev)
            if res == "failed":
                (out["failed"] if rule["enforcement"] == "hard" else out["warnings"]).append(ev)
            elif res == "passed":
                out["passed"].append(ev)
            elif res == "not_applicable":
                out["not_applicable"].append(ev)
            else:
                out["inconclusive"].append(ev)

        # Combined solve over HARD rules with tracked assertions -> unsat core
        hard = [r for r in plan["rules"] if r["enforcement"] == "hard"]
        combined = "no_hard_rules"
        if hard:
            s = z3.Solver()
            s.set("timeout", timeout)
            try:
                s.set("core.minimize", True)
            except Exception:  # noqa: BLE001 - parameter name differs across z3 versions
                pass
            vars_, ftag, rtag = {}, {}, {}
            for r in hard:
                for n in r["params_required"]:
                    if n not in vars_:
                        vars_[n] = _var(z3, n, params[n])
                        tag = f"f{len(ftag)}"
                        ftag[tag] = n
                        s.assert_and_track(vars_[n] == _const(z3, params[n]), z3.Bool(tag))
            for j, r in enumerate(hard):
                tag = f"r{j}"
                rtag[tag] = r["rule_id"]
                s.assert_and_track(z3.Implies(_conj(z3, vars_, r["applies_if"]), _conj(z3, vars_, r["must_hold"])), z3.Bool(tag))
            res = s.check()
            combined = "sat" if res == z3.sat else ("unsat" if res == z3.unsat else "unknown")
            try:
                out["smt2"] = s.to_smt2()[:8000]
            except Exception:  # noqa: BLE001 - not available in every z3 build
                out["smt2"] = None
            if res == z3.unsat:
                core = [str(c) for c in s.unsat_core()]
                out["unsat_core"] = {"rules": sorted(rtag[t] for t in core if t in rtag),
                                     "facts": sorted(ftag[t] for t in core if t in ftag),
                                     "note": "Subset of encoded assumptions that Z3 found jointly inconsistent (not guaranteed minimal). "
                                             "It identifies conflicting constraints; it is not a medical explanation."}
        out["solver"]["combined_hard_result"] = combined

        if out["failed"] or combined == "unsat":
            out["status"] = "UNSAT"
            out["reasons"].append("A hard constraint was violated: " + ", ".join(e["rule_id"] for e in out["failed"]))
        else:
            if combined == "unknown" or out["inconclusive"]:
                out["reasons"].append("Z3 could not establish SAT/UNSAT for one or more rules (solver returned unknown).")
            if out["missing_information"]:
                out["reasons"].append("Required information is missing: " + "; ".join(m["item"] for m in out["missing_information"]))
            if any(sk["policy"] == "fail_closed" for sk in out["skipped"]):
                out["reasons"].append("Rules that could not be evaluated: " + ", ".join(sk["rule_id"] for sk in out["skipped"] if sk["policy"] == "fail_closed"))
            if out["coverage_gaps"]:
                out["reasons"].append(out["coverage_gaps"][0])
            if not cand.get("complete", True):
                out["reasons"].append("The candidate medication proposal is incomplete.")
            out["status"] = "UNKNOWN" if out["reasons"] else "SAT"
    except Exception as exc:  # noqa: BLE001 - solver failure must never read as success
        out["status"] = "UNKNOWN"
        out["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        out["reasons"].append("Solver execution failed; treated as inconclusive (fail-closed).")
    out["headline"] = HEADLINES[out["status"]]
    out["requires_clinician_review"] = True
    out["has_warnings"] = bool(out["warnings"])
    out["solver"]["seconds"] = round(time.monotonic() - t0, 3)
    return out


def explain_failures(result):
    """Plain-text failure explanation handed to the planner during bounded correction."""
    lines = []
    for e in result.get("failed", []):
        lines.append(f"- {e['rule_id']} ({e['constraint_type']}, {e['severity']}): {e['description']} Required: {e['expected']}. Patient/candidate values: {e['actual']}.")
    return "\n".join(lines)
