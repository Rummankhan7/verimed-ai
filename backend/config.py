"""Central, environment-driven configuration. All values can be overridden in .env."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

SOFTWARE_VERSION = "1.1.0" # Bumped for Knowledge Center

def _str(name, default):
    return os.getenv(name, default)

def _int(name, default):
    try: return int(os.getenv(name, default))
    except ValueError: return int(default)

def _float(name, default):
    try: return float(os.getenv(name, default))
    except ValueError: return float(default)

def _bool(name, default):
    return str(os.getenv(name, default)).strip().lower() in {"1", "true", "yes", "on"}

class Settings:
    def __init__(self):
        # --- local model (Ollama) ---
        self.ollama_url = _str("OLLAMA_URL", "http://localhost:11434").rstrip("/")
        self.model_name = _str("MODEL_NAME", "medgemma1.5:4b")
        self.num_ctx = _int("NUM_CTX", "4096")
        self.max_tokens = _int("MAX_TOKENS", "1024")
        self.temperature = _float("TEMPERATURE", "0.1")
        self.ollama_max_concurrent = _int("OLLAMA_MAX_CONCURRENT", "3")
        self.keep_alive = _str("OLLAMA_KEEP_ALIVE", "15m")
        self.llm_connect_timeout_s = _float("LLM_CONNECT_TIMEOUT_S", "10")
        self.agent_timeout_s = _float("AGENT_TIMEOUT_S", "240")
        # --- orchestration ---
        self.agent_engine = _str("AGENT_ENGINE", "auto").lower()  # auto | crewai | direct
        self.use_crewai_flow = _bool("USE_CREWAI_FLOW", "false")
        self.correction_max_attempts = _int("CORRECTION_MAX_ATTEMPTS", "2")
        # --- database ---
        self.mongodb_uri = _str("MONGODB_URI", "mongodb://localhost:27017")
        self.mongodb_db = _str("MONGODB_DB", "verimed_ai")
        self.mongodb_timeout_ms = _int("MONGODB_TIMEOUT_MS", "2500")
        self.allow_memory_fallback = _bool("ALLOW_MEMORY_FALLBACK", "true")
        # --- verification / validation ---
        self.z3_timeout_ms = _int("Z3_TIMEOUT_MS", "5000")
        self.stale_vitals_hours = _float("STALE_VITALS_HOURS", "6")
        self.stale_labs_hours = _float("STALE_LABS_HOURS", "24")
        # --- information gain weights (experimental) ---
        self.ig_alpha = _float("IG_ALPHA", "0.15")
        self.ig_beta = _float("IG_BETA", "0.15")
        self.ig_gamma = _float("IG_GAMMA", "0.10")
        # --- security ---
        self.api_key = _str("API_KEY", "")  # if set, X-API-Key header is required on /api/*
        self.cors_origins = [o.strip() for o in _str("CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000").split(",") if o.strip()]
        # --- Knowledge Center ---
        self.lancedb_path = _str("LANCEDB_PATH", str(BASE_DIR / "data" / "lancedb"))
        self.embedding_model = _str("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
        self.knowledge_chunk_size = _int("KNOWLEDGE_CHUNK_SIZE", "1000")
        self.knowledge_chunk_overlap = _int("KNOWLEDGE_CHUNK_OVERLAP", "200")
        self.retrieval_top_k = _int("RETRIEVAL_TOP_K", "3")
        
        self.rules_dir = BASE_DIR / "clinical_rules"
        self.data_dir = BASE_DIR / "data"
        self.frontend_dir = BASE_DIR / "frontend"
        self.knowledge_upload_dir = BASE_DIR / "data" / "knowledge"
        
        # Ensure directories exist
        self.knowledge_upload_dir.mkdir(parents=True, exist_ok=True)
        Path(self.lancedb_path).mkdir(parents=True, exist_ok=True)

settings = Settings()