"""Root Cause Analyzer for tracing tender extraction and consultant failures.

Implements the mandatory 8-stage diagnostic sequence to locate the earliest
pipeline stage where ground truth was dropped or corrupted.
"""

from typing import Any, Dict, List, Optional
from loguru import logger

from .learning_schema import RootCauseType
from backend.app.services.tender.tender_section_retriever import PageRecord
from backend.app.services.rag.structure_chunker import TenderChunk


class RootCauseAnalyzer:
    """Diagnoses the earliest confirmed failure stage for any missing or inaccurate value."""

    def diagnose_failure(
        self,
        field_name: str,
        expected_value: str,
        raw_pages: List[PageRecord],
        chunks: Optional[List[TenderChunk]] = None,
        retrieved_chunk_ids: Optional[List[str]] = None,
        context_text: Optional[str] = None,
        generated_raw_response: Optional[str] = None,
        validator_rejected: bool = False,
    ) -> RootCauseType:
        """Traces the 8 pipeline stages sequentially to find where evidence was lost."""
        if not expected_value or expected_value in ("NOT_FOUND", "Not specified"):
            return RootCauseType.UNKNOWN_ROOT_CAUSE

        target_norm = expected_value.strip().lower()

        # -------------------------------------------------------------
        # Stage 1: PDF Extraction (Check original document pages)
        # -------------------------------------------------------------
        found_in_pages = False
        matching_page_num = None
        for page in raw_pages:
            if target_norm in page.text.lower():
                found_in_pages = True
                matching_page_num = page.page_number
                break

        if not found_in_pages:
            # Check if any pages failed extraction or were unreadable
            unreadable = [p for p in raw_pages if p.extraction_method == "ocr" and p.unreadable_reason]
            if unreadable:
                logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 1 (OCR_FAILURE)")
                return RootCauseType.OCR_FAILURE
            logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 1 (EXTRACTION_FAILURE)")
            return RootCauseType.EXTRACTION_FAILURE

        # -------------------------------------------------------------
        # Stage 2: Preprocessing and Chunking (Check TenderChunk integrity)
        # -------------------------------------------------------------
        matching_chunk_id = None
        if chunks:
            for ch in chunks:
                if target_norm in ch.text.lower():
                    matching_chunk_id = ch.chunk_id
                    break

            if not matching_chunk_id:
                logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 2 (CHUNKING_FAILURE)")
                return RootCauseType.CHUNKING_FAILURE

        # -------------------------------------------------------------
        # Stage 3 & 4: Query Generation and Retrieval
        # -------------------------------------------------------------
        if retrieved_chunk_ids is not None and matching_chunk_id:
            if matching_chunk_id not in retrieved_chunk_ids:
                # Was it due to vocabulary mismatch in query generation?
                query_terms_for_field = self._get_default_terms(field_name)
                # If target text has synonyms not in query terms -> QUERY_GENERATION_FAILURE
                has_synonym_mismatch = any(
                    term not in query_terms_for_field for term in ["emd", "earnest money", "bid security"]
                )
                if has_synonym_mismatch:
                    logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 3 (QUERY_GENERATION_FAILURE)")
                    return RootCauseType.QUERY_GENERATION_FAILURE

                logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 4 (RETRIEVAL_FAILURE)")
                return RootCauseType.RETRIEVAL_FAILURE

        # -------------------------------------------------------------
        # Stage 5: Ranking and Evidence Selection
        # -------------------------------------------------------------
        # (If retrieved in full candidate pool but excluded from top-K)
        # Checked when caller separates candidates from top-selected

        # -------------------------------------------------------------
        # Stage 6: Context Construction (Was it fed to Gemma?)
        # -------------------------------------------------------------
        if context_text is not None:
            if target_norm not in context_text.lower():
                logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 6 (CONTEXT_CONSTRUCTION_FAILURE)")
                return RootCauseType.CONTEXT_CONSTRUCTION_FAILURE

        # -------------------------------------------------------------
        # Stage 7: Model Interpretation
        # -------------------------------------------------------------
        if generated_raw_response is not None:
            if target_norm not in generated_raw_response.lower():
                logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 7 (MODEL_INTERPRETATION_FAILURE)")
                return RootCauseType.MODEL_INTERPRETATION_FAILURE

        # -------------------------------------------------------------
        # Stage 8: Output Validation and Mapping
        # -------------------------------------------------------------
        if validator_rejected:
            logger.debug(f"[ROOT_CAUSE] {field_name}: Failed at Stage 8 (VALIDATION_FAILURE)")
            return RootCauseType.VALIDATION_FAILURE

        if found_in_pages:
            logger.debug(f"[ROOT_CAUSE] {field_name}: Evidence was on Page {matching_page_num} but dropped during retrieval/selection")
            return RootCauseType.RETRIEVAL_FAILURE

        return RootCauseType.UNKNOWN_ROOT_CAUSE

    @staticmethod
    def _get_default_terms(field_name: str) -> List[str]:
        field_lower = field_name.lower()
        if "emd" in field_lower:
            return ["emd", "earnest money deposit", "bid security", "security deposit"]
        if "value" in field_lower or "estimated" in field_lower:
            return ["estimated tender value", "tender cost", "project value", "approximate cost"]
        if "date" in field_lower or "deadline" in field_lower:
            return ["submission end", "bid submission deadline", "opening date", "last date"]
        return [field_lower]


root_cause_analyzer = RootCauseAnalyzer()

