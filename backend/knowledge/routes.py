from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from datetime import datetime, timezone
import uuid

from ..database import db, new_id, now_iso
from .rag import rag
from .pubmed import pubmed


router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

class DocumentUpload(BaseModel):
    title: str
    source: str
    text: str

class ReviewAction(BaseModel):
    reviewer: str = "Development Admin"
    reason: str = ""

class SearchQuery(BaseModel):
    query: str

@router.get("/status")
def knowledge_status():
    col = db.col("knowledge_documents")
    total = col.count_documents({})
    approved = col.count_documents({"approval_status": "approved"})
    pending = col.count_documents({"approval_status": "pending"})
    
    try:
        chunks = len(rag.get_table())
    except Exception:
        chunks = 0
        
    return {
        "total_documents": total,
        "approved_documents": approved,
        "pending_documents": pending,
        "indexed_chunks": chunks
    }

@router.post("/upload")
def upload_document(doc: DocumentUpload):
    doc_id = new_id("doc")
    db.col("knowledge_documents").insert_one({
        "document_id": doc_id,
        "title": doc.title,
        "source": doc.source,
        "text": doc.text,
        "approval_status": "pending",
        "created_at": now_iso()
    })
    return {"document_id": doc_id, "status": "pending"}

@router.get("/review-queue")
def review_queue():
    return db.col("knowledge_documents").find({"approval_status": "pending"}, sort=[("created_at", -1)])

@router.post("/{doc_id}/approve")
def approve_document(doc_id: str, action: ReviewAction):
    doc = db.col("knowledge_documents").find_one({"document_id": doc_id})
    if not doc:
        raise HTTPException(404, "Document not found")
        
    # Index in LanceDB
    try:
        chunks = rag.ingest_document(doc_id, doc["title"], doc["source"], doc["text"])
    except Exception as e:
        raise HTTPException(500, f"Indexing failed: {e}")
        
    # Update Mongo
    db.col("knowledge_documents").update_one({"document_id": doc_id}, {"$set": {
        "approval_status": "approved", 
        "reviewed_by": action.reviewer,
        "reviewed_at": now_iso(),
        "indexed_chunks": chunks
    }})
    
    db.col("knowledge_reviews").insert_one({
        "review_id": new_id("rev"),
        "document_id": doc_id,
        "decision": "approved",
        "reviewer": action.reviewer,
        "timestamp": now_iso()
    })
    
    return {"status": "approved", "chunks_indexed": chunks}

@router.post("/{doc_id}/reject")
def reject_document(doc_id: str, action: ReviewAction):
    doc = db.col("knowledge_documents").find_one({"document_id": doc_id})
    if not doc:
        raise HTTPException(404, "Document not found")
        
    db.col("knowledge_documents").update_one({"document_id": doc_id}, {"$set": {
        "approval_status": "rejected",
        "reviewed_by": action.reviewer,
        "rejection_reason": action.reason,
        "reviewed_at": now_iso()
    }})
    
    db.col("knowledge_reviews").insert_one({
        "review_id": new_id("rev"),
        "document_id": doc_id,
        "decision": "rejected",
        "reason": action.reason,
        "reviewer": action.reviewer,
        "timestamp": now_iso()
    })
    
    return {"status": "rejected"}

@router.post("/search")
def search_knowledge(q: SearchQuery):
    # Only searches approved docs (because LanceDB only has approved)
    results = rag.search(q.query)
    return {"results": results}

@router.post("/external-search")
def external_search(q: SearchQuery):
    """Fetches from PubMed and puts into Review Queue."""
    results = pubmed.search_and_fetch(q.query)
    added = []
    for r in results:
        doc_id = new_id("pubmed")
        db.col("knowledge_documents").insert_one({
            "document_id": doc_id,
            "title": r["title"],
            "source": r["source"],
            "text": r["abstract"],
            "publication_date": r["publication_date"],
            "approval_status": "pending",
            "created_at": now_iso()
        })
        added.append(doc_id)
    return {"retrieved": len(added), "document_ids": added}