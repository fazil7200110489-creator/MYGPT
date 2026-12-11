"""Hybrid Retrieval Service (BM25 + Semantic Vector Search) for MYGPT.

Implements:
1. BM25Okapi Lexical Search (token-level precision for dates, amounts, codes, numbers).
2. FAISS Dense Vector Search (semantic similarity for conceptual matching).
3. Reciprocal Rank Fusion (RRF) with dynamic intent-aware weighting.
4. Surrounding context window stitching for contiguous clauses.
5. Deduplication and exact source page citation preservation.
6. Resource-safe bounded in-memory BM25 caching with telemetry.
"""

import math
import re
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field
from loguru import logger

try:
    from rank_bm25 import BM25Okapi
except ImportError:
    BM25Okapi = None

from .structure_chunker import TenderChunk
from .tender_vector_index import TenderVectorIndex, tender_index_registry
from backend.app.services.tender_intelligence.resource_monitor import resource_monitor

_MAX_BM25_CACHE_SIZE = 5


class HybridSearchResult(BaseModel):
    """Unified evidence retrieval result with relevance scoring and page provenance."""

    chunk_id: str
    doc_id: Optional[str] = None
    filename: str
    page_number: int
    content_type: str
    section_heading: Optional[str] = None
    clause_number: Optional[str] = None
    text: str
    raw_content: str
    score: float
    retrieval_source: str  # "hybrid_rrf" | "vector_only" | "bm25_only"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class HybridRetriever:
    """Combines BM25 and FAISS vector retrieval using Reciprocal Rank Fusion."""

    def __init__(self, rrf_k: int = 60) -> None:
        self.rrf_k = rrf_k
        self._bm25_cache: "OrderedDict[str, Tuple[Any, List[TenderChunk]]]" = OrderedDict()

    def _tokenize(self, text: str) -> List[str]:
        """Simple, fast lowercase alphanumeric tokenizer for BM25."""
        return re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", text.lower())

    def _get_or_create_bm25(self, doc_hash: str, chunks: List[TenderChunk]) -> Optional[Any]:
        """Caches in-memory BM25Okapi index per document hash, invalidating if chunks changed."""
        expected_fp = TenderVectorIndex.compute_chunk_fingerprint(chunks)
        if doc_hash in self._bm25_cache:
            cached_bm25, cached_chunks = self._bm25_cache[doc_hash]
            if len(cached_chunks) == len(chunks) and TenderVectorIndex.compute_chunk_fingerprint(cached_chunks) == expected_fp:
                self._bm25_cache.move_to_end(doc_hash)
                return cached_bm25
            logger.info(f"[HYBRID_RETRIEVER] BM25 cache invalidated for {doc_hash[:12]} (chunk set changed).")

        if not chunks or BM25Okapi is None:
            return None

    # Dimension-specific semantic queries + target Phase A section types
    _DIMENSION_RETRIEVAL_SPECS: Dict[str, Dict[str, Any]] = {
        "overview_timeline": {
            "query": "notice inviting tender title reference number authority estimated value EMD tender fee bid submission deadline opening date pre-bid meeting delivery period contract duration",
            "section_types": [
                "BASIC_INFORMATION_AND_NOTICE",
                "BID_SUBMISSION_AND_SCHEDULE",
                "BID_DATA_SHEET",
                "TENDER_FEE_AND_EMD",
                "IMPORTANT_DATES",
                "SCOPE_OF_WORK",
            ],
            "top_k": 5,
        },
        "eligibility": {
            "query": "bidder eligibility qualifying requirements annual turnover net worth liquid assets similar work experience completion certificate OEM MAF non-blacklisting consortium startup MSE exemption",
            "section_types": [
                "ELIGIBILITY_AND_QUALIFICATION",
                "FINANCIAL_ELIGIBILITY",
                "TECHNICAL_ELIGIBILITY",
                "PRE_QUALIFICATION_CRITERIA",
                "STARTUP_AND_MSE_EXEMPTIONS",
                "BID_DATA_SHEET",
            ],
            "top_k": 6,
        },
        "technical_scope": {
            "query": "scope of work deliverables installation testing commissioning training handover maintenance AMC SLA uptime response time",
            "section_types": [
                "SCOPE_OF_WORK",
                "SERVICE_LEVEL_AGREEMENTS_AND_WARRANTY",
                "SERVICE_LEVEL_AGREEMENTS",
                "WARRANTY_AND_MAINTENANCE",
                "TECHNICAL_SPECIFICATIONS",
            ],
            "top_k": 5,
        },
        "boq_specs": {
            "query": "bill of quantities BOQ schedule of requirements item quantity unit technical specifications processor memory storage camera NVR OEM make model",
            "section_types": [
                "BILL_OF_QUANTITIES_BOQ",
                "TECHNICAL_SPECIFICATIONS",
                "SCOPE_OF_WORK",
            ],
            "top_k": 6,
        },
        "oem_compliance": {
            "query": "OEM manufacturer authorization form MAF authorized partner channel partner compliance matrix technical compliance certificate ISO",
            "section_types": [
                "ELIGIBILITY_AND_QUALIFICATION",
                "TECHNICAL_SPECIFICATIONS",
                "FORMS_TEMPLATES_AND_DECLARATIONS",
                "CONTRACTUAL_AND_LEGAL_TERMS",
            ],
            "top_k": 4,
        },
        "commercial_financial": {
            "query": "EMD earnest money deposit tender fee empanelment fee performance bank guarantee PBG contract performance security deposit retention payment terms milestone advance taxes GST",
            "section_types": [
                "COMMERCIAL_AND_FINANCIAL_TERMS",
                "COMMERCIAL_CONDITIONS",
                "TENDER_FEE_AND_EMD",
                "PAYMENT_MILESTONES",
                "PERFORMANCE_SECURITY",
                "GENERAL_CONDITIONS_OF_CONTRACT",
                "SPECIAL_CONDITIONS_OF_CONTRACT",
                "BID_DATA_SHEET",
            ],
            "top_k": 6,
        },
        "contractual_legal": {
            "query": "liquidated damages penalty delay warranty defects liability termination dispute resolution arbitration jurisdiction force majeure indemnity limitation of liability",
            "section_types": [
                "CONTRACTUAL_AND_LEGAL_TERMS",
                "CONTRACT_AND_LEGAL_CONDITIONS",
                "GENERAL_CONDITIONS_OF_CONTRACT",
                "SPECIAL_CONDITIONS_OF_CONTRACT",
                "PENALTIES_AND_LIQUIDATED_DAMAGES",
                "WARRANTY_AND_MAINTENANCE",
            ],
            "top_k": 6,
        },
        "evaluation_award": {
            "query": "evaluation criteria award methodology L1 QCBS technical score qualifying marks bid validity reverse auction",
            "section_types": [
                "EVALUATION_AND_AWARD_CRITERIA",
                "BID_DATA_SHEET",
                "CONTRACTUAL_AND_LEGAL_TERMS",
                "COMMERCIAL_AND_FINANCIAL_TERMS",
            ],
            "top_k": 4,
        },
    }

    def retrieve_for_dimension(
        self,
        doc_hash: str,
        dimension: str,
        chunks: Optional[List[TenderChunk]] = None,
        structure_index: Optional[Any] = None,
        top_k: Optional[int] = None,
    ) -> List[HybridSearchResult]:
        """Retrieves deduplicated, section-aware evidence for a specific tender dimension,
        resolving any referenced GCC/SCC/ITB clauses in the retrieved chunks."""
        spec = self._DIMENSION_RETRIEVAL_SPECS.get(dimension)
        if not spec:
            return self.search(doc_hash=doc_hash, query=dimension, chunks=chunks, top_k=top_k or 5, exclude_non_substantive=True)

        eff_k = top_k or spec["top_k"]
        # 1. Section-scoped search first
        scoped = self.search(
            doc_hash=doc_hash,
            query=spec["query"],
            chunks=chunks,
            top_k=eff_k,
            section_types=spec["section_types"],
            exclude_non_substantive=True,
        )
        # 2. Broad substantive search to catch clauses in unclassified/mixed sections
        broad = self.search(
            doc_hash=doc_hash,
            query=spec["query"],
            chunks=chunks,
            top_k=eff_k,
            section_types=None,
            exclude_non_substantive=True,
        )

        merged: List[HybridSearchResult] = []
        seen_ids: Set[str] = set()
        for r in scoped + broad:
            if r.chunk_id not in seen_ids:
                seen_ids.add(r.chunk_id)
                merged.append(r)
            if len(merged) >= eff_k:
                break

        # 3. Cross-reference resolution: if retrieved chunks cite "Clause X of GCC/SCC/ITB", attach actual clause body
        if structure_index is not None and hasattr(structure_index, "resolve_clause_reference"):
            existing_pages = {r.page_number for r in merged}
            for r in list(merged):
                for m_ref in re.finditer(r"(?:clause|cl\.?)\s*(?:no\.?\s*)?\d+(?:\.\d+)*\s*(?:of\s+(?:gcc|scc|itb))?", r.raw_content, re.I):
                    resolved = structure_index.resolve_clause_reference(m_ref.group(0))
                    if resolved and resolved.get("body") and resolved.get("page_number") not in existing_pages:
                        existing_pages.add(resolved["page_number"])
                        merged.append(
                            HybridSearchResult(
                                chunk_id=f"resolved_{resolved.get('scope', 'CL')}_{resolved.get('clause_number')}_p{resolved['page_number']}",
                                doc_id=r.doc_id,
                                filename=r.filename,
                                page_number=int(resolved["page_number"]),
                                content_type="clause",
                                section_heading=resolved.get("section_name") or f"{resolved.get('scope', 'Clause')} {resolved.get('clause_number')}",
                                clause_number=str(resolved.get("clause_number") or ""),
                                text=resolved["body"],
                                raw_content=resolved["body"],
                                score=0.99,
                                retrieval_source="clause_reference_map",
                                metadata={"resolved_from": m_ref.group(0)},
                            )
                        )
                        if len(merged) >= eff_k + 3:
                            break
                if len(merged) >= eff_k + 3:
                    break

        return merged

    def retrieve_all_dimensions(
        self,
        doc_hash: str,
        chunks: Optional[List[TenderChunk]] = None,
        structure_index: Optional[Any] = None,
    ) -> Dict[str, List[HybridSearchResult]]:
        """Executes dimension-specific retrieval across all core consultant dimensions."""
        bundle: Dict[str, List[HybridSearchResult]] = {}
        for dim in self._DIMENSION_RETRIEVAL_SPECS:
            bundle[dim] = self.retrieve_for_dimension(
                doc_hash=doc_hash,
                dimension=dim,
                chunks=chunks,
                structure_index=structure_index,
            )
        return bundle

        t_bm25_start = time.time()
        corpus = [self._tokenize(c.text) for c in chunks]
        bm25 = BM25Okapi(corpus)

        # Bounded LRU eviction
        if len(self._bm25_cache) >= _MAX_BM25_CACHE_SIZE and doc_hash not in self._bm25_cache:
            oldest_key, _ = self._bm25_cache.popitem(last=False)
            logger.info(f"[HYBRID_RETRIEVER] Evicted BM25 cache for {oldest_key[:12]}")

        self._bm25_cache[doc_hash] = (bm25, chunks)
        self._bm25_cache.move_to_end(doc_hash)

        resource_monitor.log_stage(
            stage_name="bm25_indexing",
            start_time=t_bm25_start,
            extra={
                "doc_hash": doc_hash[:12],
                "chunk_count": len(chunks),
                "corpus_size": len(corpus),
            },
        )
        return bm25

    def search(
        self,
        doc_hash: str,
        query: str,
        chunks: Optional[List[TenderChunk]] = None,
        top_k: int = 5,
        content_type: Optional[str] = None,
        min_page: Optional[int] = None,
        max_page: Optional[int] = None,
        expand_context: bool = True,
        section_types: Optional[List[str]] = None,
        exclude_non_substantive: bool = True,
    ) -> List[HybridSearchResult]:
        """Executes Hybrid (BM25 + FAISS Vector) search with Reciprocal Rank Fusion."""
        if not query or not query.strip():
            return []

        t_search_start = time.time()

        # 1. Obtain or Load Vector Index
        vec_index = tender_index_registry.get_or_create(doc_hash, chunks=chunks)
        effective_chunks = vec_index.chunks or chunks or []
        if not effective_chunks:
            return []

        # 2. Vector Search (Top 2 * top_k)
        vector_results: List[Tuple[TenderChunk, float]] = []
        if vec_index.index is not None:
            vector_results = vec_index.search(
                query,
                top_k=top_k * 2,
                content_type=content_type,
                min_page=min_page,
                max_page=max_page,
                section_types=section_types,
                exclude_non_substantive=exclude_non_substantive,
            )

        # 3. BM25 Search (Top 2 * top_k) over the exact same effective_chunks as FAISS
        bm25 = self._get_or_create_bm25(doc_hash, effective_chunks)
        bm25_results: List[Tuple[TenderChunk, float]] = []
        tokens = self._tokenize(query)
        if bm25 is not None and tokens:
            doc_scores = bm25.get_scores(tokens)
            top_indices = sorted(range(len(doc_scores)), key=lambda i: doc_scores[i], reverse=True)
            for idx in top_indices:
                c = effective_chunks[idx]
                sc = float(doc_scores[idx])
                if sc <= 0.0:
                    break
                if exclude_non_substantive and (
                    getattr(c, "is_toc", False) or getattr(c, "is_portal_instruction", False)
                ):
                    continue
                if section_types and getattr(c, "section_type", "CUSTOM_UNCLASSIFIED") not in section_types:
                    continue
                if content_type and c.content_type != content_type:
                    continue
                if min_page and c.page_number < min_page:
                    continue
                if max_page and c.page_number > max_page:
                    continue
                bm25_results.append((c, sc))
                if len(bm25_results) >= top_k * 2:
                    break

        # Fallback lexical overlap if BM25Okapi produced 0 positive scores (e.g. small corpus negative IDF) or rank_bm25 unavailable
        if not bm25_results and tokens:
            q_set = set(tokens)
            scored_fallback: List[Tuple[TenderChunk, float]] = []
            for c in effective_chunks:
                if exclude_non_substantive and (
                    getattr(c, "is_toc", False) or getattr(c, "is_portal_instruction", False)
                ):
                    continue
                if section_types and getattr(c, "section_type", "CUSTOM_UNCLASSIFIED") not in section_types:
                    continue
                if content_type and c.content_type != content_type:
                    continue
                if min_page and c.page_number < min_page:
                    continue
                if max_page and c.page_number > max_page:
                    continue
                c_tokens = set(self._tokenize(c.text))
                overlap = len(q_set & c_tokens)
                if overlap > 0:
                    scored_fallback.append((c, float(overlap) / max(len(q_set), 1)))
            scored_fallback.sort(key=lambda x: x[1], reverse=True)
            bm25_results = scored_fallback[: top_k * 2]

        # 4. Intent-Aware Fusion Weighting
        q_lower = query.lower()
        has_exact_signals = bool(
            re.search(r"\b\d+[\.,\d]*\b", query)
            or any(k in q_lower for k in ("rs.", "inr", "crore", "lakh", "%", "section", "clause"))
        )
        w_bm25 = 0.55 if has_exact_signals else 0.40
        w_vec = 0.45 if has_exact_signals else 0.60

        # 5. Reciprocal Rank Fusion (RRF)
        fused_scores: Dict[str, float] = {}
        chunk_map: Dict[str, TenderChunk] = {}
        source_map: Dict[str, str] = {}

        # Process Vector Rankings
        for rank, (chunk, _) in enumerate(vector_results, start=1):
            cid = chunk.chunk_id
            chunk_map[cid] = chunk
            fused_scores[cid] = fused_scores.get(cid, 0.0) + (w_vec / (self.rrf_k + rank))
            source_map[cid] = "vector"

        # Process BM25 Rankings
        for rank, (chunk, _) in enumerate(bm25_results, start=1):
            cid = chunk.chunk_id
            chunk_map[cid] = chunk
            fused_scores[cid] = fused_scores.get(cid, 0.0) + (w_bm25 / (self.rrf_k + rank))
            if cid in source_map and source_map[cid] == "vector":
                source_map[cid] = "hybrid_rrf"
            else:
                source_map[cid] = "bm25"

        ranked_cids = sorted(fused_scores.keys(), key=lambda c: fused_scores[c], reverse=True)

        # 6. Assemble Final Results & Optional Context Stitching
        final_results: List[HybridSearchResult] = []
        chunks_by_id = {c.chunk_id: c for c in effective_chunks}

        for cid in ranked_cids[:top_k]:
            target_chunk = chunk_map[cid]
            assembled_text = target_chunk.text
            assembled_raw = target_chunk.raw_content

            # Expand surrounding context for clauses if requested
            if expand_context and target_chunk.content_type == "clause":
                prev_c = chunks_by_id.get(target_chunk.prev_chunk_id or "")
                next_c = chunks_by_id.get(target_chunk.next_chunk_id or "")
                parts = []
                if prev_c and prev_c.page_number == target_chunk.page_number and prev_c.content_type == "clause":
                    parts.append(prev_c.raw_content[:250] + " ...")
                parts.append(assembled_raw)
                if next_c and next_c.page_number == target_chunk.page_number and next_c.content_type == "clause":
                    parts.append("... " + next_c.raw_content[:250])
                assembled_raw = "\n\n".join(parts)

            final_results.append(
                HybridSearchResult(
                    chunk_id=target_chunk.chunk_id,
                    doc_id=target_chunk.doc_id,
                    filename=target_chunk.filename,
                    page_number=target_chunk.page_number,
                    content_type=target_chunk.content_type,
                    section_heading=target_chunk.section_heading,
                    clause_number=target_chunk.clause_number,
                    text=assembled_text,
                    raw_content=assembled_raw,
                    score=round(fused_scores[cid], 5),
                    retrieval_source=source_map.get(cid, "hybrid_rrf"),
                    metadata=target_chunk.metadata,
                )
            )

        resource_monitor.log_stage(
            stage_name="hybrid_retrieval",
            start_time=t_search_start,
            extra={
                "doc_hash": doc_hash[:12],
                "top_k": top_k,
                "vector_candidates": len(vector_results),
                "bm25_candidates": len(bm25_results),
                "fused_results": len(final_results),
            },
        )
        return final_results

    def resolve_clause_reference(
        self,
        doc_hash: str,
        ref_text: str,
        structure_index: Optional[Any] = None,
        chunks: Optional[List[TenderChunk]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolves a clause pointer (e.g. 'Clause 24 of GCC') to its actual body text and page."""
        if structure_index is not None and hasattr(structure_index, "resolve_clause_reference"):
            resolved = structure_index.resolve_clause_reference(ref_text)
            if resolved:
                return resolved

        hits = self.search(
            doc_hash=doc_hash,
            query=ref_text,
            chunks=chunks,
            top_k=3,
            exclude_non_substantive=True,
        )
        if hits:
            top = hits[0]
            return {
                "clause_number": top.clause_number or "",
                "scope": "RAG_FALLBACK",
                "title": top.section_heading or ref_text,
                "page_number": top.page_number,
                "section_name": top.section_heading or "",
                "body": top.raw_content,
            }
        return None

    # Dimension-specific semantic queries + target Phase A section types
    _DIMENSION_RETRIEVAL_SPECS: Dict[str, Dict[str, Any]] = {
        "overview_timeline": {
            "query": "notice inviting tender title reference number authority estimated value EMD tender fee bid submission deadline opening date pre-bid meeting delivery period contract duration",
            "section_types": [
                "BASIC_INFORMATION_AND_NOTICE",
                "BID_SUBMISSION_AND_SCHEDULE",
                "BID_DATA_SHEET",
                "TENDER_FEE_AND_EMD",
                "IMPORTANT_DATES",
                "SCOPE_OF_WORK",
            ],
            "top_k": 5,
        },
        "eligibility": {
            "query": "bidder eligibility qualifying requirements annual turnover net worth liquid assets similar work experience completion certificate OEM MAF non-blacklisting consortium startup MSE exemption",
            "section_types": [
                "ELIGIBILITY_AND_QUALIFICATION",
                "FINANCIAL_ELIGIBILITY",
                "TECHNICAL_ELIGIBILITY",
                "PRE_QUALIFICATION_CRITERIA",
                "STARTUP_AND_MSE_EXEMPTIONS",
                "BID_DATA_SHEET",
            ],
            "top_k": 6,
        },
        "technical_scope": {
            "query": "scope of work deliverables installation testing commissioning training handover maintenance AMC SLA uptime response time",
            "section_types": [
                "SCOPE_OF_WORK",
                "SERVICE_LEVEL_AGREEMENTS_AND_WARRANTY",
                "SERVICE_LEVEL_AGREEMENTS",
                "WARRANTY_AND_MAINTENANCE",
                "TECHNICAL_SPECIFICATIONS",
            ],
            "top_k": 5,
        },
        "boq_specs": {
            "query": "bill of quantities BOQ schedule of requirements item quantity unit technical specifications processor memory storage camera NVR OEM make model",
            "section_types": [
                "BILL_OF_QUANTITIES_BOQ",
                "TECHNICAL_SPECIFICATIONS",
                "SCOPE_OF_WORK",
            ],
            "top_k": 6,
        },
        "oem_compliance": {
            "query": "OEM manufacturer authorization form MAF authorized partner channel partner compliance matrix technical compliance certificate ISO",
            "section_types": [
                "ELIGIBILITY_AND_QUALIFICATION",
                "TECHNICAL_SPECIFICATIONS",
                "FORMS_TEMPLATES_AND_DECLARATIONS",
                "CONTRACTUAL_AND_LEGAL_TERMS",
            ],
            "top_k": 4,
        },
        "commercial_financial": {
            "query": "EMD earnest money deposit tender fee empanelment fee performance bank guarantee PBG contract performance security deposit retention payment terms milestone advance taxes GST",
            "section_types": [
                "COMMERCIAL_AND_FINANCIAL_TERMS",
                "COMMERCIAL_CONDITIONS",
                "TENDER_FEE_AND_EMD",
                "PAYMENT_MILESTONES",
                "PERFORMANCE_SECURITY",
                "GENERAL_CONDITIONS_OF_CONTRACT",
                "SPECIAL_CONDITIONS_OF_CONTRACT",
                "BID_DATA_SHEET",
            ],
            "top_k": 6,
        },
        "contractual_legal": {
            "query": "liquidated damages penalty delay warranty defects liability termination dispute resolution arbitration jurisdiction force majeure indemnity limitation of liability",
            "section_types": [
                "CONTRACTUAL_AND_LEGAL_TERMS",
                "CONTRACT_AND_LEGAL_CONDITIONS",
                "GENERAL_CONDITIONS_OF_CONTRACT",
                "SPECIAL_CONDITIONS_OF_CONTRACT",
                "PENALTIES_AND_LIQUIDATED_DAMAGES",
                "WARRANTY_AND_MAINTENANCE",
            ],
            "top_k": 6,
        },
        "evaluation_award": {
            "query": "evaluation criteria award methodology L1 QCBS technical score qualifying marks bid validity reverse auction",
            "section_types": [
                "EVALUATION_AND_AWARD_CRITERIA",
                "BID_DATA_SHEET",
                "CONTRACTUAL_AND_LEGAL_TERMS",
                "COMMERCIAL_AND_FINANCIAL_TERMS",
            ],
            "top_k": 4,
        },
    }

    def retrieve_for_dimension(
        self,
        doc_hash: str,
        dimension: str,
        chunks: Optional[List[TenderChunk]] = None,
        structure_index: Optional[Any] = None,
        top_k: Optional[int] = None,
    ) -> List[HybridSearchResult]:
        """Retrieves deduplicated, section-aware evidence for a specific tender dimension,
        resolving any referenced GCC/SCC/ITB clauses in the retrieved chunks."""
        spec = self._DIMENSION_RETRIEVAL_SPECS.get(dimension)
        if not spec:
            return self.search(doc_hash=doc_hash, query=dimension, chunks=chunks, top_k=top_k or 5, exclude_non_substantive=True)

        eff_k = top_k or spec["top_k"]
        # 1. Section-scoped search first
        scoped = self.search(
            doc_hash=doc_hash,
            query=spec["query"],
            chunks=chunks,
            top_k=eff_k,
            section_types=spec["section_types"],
            exclude_non_substantive=True,
        )
        # 2. Broad substantive search to catch clauses in unclassified/mixed sections
        broad = self.search(
            doc_hash=doc_hash,
            query=spec["query"],
            chunks=chunks,
            top_k=eff_k,
            section_types=None,
            exclude_non_substantive=True,
        )

        merged: List[HybridSearchResult] = []
        seen_ids: Set[str] = set()
        for r in scoped + broad:
            if r.chunk_id not in seen_ids:
                seen_ids.add(r.chunk_id)
                merged.append(r)
            if len(merged) >= eff_k:
                break

        # 3. Cross-reference resolution: if retrieved chunks cite "Clause X of GCC/SCC/ITB", attach actual clause body
        if structure_index is not None and hasattr(structure_index, "resolve_clause_reference"):
            existing_pages = {r.page_number for r in merged}
            for r in list(merged):
                for m_ref in re.finditer(r"(?:clause|cl\.?)\s*(?:no\.?\s*)?\d+(?:\.\d+)*\s*(?:of\s+(?:gcc|scc|itb))?", r.raw_content, re.I):
                    resolved = structure_index.resolve_clause_reference(m_ref.group(0))
                    if resolved and resolved.get("body") and resolved.get("page_number") not in existing_pages:
                        existing_pages.add(resolved["page_number"])
                        merged.append(
                            HybridSearchResult(
                                chunk_id=f"resolved_{resolved.get('scope', 'CL')}_{resolved.get('clause_number')}_p{resolved['page_number']}",
                                doc_id=r.doc_id,
                                filename=r.filename,
                                page_number=int(resolved["page_number"]),
                                content_type="clause",
                                section_heading=resolved.get("section_name") or f"{resolved.get('scope', 'Clause')} {resolved.get('clause_number')}",
                                clause_number=str(resolved.get("clause_number") or ""),
                                text=resolved["body"],
                                raw_content=resolved["body"],
                                score=0.99,
                                retrieval_source="clause_reference_map",
                                metadata={"resolved_from": m_ref.group(0)},
                            )
                        )
                        if len(merged) >= eff_k + 3:
                            break
                if len(merged) >= eff_k + 3:
                    break

        return merged

    def retrieve_all_dimensions(
        self,
        doc_hash: str,
        chunks: Optional[List[TenderChunk]] = None,
        structure_index: Optional[Any] = None,
    ) -> Dict[str, List[HybridSearchResult]]:
        """Executes dimension-specific retrieval across all core consultant dimensions."""
        bundle: Dict[str, List[HybridSearchResult]] = {}
        for dim in self._DIMENSION_RETRIEVAL_SPECS:
            bundle[dim] = self.retrieve_for_dimension(
                doc_hash=doc_hash,
                dimension=dim,
                chunks=chunks,
                structure_index=structure_index,
            )
        return bundle


# Global singleton retriever instance
hybrid_retriever = HybridRetriever()
