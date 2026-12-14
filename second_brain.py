if __name__=="__main__":
    import os, sys
    if not os.environ.get("ST_LAUNCHED"):
        os.environ["ST_LAUNCHED"]="1"
        from streamlit.web import cli as c
        sys.argv=["streamlit","run",__file__,"--server.address","127.0.0.1"]
        sys.exit(c.main())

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

def chunk_text(text: str, chunk_size: int = 2000, overlap: int = 350) -> list[str]:
    cleaned = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not cleaned:
        return []
    # Split cleanly at sentence endings or paragraph breaks so words/sentences are never cut mid-word
    units = [u.strip() for u in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\(•\])|\n\n+", cleaned) if u.strip()]
    chunks = []
    current = []
    curr_len = 0
    for u in units:
        u_len = len(u)
        if current and curr_len + u_len + 1 > chunk_size:
            chunks.append(" ".join(current))
            # Keep trailing sentences up to ~overlap chars for continuity
            overlap_buf = []
            ov_len = 0
            for prev in reversed(current):
                if ov_len + len(prev) + 1 <= overlap:
                    overlap_buf.insert(0, prev)
                    ov_len += len(prev) + 1
                else:
                    break
            current = overlap_buf
            curr_len = ov_len
        current.append(u)
        curr_len += u_len + 1
    if current:
        chunks.append(" ".join(current))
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

STOP_WORDS = {
    "how", "does", "do", "what", "is", "are", "the", "a", "an", "to", "on", "in", "for", "of",
    "and", "or", "with", "by", "as", "at", "from", "that", "this", "it", "when", "where", "which",
    "platoon", "squad", "infantry", "leader", "steps", "criteria", "planning", "considerations",
    "execution", "conducting", "conduct", "explain", "compare", "walk", "through", "exact", "three",
    "primary", "using", "used", "each", "point", "area"
}

def hybrid_retrieve(query: str, api_key: str, top_k: int = 6) -> list[dict]:
    conn = get_conn()
    c = conn.cursor()
    rows = c.execute("SELECT chunk_id, title, chunk_index, content, embedding_json FROM chunks").fetchall()
    if not rows:
        conn.close()
        return []

    all_words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", query.lower())]
    core_tokens = [w for w in all_words if w not in STOP_WORDS] or all_words

    fts_hits = {}
    if core_tokens:
        # 1. Try strict AND across core tactical keywords first
        and_q = " AND ".join(core_tokens[:4])
        try:
            for cid, rank in c.execute("SELECT chunk_id, bm25(chunks_fts) FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 40", (and_q,)).fetchall():
                fts_hits[int(cid)] = 1.5 / (1.0 + abs(float(rank)))
        except Exception:
            pass
        # 2. Supplement with OR if AND had fewer than 6 hits
        if len(fts_hits) < 6:
            or_q = " OR ".join(core_tokens)
            try:
                for cid, rank in c.execute("SELECT chunk_id, bm25(chunks_fts) FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 40", (or_q,)).fetchall():
                    if int(cid) not in fts_hits:
                        fts_hits[int(cid)] = 0.8 / (1.0 + abs(float(rank)))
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
        # High boost for rare core terms (e.g. "ambush", "overwatch", "contact")
        core_hits = sum(1 for t in core_tokens if t in low_c)
        exact_bonus = 0.25 * core_hits
        toc_penalty = 0.60 if content.count("....") >= 3 else 0.0
        base = (0.55 * sem_score) + (0.45 * kw_score) if (q_vec and emb) else kw_score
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
    top_hits = scored[:top_k]

    conn = get_conn()
    c = conn.cursor()
    for h in top_hits:
        neighbors = c.execute(
            "SELECT chunk_index, content FROM chunks WHERE title = ? AND chunk_index IN (?, ?, ?) ORDER BY chunk_index ASC",
            (h["title"], h["chunk_index"] - 1, h["chunk_index"], h["chunk_index"] + 1),
        ).fetchall()
        h["stitched_content"] = "\n\n".join(n[1] for n in neighbors) if neighbors else h["content"]
    conn.close()
    return top_hits

# --- UI ---
conn = get_conn()
docs_df = pd.read_sql_query("SELECT doc_id AS ID, title AS Title, category AS Category, chunk_count AS Chunks, created_at AS Added FROM documents ORDER BY doc_id DESC", conn)
total_chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
conn.close()

api_key = get_gemini_key()

st.title("🧠 Local AI Second Brain • Hybrid RAG Vault")
st.caption("SQLite3 (`second_brain.db`) • FTS5 Full-Text Search + `gemini-embedding-001` Vector Cosine Similarity")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Documents Indexed", len(docs_df))
m2.metric("Knowledge Chunks", total_chunks)
m3.metric("Search Engine", "FTS5 + Vector")
m4.metric("Gemini AI Status", "🟢 Ready" if api_key else "🟡 Offline FTS5 Only")

tab_ask, tab_ingest, tab_vault = st.tabs([
    "💬 Ask Your Second Brain",
    "📥 Ingest PDFs, Docs & Notes",
    "🗄️ Manage Knowledge Vault",
])

with tab_ask:
    question = st.text_input("Ask a question across all your ingested documents and notes:", placeholder="e.g., How does a platoon leader conduct an ambush or react to contact?")
    top_k = st.slider("Context Chunks to Retrieve", min_value=2, max_value=10, value=6)
    if st.button("🔍 Search & Synthesize Answer", type="primary", use_container_width=True) and question.strip():
        if total_chunks == 0:
            st.warning("Your Second Brain is empty! Upload a PDF, Word doc, or note in the 'Ingest' tab first.")
        else:
            with st.spinner("Running Hybrid FTS5 + Vector Cosine Search..."):
                hits = hybrid_retrieve(question.strip(), api_key, top_k=top_k)

            if not hits or hits[0]["score"] <= 0:
                st.info("No matching passages found in your knowledge vault for that query.")
            else:
                if api_key:
                    with st.spinner("Synthesizing grounded answer with Gemini..."):
                        context_block = "\n\n---\n\n".join(
                            f"[Source: {h['title']} | Section/Chunk #{h['chunk_index']}]\n{h.get('stitched_content', h['content'])}" for h in hits
                        )
                        prompt = (
                            "You are an expert Staff Officer and AI Second Brain synthesizing doctrine and reference documents. "
                            "Using ONLY the retrieved context windows below, provide a thorough, crystal-clear, well-structured answer. "
                            "Organize your response with bold headings, numbered sequential steps, and bulleted key details. "
                            "Cite every section inline as [Source: Document Title, Chunk #X]. "
                            "Only state that information is missing if none of the retrieved windows address the topic.\n\n"
                            f"Retrieved Context Windows:\n{context_block}\n\nQuestion: {question.strip()}"
                        )
                        client = genai.Client(api_key=api_key)
                        candidates = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash-lite"]
                        try:
                            live = [
                                m.name.replace("models/", "") for m in client.models.list()
                                if "gemini" in m.name.lower() and not any(x in m.name.lower() for x in ["embedding", "audio", "tts", "imagen", "veo", "aqa"])
                            ]
                            candidates = [m for m in candidates if m in live] + [m for m in live if m not in candidates]
                        except Exception:
                            pass
                        ans = None
                        last_err = None
                        for m_id in candidates[:4]:
                            try:
                                ans = client.models.generate_content(model=m_id, contents=prompt)
                                if ans and ans.text:
                                    break
                            except Exception as ex:
                                last_err = ex
                        if not ans or not ans.text:
                            st.error(f"Model call failed: {last_err}")
                        else:
                            st.markdown("### 💡 Grounded Answer")
                            st.markdown(ans.text)
                else:
                    st.warning("GEMINI_API_KEY not found — showing top keyword matches from SQLite FTS5:")

                st.markdown("### 📚 Retrieved Source Excerpts (Transparent RAG Audit)")
                for h in hits:
                    with st.expander(f"📄 {h['title']} (Chunk #{h['chunk_index']}) — Match Score: {h['score']} (Vector: {h['sem_score']} | Keyword: {h['kw_score']})"):
                        st.write(h["content"])

with tab_ingest:
    c_left, c_right = st.columns(2)
    with c_left:
        st.markdown("#### Upload Documents (PDF, DOCX, TXT, MD)")
        doc_cat = st.selectbox("Category Tag", ["General", "Doctrine / SOPs", "Business / Fleet", "Tech / Code", "Personal Notes"])
        up_files = st.file_uploader("Select File(s)", type=["pdf", "docx", "txt", "md", "py"], accept_multiple_files=True)
        if up_files and st.button("⚡ Index File(s) into Second Brain", type="primary", use_container_width=True):
            for uf in up_files:
                try:
                    with st.spinner(f"Chunking & embedding {uf.name}..."):
                        text_content = extract_file_text(uf)
                        count = ingest_document(uf.name, doc_cat, text_content, api_key)
                        st.success(f"✅ Indexed {uf.name} ({count} chunks stored in second_brain.db)")
                except Exception as ex:
                    st.error(f"Failed on {uf.name}: {ex}")

    with c_right:
        st.markdown("#### Quick Brain Dump / Note")
        note_title = st.text_input("Note Title*", placeholder="e.g., ABOSI Rental Damage Policy")
        note_cat = st.selectbox("Note Category", ["Personal Notes", "Business / Fleet", "Doctrine / SOPs", "Tech / Code", "General"])
        note_body = st.text_area("Paste or Write Knowledge Note*", height=180, placeholder="Write procedures, ideas, meeting notes, or reference checklists...")
        if st.button("💾 Save Note to Second Brain", use_container_width=True):
            if not note_title.strip() or not note_body.strip():
                st.error("Provide both a Note Title and Note Content.")
            else:
                try:
                    with st.spinner("Embedding note into SQLite..."):
                        count = ingest_document(note_title.strip(), note_cat, note_body.strip(), api_key)
                        st.success(f"✅ Saved {note_title.strip()} ({count} chunks)!")
                except Exception as ex:
                    st.error(f"Error saving note: {ex}")

with tab_vault:
    if docs_df.empty:
        st.info("No documents stored yet.")
    else:
        st.dataframe(docs_df, use_container_width=True, hide_index=True)
        del_options = {f"{row['Title']} ({row['Chunks']} chunks)": (int(row["ID"]), row["Title"]) for _, row in docs_df.iterrows()}
        chosen_del = st.selectbox("Select Document to Remove", list(del_options.keys()))
        if st.button("🗑️ Delete Selected Document from Vault"):
            did, dtitle = del_options[chosen_del]
            delete_document(did, dtitle)
            st.warning(f"Removed {dtitle} from Second Brain.")
            st.rerun()
