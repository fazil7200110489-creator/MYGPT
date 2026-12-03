"""Evidence Synthesizer & Arbiter for Layer 1 Document Understanding.

Synthesizes Python structural extraction with Gemma 4 semantic understanding,
strictly enforcing ground-truth verification, disambiguation rules, and conflict detection.
"""

import re
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from backend.app.services.tender.tender_section_retriever import PageRecord
from .document_understanding_models import (
    CanonicalEvidenceStore,
    ConflictRecord,
    DocumentUnderstandingRequirement,
    PageUnderstandingResult,
    RequirementCategory,
    RequirementClassification,
    VerificationStatus,
)


class EvidenceSynthesizer:
    """Combines deterministic Python extraction and Gemma semantic understanding into canonical evidence."""

    def synthesize(
        self,
        document_id: str,
        filename: str,
        records: List[PageRecord],
        page_results: List[PageUnderstandingResult],
        file_hash: str,
    ) -> CanonicalEvidenceStore:
        """Synthesizes page-level understanding into a unified CanonicalEvidenceStore."""
        all_reqs: List[DocumentUnderstandingRequirement] = []
        page_map: Dict[int, PageUnderstandingResult] = {}
        conflicts: List[ConflictRecord] = []

        # Map page records by page number for instant text lookup
        record_map = {r.page_number: r for r in records}

        for pr in page_results:
            page_map[pr.page_number] = pr
            rec = record_map.get(pr.page_number)
            page_text = rec.text if rec else ""

            for req in pr.requirements:
                # 1. Verification against original page text
                self._verify_ground_truth(req, page_text)

                # 2. Combined Disambiguation Rules
                self._apply_disambiguation_rules(req, page_text)

                all_reqs.append(req)

        # 3. Cross-page conflict and contradiction detection
        conflicts = self._detect_cross_page_conflicts(all_reqs)

        # 4. Build category indexing
        cat_index: Dict[str, List[DocumentUnderstandingRequirement]] = {}
        for req in all_reqs:
            cat_name = req.requirement_category.value
            cat_index.setdefault(cat_name, []).append(req)

        return CanonicalEvidenceStore(
            document_id=document_id,
            filename=filename,
            total_pages=len(records),
            file_hash=file_hash,
            page_understandings=page_map,
            all_requirements=all_reqs,
            conflicts=conflicts,
            requirements_by_category=cat_index,
        )

    def _verify_ground_truth(self, req: DocumentUnderstandingRequirement, page_text: str) -> None:
        """Enforces rule: A requirement must NEVER become VERIFIED solely from LLM generation."""
        if not page_text:
            req.status = VerificationStatus.NEEDS_REVIEW
            req.confidence = 0.5
            return

        text_norm = re.sub(r"\s+", " ", page_text).lower()
        orig_norm = re.sub(r"\s+", " ", req.original_text).lower()

        # Check exact or fuzzy presence of original text
        if orig_norm and (orig_norm in text_norm or (len(orig_norm) >= 25 and orig_norm[:30] in text_norm)):
            req.status = VerificationStatus.VERIFIED
            req.confidence = 1.0
        else:
            # Check if extracted value is present
            val_norm = re.sub(r"\s+", " ", req.extracted_value).lower()
            if val_norm and val_norm in text_norm:
                req.status = VerificationStatus.VERIFIED
                req.confidence = 0.90
            else:
                req.status = VerificationStatus.NEEDS_REVIEW
                req.confidence = 0.60

    def _apply_disambiguation_rules(self, req: DocumentUnderstandingRequirement, page_text: str) -> None:
        """Applies domain-specific disambiguation separating often-confused tender concepts."""
        text_low = req.original_text.lower()
        meaning_low = req.interpreted_meaning.lower()
        val_low = req.extracted_value.lower()
        combined = f"{text_low} {meaning_low} {val_low}"

        # 1. Delivery Timeline vs. Unsuccessful Bidder EMD Return / Contract Signing
        if req.requirement_category == RequirementCategory.DELIVERY_TIMELINES:
            if any(k in combined for k in ("unsuccessful", "return of emd", "refund of emd", "within 30 days of opening")):
                # Misclassified EMD return
                req.requirement_category = RequirementCategory.EMD_SECURITY
                req.interpreted_meaning = "EMD Refund Timeline for Unsuccessful Bidders"
            elif any(k in combined for k in ("agreement", "contract signing", "sign the agreement", "within 15 days of loi")):
                # Misclassified contract agreement signing period
                req.requirement_category = RequirementCategory.COMMERCIAL_PAYMENT
                req.interpreted_meaning = "Contract Agreement Signing Timeline (Post-Award)"

        # 2. Performance Bank Guarantee (PBG) vs. Security Deposit (SD)
        if any(k in combined for k in ("security deposit", "sd of", "5% security deposit", "5 % security deposit")):
            if "pbg" not in combined and "bank guarantee" not in combined:
                req.requirement_category = RequirementCategory.EMD_SECURITY
                req.interpreted_meaning = "Security Deposit Deduction / Retention"
        elif any(k in combined for k in ("performance bank guarantee", "performance guarantee", "pbg", "performance security")):
            req.requirement_category = RequirementCategory.PBG_PERFORMANCE

        # 3. Bid Submission Deadline vs. Pre-Bid Query Deadline
        if req.requirement_category == RequirementCategory.TENDER_DETAILS:
            if any(k in combined for k in ("query", "queries", "clarification end", "clarification start", "pre-bid query")):
                req.requirement_category = RequirementCategory.SUBMISSION_CONDITIONS
                req.interpreted_meaning = "Pre-Bid Query / Clarification Deadline"

        # 4. Technical Specifications vs. BOQ Line Items
        if req.requirement_category in (RequirementCategory.TECHNICAL_SPECIFICATIONS, RequirementCategory.BOQ_QUANTITIES):
            has_qty = bool(re.search(r"\b\d+\s*(?:nos|units|pcs|sites?|sets?|mtr|meters|km)\b", combined, re.I))
            is_param = any(p in combined for p in ("resolution", "megapixel", "fps", "sensor", "lens", "operating temp", "ip66", "ip67", "storage", "poe", "lux"))
            if has_qty and not is_param:
                req.requirement_category = RequirementCategory.BOQ_QUANTITIES
            elif is_param and not has_qty:
                req.requirement_category = RequirementCategory.TECHNICAL_SPECIFICATIONS

        # 5. Project Location vs. Issuing Authority Headquarter Address
        if req.requirement_category == RequirementCategory.TENDER_DETAILS:
            if "project location" in meaning_low or "site location" in meaning_low:
                if any(addr in combined for addr in ("kamarajar salai", "dgp office", "chennai-600 004", "bhadbhada road")) and "office" in combined:
                    req.interpreted_meaning = "Issuing Authority Administrative Office Address"

        # 6. Comprehensive Project Warranty vs. Component-Specific Warranty
        if req.requirement_category == RequirementCategory.WARRANTY_MAINTENANCE:
            if any(comp in combined for comp in ("battery", "hdd", "hard disk", "cable", "ups battery")):
                req.interpreted_meaning = f"Component-Level Warranty ({req.extracted_value})"
                req.classification = RequirementClassification.CONDITIONAL
            elif any(gen in combined for gen in ("comprehensive warranty", "project warranty", "warranty & maintenance", "entire product")):
                req.interpreted_meaning = f"Comprehensive Project Warranty ({req.extracted_value})"
                req.classification = RequirementClassification.MANDATORY

        # 7. Similar Work Experience vs. General Eligibility
        if any(exp in combined for exp in ("similar work", "similar equipment", "similar project", "single order", "two orders", "three orders")):
            req.requirement_category = RequirementCategory.ELIGIBILITY_PQ
            req.classification = RequirementClassification.MANDATORY

        # 8. Mandatory vs. Optional Classification
        if any(opt in combined for opt in ("optional", "desirable", "preferable", "may submit", "if available")):
            req.classification = RequirementClassification.OPTIONAL
        elif any(mand in combined for mand in ("mandatory", "must", "shall", "required", "strictly", "rejection", "disqualif")):
            req.classification = RequirementClassification.MANDATORY

    def _detect_cross_page_conflicts(
        self, requirements: List[DocumentUnderstandingRequirement]
    ) -> List[ConflictRecord]:
        """Identifies conflicting statements across different pages/sections and flags them."""
        conflicts: List[ConflictRecord] = []
        
        # Check Warranty conflicts
        warr_reqs = [r for r in requirements if r.requirement_category == RequirementCategory.WARRANTY_MAINTENANCE and "component" not in r.interpreted_meaning.lower()]
        if len(warr_reqs) >= 2:
            vals = set(r.extracted_value for r in warr_reqs)
            if len(vals) > 1:
                conflicts.append(
                    ConflictRecord(
                        field_or_topic="Warranty Period",
                        requirement_a=warr_reqs[0],
                        requirement_b=warr_reqs[1],
                        discrepancy_explanation=f"Conflicting warranty terms found: '{warr_reqs[0].extracted_value}' on Page {warr_reqs[0].source_page_number} vs '{warr_reqs[1].extracted_value}' on Page {warr_reqs[1].source_page_number}.",
                    )
                )
                warr_reqs[0].contradiction_flag = True
                warr_reqs[1].contradiction_flag = True

        # Check Advance Payment conflicts
        adv_reqs = [r for r in requirements if "advance" in r.original_text.lower() or "advance" in r.interpreted_meaning.lower()]
        has_no_adv = any("no advance" in r.original_text.lower() for r in adv_reqs)
        has_adv = any("advance payment" in r.original_text.lower() and "no advance" not in r.original_text.lower() for r in adv_reqs)
        if has_no_adv and has_adv:
            req_no = next(r for r in adv_reqs if "no advance" in r.original_text.lower())
            req_yes = next(r for r in adv_reqs if "no advance" not in r.original_text.lower() and "advance payment" in r.original_text.lower())
            conflicts.append(
                ConflictRecord(
                    field_or_topic="Advance Payment",
                    requirement_a=req_no,
                    requirement_b=req_yes,
                    discrepancy_explanation="Tender contains contradictory clauses regarding advance payments: one clause prohibits advance payments while another references advance payment terms.",
                )
            )
            req_no.contradiction_flag = True
            req_yes.contradiction_flag = True

        return conflicts


evidence_synthesizer = EvidenceSynthesizer()

