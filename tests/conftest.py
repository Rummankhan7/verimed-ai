import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


@pytest.fixture(scope="session", autouse=True)
def memory_db():
    from backend.config import settings
    from backend.database import db
    settings.mongodb_uri, settings.mongodb_timeout_ms, settings.allow_memory_fallback = "mongodb://127.0.0.1:1", 300, True
    db.connect()
    return db


@pytest.fixture(scope="session")
def mock_llm():
    from backend.config import settings
    from mock_ollama import Mock
    m = Mock().start()
    settings.ollama_url, settings.model_name, settings.agent_engine = m.url, "medgemma-test:latest", "direct"
    settings.agent_timeout_s = 20
    yield m
    m.shutdown()
