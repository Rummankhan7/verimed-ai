import os
import uuid
import re
from datetime import datetime, timezone
import lancedb
from sentence_transformers import SentenceTransformer
from ..config import settings

class RAGEngine:
    def __init__(self):
        self._model = None
        self._db = None
        self._table = None

    @property
    def model(self):
        if self._model is None:
            print(f"Loading embedding model {settings.embedding_model}...")
            self._model = SentenceTransformer(settings.embedding_model)
        return self._model

    @property
    def db(self):
        if self._db is None:
            self._db = lancedb.connect(settings.lancedb_path)
        return self._db

    def get_table(self):
        if self._table is None:
            try:
                self._table = self.db.open_table("clinical_knowledge")
            except Exception:
                # Create empty table with schema on first run
                import pyarrow as pa
                schema = pa.schema([
                    pa.field("id", pa.string()),
                    pa.field("document_id", pa.string()),
                    pa.field("title", pa.string()),
                    pa.field("source", pa.string()),
                    pa.field("text", pa.string()),
                    pa.field("vector", pa.list_(pa.float32(), self.model.get_sentence_embedding_dimension()))
                ])
                self._table = self.db.create_table("clinical_knowledge", schema=schema)
        return self._table

    def chunk_text(self, text):
        """Simple sentence-aware overlapping chunker."""
        sentences = re.split(r'(?<=[.!?])\s+', text.replace('\n', ' '))
        chunks = []
        current_chunk = []
        current_length = 0
        
        for sentence in sentences:
            sentence_len = len(sentence)
            if current_length + sentence_len > settings.knowledge_chunk_size and current_chunk:
                chunks.append(" ".join(current_chunk))
                # Keep overlap (remove older sentences)
                overlap_len = 0
                while current_chunk and overlap_len < settings.knowledge_chunk_overlap:
                    removed = current_chunk.pop(0)
                    overlap_len += len(removed)
                current_length = sum(len(s) for s in current_chunk)
            
            current_chunk.append(sentence)
            current_length += sentence_len

        if current_chunk:
            chunks.append(" ".join(current_chunk))
        return chunks

    def ingest_document(self, doc_id, title, source, text):
        """Chunks, embeds, and adds to LanceDB."""
        chunks = self.chunk_text(text)
        if not chunks: return 0
        
        vectors = self.model.encode(chunks).tolist()
        
        data = []
        for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
            data.append({
                "id": f"{doc_id}_c{i}",
                "document_id": doc_id,
                "title": title,
                "source": source,
                "text": chunk,
                "vector": vec
            })
        
        self.get_table().add(data)
        return len(data)

    def search(self, query, limit=None):
        """Semantic search over approved knowledge."""
        limit = limit or settings.retrieval_top_k
        vec = self.model.encode([query])[0].tolist()
        try:
            results = self.get_table().search(vec).limit(limit).to_list()
            return results
        except Exception as e:
            print(f"Vector search failed (table may be empty): {e}")
            return []

rag = RAGEngine()