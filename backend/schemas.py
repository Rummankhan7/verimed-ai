"""Pydantic models for API input and for validated LLM output."""
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

Urgency = Literal["critical", "high", "moderate", "low", "insufficient_information"]

class Base(BaseModel):
    model_config = ConfigDict(extra="ignore")

class Vitals(Base):
    heart_rate: Optional[float] = None
    systolic_bp: Optional[float] = None
    diastolic_bp: Optional[float] = None
    respiratory_rate: Optional[float] = None
    spo2: Optional[float] = None
    temperature_c: Optional[float] = None
    recorded_at: Optional[str] = None

class LabValue(Base):
    name: str
    value: Optional[float] = None
    unit: Optional[str] = None
    collected_at: Optional[str] = None

class Investigation(Base):
    name: str
    status: Literal["available", "not_available", "pending"] = "not_available"
    result: Optional[str] = None

class Medication(Base):
    name: str = ""
    active_ingredient: Optional[str] = None
    strength_value: Optional[float] = None
    strength_unit: Optional[str] = None
    dose_value: Optional[float] = None
    dose_unit: Optional[str] = None
    route: Optional[str] = None
    frequency: Optional[str] = None
    duration_days: Optional[float] = None
    is_new_start: Optional[bool] = None
    replaces_current_medication: bool = False

class Allergy(Base):
    substance: str
    reaction: Optional[str] = None
    severity: Optional[str] = None

class ClinicalCaseIn(Base):
    patient_id: str = ""
    age: Optional[float] = None
    sex: Optional[str] = None
    weight_kg: Optional[float] = None
    height_cm: Optional[float] = None
    presenting_complaint: str = ""
    symptom_duration: Optional[str] = None
    symptom_severity: Optional[str] = None
    symptoms: List[str] = Field(default_factory=list)
    history: List[str] = Field(default_factory=list)
    known_conditions: List[str] = Field(default_factory=list)
    clinical_notes: Optional[str] = None
    working_diagnosis: str = ""
    hepatic_impairment: Optional[bool] = None
    vitals: Vitals = Field(default_factory=Vitals)
    labs: List[LabValue] = Field(default_factory=list)
    investigations: List[Investigation] = Field(default_factory=list)
    medication_status: Literal["unknown", "none_taking", "listed"] = "unknown"
    medications: List[Medication] = Field(default_factory=list)
    allergy_status: Literal["unknown", "none_known", "known"] = "unknown"
    allergies: List[Allergy] = Field(default_factory=list)
    synthetic: bool = True

def _as_list(v):
    if v is None or v == "": return []
    if isinstance(v, str): return [v]
    if isinstance(v, (list, tuple)): return [x if isinstance(x, str) else str(x) for x in v if x not in (None, "")]
    return [str(v)]

class AgentFinding(Base):
    specialty: str = ""
    working_diagnosis_examined: str = ""
    candidate_alternative_explanations: List[str] = Field(default_factory=list)
    supporting_evidence: List[str] = Field(default_factory=list)
    contradictory_evidence: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    observed_facts: List[str] = Field(default_factory=list)
    inferences: List[str] = Field(default_factory=list)
    clinical_significance: str = ""
    urgency: Urgency = "insufficient_information"
    suggested_investigations: List[str] = Field(default_factory=list)
    source_references: List[str] = Field(default_factory=list)
    uncertainty_statement: str = ""
    evidence_strength: str = ""

    @field_validator("candidate_alternative_explanations", "supporting_evidence", "contradictory_evidence", "missing_evidence", "observed_facts", "inferences", "suggested_investigations", "source_references", mode="before")
    @classmethod
    def _lists(cls, v): return _as_list(v)

    @field_validator("specialty", "working_diagnosis_examined", "clinical_significance", "uncertainty_statement", "evidence_strength", mode="before")
    @classmethod
    def _strs(cls, v):
        if v is None: return ""
        if isinstance(v, (list, tuple)): return "; ".join(str(x) for x in v)
        return str(v)

    @field_validator("urgency", mode="before")
    @classmethod
    def _urg(cls, v):
        s = str(v or "").strip().lower().replace(" concern", "").replace(" ", "_")
        return s if s in {"critical", "high", "moderate", "low", "insufficient_information"} else "insufficient_information"

class CandidateIn(Base):
    medication_name: str = ""
    active_ingredient: Optional[str] = None
    strength_value: Optional[float] = None
    strength_unit: Optional[str] = None
    dose_value: Optional[float] = None
    dose_unit: Optional[str] = None
    route: Optional[str] = None
    frequency: Optional[str] = None
    duration_days: Optional[float] = None
    total_daily_dose_mg: Optional[float] = None
    reason: Optional[str] = None
    source_references: List[str] = Field(default_factory=list)
    uncertainty: Optional[str] = None
    is_new_start: Optional[bool] = None
    replaces_current_medication: bool = False
    source: str = "clinician_entered"

    @field_validator("source_references", mode="before")
    @classmethod
    def _refs(cls, v): return _as_list(v)

class ReviewIn(Base):
    reviewer: str = Field(min_length=1)
    acknowledged: bool
    note: Optional[str] = None

class TreatmentPlanIn(Base):
    treatment_intent: str = Field(min_length=3)

class VerifyIn(Base):
    candidate: CandidateIn
    run_correction: bool = True
    proposal_id: Optional[str] = None

# --- NEW: Human-in-the-Loop Schema ---
class ClinicianInterventionIn(Base):
    medications: List[CandidateIn]
    rationale: str = Field(min_length=3)