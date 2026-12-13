import datetime
import json
import os
import re
import sqlite3
import tomllib
import numpy as np
import pandas as pd
import streamlit as st
from google import genai

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

try:
    import docx
except Exception:
    docx = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "second_brain.db")

st.set_page_config(page_title="AI Second Brain • Hybrid RAG Vault", page_icon="🧠", layout="wide")

def get_gemini_key() -> str:
    val = ""
    try:
        if "GEMINI_API_KEY" in st.secrets:
            val = str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    if not val:
        local_toml = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
        if os.path.exists(local_toml):
            try:
                with open(local_toml, "rb") as f:
                    val = str(tomllib.load(f).get("GEMINI_API_KEY", "")).strip()
            except Exception:
                pass
    if not val:
        env_v = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_v.startswith("AIza"):
            val = env_v
    return val.strip().strip("'").strip('"')

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT UNIQUE,
            category TEXT DEFAULT 'General',
            chunk_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER,
            title TEXT,
            chunk_index INTEGER,
            content TEXT,
            embedding_json TEXT DEFAULT '[]',
            FOREIGN KEY(doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
        )
        """
    )
    c.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
        USING fts5(chunk_id UNINDEXED, title, content)
        """
    )
    conn.commit()
    return conn

def chunk_text(text: str, chunk_size: int = 850, overlap: int = 150) -> list[str]:
    cleaned = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not cleaned:
        return []
    chunks = []
    start = 0
    while start < len(cleaned):
        end = start + chunk_size
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        start += max(1, chunk_size - overlap)
    return chunks

def extract_file_text(uploaded_file) -> str:
    fname = uploaded_file.name.lower()
    if fname.endswith(".pdf"):
        if PdfReader is None:
            raise Exception("pypdf not installed.")
        reader = PdfReader(uploaded_file)
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if fname.endswith(".docx"):
        if docx is None:
            raise Exception("python-docx not installed.")
        doc_obj = docx.Document(uploaded_file)
        return "\n".join(p.text for p in doc_obj.paragraphs if p.text.strip())
    return uploaded_file.read().decode("utf-8", errors="ignore")

def embed_texts(texts: list[str], api_key: str, batch_size: int = 50) -> list[list[float]]:
    if not api_key or not texts:
        return [[] for _ in texts]
    client = genai.Client(api_key=api_key)
    vectors = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        try:
            resp = client.models.embed_content(model="gemini-embedding-001", contents=batch)
            embs = getattr(resp, "embeddings", None) or []
            if len(embs) == len(batch):
                vectors.extend([list(e.values) for e in embs])
            else:
                vectors.extend([[] for _ in batch])
        except Exception:
            vectors.extend([[] for _ in batch])
    return vectors

def ingest_document(title: str, category: str, raw_text: str, api_key: str) -> int:
    pieces = chunk_text(raw_text)
    if not pieces:
        raise Exception("No readable text found in document.")
    vectors = embed_texts(pieces, api_key)
    conn = get_conn()
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    existing = c.execute("SELECT doc_id FROM documents WHERE title = ?", (title,)).fetchone()
    if existing:
        old_id = existing[0]
        c.execute("DELETE FROM chunks_fts WHERE title = ?", (title,))
        c.execute("DELETE FROM chunks WHERE doc_id = ?", (old_id,))
        c.execute("DELETE FROM documents WHERE doc_id = ?", (old_id,))

    c.execute(
        "INSERT INTO documents (title, category, chunk_count, created_at) VALUES (?, ?, ?, ?)",
        (title, category, len(pieces), now),
    )
    doc_id = c.lastrowid

    for idx, (piece, vec) in enumerate(zip(pieces, vectors)):
        c.execute(
            "INSERT INTO chunks (doc_id, title, chunk_index, content, embedding_json) VALUES (?, ?, ?, ?, ?)",
            (doc_id, title, idx + 1, piece, json.dumps(vec)),
        )
        cid = c.lastrowid
        c.execute("INSERT INTO chunks_fts (chunk_id, title, content) VALUES (?, ?, ?)", (cid, title, piece))

    conn.commit()
    conn.close()
    return len(pieces)

def delete_document(doc_id: int, title: str):
    conn = get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM chunks_fts WHERE title = ?", (title,))
    c.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    c.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
    conn.commit()
    conn.close()

def cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.array(a, dtype=np.float32)
    vb = np.array(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(np.dot(va, vb) / denom) if denom > 0 else 0.0

STOP_WORDS = {"how", "does", "do", "what", "is", "are", "the", "a", "an", "to", "on", "in", "for", "of", "and", "or", "with", "by", "as", "at", "from", "that", "this", "it"}

def hybrid_retrieve(query: str, api_key: str, top_k: int = 6) -> list[dict]:
    conn = get_conn()
    c = conn.cursor()
    rows = c.execute("SELECT chunk_id, title, chunk_index, content, embedding_json FROM chunks").fetchall()
    if not rows:
        conn.close()
        return []

    tokens = [w for w in re.findall(r"[A-Za-z0-9]{3,}", query.lower()) if w not in STOP_WORDS]
    fts_hits = {}
    if tokens:
        safe_q = " OR ".join(tokens)
        try:
            for cid, rank in c.execute("SELECT chunk_id, bm25(chunks_fts) FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 40", (safe_q,)).fetchall():
                fts_hits[int(cid)] = 1.0 / (1.0 + abs(float(rank)))
        except Exception:
            pass
    conn.close()

    q_vecs = embed_texts([query], api_key) if api_key else [[]]
    q_vec = q_vecs[0] if q_vecs else []

    scored = []
    for cid, title, cidx, content, emb_json in rows:
        emb = json.loads(emb_json) if emb_json else []
        sem_score = cosine_sim(q_vec, emb) if q_vec and emb else 0.0
        kw_score = fts_hits.get(int(cid), 0.0)
        low_c = content.lower()
        exact_bonus = sum(0.08 for t in tokens if t in low_c)
        toc_penalty = 0.35 if content.count("....") >= 3 else 0.0
        base = (0.65 * sem_score) + (0.35 * kw_score) if (q_vec and emb) else kw_score
        hybrid_score = max(0.0, base + exact_bonus - toc_penalty)
        scored.append({
            "chunk_id": cid,
            "title": title,
            "chunk_index": cidx,
            "content": content,
            "sem_score": round(sem_score, 3),
            "kw_score": round(kw_score, 3),
            "score": round(hybrid_score, 3),
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


