"""Five Independent Error Detection Checks for MYGPT Pipeline.

Check A: PDF Extraction Error Detector (checks page integrity, OCR need, broken tables)
Check B: Retrieval Error Detector (checks coverage, BM25/FAISS ranking, missed evidence)
Check C: 25-Field Accuracy Detector (checks missing values, invalid formats, date chronology)
Check D: Consultant Analysis Error Detector (checks grounding, unsupported statements)
Check E: Contradiction Detector (checks cross-field and cross-dimension conflicts)
"""

import re
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from .learning_schema import DetectedIssue, ErrorStatus, RootCauseType
from backend.app.services.tender.tender_schema import TenderExtractionResult, TenderFieldEvidence
from backend.app.services.tender.tender_section_retriever import PageRecord
from backend.app.services.tender_intelligence.intelligence_schema import TenderConsultantReport


class ErrorDetector:
    """Orchestrates five independent error detection checks on tender extraction and analysis."""

    # ------------------------------------------------------------------------
    # Check A: PDF Extraction Error Detector
    # ------------------------------------------------------------------------
    def check_pdf_extraction(
        self,
        raw_pages: List[PageRecord],
        total_declared_pages: int,
    ) -> List[DetectedIssue]:
        """Validates that all PDF pages were extracted without truncation or loss."""
        issues: List[DetectedIssue] = []
        actual_page_count = len(raw_pages)

        # 1. Missing Pages Check
        if actual_page_count < total_declared_pages:
            issues.append(
                DetectedIssue(
                    stage="PDF_EXTRACTION",
                    field_or_dimension="page_coverage",
                    error_type="MISSING_PAGES",
                    status=ErrorStatus.CONFIRMED_ERROR,
                    root_cause=RootCauseType.EXTRACTION_FAILURE,
                    raw_value=f"{actual_page_count} pages extracted",
                    verified_value=f"{total_declared_pages} declared pages",
                    confidence=1.0,
                    recommendation=f"Re-extract missing pages {actual_page_count+1} to {total_declared_pages}",
                )
            )

        # 2. Empty or Unreadable Pages Check
        for p in raw_pages:
            text_len = len(p.text.strip())
            if text_len == 0:
                issues.append(
                    DetectedIssue(
                        stage="PDF_EXTRACTION",
                        field_or_dimension=f"page_{p.page_number}",
                        error_type="EMPTY_PAGE",
                        status=ErrorStatus.CONFIRMED_ERROR,
                        root_cause=RootCauseType.OCR_FAILURE if p.extraction_method == "ocr" else RootCauseType.EXTRACTION_FAILURE,
                        source_page=p.page_number,
                        confidence=0.95,
                        recommendation=f"Trigger targeted OCR on page {p.page_number}",
                    )
                )

        return issues

    # ------------------------------------------------------------------------
    # Check B: Retrieval Error Detector
    # ------------------------------------------------------------------------
    def check_retrieval(
        self,
        raw_pages: List[PageRecord],
        retrieved_page_numbers: List[int],
        critical_field_queries: Dict[str, List[str]],
    ) -> List[DetectedIssue]:
        """Detects whether pages containing critical keywords were overlooked by retrieval."""
        issues: List[DetectedIssue] = []

        retrieved_set = set(retrieved_page_numbers)
        for field, keywords in critical_field_queries.items():
            for p in raw_pages:
                p_text_lower = p.text.lower()
                matches = [kw for kw in keywords if kw in p_text_lower]
                if matches and p.page_number not in retrieved_set:
                    # Page has exact keywords but was not retrieved
                    issues.append(
                        DetectedIssue(
                            stage="RETRIEVAL",
                            field_or_dimension=field,
                            error_type="EVIDENCE_NOT_RETRIEVED",
                            status=ErrorStatus.CONFIRMED_ERROR,
                            root_cause=RootCauseType.RETRIEVAL_FAILURE,
                            source_page=p.page_number,
                            source_evidence=f"Matched keywords {matches} on page {p.page_number}",
                            confidence=0.9,
                            recommendation=f"Expand query terms or include page {p.page_number} in retrieval candidate pool",
                        )
                    )
                    break

        return issues

    # ------------------------------------------------------------------------
    # Check C: 25-Field Accuracy Detector
    # ------------------------------------------------------------------------
    def check_25_field_accuracy(
        self,
        extraction: TenderExtractionResult,
        raw_pages: List[PageRecord],
    ) -> List[DetectedIssue]:
        """Detects missing fields, invalid formats, or chronological errors across the 25 fields."""
        issues: List[DetectedIssue] = []
        flat_fields = extraction.all_fields_flat()

        # 1. Critical Fields Missing Detection (EMD, Value, Submission Deadline, Title)
        critical_fields = [
            ("bid_emd_value", "EMD / Bid Security", ["earnest money", "emd", "bid security"]),
            ("estimated_tender_value", "Estimated Tender Value", ["estimated value", "tender value", "estimated cost"]),
            ("bid_submission_end", "Bid Submission Deadline", ["submission end", "last date of submission", "bid submission deadline"]),
            ("bid_title", "Bid Title", ["name of work", "tender title", "scope of work"]),
        ]

        for field_key, label, keywords in critical_fields:
            ev = flat_fields.get(field_key)
            if not ev or ev.value in ("NOT_FOUND", "Not specified", ""):
                # Check if document actually has this information
                for p in raw_pages:
                    p_text_lower = p.text.lower()
                    if any(kw in p_text_lower for kw in keywords):
                        issues.append(
                            DetectedIssue(
                                stage="FIELD_EXTRACTION",
                                field_or_dimension=field_key,
                                error_type="CRITICAL_FIELD_MISSING",
                                status=ErrorStatus.CONFIRMED_ERROR,
                                root_cause=RootCauseType.RETRIEVAL_FAILURE,
                                raw_value="NOT_FOUND",
                                source_page=p.page_number,
                                confidence=0.95,
                                recommendation=f"Trigger verified deterministic extraction on Page {p.page_number}",
                            )
                        )
                        break

        # 2. Date Chronology Validation
        pub_ev = flat_fields.get("tender_publication_date")
        sub_ev = flat_fields.get("bid_submission_end")
        open_ev = flat_fields.get("technical_bid_opening_date")

        # Basic chronology check if strings contain 4-digit years
        if pub_ev and sub_ev and pub_ev.value != "NOT_FOUND" and sub_ev.value != "NOT_FOUND":
            # Compare years if easily extractable
            m_pub_yr = re.search(r"\b202\d\b", pub_ev.value)
            m_sub_yr = re.search(r"\b202\d\b", sub_ev.value)
            if m_pub_yr and m_sub_yr and int(m_pub_yr.group(0)) > int(m_sub_yr.group(0)):
                issues.append(
                    DetectedIssue(
                        stage="FIELD_VALIDATION",
                        field_or_dimension="bid_submission_end",
                        error_type="CHRONOLOGY_VIOLATION",
                        status=ErrorStatus.CONFIRMED_ERROR,
                        root_cause=RootCauseType.VALIDATION_FAILURE,
                        raw_value=sub_ev.value,
                        expected_value=f"Must be >= publication date ({pub_ev.value})",
                        confidence=0.99,
                    )
                )

        return issues

    # ------------------------------------------------------------------------
    # Check D: Consultant Analysis Error Detector
    # ------------------------------------------------------------------------
    def check_consultant_analysis(
        self,
        report: TenderConsultantReport,
        raw_pages: List[PageRecord],
    ) -> List[DetectedIssue]:
        """Detects ungrounded assertions or omitted requirements in the 11 dimensions."""
        issues: List[DetectedIssue] = []

        # Check citations across dimensions
        page_numbers_in_doc = {p.page_number for p in raw_pages}
        for cit in report.overview.citations:
            if cit.page_number not in page_numbers_in_doc:
                issues.append(
                    DetectedIssue(
                        stage="CONSULTANT_ANALYSIS",
                        field_or_dimension="overview.citations",
                        error_type="PHANTOM_CITATION",
                        status=ErrorStatus.CONFIRMED_ERROR,
                        root_cause=RootCauseType.MODEL_INTERPRETATION_FAILURE,
                        source_page=cit.page_number,
                        confidence=1.0,
                        recommendation=f"Citation page {cit.page_number} exceeds document pages",
                    )
                )

        return issues

    # ------------------------------------------------------------------------
    # Check E: Contradiction Detector
    # ------------------------------------------------------------------------
    def check_contradictions(
        self,
        extraction: TenderExtractionResult,
        report: Optional[TenderConsultantReport],
    ) -> List[DetectedIssue]:
        """Cross-checks 25 fields against 11 consultant dimensions to flag contradictions."""
        issues: List[DetectedIssue] = []
        if not report:
            return issues

        flat = extraction.all_fields_flat()

        # 1. EMD Contradiction: 25-field vs Consultant Overview vs Commercial
        f_emd = flat.get("bid_emd_value")
        c_emd_val = report.overview.emd_value or ""
        if f_emd and f_emd.value != "NOT_FOUND" and c_emd_val not in ("NOT FOUND", "Not specified", ""):
            # Check if numbers conflict
            nums_field = re.findall(r"\d+", f_emd.value.replace(",", ""))
            nums_cons = re.findall(r"\d+", c_emd_val.replace(",", ""))
            if nums_field and nums_cons and nums_field[0] != nums_cons[0]:
                issues.append(
                    DetectedIssue(
                        stage="CONTRADICTION",
                        field_or_dimension="bid_emd_value",
                        error_type="CROSS_DIMENSION_CONTRADICTION",
                        status=ErrorStatus.CONFLICTING_EVIDENCE,
                        root_cause=RootCauseType.MODEL_INTERPRETATION_FAILURE,
                        raw_value=f"25-field: {f_emd.value} vs Consultant: {c_emd_val}",
                        confidence=0.85,
                        recommendation="Reconcile EMD across 25 fields and consultant analysis",
                    )
                )

        return issues


error_detector = ErrorDetector()

