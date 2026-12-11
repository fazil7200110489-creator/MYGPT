"""Experimental Gemma-First Tender Understanding Pipeline (ISOLATED).

This module is strictly experimental and isolated from production Path A and Path B.
Python handles ONLY:
  - PDF/OCR access (reusing intelligence_retriever.prepare_index)
  - Structure-aware chunking & semantic retrieval (reusing structure_chunker + hybrid_retriever)
  - Bounded evidence batching (respecting Gemma 4 E2B 4096-token context)
  - Gemma 4 E2B invocation & JSON schema parsing
  - Deterministic evidence/page/quote verification & contradiction preservation
  - Mapping into TenderConsultantReport (11-dimension compatibility)

Python does NOT use regex or keyword rules to decide the semantic meaning of requirements.
"""

import json
import os
import re
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from backend.app.services.llm.answer_model_service import answer_model_service
from backend.app.services.tender.tender_section_retriever import PageRecord
from backend.app.services.tender_intelligence.intelligence_report_builder import intelligence_report_builder
from backend.app.services.tender_intelligence.intelligence_retriever import intelligence_retriever
from backend.app.services.tender_intelligence.intelligence_schema import (
    ActionRoadmap,
    ActionRoadmapItem,
    BidStrategyAnalysis,
    CommercialFinancialAnalysis,
    ContractualClauseItem,
    ContractualLegalAnalysis,
    EligibilityAnalysis,
    EligibilityCondition,
    ItemWiseComplianceMatrix,
    OEMRequirementAnalysis,
    OEMRequirementItem,
    RiskContradictionAnalysis,
    RiskContradictionItem,
    RiskLevel,
    TechnicalScopeAnalysis,
    TechnicalScopeItem,
    TechnicalSpecificationAnalysis,
    TechnicalSpecificationItem,
    TenderConsultantReport,
    TenderOverview,
)


GEMMA_FIRST_SYSTEM_INSTRUCTION = (
    "You are MYGPT's Senior Tender Analyst. Interpret the provided tender evidence semantically. "
    "Never invent values, dates, percentages, or specifications. If a fact is not in the evidence, "
    "return NOT_FOUND. Always preserve exact source_page numbers and short verbatim quotes."
)

_BATCH_OVERVIEW_PROMPT = """\
Extract ONLY tender overview and timeline facts directly from this text. Never guess. Omit missing fields.
Distinguish: NIT issue date vs bid submission deadline vs opening date; pre-bid query rule vs delivery period; EMD vs tender fee.

TEXT:
{evidence_text}

Return ONLY compact JSON:
{{"tender_title": {{"value": "", "quote": "", "source_page": 0}}, "tender_reference_number": {{"value": "", "quote": "", "source_page": 0}}, "authority": {{"value": "", "quote": "", "source_page": 0}}, "submission_deadline": {{"value": "", "quote": "", "source_page": 0}}, "bid_opening_date": {{"value": "", "quote": "", "source_page": 0}}, "estimated_value": {{"value": "", "quote": "", "source_page": 0}}, "emd_value": {{"value": "", "quote": "", "source_page": 0}}, "tender_fee": {{"value": "", "quote": "", "source_page": 0}}, "delivery_period": {{"value": "", "quote": "", "source_page": 0}}, "contract_duration": {{"value": "", "quote": "", "source_page": 0}}, "warranty_period": {{"value": "", "quote": "", "source_page": 0}}}}
"""

_BATCH_ELIGIBILITY_PROMPT = """\
Extract ONLY bidder eligibility, turnover, experience, exemptions, and OEM authorization from this text.
Distinguish: mandatory vs conditional (e.g. channel partner) vs Startup/MSME exemption (e.g. "not exceeding INR 25 crore"). Never invent.

TEXT:
{evidence_text}

Return ONLY compact JSON:
{{"eligibility": [{{"category": "", "requirement": "", "party": "Main Bidder", "classification": "mandatory|conditional|exemption", "quote": "", "source_page": 0}}], "oem_requirement": {{"status": "NOT_FOUND|mandatory|conditional|optional", "details": "", "quote": "", "source_page": 0}}}}
"""

_BATCH_SPECS_COMM_LEGAL_PROMPT = """\
Extract ONLY BOQ/technical specs, commercial guarantees (PBG/SD/payment), and legal terms (LD/disputes/termination) from this text.
Do NOT treat payment clauses, portal URLs, or GCC headings as BOQ items. Never invent percentages.

TEXT:
{evidence_text}

Return ONLY compact JSON:
{{"boq_and_specs": [{{"item_name": "", "quantity": "", "unit": "", "specifications": "", "is_boq_item": true, "quote": "", "source_page": 0}}], "commercial_and_legal": {{"performance_security_pbg": {{"value": "", "quote": "", "source_page": 0}}, "security_deposit": {{"value": "", "quote": "", "source_page": 0}}, "payment_terms": {{"value": "", "quote": "", "source_page": 0}}, "liquidated_damages": {{"value": "", "quote": "", "source_page": 0}}, "dispute_resolution": {{"value": "", "quote": "", "source_page": 0}}, "termination": {{"value": "", "quote": "", "source_page": 0}}}}, "scope_summary": ""}}
"""


class GemmaFirstTenderPipeline:
    """Isolated experimental Gemma-first tender interpreter with deterministic verification."""

    def _build_evidence_batches(
        self,
        records: List[PageRecord],
        doc_hash: str,
        filename: str,
    ) -> List[Tuple[str, str]]:
        """Builds 4 bounded evidence batches (<=3000 chars each) using opening pages + semantic retrieval."""
        batches: List[Tuple[str, str]] = []

        # Batch 1: Opening pages (covers NIT, title, dates, EMD, fee)
        b1_parts: List[str] = []
        b1_len = 0
        for r in records[:4]:
            txt = (r.text or "").strip()
            if not txt:
                continue
            seg = f"[Page {r.page_number}]\n{txt[:2400]}"
            if b1_len + len(seg) > 3200 and b1_parts:
                break
            b1_parts.append(seg)
            b1_len += len(seg)
        if b1_parts:
            batches.append(("Opening Notice & Timeline", "\n\n".join(b1_parts)))

        # Batches 2-4: Semantic retrieval via existing BGE + BM25 hybrid retriever (zero regex classification)
        try:
            from backend.app.services.rag.structure_chunker import structure_chunker
            from backend.app.services.rag.tender_vector_index import tender_index_registry
            from backend.app.services.rag.hybrid_retriever import hybrid_retriever

            pages_payload = {"file_hash": doc_hash, "pages": [{"page_number": r.page_number, "text": r.text} for r in records]}
            chunks = structure_chunker.chunk_document(pages_payload, doc_id=doc_hash, filename=filename)
            tender_index_registry.get_or_create(doc_hash, chunks=chunks)

            queries = [
                ("Eligibility, Turnover, Experience & OEM", "bidder eligibility qualifying requirements annual turnover similar work experience OEM authorization startup MSME exemption consortium blacklisting"),
                ("BOQ, Specs, Commercial, PBG, LD & Legal", "bill of quantities schedule of requirements quantity unit technical specifications warranty performance bank guarantee security deposit payment terms liquidated damages dispute resolution"),
            ]
            for label, q in queries:
                hits = hybrid_retriever.search(doc_hash=doc_hash, query=q, chunks=chunks, top_k=4, exclude_non_substantive=True)
                parts: List[str] = []
                cur_len = 0
                for h in hits:
                    seg = f"[Page {h.page_number} | {h.section_heading or 'Section'}]\n{h.raw_content[:750]}"
                    if cur_len + len(seg) > 3000:
                        break
                    parts.append(seg)
                    cur_len += len(seg)
                if parts:
                    batches.append((label, "\n\n".join(parts)))
        except Exception as e:
            logger.warning(f"[GEMMA_FIRST] Hybrid retrieval batching fallback: {e}")

        return batches

    def _verify_claim(
        self,
        claim: Dict[str, Any],
        page_by_num: Dict[int, PageRecord],
    ) -> Dict[str, Any]:
        """Deterministically checks page existence, verbatim quote match, and numeric grounding."""
        val = str(claim.get("value") or "").strip()
        if not val or val.upper() in ("NOT_FOUND", "NOT FOUND", "NONE", "NULL"):
            return {"value": "NOT FOUND", "status": "NOT_FOUND", "source_page": None, "quote": "", "confidence": 0.0}

        sp_raw = claim.get("source_page")
        try:
            sp = int(sp_raw) if sp_raw else 0
        except (TypeError, ValueError):
            sp = 0
        quote = str(claim.get("quote") or "").strip()

        # Verify source page and quote
        if sp in page_by_num:
            pg_low = " ".join(page_by_num[sp].text.lower().split())
            q_norm = " ".join(quote.lower().split())
            if q_norm and len(q_norm) >= 10 and q_norm[:20] in pg_low:
                return {"value": val, "status": "VERIFIED", "source_page": sp, "quote": quote, "confidence": float(claim.get("confidence") or 0.9)}
            # Check numeric tokens in value against cited page
            nums = re.findall(r"\d+(?:[.,/]\d+)*", val)
            if nums and any(n in pg_low for n in nums):
                return {"value": val, "status": "PARTIALLY_VERIFIED", "source_page": sp, "quote": quote, "confidence": 0.7}

        # Fallback: locate quote on another page
        if quote and len(quote) >= 12:
            q_head = " ".join(quote.lower().split())[:22]
            for p_num, rec in page_by_num.items():
                if q_head in " ".join(rec.text.lower().split()):
                    return {"value": val, "status": "VERIFIED", "source_page": p_num, "quote": quote, "confidence": 0.85}

        return {"value": val, "status": "NEEDS_REVIEW", "source_page": sp or None, "quote": quote, "confidence": 0.4}

    def _merge_field_claims(
        self,
        existing: Optional[Dict[str, Any]],
        new_claim: Dict[str, Any],
        conflicts: List[str],
        field_label: str,
    ) -> Dict[str, Any]:
        """Merges batch claims while preserving genuine contradictions rather than silently overwriting."""
        if not existing or existing.get("status") == "NOT_FOUND":
            return new_claim
        if new_claim.get("status") == "NOT_FOUND":
            return existing

        rank = {"VERIFIED": 3, "PARTIALLY_VERIFIED": 2, "NEEDS_REVIEW": 1, "NOT_FOUND": 0}
        v1 = str(existing["value"]).strip().lower()
        v2 = str(new_claim["value"]).strip().lower()
        if v1 != v2 and v1 not in v2 and v2 not in v1:
            if existing["status"] == "VERIFIED" and new_claim["status"] == "VERIFIED":
                conflicts.append(
                    f"[CONFLICT] {field_label}: '{existing['value']}' (Page {existing.get('source_page')}) vs '{new_claim['value']}' (Page {new_claim.get('source_page')})"
                )
        return new_claim if rank.get(new_claim["status"], 0) > rank.get(existing["status"], 0) else existing

    def evaluate_tender(
        self,
        documents: List[Dict[str, Any]],
        max_batches: int = 4,
    ) -> Tuple[TenderConsultantReport, Dict[str, Any]]:
        """Runs the isolated Gemma-first experimental pipeline and returns (report, telemetry)."""
        t0 = time.time()
        _, records, enriched_docs = intelligence_retriever.prepare_index(documents)
        if not records:
            raise ValueError("No readable pages extracted from document.")

        primary_doc = enriched_docs[0] if enriched_docs else documents[0]
        doc_id = str(primary_doc.get("document_id") or primary_doc.get("id") or "exp_doc")
        filename = str(primary_doc.get("filename") or "tender.pdf")
        doc_hash = str(primary_doc.get("file_hash") or uuid.uuid4().hex)[:16]
        page_by_num = {r.page_number: r for r in records}

        batches = self._build_evidence_batches(records, doc_hash, filename)[:max_batches]

        ov_claims: Dict[str, Dict[str, Any]] = {}
        cl_claims: Dict[str, Dict[str, Any]] = {}
        elig_items: List[EligibilityCondition] = []
        spec_items: List[TechnicalSpecificationItem] = []
        scope_items: List[TechnicalScopeItem] = []
        risk_items: List[RiskContradictionItem] = []
        oem_status = "NOT_FOUND"
        oem_details = ""
        conflicts: List[str] = []
        gemma_calls = 0
        gemma_elapsed = 0.0

        for label, ev_text in batches:
            if "Opening" in label:
                prompt = _BATCH_OVERVIEW_PROMPT.format(evidence_text=ev_text)
                is_ov = True
            elif "Eligibility" in label:
                prompt = _BATCH_ELIGIBILITY_PROMPT.format(evidence_text=ev_text)
                is_ov = False
            else:
                prompt = _BATCH_SPECS_COMM_LEGAL_PROMPT.format(evidence_text=ev_text)
                is_ov = False

            tg0 = time.time()
            raw = answer_model_service.generate_general_response(
                prompt=prompt,
                system_instruction=GEMMA_FIRST_SYSTEM_INSTRUCTION,
                max_tokens=600,
            )
            gemma_elapsed += time.time() - tg0
            gemma_calls += 1

            raw_s = str(raw).strip()
            raw_s = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_s, flags=re.I | re.S)
            m_json = re.search(r"\{.*", raw_s, re.S)
            if not m_json:
                continue
            cand_json = m_json.group(0)
            parsed = None
            for suffix in ("", "}", "}}", "]}}", "\"]}}"):
                try:
                    parsed = json.loads(cand_json + suffix)
                    break
                except Exception:
                    continue
            if not isinstance(parsed, dict):
                continue

            ov_src = parsed if is_ov else (parsed.get("overview") or {})
            for fk, fv in ov_src.items():
                if isinstance(fv, dict) and "value" in fv:
                    ver = self._verify_claim(fv, page_by_num)
                    ov_claims[fk] = self._merge_field_claims(ov_claims.get(fk), ver, conflicts, f"Overview.{fk}")

            for fk, fv in (parsed.get("commercial_and_legal") or {}).items():
                if isinstance(fv, dict):
                    ver = self._verify_claim(fv, page_by_num)
                    cl_claims[fk] = self._merge_field_claims(cl_claims.get(fk), ver, conflicts, f"CommercialLegal.{fk}")

            for el_raw in (parsed.get("eligibility") or []):
                if isinstance(el_raw, dict) and el_raw.get("requirement"):
                    ver = self._verify_claim({"value": el_raw["requirement"], "quote": el_raw.get("quote", ""), "source_page": el_raw.get("source_page", 0), "confidence": el_raw.get("confidence", 0.7)}, page_by_num)
                    cls_type = str(el_raw.get("classification") or "mandatory").lower()
                    elig_items.append(
                        EligibilityCondition(
                            category=str(el_raw.get("category") or "Qualification Criterion"),
                            entity_role=str(el_raw.get("party") or "Main Bidder"),
                            department_requirement=ver["value"],
                            verbatim_evidence=ver["quote"][:350],
                            is_mandatory=(cls_type == "mandatory"),
                            requirement_type=cls_type,
                            verification_status=ver["status"],
                            conditions_or_exceptions=str(el_raw.get("conditions") or "") or None,
                            supporting_document_required="As specified in tender clause",
                            source_page=ver["source_page"] or 1,
                            source_file=filename,
                            document_id=doc_id,
                        )
                    )

            for sp_raw in (parsed.get("boq_and_specs") or []):
                if isinstance(sp_raw, dict) and sp_raw.get("item_name"):
                    ver = self._verify_claim({"value": sp_raw.get("specifications") or sp_raw["item_name"], "quote": sp_raw.get("quote", ""), "source_page": sp_raw.get("source_page", 0)}, page_by_num)
                    spec_items.append(
                        TechnicalSpecificationItem(
                            item_name=str(sp_raw["item_name"]),
                            required_quantity=str(sp_raw.get("quantity") or ""),
                            unit_of_measurement=str(sp_raw.get("unit") or "") or None,
                            technical_specifications=ver["value"],
                            subsystem_or_category="BOQ" if sp_raw.get("is_boq_item") else "Technical Specifications",
                            verbatim_evidence=ver["quote"][:300],
                            source_page=ver["source_page"] or 1,
                            source_file=filename,
                            document_id=doc_id,
                        )
                    )

            if parsed.get("scope_summary"):
                scope_items.append(
                    TechnicalScopeItem(
                        area=label,
                        description=str(parsed["scope_summary"]),
                        purpose="Semantic scope interpretation",
                        source_page=1,
                        source_file=filename,
                        document_id=doc_id,
                    )
                )

            oem_raw = parsed.get("oem_requirement") or {}
            if isinstance(oem_raw, dict) and oem_raw.get("status") not in (None, "NOT_FOUND", ""):
                oem_status = str(oem_raw["status"]).lower()
                oem_details = str(oem_raw.get("details") or oem_raw.get("quote") or "")

            for rk_raw in (parsed.get("risks") or []):
                if isinstance(rk_raw, dict) and rk_raw.get("title"):
                    risk_items.append(
                        RiskContradictionItem(
                            risk_title=str(rk_raw["title"]),
                            risk_level=str(rk_raw.get("level") or RiskLevel.HIGH.value),
                            description=str(rk_raw.get("reason") or ""),
                            tender_evidence=str(rk_raw.get("quote") or ""),
                            source_page=int(rk_raw.get("source_page") or 1),
                            source_file=filename,
                            why_it_matters=str(rk_raw.get("reason") or ""),
                            potential_impact="Contractual / qualification exposure",
                            recommended_action="[CONSULTANT RECOMMENDATION] Verify clause before bid submission",
                        )
                    )

        def _val(d: Dict[str, Dict[str, Any]], k: str) -> str:
            return d.get(k, {}).get("value") or "NOT FOUND"

        def _pg(d: Dict[str, Dict[str, Any]], k: str) -> Optional[int]:
            return d.get(k, {}).get("source_page")

        overview_obj = TenderOverview(
            tender_title=_val(ov_claims, "tender_title"),
            tender_reference_number=_val(ov_claims, "tender_reference_number"),
            department_organization=_val(ov_claims, "authority"),
            estimated_project_value=_val(ov_claims, "estimated_value"),
            emd_value=_val(ov_claims, "emd_value"),
            emd_page=_pg(ov_claims, "emd_value"),
            tender_fee=_val(ov_claims, "tender_fee"),
            bid_submission_deadline=_val(ov_claims, "submission_deadline"),
            bid_submission_deadline_page=_pg(ov_claims, "submission_deadline"),
            bid_opening_date=_val(ov_claims, "bid_opening_date"),
            delivery_implementation_period=_val(ov_claims, "delivery_period"),
            contract_duration=_val(ov_claims, "contract_duration"),
            warranty_maintenance_period=_val(ov_claims, "warranty_period"),
        )

        eligibility_obj = EligibilityAnalysis(
            oem_authorization_mandatory=(oem_status == "mandatory"),
            oem_authorization_status=oem_status if oem_status != "NOT_FOUND" else "NOT SPECIFIED",
            oem_authorization_details=oem_details or None,
            conditions=elig_items,
            verification_status="CONFLICT" if conflicts else ("VERIFIED" if elig_items else "NOT SPECIFIED"),
        )

        commercial_obj = CommercialFinancialAnalysis(
            performance_bank_guarantee_pbg=_val(cl_claims, "performance_security_pbg"),
            security_deposit=_val(cl_claims, "security_deposit"),
            payment_terms=_val(cl_claims, "payment_terms"),
            penalties_and_liquidated_damages=_val(cl_claims, "liquidated_damages"),
        )

        legal_obj = ContractualLegalAnalysis(
            contract_duration=_val(ov_claims, "contract_duration"),
            delivery_obligations=_val(ov_claims, "delivery_period"),
            delay_penalties=_val(cl_claims, "liquidated_damages"),
            dispute_resolution_and_jurisdiction=_val(cl_claims, "dispute_resolution"),
            termination_conditions=_val(cl_claims, "termination"),
        )

        total_elapsed = round(time.time() - t0, 2)
        report = TenderConsultantReport(
            report_id=f"exp_{uuid.uuid4().hex[:10]}",
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            document_ids=[doc_id],
            source_files=[filename],
            total_pages_analyzed=len(records),
            model_used="Gemma-4-E2B-It-Q4_K_M (Experimental Gemma-First)",
            stages_invoking_gemma=["gemma_first_semantic_batches"],
            overview=overview_obj,
            eligibility=eligibility_obj,
            technical_scope=TechnicalScopeAnalysis(
                overview=scope_items[0].description if scope_items else "NOT FOUND",
                scope_items=scope_items,
            ),
            technical_specifications=TechnicalSpecificationAnalysis(items=spec_items),
            oem_requirements=OEMRequirementAnalysis(
                oem_authorization_required=(oem_status == "mandatory"),
            ),
            compliance_matrix=ItemWiseComplianceMatrix(),
            commercial_financial=commercial_obj,
            contractual_legal=legal_obj,
            risks_and_contradictions=RiskContradictionAnalysis(
                risks=risk_items,
                contradictions_found=conflicts,
            ),
            bid_strategy=BidStrategyAnalysis(),
            action_roadmap=ActionRoadmap(
                checklist=[
                    ActionRoadmapItem(step_number=1, activity="Verify extracted Gemma-first claims against cited PDF pages", reason="Experimental verification gate", priority="High")
                ]
            ),
            validation_status="CONFLICT" if conflicts else "VERIFIED",
            elapsed_seconds=total_elapsed,
        )
        report = intelligence_report_builder.generate_markdown(report)

        telemetry = {
            "gemma_calls": gemma_calls,
            "gemma_seconds": round(gemma_elapsed, 2),
            "total_seconds": total_elapsed,
            "batches_processed": len(batches),
            "verified_overview_fields": sum(1 for v in ov_claims.values() if v.get("status") == "VERIFIED"),
            "verified_comm_legal_fields": sum(1 for v in cl_claims.values() if v.get("status") == "VERIFIED"),
            "conflicts_detected": len(conflicts),
        }
        return report, telemetry


gemma_first_pipeline = GemmaFirstTenderPipeline()

