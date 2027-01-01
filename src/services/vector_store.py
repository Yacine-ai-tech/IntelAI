"""Pluggable vector store for IntelAI RAG.

Selected at runtime via ``VECTOR_STORE`` (env):

  * ``memory``   — no persistent store; the in-process hybrid path (BM25 + in-memory dense)
                   in ``hybrid_retrieval`` handles dense retrieval. ``get_vector_store()``
                   returns ``None`` and callers keep their existing behaviour. (default)
  * ``chroma``   — ChromaDB persistent client (the dev default per STRATEGY).
  * ``pgvector`` — Postgres + the ``vector`` extension; runs on the existing database (prod).
  * ``qdrant``   — a Qdrant server, configured via ``QDRANT_URL`` / ``QDRANT_API_KEY`` (prod).

Every backend embeds documents with ``EMBEDDING_MODEL`` (sentence-transformers) and supports
``upsert(docs)`` + ``query(text, n)``. ``vector_store_retrieve()`` fuses the store's dense
hits with BM25 (RRF) and applies the configured reranker.

When Qdrant is configured, connection and retrieval failures are errors; callers must not
silently replace persistent retrieval with an in-process index.
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from src.core.config import settings
from src.core.logger import get_logger

log = get_logger(__name__)

Doc = Dict[str, Any]  # {doc_id, title, content, source, category?}

def _embedder():
    from src.services.hybrid_retrieval import load_local_embedder
    return load_local_embedder(settings.EMBEDDING_MODEL)


def _embed(texts: List[str]):
    """Same explicit local|remote contract as hybrid_retrieval.py's _encode() — no
    silent multi-provider fallback chain. remote dispatches on EMBED_URL's own shape
    (HF vs. the generic self-hosted contract), same as there; INFERENCE_TOKEN is the
    credential for whichever endpoint is configured. Raises on failure rather than
    quietly trying another provider — a silent swap changes retrieval quality and
    hides a misconfigured or down host.

    Chunks into EMBED_BATCH_SIZE-sized calls for the remote path — a bulk reindex
    passes hundreds of documents in one call, and asking a remote host to embed all
    of them in a single request can outlast EMBED_TIMEOUT even though each individual
    document would embed quickly."""
    provider = (os.environ.get("EMBEDDING_PROVIDER", "").strip().lower()
                or ("remote" if os.environ.get("INFERENCE_MODE", "remote").strip().lower() == "remote"
                    else "local"))
    if provider == "remote" and len(texts) > 1:
        batch_size = int(os.environ.get("EMBED_BATCH_SIZE", "32"))
        if len(texts) > batch_size:
            import numpy as np
            chunks = [_embed_batch(texts[i:i + batch_size]) for i in range(0, len(texts), batch_size)]
            return np.concatenate(chunks, axis=0)
    return _embed_batch(texts)


def _embed_batch(texts: List[str]):
    import numpy as np
    provider = (os.environ.get("EMBEDDING_PROVIDER", "").strip().lower()
                or ("remote" if os.environ.get("INFERENCE_MODE", "remote").strip().lower() == "remote"
                    else "local"))

    if provider == "local":
        from src.services.hybrid_retrieval import encode_local_embeddings
        vecs = encode_local_embeddings(
            _embedder(),
            list(texts),
            batch_size=max(1, int(os.environ.get("EMBED_BATCH_SIZE", "16"))),
        )
        return np.asarray(vecs, dtype="float32")

    if provider != "remote":
        raise RuntimeError(f"EMBEDDING_PROVIDER must be 'local' or 'remote', got {provider!r}")

    remote = os.environ.get("EMBED_URL", "").strip() or os.environ.get("EMBEDDING_ENDPOINT", "").strip()
    if not remote:
        raise RuntimeError("EMBEDDING_PROVIDER=remote but neither EMBED_URL nor EMBEDDING_ENDPOINT is set")
    import time
    import urllib.error
    import urllib.request, json as _json
    h = {"Content-Type": "application/json", "User-Agent": "IntelAI/1.0"}
    tk = os.environ.get("INFERENCE_TOKEN", "").strip()
    if tk:
        h["Authorization"] = "Bearer " + tk
    timeout = float(os.environ.get("EMBED_TIMEOUT", "30"))

    # A self-hosted remote embed host can be up and still fail an occasional request.
    # A single unretried attempt would turn that transient failure into a hard reindex
    # failure for the whole batch, so retry a few times with backoff — a persistently
    # broken host still raises after all attempts fail.
    attempts = int(os.environ.get("EMBED_RETRY_ATTEMPTS", "4"))
    backoffs = [3, 8, 20, 20][:attempts]
    last_exc: Optional[Exception] = None
    for attempt, wait in enumerate(backoffs):
        try:
            if "huggingface.co" in remote:
                body = _json.dumps({"inputs": list(texts)}).encode()
                req = urllib.request.Request(remote, data=body, headers=h)
                res = _json.loads(urllib.request.urlopen(req, timeout=timeout).read())
                arr = np.asarray(res, dtype="float32")
                if arr.ndim == 3:  # per-token vectors from a plain feature-extraction pipeline
                    arr = arr.mean(axis=1)
                return arr

            body = _json.dumps({"texts": list(texts)}).encode()
            endpoint = remote if remote.endswith("/embed") else remote.rstrip("/") + "/embed"
            req = urllib.request.Request(endpoint, data=body, headers=h)
            res = _json.loads(urllib.request.urlopen(req, timeout=timeout).read())
            vecs = res.get("embeddings")
            if not (isinstance(vecs, list) and len(vecs) == len(texts)):
                raise RuntimeError(f"remote embed host returned {len(vecs) if isinstance(vecs, list) else type(vecs)} vectors for {len(texts)} texts")
            return np.asarray(vecs, dtype="float32")
        except (urllib.error.URLError, TimeoutError) as e:
            last_exc = e
            if attempt < len(backoffs) - 1:
                log.warning("remote embed attempt %d/%d failed (%s) — retrying in %ds",
                            attempt + 1, len(backoffs), e, wait)
                time.sleep(wait)
    raise RuntimeError(f"remote embed host failed after {len(backoffs)} attempts: {last_exc}") from last_exc

def _dim() -> int:
    provider = os.environ.get("EMBEDDING_PROVIDER", "hf").lower()
    if provider in ("cohere", "hf", "remote"):
        return 1024 # embed-english-v3.0 / bge-m3 dense dim — the portfolio's default embed model
    emb = _embedder()
    getter = getattr(emb, "get_embedding_dimension", None) or emb.get_sentence_embedding_dimension
    return int(getter())


# ── Backends ──────────────────────────────────────────────────────────────────
class ChromaVectorStore:
    name = "chroma"

    def __init__(self):
        import chromadb
        self.client = chromadb.PersistentClient(path=settings.CHROMA_DB_PATH)
        self.col = self.client.get_or_create_collection(
            settings.CHROMA_COLLECTION, metadata={"hnsw:space": "cosine"}
        )

    @staticmethod
    def _owner_meta(d: Doc) -> Dict[str, str]:
        """Owner/scope fields stamped on every point so retrieval can be filtered
        (and post-filtered) by owner instead of trusting fuzzy title/content match —
        two users' docs with identical titles used to collide and leak across scopes."""
        return {"doc_id": str(d.get("doc_id", "")),
                "owner_user_id": str(d.get("owner_user_id") or "")}

    def upsert(self, docs: List[Doc]) -> int:
        if not docs:
            return 0
        embs = _embed([d["content"] for d in docs]).tolist()
        self.col.upsert(
            ids=[str(d["doc_id"]) for d in docs],
            embeddings=embs,
            documents=[d["content"] for d in docs],
            metadatas=[{"title": d.get("title", ""), "source": d.get("source", ""),
                        "category": d.get("category", ""), **self._owner_meta(d)} for d in docs],
        )
        return len(docs)

    def query(self, text: str, n: int = 10, owner_user_id: Optional[str] = None,
              strict: bool = False, apply_owner_filter: bool = False) -> List[Doc]:
        where = None
        if apply_owner_filter:
            # Same contract as get_knowledge_docs(): non-strict sees global rows
            # (owner_user_id == "") plus the requester's own; strict (sandbox) sees
            # only the requester's own points.
            if strict:
                where = {"owner_user_id": owner_user_id or ""}
            else:
                where = {"$or": [{"owner_user_id": ""},
                                 {"owner_user_id": owner_user_id or ""}]}
        res = self.col.query(query_embeddings=_embed([text]).tolist(), n_results=n, where=where)
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        out: List[Doc] = []
        for i, doc in enumerate(docs):
            m = metas[i] if i < len(metas) else {}
            dist = dists[i] if i < len(dists) else 1.0
            out.append({"doc_id": m.get("doc_id", ""), "owner_user_id": m.get("owner_user_id", "") or None,
                        "title": m.get("title", ""), "content": doc,
                        "source": m.get("source", ""), "score": 1.0 - float(dist)})
        return out

    def count(self) -> int:
        return self.col.count()

    def reset(self) -> None:
        """Drop + recreate the collection — see QdrantVectorStore.reset()'s docstring
        for why this matters: without it, reindex(force=True) silently no-ops here too,
        and upsert()'s add/update-by-id never removes a point whose document was
        deleted from Postgres."""
        self.client.delete_collection(settings.CHROMA_COLLECTION)
        self.col = self.client.get_or_create_collection(
            settings.CHROMA_COLLECTION, metadata={"hnsw:space": "cosine"}
        )


class PgVectorStore:
    name = "pgvector"

    def __init__(self):
        from pgvector.psycopg import register_vector  # noqa: F401 — import-checks availability
        from src.services.pg_store import _get_conn
        self._register = register_vector
        self._get_conn = _get_conn
        self.dim = _dim()
        conn = _get_conn()
        try:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS doc_vectors ("
                f"doc_id TEXT PRIMARY KEY, title TEXT, content TEXT, source TEXT, "
                f"category TEXT, owner_user_id TEXT, embedding vector({self.dim}))"
            )
            # Idempotent migration for tables created before owner scoping existed —
            # without it every row reads as ownerless and the retrieval-time owner
            # filter would silently drop the entire index.
            conn.execute("ALTER TABLE doc_vectors ADD COLUMN IF NOT EXISTS owner_user_id TEXT")
            conn.commit()
        finally:
            conn.close()

    def _conn(self):
        c = self._get_conn()
        self._register(c)
        return c

    def upsert(self, docs: List[Doc]) -> int:
        if not docs:
            return 0
        embs = _embed([d["content"] for d in docs])
        conn = self._conn()
        try:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO doc_vectors (doc_id, title, content, source, category, owner_user_id, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (doc_id) DO UPDATE SET title=EXCLUDED.title, "
                    "content=EXCLUDED.content, source=EXCLUDED.source, owner_user_id=EXCLUDED.owner_user_id, "
                    "embedding=EXCLUDED.embedding",
                    [(str(d["doc_id"]), d.get("title", ""), d["content"], d.get("source", ""),
                      d.get("category", ""), d.get("owner_user_id") or None, embs[i]) for i, d in enumerate(docs)],
                )
            conn.commit()
        finally:
            conn.close()
        return len(docs)

    def query(self, text: str, n: int = 10, owner_user_id: Optional[str] = None,
              strict: bool = False, apply_owner_filter: bool = False) -> List[Doc]:
        q = _embed([text])[0]
        sql = "SELECT doc_id, title, content, source, owner_user_id, 1 - (embedding <=> %s) AS score FROM doc_vectors"
        params: List[Any] = [q]
        if apply_owner_filter:
            # Same contract as get_knowledge_docs(): non-strict sees global rows
            # (owner_user_id IS NULL) plus the requester's own; strict (sandbox)
            # sees only the requester's own points.
            if strict:
                sql += " WHERE owner_user_id = %s"
            else:
                sql += " WHERE (owner_user_id IS NULL OR owner_user_id = %s)"
            params.append(owner_user_id)
        sql += " ORDER BY embedding <=> %s LIMIT %s"
        params += [q, n]
        conn = self._conn()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return [{"doc_id": r["doc_id"], "owner_user_id": r["owner_user_id"],
                 "title": r["title"], "content": r["content"], "source": r["source"],
                 "score": float(r["score"])} for r in rows]

    def count(self) -> int:
        conn = self._get_conn()
        try:
            return int(conn.execute("SELECT count(*) AS c FROM doc_vectors").fetchone()["c"])
        finally:
            conn.close()

    def reset(self) -> None:
        """Drop + recreate the table at the CURRENT embedding dimension. Fixes a dimension
        mismatch (e.g. table built with 1024-d vectors but the active model is 384-d)."""
        conn = self._get_conn()
        try:
            conn.execute("DROP TABLE IF EXISTS doc_vectors")
            conn.execute(
                f"CREATE TABLE doc_vectors ("
                f"doc_id TEXT PRIMARY KEY, title TEXT, content TEXT, source TEXT, "
                f"category TEXT, owner_user_id TEXT, embedding vector({self.dim}))"
            )
            conn.commit()
        finally:
            conn.close()


class QdrantVectorStore:
    name = "qdrant"

    def __init__(self):
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams
        if not settings.QDRANT_URL:
            raise RuntimeError("QDRANT_URL not set")
        self.client = QdrantClient(
            url=settings.QDRANT_URL,
            api_key=settings.QDRANT_API_KEY or None,
            timeout=float(os.getenv("QDRANT_TIMEOUT", "8")),
        )
        self.coll = settings.QDRANT_COLLECTION
        self.dim = _dim()
        if not self.client.collection_exists(self.coll):
            try:
                self.client.create_collection(
                    self.coll,
                    vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
                )
            except Exception:
                # Concurrent app startup can race between collection_exists() and
                # create_collection(). Accept the race only if the collection now exists.
                if not self.client.collection_exists(self.coll):
                    raise

    @staticmethod
    def _pid(doc_id: str) -> int:
        import hashlib
        return int(hashlib.md5(str(doc_id).encode()).hexdigest()[:15], 16)

    def upsert(self, docs: List[Doc]) -> int:
        from qdrant_client.models import PointStruct
        if not docs:
            return 0
        embs = _embed([d["content"] for d in docs])
        pts = [PointStruct(
            id=self._pid(d["doc_id"]), vector=embs[i].tolist(),
            payload={"doc_id": str(d.get("doc_id", "")),
                     "owner_user_id": str(d.get("owner_user_id") or ""),
                     "title": d.get("title", ""), "content": d["content"],
                     "source": d.get("source", ""), "category": d.get("category", "")},
        ) for i, d in enumerate(docs)]
        self.client.upsert(self.coll, points=pts)
        return len(docs)

    def query(self, text: str, n: int = 10, owner_user_id: Optional[str] = None,
              strict: bool = False, apply_owner_filter: bool = False) -> List[Doc]:
        vec = _embed([text])[0].tolist()
        query_filter = None
        if apply_owner_filter:
            # Same contract as get_knowledge_docs(): non-strict sees global points
            # (owner_user_id == "") plus the requester's own; strict (sandbox) sees
            # only the requester's own points.
            from qdrant_client.models import FieldCondition, Filter, MatchValue
            owner = owner_user_id or ""
            if strict:
                query_filter = Filter(must=[FieldCondition(key="owner_user_id", match=MatchValue(value=owner))])
            else:
                query_filter = Filter(should=[
                    FieldCondition(key="owner_user_id", match=MatchValue(value="")),
                    FieldCondition(key="owner_user_id", match=MatchValue(value=owner)),
                ])
        if hasattr(self.client, "query_points"):  # qdrant-client >= 1.10 (search() is deprecated)
            pts = self.client.query_points(
                collection_name=self.coll, query=vec, limit=n, query_filter=query_filter,
            ).points
        else:
            pts = self.client.search(
                collection_name=self.coll, query_vector=vec, limit=n, query_filter=query_filter,
            )
        return [{"doc_id": p.payload.get("doc_id", ""),
                 "owner_user_id": p.payload.get("owner_user_id", "") or None,
                 "title": p.payload.get("title", ""), "content": p.payload.get("content", ""),
                 "source": p.payload.get("source", ""), "score": float(p.score)} for p in pts]

    def delete_by_doc_ids(self, doc_ids: List[str]) -> int:
        """Delete points whose doc_id hashes to a stored point id — used by the
        sandbox wipe path. Missing ids are ignored by Qdrant."""
        if not doc_ids:
            return 0
        self.client.delete(self.coll, points=[self._pid(d) for d in doc_ids])
        return len(doc_ids)

    def count(self) -> int:
        return int(self.client.count(self.coll).count)

    def reset(self) -> None:
        """Drop + recreate the collection. reindex(force=True) calls this (when the
        backend has reset()), because upsert() only adds/updates by doc_id and never
        deletes, so points for documents removed from Postgres would otherwise stay
        retrievable."""
        from qdrant_client.models import Distance, VectorParams
        if self.client.collection_exists(self.coll):
            self.client.delete_collection(self.coll)
        self.client.create_collection(
            self.coll, vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE)
        )


# ── Factory (cached) ──────────────────────────────────────────────────────────
_STORE: Any = "unset"
_STORE_LOCK = threading.Lock()
_BACKENDS = {"chroma": ChromaVectorStore, "pgvector": PgVectorStore, "qdrant": QdrantVectorStore}


def get_vector_store():
    """Return the configured backend; fail explicitly if configured Qdrant is unavailable."""
    global _STORE
    if _STORE != "unset":
        return _STORE
    with _STORE_LOCK:
        if _STORE != "unset":
            return _STORE
        kind = settings.VECTOR_STORE
        cls = _BACKENDS.get(kind)
        if cls is None:
            _STORE = None
            return _STORE
        try:
            _STORE = cls()
            log.info("Vector store backend active: %s", kind)
        except Exception as e:
            if kind == "qdrant":
                log.error("Required Qdrant backend '%s' is unavailable: %s", kind, e)
                raise RuntimeError(f"Required Qdrant backend is unavailable: {e}") from e
            log.warning("Vector store '%s' unavailable (%s)", kind, e)
            _STORE = None
    return _STORE


def reset_cache() -> None:
    """Drop the cached backend (used by tests that flip VECTOR_STORE)."""
    global _STORE
    with _STORE_LOCK:
        _STORE = "unset"


def reindex(docs: Optional[List[Doc]] = None, force: bool = False) -> int:
    """Embed + upsert the knowledge base into the configured store. No-op for ``memory``.
    ``force=True`` drops + recreates the store first (rebuilds at the current embedding dim)."""
    vs = get_vector_store()
    if vs is None:
        return 0
    if force and hasattr(vs, "reset"):
        vs.reset()
    if docs is None:
        from src.services.pg_store import get_knowledge_docs
        # all_owners=True: the store is one shared collection embedding the whole
        # corpus, including every visitor's private uploads — vector_store_retrieve()
        # enforces owner scoping afterwards (query-level owner filter + doc_id
        # post-filter against the requester's scoped corpus), not by narrowing what
        # gets indexed here.
        # limit=None is load-bearing: the old default of 2000 silently truncated the
        # corpus to the OLDEST 2000 rows, so reindex() reported success while every
        # newer document stayed absent from dense retrieval.
        df = get_knowledge_docs(all_owners=True, limit=None)
        # This store keeps one embedding per document (not per-chunk, unlike
        # hybrid_retrieval.py's proper chunking) — some real documents in this corpus
        # are 100K+ chars (a 56-page report), and embedding that whole string as one
        # HF request is what actually made a 455-doc reindex outlast every timeout
        # tried so far, not the batch count. Capped to what's actually useful for a
        # single dense vector anyway; the fused chat path still gets full-length
        # chunks from hybrid_retrieval.py separately.
        cap = int(os.getenv("VECTOR_STORE_CONTENT_CHARS", "4000"))
        docs = [{"doc_id": r.doc_id, "title": r.title, "content": (r.content or "")[:cap],
                 "source": r.source, "category": "",
                 "owner_user_id": getattr(r, "owner_user_id", None)} for r in df.itertuples()]
    n = vs.upsert(docs)
    if n != len(docs):
        raise RuntimeError(f"vector reindex wrote {n} of {len(docs)} documents")
    return n


# ── Fused retrieval (dense store + BM25 + RRF + optional rerank) ───────────────
_BM25_LOCK = threading.Lock()
_BM25_CACHE: Dict[str, Any] = {"sig": None, "bm": None}


def _retrieval_is_decisive(dense: List[Dict[str, Any]], sparse: List[Tuple[str, str]],
                           fused: Dict[str, float], ranked: List[str]) -> bool:
    """True when both searches agree on the top document and it clearly leads the fusion."""
    if os.getenv("RERANK_SKIP_WHEN_DECISIVE", "true").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    if len(ranked) < 2 or not dense or not sparse:
        return False
    margin = float(os.getenv("RERANK_DECISIVE_MARGIN", "0.25"))
    top, second = fused[ranked[0]], fused[ranked[1]]
    if top <= 0 or (top - second) / top < margin:
        return False
    top_dense = f"{dense[0]['title']}{(dense[0]['content'] or '')[:80]}"
    top_sparse = f"{sparse[0][0]}{(sparse[0][1] or '')[:80]}"
    return top_dense == top_sparse == ranked[0]


def _pool_sizes(top_k: int) -> Tuple[int, int, int]:
    """Dense top-N, sparse top-N and rerank pool, from env with the documented
    strategy defaults (dense 50 + BM25 50 -> RRF top-30 -> cross-encoder)."""
    dense_k = max(top_k, int(os.getenv("RETRIEVAL_DENSE_K", "50")))
    sparse_k = max(top_k, int(os.getenv("RETRIEVAL_SPARSE_K", "50")))
    pool = max(int(os.getenv("RERANK_CANDIDATES", "12")), top_k * 3)
    return dense_k, sparse_k, pool


def _bm25_index(titles: List[str], contents: List[str]):
    """BM25 over title-weighted documents, rebuilt only when the corpus changes."""
    import hashlib
    from rank_bm25 import BM25Okapi
    from src.services.hybrid_retrieval import _tokenize

    h = hashlib.blake2b(digest_size=16)
    for t, c in zip(titles, contents):
        h.update(t.encode("utf-8", "ignore"))
        h.update(b"\x00")
        h.update(c.encode("utf-8", "ignore"))
        h.update(b"\x01")
    sig = h.hexdigest()
    with _BM25_LOCK:
        if _BM25_CACHE["sig"] == sig and _BM25_CACHE["bm"] is not None:
            return _BM25_CACHE["bm"]
        corpus = [f"{t}. {t}. {c}" for t, c in zip(titles, contents)]
        bm = BM25Okapi([_tokenize(x) for x in corpus])
        _BM25_CACHE["sig"], _BM25_CACHE["bm"] = sig, bm
        return bm


def vector_store_retrieve(
    query: str, top_k: int = 5, language: Optional[str] = None, rerank_results: bool = True
) -> Optional[List[Tuple[str, str, float]]]:
    """Return ``[(title, content, score)]`` from the persistent store fused with BM25,
    or ``None`` when no persistent store is configured. Configured backend failures raise.

    Pipeline (STRATEGY.md): dense top-N + BM25 top-N -> RRF -> cross-encoder over the
    fused pool. When a retrieval context is bound, each stage reports progress and the
    fused (pre-rerank) ranking is published as the preliminary result; if the context is
    cancelled mid-rerank the fusion ranking is returned flagged ``partial``.
    """
    from src.services.retrieval_progress import (
        RankedHits, RetrievalCancelled, current as _current_ctx, snippet_rows,
    )

    ctx = _current_ctx()
    vs = get_vector_store()
    if vs is None:
        if settings.VECTOR_STORE == "qdrant":
            raise RuntimeError("Required Qdrant backend is unavailable")
        return None
    from src.services.pg_store import get_knowledge_docs
    from src.services.hybrid_retrieval import rerank

    dense_k, sparse_k, cand = _pool_sizes(top_k)
    if ctx:
        ctx.report("searching", done=0, total=0)

    def _key(t: str, c: str) -> str:
        return f"{t}{(c or '')[:80]}"

    # get_knowledge_docs() is scoped to this requester (global + their own uploads) —
    # the store itself is one shared collection indexed with every visitor's private
    # docs (see reindex()'s all_owners=True). Authorization is enforced twice: the
    # backend gets an owner filter at query level (payload WHERE / metadata where /
    # Qdrant Filter — see each backend's query()), and every surviving dense hit is
    # then post-filtered by doc_id membership in this scoped corpus. The old check
    # matched only title + first-80-chars of content, so two users' documents with
    # the same title and opening collided and leaked across scopes.
    # Over-fetch since some raw hits get dropped by the filter below.
    docs = get_knowledge_docs()
    from src.services.pg_store import (
        _demo_session_scoping_enabled, get_request_scope_strict, get_request_scope_user,
    )
    scoping_on = _demo_session_scoping_enabled()
    scope_user = get_request_scope_user()
    scope_strict = get_request_scope_strict()
    # Documents of every language stay eligible (the models are multilingual); documents in
    # the query's language get a modest boost after fusion.
    lang_of: Dict[str, str] = {}
    if language and not docs.empty and "language" in docs.columns:
        lang_of = {
            _key(t, c): str(lg or "en")
            for t, c, lg in zip(docs["title"].tolist(), docs["content"].fillna("").tolist(),
                                docs["language"].tolist())
        }

    allowed = {
        _key(t, c) for t, c in zip(docs["title"].tolist(), docs["content"].fillna("").tolist())
    } if not docs.empty else set()
    # doc_id membership is the authoritative authorization check — it cannot collide
    # the way title+content-prefix matching could. Points written before doc_id was
    # stamped into payloads fall back to the fuzzy key check (they age out on reindex).
    allowed_doc_ids = (
        {str(d) for d in docs["doc_id"].tolist() if d} if not docs.empty and "doc_id" in docs.columns else set()
    )
    titles = docs["title"].tolist() if not docs.empty else []
    contents = docs["content"].fillna("").tolist() if not docs.empty else []

    def _authorized(d: Dict[str, Any]) -> bool:
        doc_id = d.get("doc_id")
        if doc_id:
            return str(doc_id) in allowed_doc_ids
        return _key(d["title"], d["content"]) in allowed

    def _dense() -> List[Dict[str, Any]]:
        raw = vs.query(query, n=dense_k * 3, owner_user_id=scope_user,
                       strict=scope_strict, apply_owner_filter=scoping_on)
        return [d for d in raw if _authorized(d)][:dense_k]

    def _sparse() -> List[Tuple[str, str]]:
        # BM25 side (title weighted 2x, matching the in-process retriever).
        if not titles:
            return []
        try:
            from src.services.hybrid_retrieval import _tokenize
            bm = _bm25_index(titles, contents)
            scores = bm.get_scores(_tokenize(query, drop_stop=True))
            order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:sparse_k]
            return [(titles[i], contents[i]) for i in order]
        except Exception as e:
            if settings.VECTOR_STORE == "qdrant":
                raise RuntimeError("BM25 indexing failed; refusing degraded Qdrant retrieval") from e
            log.warning("BM25 side skipped in vector_store_retrieve: %s", e)
            return []

    # The two searches are independent; run the cheap lexical one while the dense
    # side embeds the query and queries the store.
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_dense = pool.submit(_dense)
        f_sparse = pool.submit(_sparse)
        dense = f_dense.result()
        sparse = f_sparse.result()
    if ctx:
        ctx.check()

    # Reciprocal Rank Fusion, keyed by title + content prefix (stable across both sources).
    K = 60
    fused: Dict[str, float] = {}
    meta: Dict[str, Tuple[str, str]] = {}

    # Prefer the fuller copy of a document's content when both dense (Qdrant, whose
    # embedded copy is capped at VECTOR_STORE_CONTENT_CHARS — see reindex()) and
    # sparse (BM25 over Postgres, always the full content) surface the same doc.
    # _key() only looks at the first 80 chars, so a truncated and an untruncated
    # copy of the same document collide on the same key, so the longer content wins
    # instead of whichever loop assigned meta[k] first.
    for rank, d in enumerate(dense):
        k = _key(d["title"], d["content"])
        fused[k] = fused.get(k, 0.0) + 1.0 / (K + rank + 1)
        if k not in meta or len(d["content"] or "") > len(meta[k][1] or ""):
            meta[k] = (d["title"], d["content"])
    for rank, (t, c) in enumerate(sparse):
        k = _key(t, c)
        fused[k] = fused.get(k, 0.0) + 1.0 / (K + rank + 1)
        if k not in meta or len(c or "") > len(meta[k][1] or ""):
            meta[k] = (t, c)

    if lang_of:
        boost = float(os.getenv("RETRIEVAL_LANGUAGE_BOOST", "1.25"))
        for k in fused:
            if lang_of.get(k) == language:
                fused[k] *= boost

    ranked = sorted(fused, key=lambda k: fused[k], reverse=True)[:cand]
    if not ranked:
        return RankedHits()
    cands = [meta[k] for k in ranked]

    # Cross-encoder reranking is the slowest stage on CPU. When the dense and the lexical
    # searches independently put the same document first, and it leads the fused ranking
    # by a clear margin, the fused order is already decisive and reranking is skipped.
    if _retrieval_is_decisive(dense, sparse, fused, ranked):
        top = ranked[:top_k]
        mx = max((fused[k] for k in top), default=1.0) or 1.0
        hits = RankedHits((meta[k][0], meta[k][1], fused[k] / mx) for k in top)
        if ctx:
            ctx.report("done", done=len(cands), total=len(cands))
        return hits

    top = ranked[:top_k]
    mx = max((fused[k] for k in top), default=1.0) or 1.0
    fusion_rows = [(meta[k][0], meta[k][1], fused[k] / mx) for k in top]
    if ctx:
        ctx.preliminary = fusion_rows
        ctx.report("fused", done=0, total=len(cands), candidates=len(cands),
                   preliminary=snippet_rows(fusion_rows))

    if not rerank_results:
        # Fast path (chat and synchronous search): the fused ranking is final. The
        # cross-encoder refinement is applied by the progressive search job instead.
        return RankedHits(fusion_rows)

    try:
        rr = rerank(query, [c for _, c in cands])
    except RetrievalCancelled:
        hits = RankedHits(fusion_rows)
        hits.partial, hits.stage = True, "fused"
        return hits
    if rr is None and os.getenv("USE_RERANKER", "true").strip().lower() in (
        "1", "true", "yes", "on"
    ):
        raise RuntimeError("Configured reranker failed; refusing degraded Qdrant retrieval")
    if rr:
        idx = sorted(range(len(cands)), key=lambda j: rr[j], reverse=True)[:top_k]
        final = RankedHits((cands[j][0], cands[j][1], float(rr[j])) for j in idx)
    else:
        final = RankedHits(fusion_rows)
    if ctx:
        ctx.report("done", done=len(cands), total=len(cands))
    return final
