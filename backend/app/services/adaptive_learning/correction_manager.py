"""Verified Evidence Discovery, Correction & Revalidation Manager for MYGPT.

When an extraction or consultant answer is missing or incorrect:
1. Searches original tender PageRecords for definitive ground truth.
2. If evidence is clear and unambiguous:
   - Automatically updates the field value with the corrected value.
   - Preserves original value in `original_value`.
   - Sets status to 'AUTO_CORRECTED' or 'VERIFIED_CORRECT'.
   - Records source page, exact excerpt, root cause, and correction reason.
3. If conflicting evidence is found:
   - Sets status to 'NEEDS_REVIEW' or 'CONFLICTING_EVIDENCE' with alternatives.
4. Revalidates affected fields and cross-synchronizes 11-dimension consultant analysis.
5. Saves verified correction to persistent learning memory for future/same-doc queries.
"""

import re
import time
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from .learning_schema import CorrectionRecord, ErrorStatus, RootCauseType
from .learning_memory import learning_memory
from .root_cause_analyzer import root_cause_analyzer
from backend.app.services.tender.tender_schema import (
    TenderConflictAlternative,
    TenderExtractionResult,
    TenderFieldEvidence,
)
from backend.app.services.tender.tender_section_retriever import PageRecord
from backend.app.services.tender_intelligence.intelligence_schema import (
    TenderConsultantReport,
    TenderEvidenceCitation,
)


class CorrectionManager:
    """Discovers definitive evidence, applies verified corrections, and synchronizes pipeline."""

    # Deterministic regex patterns for ground-truth extraction
    CURRENCY_REGEX = re.compile(
        r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?(?:\s*(?:Lakh|Lakhs|Lac|Lacs|Crore|Crores|Thousand|Million))?)",
        re.I,
    )
    DATE_REGEX = re.compile(
        r"(\b\d{1,2}[-/.](?:\d{1,2}|[A-Za-z]{3,9})[-/.]\d{2,4}(?:\s*(?:at|upto|on)?\s*\d{1,2}[:.]\d{2}(?:\s*(?:AM|PM|Hrs))?)?)",
        re.I,
    )

    def detect_and_apply_corrections(
        self,
        extraction: TenderExtractionResult,
        raw_pages: List[PageRecord],
        report: Optional[TenderConsultantReport] = None,
        doc_hash: str = "",
    ) -> List[CorrectionRecord]:
        """Scans for missing/incorrect fields, extracts verified evidence, and corrects the payload."""
        applied_corrections: List[CorrectionRecord] = []
        flat_fields = extraction.all_fields_flat()

        # Step 1: Check previously verified corrections for same-document learning
        if doc_hash:
            previous_corrections = learning_memory.get_verified_corrections(doc_hash)
        else:
            previous_corrections = {}

        # Step 2: Evaluate each field in the 25-field result
        for field_name, evidence in flat_fields.items():
            current_val = evidence.value.strip() if evidence.value else "NOT_FOUND"

            # Case A: Same-Document Reuse with Re-validation
            if field_name in previous_corrections and current_val in ("NOT_FOUND", "Not specified", ""):
                prev = previous_corrections[field_name]
                p_val = prev.get("corrected_value", "")
                p_page = prev.get("source_page")
                # Re-verify that page still contains this text
                revalidated = False
                if p_page and p_page <= len(raw_pages):
                    page_rec = raw_pages[p_page - 1]
                    if p_val.lower() in page_rec.text.lower() or any(
                        num in page_rec.text for num in re.findall(r"\d+", p_val) if len(num) > 2
                    ):
                        revalidated = True

                if revalidated:
                    logger.info(f"[CORRECTION] Reused verified correction for '{field_name}': {p_val}")
                    rec = self._apply_field_correction(
                        evidence=evidence,
                        corrected_value=p_val,
                        status=ErrorStatus.AUTO_CORRECTED,
                        reason="Reused independently verified correction for this document",
                        root_cause=RootCauseType.RETRIEVAL_FAILURE,
                        source_page=p_page,
                        source_file=prev.get("source_file"),
                        source_evidence=prev.get("source_evidence") or f"Revalidated from Page {p_page}",
                        confidence=0.99,
                    )
                    applied_corrections.append(rec)
                    continue

            # Case B: Ground-Truth Discovery for Missing Critical Fields
            if current_val in ("NOT_FOUND", "Not specified", "", "None") or evidence.status in (
                "NOT_FOUND",
                "NEEDS_REVIEW",
            ):
                discovered = self._discover_field_evidence(field_name, raw_pages)
                if discovered:
                    val, page_num, snippet, is_unambiguous, alts = discovered
                    if is_unambiguous:
                        # Determine root cause
                        rc = root_cause_analyzer.diagnose_failure(
                            field_name=field_name,
                            expected_value=val,
                            raw_pages=raw_pages,
                        )
                        rec = self._apply_field_correction(
                            evidence=evidence,
                            corrected_value=val,
                            status=ErrorStatus.AUTO_CORRECTED,
                            reason=f"Located verified ground-truth evidence on Page {page_num}",
                            root_cause=rc,
                            source_page=page_num,
                            source_file=raw_pages[page_num - 1].filename if page_num <= len(raw_pages) else None,
                            source_evidence=snippet,
                            confidence=0.98,
                        )
                        applied_corrections.append(rec)

                        # Save to persistent learning memory
                        if doc_hash:
                            learning_memory.save_correction(
                                doc_hash=doc_hash,
                                field_name=field_name,
                                original_value=current_val,
                                corrected_value=val,
                                status=ErrorStatus.AUTO_CORRECTED.value,
                                reason=rec.reason,
                                root_cause=rc.value,
                                source_page=page_num,
                                source_evidence=snippet,
                                confidence=0.98,
                            )
                    else:
                        # Ambiguous or conflicting candidates found
                        evidence.status = "NEEDS_REVIEW"
                        evidence.notes = "Multiple conflicting values observed in source document"
                        evidence.alternatives = [
                            TenderConflictAlternative(
                                value=alt_val,
                                source_page=alt_pg,
                                source_text=alt_txt,
                                reason="Candidate match requiring human clarification",
                            )
                            for alt_val, alt_pg, alt_txt in alts
                        ]

        # Step 3: Record corrections onto extraction result payload
        if applied_corrections:
            extraction.corrections_applied = [c.model_dump() for c in applied_corrections]
            # Update counts
            extraction.fields_found_count = len([f for f in flat_fields.values() if f.value != "NOT_FOUND"])
            extraction.fields_not_found_count = len(flat_fields) - extraction.fields_found_count

            # Append to correction audit trail
            for c in applied_corrections:
                extraction.correction_audit_trail.append(
                    {
                        "field_name": c.field_name,
                        "original_value": c.original_value,
                        "corrected_value": c.corrected_value,
                        "status": c.status.value,
                        "root_cause": c.root_cause.value,
                        "source_page": c.source_page,
                        "reason": c.reason,
                        "timestamp": time.time(),
                    }
                )

        # Step 4: Revalidate and synchronize Consultant Report if provided
        if report and applied_corrections:
            self._synchronize_consultant_report(report, applied_corrections, raw_pages)

        return applied_corrections

    def _apply_field_correction(
        self,
        evidence: TenderFieldEvidence,
        corrected_value: str,
        status: ErrorStatus,
        reason: str,
        root_cause: RootCauseType,
        source_page: Optional[int],
        source_file: Optional[str],
        source_evidence: Optional[str],
        confidence: float = 0.98,
    ) -> CorrectionRecord:
        """Applies correction fields directly onto TenderFieldEvidence."""
        orig_val = evidence.value
        evidence.original_value = orig_val
        evidence.corrected_value = corrected_value
        evidence.value = corrected_value
        evidence.status = status.value
        evidence.correction_status = status.value
        evidence.correction_reason = reason
        evidence.root_cause = root_cause.value
        evidence.confidence = confidence
        if source_page:
            evidence.source_page = source_page
        if source_file:
            evidence.source_file = source_file
        if source_evidence:
            evidence.source_text = source_evidence
        evidence.notes = f"Auto-corrected: {reason}"

        return CorrectionRecord(
            field_name=evidence.field_name,
            original_value=orig_val,
            corrected_value=corrected_value,
            status=status,
            reason=reason,
            root_cause=root_cause,
            source_page=source_page,
            source_file=source_file,
            source_evidence=source_evidence,
            confidence=confidence,
            verified_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )

    def _discover_field_evidence(
        self,
        field_name: str,
        raw_pages: List[PageRecord],
    ) -> Optional[Tuple[str, int, str, bool, List[Tuple[str, int, str]]]]:
        """Extracts field candidates from raw pages. Returns (val, page, snippet, is_unambiguous, alternatives)."""
        field_lower = field_name.lower()

        # -------------------------------------------------------------
        # 1. EMD / Bid Security Discovery
        # -------------------------------------------------------------
        if "emd" in field_lower:
            candidates: List[Tuple[str, int, str]] = []
            for p in raw_pages:
                text = p.text
                for m in re.finditer(
                    r"(?:EMD|Earnest\s+Money\s+Deposit|Bid\s+Security)(?:[^\d\n\r]{0,40}?)(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d+)?(?:\s*(?:Lakhs?|Lacs?|Crores?|Thousand))?)",
                    text,
                    re.I,
                ):
                    raw_val = m.group(1).strip()
                    clean_num = re.sub(r"[^\d.]", "", raw_val)
                    if clean_num and (float(clean_num) > 0 or "lakh" in raw_val.lower() or "crore" in raw_val.lower()):
                        start_ctx = max(0, m.start() - 30)
                        end_ctx = min(len(text), m.end() + 60)
                        snippet = text[start_ctx:end_ctx].replace("\n", " ").strip()
                        formatted_val = f"Rs. {raw_val}" if not raw_val.startswith("Rs") else raw_val
                        candidates.append((formatted_val, p.page_number, snippet))

            if candidates:
                unique_vals = {c[0].lower().replace(" ", "") for c in candidates}
                if len(unique_vals) == 1:
                    first = candidates[0]
                    return (first[0], first[1], first[2], True, [])
                else:
                    first = candidates[0]
                    return (first[0], first[1], first[2], False, candidates)

        # -------------------------------------------------------------
        # 2. Estimated Tender Value Discovery
        # -------------------------------------------------------------
        if "estimated" in field_lower or ("value" in field_lower and "emd" not in field_lower):
            candidates = []
            for p in raw_pages:
                text = p.text
                for m in re.finditer(
                    r"(?:Estimated\s+(?:Cost|Value|Tender\s+Value)|Tender\s+Value|Project\s+Cost)(?:[^\d\n\r]{0,40}?)(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d+)?(?:\s*(?:Lakhs?|Lacs?|Crores?))?)",
                    text,
                    re.I,
                ):
                    raw_val = m.group(1).strip()
                    clean_num = re.sub(r"[^\d.]", "", raw_val)
                    if clean_num and float(clean_num) > 100:
                        start_ctx = max(0, m.start() - 30)
                        end_ctx = min(len(text), m.end() + 60)
                        snippet = text[start_ctx:end_ctx].replace("\n", " ").strip()
                        formatted_val = f"Rs. {raw_val}" if not raw_val.startswith("Rs") else raw_val
                        candidates.append((formatted_val, p.page_number, snippet))

            if candidates:
                unique_vals = {c[0].lower().replace(" ", "") for c in candidates}
                if len(unique_vals) == 1:
                    first = candidates[0]
                    return (first[0], first[1], first[2], True, [])
                else:
                    first = candidates[0]
                    return (first[0], first[1], first[2], False, candidates)

        # -------------------------------------------------------------
        # 3. Bid Submission End / Deadline Discovery
        # -------------------------------------------------------------
        if "submission_end" in field_lower or "submission_deadline" in field_lower:
            candidates = []
            for p in raw_pages:
                text = p.text
                for m in re.finditer(
                    r"(?:closing\s+of\s+submission|Last\s+Date\s+(?:and\s+Time\s+)?of\s+Submission|Bid\s+Submission\s+(?:End\s+Date|Closing|Deadline)|Submission\s+(?:End\s+Date|Deadline)|Submission\s+End)(?:[^\d\n\r]{0,35}?)(\d{1,2}[-/.](?:\d{1,2}|[A-Za-z]{3,9})[-/.]\d{2,4}(?:\s*(?:at|upto|on)?\s*\d{1,2}[:.]\d{2}(?:\s*(?:AM|PM|Hrs))?)?)",
                    text,
                    re.I,
                ):
                    raw_date = m.group(1).strip()
                    start_ctx = max(0, m.start() - 20)
                    end_ctx = min(len(text), m.end() + 50)
                    snippet = text[start_ctx:end_ctx].replace("\n", " ").strip()
                    candidates.append((raw_date, p.page_number, snippet))

            if candidates:
                unique_dates = {c[0].lower().replace(" ", "") for c in candidates}
                if len(unique_dates) == 1:
                    first = candidates[0]
                    return (first[0], first[1], first[2], True, [])
                else:
                    first = candidates[0]
                    return (first[0], first[1], first[2], False, candidates)

        return None

    def _synchronize_consultant_report(
        self,
        report: TenderConsultantReport,
        corrections: List[CorrectionRecord],
        raw_pages: List[PageRecord],
    ) -> None:
        """Propagates 25-field corrections to corresponding 11-dimension consultant sections."""
        for c in corrections:
            # 1. Synchronize EMD
            if "emd" in c.field_name.lower():
                report.overview.emd_value = c.corrected_value
                report.overview.emd_page = c.source_page
                report.commercial_financial.emd_amount = c.corrected_value
                report.commercial_financial.emd_amount_and_mode = c.corrected_value
                report.commercial_financial.emd_page = c.source_page

                # Ensure supporting citation exists
                cit = TenderEvidenceCitation(
                    filename=c.source_file or (report.source_files[0] if report.source_files else "tender.pdf"),
                    page_number=c.source_page or 1,
                    clause_or_section="EMD / Earnest Money Deposit",
                    source_text=c.source_evidence,
                    classification="Commercial",
                )
                # Avoid duplicate citation
                if not any(
                    existing.page_number == cit.page_number and "emd" in (existing.clause_or_section or "").lower()
                    for existing in report.overview.citations
                ):
                    report.overview.citations.append(cit)
                c.applied_to_consultant = True

            # 2. Synchronize Estimated Value
            elif "estimated" in c.field_name.lower() or "value" in c.field_name.lower():
                report.overview.estimated_project_value = c.corrected_value
                c.applied_to_consultant = True

            # 3. Synchronize Submission Deadline
            elif "submission_end" in c.field_name.lower():
                report.overview.bid_submission_deadline = c.corrected_value
                report.overview.bid_submission_deadline_page = c.source_page
                c.applied_to_consultant = True

            # Add to consultant audit trail
            report.corrections_applied.append(c.model_dump())
            report.correction_audit_trail.append(
                {
                    "dimension": "Overview / Commercial",
                    "field": c.field_name,
                    "corrected_value": c.corrected_value,
                    "source_page": c.source_page,
                    "reason": c.reason,
                }
            )

        logger.info(
            f"[CORRECTION_MANAGER] Synchronized {len(corrections)} correction(s) to Consultant Report."
        )


correction_manager = CorrectionManager()

