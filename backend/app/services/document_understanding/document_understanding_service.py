"""Master Layer 1 Document Understanding Service.

Coordinates page-level semantic analysis using Gemma 4 E2B, disk caching,
high-signal page clustering, and canonical evidence synthesis.
"""

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from loguru import logger

from backend.app.services.tender.tender_section_retriever import PageRecord
from .document_understanding_models import (
    CanonicalEvidenceStore,
    DocumentUnderstandingRequirement,
    PageUnderstandingResult,
    RequirementCategory,
)
from .page_understanding_engine import page_understanding_engine
from .evidence_synthesizer import evidence_synthesizer

CANONICAL_CACHE_DIR = Path("data/cache/document_understanding")
CANONICAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)


class DocumentUnderstandingService:
    """Orchestrates Layer 1 Document Understanding on original tender pages before downstream filtering."""

    def __init__(self):
        self._cache_dir = CANONICAL_CACHE_DIR
        self._memory_cache: Dict[str, CanonicalEvidenceStore] = {}

    def _compute_bundle_hash(self, records: List[PageRecord]) -> str:
        h = hashlib.sha256(b"v2_unlimited|")
        for r in records[:10]:
            h.update(f"{r.filename}:{r.page_number}:{len(r.text)}".encode("utf-8"))
        h.update(str(len(records)).encode("utf-8"))
        return h.hexdigest()[:24]

    def select_informative_pages(self, records: List[PageRecord], max_pages: int = 4) -> List[PageRecord]:
        """Intelligently identifies high-signal substantive pages across key tender dimensions for CPU efficiency."""
        if len(records) <= max_pages:
            return records

        def _is_toc(rec: PageRecord) -> bool:
            txt = rec.text.lower()
            return "table of contents" in txt or "\ncontents\n" in txt or "\nindex\n" in txt or txt.count(".....") > 3 or txt.count(". . .") > 3

        selected_pages: Dict[int, PageRecord] = {}

        # 1. Front page (Page 1) - NIT, Title, Authority, EMD summary
        selected_pages[records[0].page_number] = records[0]

        # 2. Eligibility & PQ substantive section (1 page)
        pq_candidates = [
            r for r in records
            if not _is_toc(r) and any(k in r.text.lower() for k in ("pre-qualification criteria", "eligibility criteria", "qualifying requirements", "minimum eligibility", "turnover of", "annual turnover"))
        ]
        if pq_candidates:
            selected_pages[pq_candidates[0].page_number] = pq_candidates[0]

        # 3. Commercial, Payments & PBG substantive section (1 page)
        comm_candidates = [
            r for r in records
            if not _is_toc(r) and any(k in r.text.lower() for k in ("terms of payment", "payment terms", "performance bank guarantee", "security deposit and release", "liquidated damages"))
        ]
        if comm_candidates:
            selected_pages[comm_candidates[0].page_number] = comm_candidates[0]

        # 4. BOQ & Scope substantive section (1 page)
        boq_candidates = [
            r for r in records
            if not _is_toc(r) and (
                any(k in r.text.lower() for k in ("bill of quantities", "bill of material", "schedule of requirement"))
                or (getattr(r, "standard_section_name", "") == "BILL_OF_QUANTITIES_BOQ")
            )
        ]
        if boq_candidates:
            selected_pages[boq_candidates[0].page_number] = boq_candidates[0]

        # Return sorted by page number
        sorted_pages = [records[p - 1] for p in sorted(selected_pages.keys()) if p <= len(records)]
        return sorted_pages[:max_pages]

    def process_document(
        self,
        document_id: str,
        filename: str,
        records: List[PageRecord],
        force_refresh: bool = False,
    ) -> CanonicalEvidenceStore:
        """Runs Layer 1 Document Understanding across original pages and produces canonical evidence."""
        if not records:
            return CanonicalEvidenceStore(
                document_id=document_id,
                filename=filename,
                total_pages=0,
                file_hash="empty",
            )

        file_hash = self._compute_bundle_hash(records)
        cache_file = self._cache_dir / f"{file_hash}_canonical.json"

        # Check memory cache
        if not force_refresh and file_hash in self._memory_cache:
            return self._memory_cache[file_hash]

        # Check disk cache
        if not force_refresh and cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                store = CanonicalEvidenceStore.model_validate(data)
                self._memory_cache[file_hash] = store
                logger.info(f"[DOC_UNDERSTANDING] Loaded canonical evidence from disk cache for {filename}")
                return store
            except Exception as e:
                logger.warning(f"[DOC_UNDERSTANDING] Failed to read disk cache: {e}")

        logger.info(f"[DOC_UNDERSTANDING] Building CanonicalEvidenceStore for {filename} ({len(records)} pages)...")
        t0 = time.time()

        enable_gemma_pages = os.getenv("ENABLE_GEMMA_PAGE_UNDERSTANDING", "false").lower() in ("true", "1")
        page_results: List[PageUnderstandingResult] = []
        if enable_gemma_pages:
            target_pages = self.select_informative_pages(records)
            for idx, rec in enumerate(target_pages):
                prev_rec = target_pages[idx - 1] if idx > 0 else None
                p_res = page_understanding_engine.analyze_page(
                    record=rec,
                    prev_record=prev_rec,
                    force_refresh=force_refresh,
                )
                page_results.append(p_res)
        else:
            # Fast deterministic indexing across ALL pages (preserves tables, headings, OCR, and page provenance)
            for rec in records:
                tbls = getattr(rec, "tables", None) or []
                sec_name = getattr(rec, "standard_section_name", None) or (rec.headings[0] if getattr(rec, "headings", None) else "GENERAL")
                raw_hdrs = [
                    h.get("title", "") if isinstance(h, dict) else str(h)
                    for h in (getattr(rec, "headings", []) or [])[:10]
                ]
                page_results.append(
                    PageUnderstandingResult(
                        page_number=rec.page_number,
                        filename=rec.filename or filename,
                        page_purpose=sec_name,
                        section_name=sec_name,
                        has_tables=bool(tbls),
                        requirements=[],
                        raw_clauses_detected=[x for x in raw_hdrs if x],
                    )
                )

        # Synthesize into CanonicalEvidenceStore
        store = evidence_synthesizer.synthesize(
            document_id=document_id,
            filename=filename,
            records=records,
            page_results=page_results,
            file_hash=file_hash,
        )

        elapsed = round(time.time() - t0, 2)
        logger.info(
            f"[DOC_UNDERSTANDING] Completed Layer 1 Understanding for {filename} in {elapsed}s: "
            f"{len(store.all_requirements)} requirements extracted ({len(store.get_verified_requirements())} verified, {len(store.conflicts)} conflicts)"
        )

        # Save to disk cache and memory cache
        try:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(store.model_dump(), f, indent=2)
        except Exception as e:
            logger.warning(f"[DOC_UNDERSTANDING] Failed to write canonical cache: {e}")

        self._memory_cache[file_hash] = store
        return store

    understand_document = process_document


document_understanding_service = DocumentUnderstandingService()
