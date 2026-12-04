"""Audit trail with an optional tamper-evident SHA-256 hash chain.

The hash chain only helps DETECT later modification of stored events. It does not establish
that an event's content is accurate or clinically safe."""
import hashlib
import json
import threading

from ..config import SOFTWARE_VERSION, settings
from ..database import db, new_id, now_iso

_lock = threading.Lock()
_model_digest = {"digest": None}


def set_model_digest(digest):
    _model_digest["digest"] = digest


def _canon(obj):
    return json.loads(json.dumps(obj, default=str))


def _hash(core):
    return hashlib.sha256(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()


def log_event(event_type, case_id=None, agent=None, refs=None, rule_ids=None, rule_set_version=None,
              verification_status=None, correction_attempt=None, clinician_review_state=None, payload=None):
    col = db.col("audit_logs")
    with _lock:
        last = col.find_one({}, sort=[("seq", -1)])
        doc = {
            "event_id": new_id("evt"), "seq": (last["seq"] + 1) if last else 1,
            "case_id": case_id, "event_type": event_type, "timestamp": now_iso(),
            "agent": agent, "model": {"name": settings.model_name, "digest": _model_digest["digest"]},
            "software_version": SOFTWARE_VERSION, "refs": _canon(refs or {}),
            "rule_ids": list(rule_ids or []), "rule_set_version": rule_set_version,
            "verification_status": verification_status, "correction_attempt": correction_attempt,
            "clinician_review_state": clinician_review_state, "payload": _canon(payload or {}),
            "prev_hash": last["hash"] if last else "GENESIS",
        }
        doc["hash"] = _hash(doc)
        col.insert_one(doc)  # a database failure propagates to the caller (never hidden)
    return doc


def list_events(case_id=None, limit=200):
    flt = {"case_id": case_id} if case_id else {}
    return db.col("audit_logs").find(flt, sort=[("seq", -1)], limit=limit)


def verify_chain():
    events = db.col("audit_logs").find({}, sort=[("seq", 1)])
    prev = "GENESIS"
    for e in events:
        core = {k: v for k, v in e.items() if k != "hash"}
        if e.get("prev_hash") != prev or _hash(core) != e.get("hash"):
            return {"valid": False, "checked": len(events), "first_invalid_seq": e.get("seq"),
                    "note": "Hash mismatch indicates the record was modified or removed after it was written."}
        prev = e["hash"]
    return {"valid": True, "checked": len(events), "first_invalid_seq": None,
            "note": "Chain intact. This detects later tampering only; it does not prove clinical accuracy."}
