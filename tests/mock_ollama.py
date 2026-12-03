"""TEST FIXTURE ONLY: a tiny fake Ollama HTTP server used by the automated tests so the pipeline can be
exercised without a GPU/model. It is never used by the application itself, and its canned outputs are
not clinical content."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FINDINGS = {
    "Cardiology": {"specialty": "Cardiology", "working_diagnosis_examined": "Acute gastritis",
                   "candidate_alternative_explanations": ["Acute coronary syndrome cannot be excluded"],
                   "supporting_evidence": ["Epigastric discomfort"], "contradictory_evidence": ["Diaphoresis with HR 112 and BP 92/60 is atypical for isolated gastritis"],
                   "missing_evidence": ["ECG not available", "Serial hs-troponin not available"], "observed_facts": ["HR 112 bpm", "BP 92/60 mmHg"],
                   "inferences": ["Possible cardiac cause (not established)"], "clinical_significance": "Hemodynamic findings warrant urgent assessment.",
                   "urgency": "high", "suggested_investigations": ["12-lead ECG", "Serial high-sensitivity troponin"],
                   "source_references": ["case: vitals", "2025 ACC/AHA Acute Coronary Syndromes Guideline"],
                   "uncertainty_statement": "Cannot resolve without ECG and troponin.", "evidence_strength": "limited"},
    "Toxicology": {"specialty": "Toxicology/Metabolic", "working_diagnosis_examined": "Acute gastritis",
                   "candidate_alternative_explanations": ["Metabolic derangement related to renal impairment"],
                   "supporting_evidence": [], "contradictory_evidence": [], "missing_evidence": ["Lactate not available", "Electrolytes not available"],
                   "observed_facts": ["Creatinine 2.1 mg/dL", "eGFR 32 mL/min/1.73m²"], "inferences": ["Metformin review needed at this eGFR"],
                   "clinical_significance": "Renal impairment on metformin.", "urgency": "moderate", "suggested_investigations": ["Serum lactate", "Blood gas with electrolytes"],
                   "source_references": ["FDA Metformin prescribing information"], "uncertainty_statement": "No diagnosis of lactic acidosis can be made.", "evidence_strength": "limited"},
    "Infectious": {"specialty": "Infectious Disease", "working_diagnosis_examined": "Acute gastritis",
                   "candidate_alternative_explanations": [], "supporting_evidence": [], "contradictory_evidence": [], "missing_evidence": ["Temperature not recorded", "WBC not available"],
                   "observed_facts": ["HR 112 bpm"], "inferences": [], "clinical_significance": "Infection cannot be assessed.", "urgency": "insufficient_information",
                   "suggested_investigations": ["Complete blood count"], "source_references": [], "uncertainty_statement": "Insufficient data.", "evidence_strength": "very limited"},
}
CANDIDATE = {"medication_name": "Metformin", "active_ingredient": "metformin", "strength_value": 500, "strength_unit": "mg", "dose_value": 1000, "dose_unit": "mg",
             "route": "oral", "frequency": "BID", "reason": "test", "source_references": [], "uncertainty": "test", "is_new_start": False, "replaces_current_medication": True}
REVISED = {**CANDIDATE, "dose_value": 500}


class Mock(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.fail_roles = set()      # roles that should return unparseable text
        self.planner_initial = CANDIDATE
        self.calls = []

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._send(200, {"models": [{"name": "medgemma-test:latest", "digest": "sha256:testdigest"}]})
        self._send(404, {"error": "nf"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        user = body["messages"][-1]["content"]
        self.server.calls.append(user[:60])
        if user.startswith("ROLE: Cardiology"):
            role, out = "Cardiology", FINDINGS["Cardiology"]
        elif user.startswith("ROLE: Toxicology"):
            role, out = "Toxicology", FINDINGS["Toxicology"]
        elif user.startswith("ROLE: Infectious"):
            role, out = "Infectious", FINDINGS["Infectious"]
        else:
            role = "Planner"
            out = REVISED if "FAILED formal verification" in user else self.server.planner_initial
        text = "I cannot produce JSON right now." if role in self.server.fail_roles else json.dumps(out)
        lines = [json.dumps({"message": {"content": text[i:i + 40]}, "done": False}) for i in range(0, len(text), 40)]
        lines.append(json.dumps({"done": True}))
        self._send(200, ("\n".join(lines) + "\n").encode())
