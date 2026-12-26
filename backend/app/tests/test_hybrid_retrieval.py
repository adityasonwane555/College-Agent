"""
BUDDY AI 2.0 — Hybrid Retrieval & Fusion Tests
Verifies that SQL structured queries, FTS5 full-text keyword search,
and local vector similarity combine effectively via Reciprocal Rank Fusion.
"""

from app.documents.hybrid_retrieval import retrieve_structured_facts, hybrid_search, build_citations
from app.documents.vector_store import LocalMultilingualVectorizer
import numpy as np


def test_structured_facts_retrieval():
    facts = retrieve_structured_facts("When is the robotics event?")
    assert len(facts) >= 1
    assert "APCOER Robotics Innovation Day 2026" in facts[0]["content"]
    assert facts[0]["is_authoritative"] is True


def test_multilingual_vectorizer_similarity():
    vectorizer = LocalMultilingualVectorizer()

    # English semantic proximity
    v_comp1 = np.array(vectorizer.embed_text("Computer Engineering Department Labs"), dtype=np.float32)
    v_comp2 = np.array(vectorizer.embed_text("Computers and coding laboratory in college"), dtype=np.float32)
    v_food = np.array(vectorizer.embed_text("Cafeteria food menu snacks"), dtype=np.float32)

    sim_comp = float(np.dot(v_comp1, v_comp2))
    sim_food = float(np.dot(v_comp1, v_food))
    assert sim_comp > sim_food

    # Marathi (Devanagari) vectorization
    v_marathi1 = np.array(vectorizer.embed_text("अभियांत्रिकी महाविद्यालय प्रवेश"), dtype=np.float32)
    v_marathi2 = np.array(vectorizer.embed_text("महाविद्यालयीन शिक्षण"), dtype=np.float32)
    assert np.linalg.norm(v_marathi1) > 0.99
    assert float(np.dot(v_marathi1, v_marathi2)) > 0.0


def test_hybrid_search_fusion():
    results = hybrid_search("Robotics Innovation Day Main Auditorium", top_k=3)
    assert len(results) >= 1
    citations = build_citations(results)
    assert len(citations) >= 1
    assert citations[0].source is not None
    assert citations[0].snippet is not None


def test_retrieval_metrics_and_confidence():
    from backend.app.documents.hybrid_retrieval import has_sufficient_confidence
    from backend.app.documents.retrieval import is_search_query_relevant, calculate_retrieval_metrics

    assert has_sufficient_confidence([{"fusion_score": 0.45}], min_score=0.1) is True
    assert has_sufficient_confidence([], min_score=0.1) is False
    assert is_search_query_relevant("Robotics Innovation Day") is True
    assert is_search_query_relevant("a an the") is False

    metrics = calculate_retrieval_metrics([
        {"source": "guide.pdf", "relevance_score": 0.9},
        {"source": "faq.txt", "relevance_score": 0.5},
    ])
    assert metrics["result_count"] == 2
    assert metrics["max_score"] == 0.9




def test_calculate_retrieval_metrics_empty():
    from app.documents.retrieval import calculate_retrieval_metrics
    m = calculate_retrieval_metrics([])
    assert m["result_count"] == 0
    assert m["distinct_sources"] == []


def test_vectorizer_embed_batch():
    from app.documents.vector_store import LocalMultilingualVectorizer
    v = LocalMultilingualVectorizer()
    batch = v.embed_batch(["hello", "world"])
    assert len(batch) == 2
    assert len(batch[0]) == 128


def test_get_retrieval_stats_populated():
    from app.documents.hybrid_retrieval import get_retrieval_stats
    items = [
        {"retrieval_method": "fts", "fusion_score": 0.4},
        {"retrieval_method": "vector", "fusion_score": 0.6},
        {"retrieval_method": "fts", "fusion_score": 0.8},
    ]
    stats = get_retrieval_stats(items)
    assert stats["total"] == 3
    assert stats["methods"]["fts"] == 2
    assert stats["methods"]["vector"] == 1


def test_vectorizer_empty_text():
    from app.documents.vector_store import LocalMultilingualVectorizer
    vec = LocalMultilingualVectorizer().embed_text("   ")
    assert len(vec) == 128
    assert all(v == 0.0 for v in vec)


def test_calculate_score_positive_match():
    from app.documents.retrieval import calculate_score
    s1 = calculate_score(["library"], "library hours and library rules")
    s2 = calculate_score(["library"], "canteen menu")
    assert s1 > s2


def test_has_sufficient_confidence_threshold():
    from app.documents.hybrid_retrieval import has_sufficient_confidence
    assert has_sufficient_confidence([{"fusion_score": 0.05}], min_score=0.2) is False
    assert has_sufficient_confidence([{"fusion_score": 0.25}], min_score=0.2) is True


def test_is_search_query_relevant_blank():
    from app.documents.retrieval import is_search_query_relevant
    assert is_search_query_relevant("") is False
    assert is_search_query_relevant("   ") is False
