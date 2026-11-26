"""检索（M1.3 / Phase 2a）：支持纯向量（naive）与混合检索（BM25 + dense + RRF）。"""

from __future__ import annotations

from enterprise_kb.config import get_settings
from enterprise_kb.embed import encode, get_client
from enterprise_kb.hybrid import BM25Retriever, rrf_fusion
from enterprise_kb.logging import get_logger

logger = get_logger(__name__)

# 全局 BM25 索引（惰性初始化，从 Qdrant 读全部 chunk text 构建，按 collection 隔离缓存）
_bm25: dict[str, BM25Retriever] = {}

# dense 检索时取多少候选参与 RRF 融合（比最终 top_k 更大，给 BM25 留融合空间）
_FUSION_CANDIDATE_FACTOR = 4


def retrieve(query: str, top_k: int | None = None, collection: str | None = None) -> list[str]:
    """Phase 1 naive：纯 dense 向量 top-k。"""
    settings = get_settings()
    top_k = top_k or settings.retrieval.top_k
    collection = collection or settings.qdrant.collection
    client = get_client()

    query_vec = encode([query])[0]
    hits = client.query_points(
        collection_name=collection,
        query=query_vec,
        limit=top_k,
    )
    return [h.payload["text"] for h in hits.points]


def _get_bm25(collection: str) -> BM25Retriever:
    """惰性构建 BM25 索引（首次调用时从 Qdrant scroll 全部 chunk text，按 collection 缓存）。"""
    global _bm25
    if collection not in _bm25:
        settings = get_settings()
        client = get_client()
        points, _ = client.scroll(
            collection_name=collection,
            limit=10_000,
            with_payload=True,
            with_vectors=False,
        )
        texts = [p.payload["text"] for p in points]
        _bm25[collection] = BM25Retriever(texts)
        logger.info("BM25 索引已构建（%d chunks, collection=%s）", len(texts), collection)
    return _bm25[collection]


def invalidate_bm25(collection: str | None = None) -> None:
    """失效 BM25 缓存（index 新 chunk 后调用，否则新 chunk 进不了 BM25 检索）。"""
    global _bm25
    settings = get_settings()
    collection = collection or settings.qdrant.collection
    _bm25.pop(collection, None)
    logger.info("BM25 缓存已失效 collection=%s", collection)


def _dense_ranked(query: str, top_n: int, collection: str) -> list[str]:
    """dense 向量检索，返回 top-n 文档（按相关度降序）。"""
    settings = get_settings()
    client = get_client()
    query_vec = encode([query])[0]
    hits = client.query_points(
        collection_name=collection,
        query=query_vec,
        limit=top_n,
    )
    return [h.payload["text"] for h in hits.points]


def retrieve_hybrid(query: str, top_k: int | None = None, collection: str | None = None) -> list[str]:
    """Phase 2a 混合检索：dense（Qdrant）+ sparse（BM25）+ RRF 融合。"""
    settings = get_settings()
    top_k = top_k or settings.retrieval.top_k
    collection = collection or settings.qdrant.collection
    candidate_n = top_k * _FUSION_CANDIDATE_FACTOR

    dense_ranked = _dense_ranked(query, candidate_n, collection)
    bm25 = _get_bm25(collection)
    sparse_ranked = bm25.search(query, k=candidate_n)

    fused = rrf_fusion([dense_ranked, sparse_ranked])
    return fused[:top_k]


def retrieve_hybrid_candidates(
    query: str, candidate_n: int | None = None, collection: str | None = None
) -> list[str]:
    """Phase 2b 混合召回：dense + BM25 + RRF，返回候选池（供 rerank 精排）。

    与 retrieve_hybrid 的区别：不截断到 top_k，而是返回完整 RRF 融合结果，
    交给 reranker 精排。候选数用 reranker.top_n（默认 20）。
    """
    settings = get_settings()
    candidate_n = candidate_n or settings.reranker.top_n
    collection = collection or settings.qdrant.collection

    dense_ranked = _dense_ranked(query, candidate_n, collection)
    bm25 = _get_bm25(collection)
    sparse_ranked = bm25.search(query, k=candidate_n)

    fused = rrf_fusion([dense_ranked, sparse_ranked])
    return fused
