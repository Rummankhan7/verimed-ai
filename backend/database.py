"""MongoDB access with an explicit, visible in-memory fallback (never silent)."""
import copy
import logging
import threading
import uuid
from datetime import datetime, timezone

from .config import settings

log = logging.getLogger("verimed.db")

COLLECTIONS = [
    "patients", "clinical_cases", "diagnostic_reports", "medication_proposals",
    "clinical_rules", "verification_records", "audit_logs",
    "knowledge_documents", "knowledge_reviews" # <-- NEW
]

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:12]}"

class MemoryCollection:
    def __init__(self):
        self.docs = []
        self.lock = threading.RLock()

    @staticmethod
    def _match(doc, flt):
        return all(doc.get(k) == v for k, v in (flt or {}).items())

    def insert_one(self, doc):
        with self.lock:
            self.docs.append(copy.deepcopy(doc))

    def find(self, flt=None, sort=None, limit=0):
        with self.lock:
            res = [copy.deepcopy(d) for d in self.docs if self._match(d, flt)]
        for key, direction in reversed(sort or []):
            res.sort(key=lambda d: (d.get(key) is None, d.get(key)), reverse=(direction == -1))
        return res[:limit] if limit else res

    def find_one(self, flt=None, sort=None):
        res = self.find(flt, sort, 1)
        return res[0] if res else None

    def update_one(self, flt, update, upsert=False):
        with self.lock:
            for d in self.docs:
                if self._match(d, flt):
                    d.update(copy.deepcopy(update.get("$set", {})))
                    return
            if upsert:
                nd = dict(flt)
                nd.update(copy.deepcopy(update.get("$set", {})))
                self.docs.append(nd)

    def count_documents(self, flt=None):
        with self.lock:
            return sum(1 for d in self.docs if self._match(d, flt))

    def create_index(self, *a, **k):
        return None

class MongoCollection:
    def __init__(self, col):
        self.col = col

    def insert_one(self, doc):
        self.col.insert_one(dict(doc))

    def find(self, flt=None, sort=None, limit=0):
        cur = self.col.find(flt or {}, {"_id": 0})
        if sort:
            cur = cur.sort(sort)
        if limit:
            cur = cur.limit(limit)
        return list(cur)

    def find_one(self, flt=None, sort=None):
        res = self.find(flt, sort, 1)
        return res[0] if res else None

    def update_one(self, flt, update, upsert=False):
        self.col.update_one(flt, update, upsert=upsert)

    def count_documents(self, flt=None):
        return self.col.count_documents(flt or {})

    def create_index(self, *a, **k):
        return self.col.create_index(*a, **k)

class Database:
    def __init__(self):
        self.mode = "disconnected"
        self.error = None
        self._cols = {}
        self._client = None

    def connect(self):
        try:
            from pymongo import MongoClient
            client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=settings.mongodb_timeout_ms)
            client.admin.command("ping")
            self._client = client
            mdb = client[settings.mongodb_db]
            self._cols = {n: MongoCollection(mdb[n]) for n in COLLECTIONS}
            self.mode, self.error = "mongodb", None
            self._indexes()
            log.info("Connected to MongoDB at %s", settings.mongodb_uri)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if not settings.allow_memory_fallback:
                self.mode = "disconnected"
                raise
            log.warning("MongoDB unavailable (%s). Using IN-MEMORY storage.", self.error)
            self._cols = {n: MemoryCollection() for n in COLLECTIONS}
            self.mode = "memory"

    def _indexes(self):
        c = self._cols
        c["patients"].create_index("patient_id", unique=True)
        c["clinical_cases"].create_index("case_id", unique=True)
        c["diagnostic_reports"].create_index([("case_id", 1), ("created_at", -1)])
        c["medication_proposals"].create_index([("case_id", 1), ("created_at", -1)])
        c["verification_records"].create_index([("case_id", 1), ("created_at", -1)])
        c["clinical_rules"].create_index([("rule_id", 1), ("rule_version", 1)])
        c["audit_logs"].create_index("seq", unique=True)
        c["audit_logs"].create_index("case_id")
        c["knowledge_documents"].create_index("document_id", unique=True)
        c["knowledge_documents"].create_index("approval_status")
        c["knowledge_reviews"].create_index("document_id")

    def col(self, name):
        if not self._cols:
            self.connect()
        return self._cols[name]

    def health(self):
        if self.mode == "mongodb":
            try:
                self._client.admin.command("ping")
                return {"status": "ok", "mode": "mongodb", "detail": f"{settings.mongodb_uri} / {settings.mongodb_db}"}
            except Exception as exc:
                return {"status": "error", "mode": "mongodb", "detail": f"MongoDB unreachable: {str(exc)[:160]}"}
        if self.mode == "memory":
            return {"status": "degraded", "mode": "memory", "detail": f"Using in-memory storage; records are lost on restart."}
        return {"status": "error", "mode": self.mode, "detail": self.error or "not connected"}

db = Database()