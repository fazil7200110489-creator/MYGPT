"""Hybrid General Document Classifier & Evidence Validator.

Identifies document types purely from content (headings, keywords, tables,
structural patterns) across pages, using rule-based signals first for CPU speed
and invoking existing local Gemma 4 E2B only when contextual disambiguation is needed.
"""

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from .schemas import (
    DocumentClassificationResult,
    DocumentType,
    PageTypeSummary,
)


# Weighted (pattern, weight, evidence_label) per DocumentType
_TYPE_RULES: Dict[DocumentType, List[Tuple[re.Pattern, int, str]]] = {
    DocumentType.TENDER: [
        (re.compile(r"\bnotice\s+inviting\s+(?:e-)?tenders?\b", re.I), 4, "Notice Inviting Tender"),
        (re.compile(r"\bnotice\s+inviting\s+bids?\b", re.I), 4, "Notice Inviting Bids"),
        (re.compile(r"\bearnest\s+money\s+deposit\b|\bemd\s*(?:amount|value|rs\.?|inr|₹|:)", re.I), 3, "Earnest Money Deposit"),
        (re.compile(r"\b(?:pre-qualification|eligibility)\s+criteria\b", re.I), 3, "Eligibility Criteria"),
        (re.compile(r"\b(?:last|closing)\s+date\s+(?:and\s+time\s+)?(?:for|of)\s+(?:bid\s+)?submission\b|\bbid\s+submission\s+(?:end|deadline)\b", re.I), 3, "Bid Submission Deadline"),
        (re.compile(r"\b(?:technical|financial)\s+bid\s+(?:opening|evaluation|document)\b", re.I), 3, "Technical/Financial Bid"),
        (re.compile(r"\brequest\s+for\s+proposals?\b|\b(?:nit|rfp|rfq)\s*(?:no|number|ref)?[.:\s]+[a-z0-9\-_/]{3,}", re.I), 3, "RFP / NIT Reference"),
        (re.compile(r"\btender\s+inviting\s+authority\b|\binstruction\s+to\s+bidders?\b", re.I), 3, "Instruction to Bidders"),
        (re.compile(r"\bperformance\s+(?:bank\s+guarantee|security)\b", re.I), 2, "Performance Bank Guarantee"),
        (re.compile(r"\b(?:eprocure|etenders)\.gov\.in\b|\bgem\s+(?:bid|portal|contract)\b", re.I), 3, "E-Procurement Portal"),
        (re.compile(r"\bpre-bid\s+(?:meeting|conference|clarification)\b", re.I), 2, "Pre-Bid Meeting"),
        (re.compile(r"\bgeneral\s+conditions\s+of\s+contract\b|\bspecial\s+conditions\s+of\s+contract\b", re.I), 2, "GCC / SCC Terms"),
    ],
    DocumentType.RESUME: [
        (re.compile(r"\bcurriculum\s+vitae\b", re.I), 4, "Curriculum Vitae"),
        (re.compile(r"\b(?:professional|work)\s+experience\b|\bemployment\s+history\b", re.I), 3, "Professional Experience"),
        (re.compile(r"\b(?:career\s+objective|professional\s+summary|profile\s+summary)\b", re.I), 3, "Career Summary"),
        (re.compile(r"\b(?:education|academic\s+(?:qualification|background))\b", re.I), 2, "Education"),
        (re.compile(r"\b(?:technical\s+skills|core\s+competencies|programming\s+languages)\b", re.I), 3, "Technical Skills"),
        (re.compile(r"\b(?:b\.tech|m\.tech|b\.e\.|m\.ca|b\.sc|m\.sc|bachelor\s+of|master\s+of)\b", re.I), 2, "Academic Degree"),
        (re.compile(r"\b(?:certifications|projects\s+undertaken|achievements|languages\s+known)\b", re.I), 1, "Projects & Certifications"),
    ],
    DocumentType.INVOICE: [
        (re.compile(r"\btax\s+invoice\b|\bcommercial\s+invoice\b|\bproforma\s+invoice\b", re.I), 4, "Tax / Commercial Invoice"),
        (re.compile(r"\binvoice\s*(?:no|number|#|date)\b", re.I), 3, "Invoice Number / Date"),
        (re.compile(r"\b(?:bill\s+to|billed\s+to|ship\s+to)\b", re.I), 2, "Bill To / Ship To"),
        (re.compile(r"\b(?:subtotal|sub-total|amount\s+due|balance\s+due|grand\s+total)\b", re.I), 3, "Invoice Totals / Amount Due"),
        (re.compile(r"\b(?:cgst|sgst|igst|gstin|hsn/sac|hsn\s+code)\b", re.I), 2, "Tax / GST Details"),
        (re.compile(r"\bpayment\s+due\b|\bremit\s+to\b", re.I), 2, "Payment Due Terms"),
    ],
    DocumentType.PURCHASE_ORDER: [
        (re.compile(r"\bpurchase\s+order\b", re.I), 4, "Purchase Order"),
        (re.compile(r"\bp\.?o\.?\s*(?:no|number|#)\s*[:\-]?\s*[a-z0-9\-/]+", re.I), 3, "PO Number"),
        (re.compile(r"\b(?:vendor\s+code|supplier\s+details|ship\s+to|deliver\s+to)\b", re.I), 2, "Vendor / Delivery Target"),
        (re.compile(r"\b(?:order\s+date|delivery\s+schedule|payment\s+terms|authorized\s+signatory)\b", re.I), 2, "Order & Delivery Terms"),
        (re.compile(r"\b(?:unit\s+price|qty|quantity|total\s+amount)\b", re.I), 1, "Order Line Items"),
    ],
    DocumentType.BOQ: [
        (re.compile(r"\bbill\s+of\s+quantities\b|\bbill\s+of\s+materials?\b|\bboq\b", re.I), 4, "Bill of Quantities (BOQ)"),
        (re.compile(r"\bprice\s+schedule\b|\bschedule\s+of\s+(?:quantities|rates)\b", re.I), 3, "Price / Quantity Schedule"),
        (re.compile(r"\b(?:sl\.?\s*no|item\s+no|s\.?\s*no)\b.{0,80}\b(?:description|particulars|item)\b.{0,80}\b(?:qty|quantity)\b", re.I), 3, "BOQ Columns (Item / Qty)"),
        (re.compile(r"\b(?:unit\s+rate|uom|unit\s+of\s+measurement|total\s+price|estimated\s+rate)\b", re.I), 2, "Unit Rate / UOM"),
    ],
    DocumentType.TECHNICAL_DATASHEET: [
        (re.compile(r"\btechnical\s+datasheet\b|\bproduct\s+datasheet\b|\bspecification\s+sheet\b", re.I), 4, "Technical Datasheet"),
        (re.compile(r"\b(?:model\s*(?:no|number)|part\s+number|ordering\s+information)\b", re.I), 3, "Model / Part Number"),
        (re.compile(r"\b(?:operating\s+temperature|storage\s+temperature|power\s+consumption|input\s+voltage)\b", re.I), 3, "Electrical / Environmental Specs"),
        (re.compile(r"\b(?:dimensions|weight|ingress\s+protection|ip6[5678]|mtbf|key\s+features)\b", re.I), 2, "Physical & Feature Specs"),
        (re.compile(r"\b(?:datasheet|mechanical\s+specifications|optical\s+specifications)\b", re.I), 2, "Hardware Specifications"),
    ],
    DocumentType.AGREEMENT: [
        (re.compile(r"\b(?:master\s+service\s+agreement|service\s+level\s+agreement|non-disclosure\s+agreement|contract\s+agreement)\b", re.I), 4, "Agreement Title"),
        (re.compile(r"\bthis\s+agreement\s+is\s+(?:made|entered\s+into)\b|\bwitnesseth\b|\bin\s+witness\s+whereof\b", re.I), 4, "Legal Agreement Preamble / Execution"),
        (re.compile(r"\b(?:whereas|hereinafter\s+referred\s+to\s+as|party\s+of\s+the\s+first\s+part)\b", re.I), 3, "Contracting Parties"),
        (re.compile(r"\b(?:indemnification|limitation\s+of\s+liability|governing\s+law|termination\s+for\s+convenience)\b", re.I), 2, "Legal Clauses"),
    ],
}


def _score_text_block(text: str) -> Dict[DocumentType, Tuple[int, List[str]]]:
    """Scores a text block against all known DocumentTypes, returning {type: (score, evidence)}."""
    results: Dict[DocumentType, Tuple[int, List[str]]] = {}
    if not text or not text.strip():
        return results
    for dtype, rules in _TYPE_RULES.items():
        score = 0
        ev: List[str] = []
        for pat, weight, label in rules:
            m = pat.search(text)
            if m:
                score += weight
                if label not in ev:
                    ev.append(label)
        if score > 0:
            results[dtype] = (score, ev)
    return results


class GeneralDocumentClassifier:
    """Hybrid Rule + Evidence Validator + Selective Gemma 4 E2B Document Classifier."""

    def classify(
        self,
        extracted_text: str,
        pages: Optional[List[Dict[str, Any]]] = None,
        sheets: Optional[List[Dict[str, Any]]] = None,
        filename: str = "",
        file_type: str = "",
        use_gemma: bool = False,
    ) -> DocumentClassificationResult:
        t0 = time.perf_counter()
        text = (extracted_text or "").strip()

        # Build page list if not provided
        page_items: List[Tuple[int, str]] = []
        if pages:
            for idx, p in enumerate(pages, start=1):
                pno = int(p.get("page_number") or idx)
                ptxt = str(p.get("text") or "").strip()
                if ptxt:
                    page_items.append((pno, ptxt))
        elif text:
            page_items.append((1, text))

        # Insufficient or unreadable content check
        total_chars = max(len(text), sum(len(pt) for _, pt in page_items))
        if total_chars < 25 and not sheets:
            return DocumentClassificationResult(
                document_type=DocumentType.UNKNOWN,
                supporting_evidence=[],
                alternative_types=[],
                requires_confirmation=True,
                page_breakdown=[],
                used_gemma=False,
                classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                validation_notes=["Insufficient readable text extracted from document."],
            )

        # 1. Per-page scoring (Phase 4 Mixed Document detection)
        page_breakdown: List[PageTypeSummary] = []
        doc_scores: Dict[DocumentType, int] = {}
        doc_evidence: Dict[DocumentType, List[str]] = {}
        distinct_page_types: Dict[DocumentType, int] = {}

        for pno, ptxt in page_items[:60]:
            pscores = _score_text_block(ptxt)
            if pscores:
                best_pt, (best_ps, best_pev) = max(pscores.items(), key=lambda kv: kv[1][0])
                if best_ps >= 3:
                    page_breakdown.append(
                        PageTypeSummary(page_number=pno, detected_type=best_pt, evidence=best_pev[:4])
                    )
                    distinct_page_types[best_pt] = distinct_page_types.get(best_pt, 0) + 1
                for dt, (sc, ev) in pscores.items():
                    doc_scores[dt] = doc_scores.get(dt, 0) + sc
                    cur_ev = doc_evidence.setdefault(dt, [])
                    for item in ev:
                        if item not in cur_ev:
                            cur_ev.append(item)

        # Also score full text sample (for cross-page signals & Excel sheets)
        full_scores = _score_text_block(text[:25000])
        for dt, (sc, ev) in full_scores.items():
            doc_scores[dt] = max(doc_scores.get(dt, 0), sc)
            cur_ev = doc_evidence.setdefault(dt, [])
            for item in ev:
                if item not in cur_ev:
                    cur_ev.append(item)

        # Excel BOQ structural boost if sheets exist
        if sheets and not doc_scores.get(DocumentType.TENDER):
            sheet_parts = []
            for s in sheets:
                if isinstance(s, dict):
                    sheet_parts.append(str(s.get("name") or "") + " " + " ".join(str(h) for h in (s.get("headers") or [])))
                else:
                    sheet_parts.append(str(s or ""))
            sheet_txt = " ".join(sheet_parts).lower()
            if any(k in sheet_txt for k in ("boq", "bill of quantit", "schedule of rate", "price schedule")) or (
                any(k in sheet_txt for k in ("qty", "quantity")) and any(k in sheet_txt for k in ("rate", "amount", "unit"))
            ):
                doc_scores[DocumentType.BOQ] = doc_scores.get(DocumentType.BOQ, 0) + 5
                doc_evidence.setdefault(DocumentType.BOQ, []).append("Spreadsheet BOQ Columns (Qty / Rate / Unit)")

        ranked = sorted(doc_scores.items(), key=lambda kv: kv[1], reverse=True)

        # 2. Check for truly mixed document across distinct pages
        # Note: Tender + BOQ / Datasheet / Agreement inside one PDF is a coherent Tender package, NOT mixed.
        tender_attachments = {
            DocumentType.TENDER,
            DocumentType.BOQ,
            DocumentType.TECHNICAL_DATASHEET,
            DocumentType.AGREEMENT,
        }
        strong_page_types = [dt for dt, cnt in distinct_page_types.items() if cnt >= 1]
        if len(strong_page_types) >= 2:
            tender_pages_cnt = distinct_page_types.get(DocumentType.TENDER, 0)
            tender_total_score = doc_scores.get(DocumentType.TENDER, 0)
            if DocumentType.TENDER in strong_page_types and (
                set(strong_page_types).issubset(tender_attachments)
                or (tender_total_score >= 12 and tender_pages_cnt >= 2)
            ):
                # Coherent Tender Package (Tender + BOQ/Datasheet/Agreement/Annexure forms) -> Tender
                pass
            else:
                # Unrelated mixed document types (e.g. Resume + Invoice, or Tender + Resume)
                # Ensure non-trivial presence of >= 2 incompatible types
                top_two_compatible = False
                if len(ranked) >= 2 and ranked[0][1] >= ranked[1][1] * 2.5 and ranked[0][1] >= 8:
                    top_two_compatible = True
                if not top_two_compatible:
                    merged_ev: List[str] = []
                    for pt in strong_page_types:
                        for e in doc_evidence.get(pt, [])[:2]:
                            merged_ev.append(f"{pt.value}: {e}")
                    return DocumentClassificationResult(
                        document_type=DocumentType.MIXED,
                        supporting_evidence=merged_ev[:6],
                        alternative_types=strong_page_types,
                        requires_confirmation=True,
                        page_breakdown=page_breakdown,
                        used_gemma=False,
                        classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                        validation_notes=["Multiple distinct document types detected across pages."],
                    )

        # 3. Evaluate rule-based winner vs ambiguity
        is_spreadsheet_ext = (file_type or "").lower() in (".xlsx", ".xlsm", ".xls", ".csv") or (filename or "").lower().endswith((".xlsx", ".xlsm", ".xls", ".csv"))
        if ranked:
            top_type, top_score = ranked[0]
            second_score = ranked[1][1] if len(ranked) > 1 else 0
            # Disambiguate PO vs Invoice if both have high close scores
            is_ambiguous = top_score < 4 or (second_score >= 4 and (top_score - second_score) <= 1 and top_type not in tender_attachments)
        elif is_spreadsheet_ext and (sheets or len(text.strip()) > 0):
            return DocumentClassificationResult(
                document_type=DocumentType.SPREADSHEET,
                supporting_evidence=[f"Structured Spreadsheet ({len(sheets or [])} worksheet(s))" if sheets else "Structured Spreadsheet / Tabular Data"],
                alternative_types=[],
                requires_confirmation=False,
                page_breakdown=page_breakdown,
                used_gemma=False,
                classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                validation_notes=[],
            )
        else:
            top_type, top_score = DocumentType.GENERAL_DOCUMENT, 0
            is_ambiguous = True

        if is_spreadsheet_ext and top_score < 4 and (sheets or len(text.strip()) > 0):
            return DocumentClassificationResult(
                document_type=DocumentType.SPREADSHEET,
                supporting_evidence=[f"Structured Spreadsheet ({len(sheets or [])} worksheet(s))" if sheets else "Structured Spreadsheet / Tabular Data"],
                alternative_types=[],
                requires_confirmation=False,
                page_breakdown=page_breakdown,
                used_gemma=False,
                classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                validation_notes=[],
            )

        # 4. Selective Gemma 4 E2B Disambiguation (ONLY when uncertain & use_gemma=True)
        used_gemma = False
        notes: List[str] = []
        if is_ambiguous and use_gemma:
            gemma_res = self._disambiguate_with_gemma(text[:1400])
            if gemma_res:
                used_gemma = True
                g_type_raw = str(gemma_res.get("document_type") or "").strip().lower()
                try:
                    g_type = DocumentType(g_type_raw)
                except ValueError:
                    g_type = DocumentType.UNKNOWN
                g_ev = [str(e).strip() for e in (gemma_res.get("supporting_evidence") or []) if str(e).strip()]
                # Evidence validation: only accept Gemma's choice if supported by actual text evidence
                validated_ev = [e for e in g_ev if any(w in text.lower() for w in re.findall(r"[a-z0-9]{4,}", e.lower()))]
                if g_type not in (DocumentType.UNKNOWN, DocumentType.MIXED) and (validated_ev or doc_evidence.get(g_type)):
                    top_type = g_type
                    doc_evidence[top_type] = validated_ev or doc_evidence.get(top_type, [])
                    is_ambiguous = False
                    notes.append("Disambiguated via local Gemma 4 E2B with evidence verification.")
                else:
                    notes.append("Gemma classification lacked verbatim document evidence; requiring user confirmation.")

        # 5. Final Evidence Validation
        if not ranked and not used_gemma:
            # General prose document with no specialized template signals
            if len(text) >= 100:
                return DocumentClassificationResult(
                    document_type=DocumentType.GENERAL_DOCUMENT,
                    supporting_evidence=["General unstructured text document"],
                    alternative_types=[],
                    requires_confirmation=False,
                    page_breakdown=page_breakdown,
                    used_gemma=used_gemma,
                    classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                    validation_notes=notes,
                )
            return DocumentClassificationResult(
                document_type=DocumentType.UNKNOWN,
                supporting_evidence=[],
                alternative_types=[],
                requires_confirmation=True,
                page_breakdown=page_breakdown,
                used_gemma=used_gemma,
                classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                validation_notes=notes or ["No matching document type signals found."],
            )

        if is_ambiguous:
            alts = [dt for dt, sc in ranked[:3] if sc >= 2]
            return DocumentClassificationResult(
                document_type=DocumentType.UNKNOWN,
                supporting_evidence=doc_evidence.get(top_type, [])[:4],
                alternative_types=alts,
                requires_confirmation=True,
                page_breakdown=page_breakdown,
                used_gemma=used_gemma,
                classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
                validation_notes=notes or ["Ambiguous document signals; user confirmation required."],
            )

        alts = [dt for dt, sc in ranked[1:3] if sc >= 4 and dt not in tender_attachments]
        return DocumentClassificationResult(
            document_type=top_type,
            supporting_evidence=doc_evidence.get(top_type, [])[:6],
            alternative_types=alts,
            requires_confirmation=False,
            page_breakdown=page_breakdown,
            used_gemma=used_gemma,
            classification_time_ms=round((time.perf_counter() - t0) * 1000, 2),
            validation_notes=notes,
        )

    def _disambiguate_with_gemma(self, sample_text: str) -> Optional[Dict[str, Any]]:
        """Calls local Gemma 4 E2B only when rule-based signals are ambiguous."""
        try:
            from backend.app.services.llm.answer_model_service import answer_model_service

            prompt = (
                "Classify the following document excerpt into ONE of: "
                "tender, resume, invoice, purchase_order, boq, technical_datasheet, agreement, general_document, unknown.\n"
                "Return ONLY valid JSON: "
                '{"document_type": "...", "supporting_evidence": ["exact phrase from text"]}.\n\n'
                f"TEXT:\n{sample_text}"
            )
            raw = answer_model_service.generate_general_response(prompt=prompt, max_tokens=120, temperature=0.1)
            m = re.search(r"\{.*\}", raw or "", re.S)
            if m:
                return json.loads(m.group(0))
        except Exception as e:
            logger.warning(f"[DOC_CLASSIFIER] Gemma disambiguation skipped: {e}")
        return None


general_document_classifier = GeneralDocumentClassifier()

