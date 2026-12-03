"""CanonicalEvidenceStore Bridge & RAG/Gemma Integration for Experimental VLM Pipeline."""

import os
import time
from typing import Any, Dict, List
import psutil
from loguru import logger

from backend.app.services.document_understanding.document_understanding_models import (
    CanonicalEvidenceStore,
    ConflictRecord,
    DocumentUnderstandingRequirement,
    PageUnderstandingResult,
    RequirementCategory,
    RequirementClassification,
    VerificationStatus,
)
from backend.app.services.llm.vision_model import vision_model
from backend.app.services.tender.tender_extractor import tender_extractor
from backend.app.services.tender_intelligence.intelligence_engine import tender_intelligence_engine


def build_canonical_store(
    document_id: str,
    filename: str,
    pdf_hash: str,
    total_pages: int,
    reconciled_pages: List[Dict[str, Any]],
) -> CanonicalEvidenceStore:
    """Populates CanonicalEvidenceStore with reconciled multi-source page evidence."""
    store = CanonicalEvidenceStore(
        document_id=document_id,
        filename=filename,
        total_pages=total_pages,
        file_hash=pdf_hash,
    )

    for rp in reconciled_pages:
        pnum = rp["page_number"]
        qwen = rp.get("qwen_output") or {}
        status_enum = (
            VerificationStatus.VERIFIED
            if rp["review_status"] == "VERIFIED"
            else VerificationStatus.NEEDS_REVIEW
        )

        reqs: List[DocumentUnderstandingRequirement] = []
        for idx, fv in enumerate(qwen.get("financial_values") or [], 1):
            label = fv.get("label", "Financial Value") if isinstance(fv, dict) else "Financial Value"
            val = fv.get("value", fv) if isinstance(fv, dict) else str(fv)
            req = DocumentUnderstandingRequirement(
                requirement_id=f"vlm_{pdf_hash[:8]}_p{pnum}_fin_{idx}",
                original_text=f"{label}: {val}",
                interpreted_meaning=f"Visual + native reconciled {label}",
                source_filename=filename,
                source_page_number=pnum,
                section_name=str(qwen.get("document_section") or "GENERAL"),
                requirement_category=RequirementCategory.EMD_SECURITY,
                extracted_value=str(val),
                confidence=rp["confidence"],
                status=status_enum,
                contradiction_flag=bool(rp["conflicts"]),
                conflict_notes=str(rp["conflicts"][0]["reason"]) if rp["conflicts"] else None,
            )
            reqs.append(req)
            store.all_requirements.append(req)

        for idx, dt in enumerate(qwen.get("dates_and_times") or [], 1):
            ev = dt.get("event", "Schedule Event") if isinstance(dt, dict) else "Schedule Event"
            d_val = f"{dt.get('date', '')} {dt.get('time', '')}".strip() if isinstance(dt, dict) else str(dt)
            req = DocumentUnderstandingRequirement(
                requirement_id=f"vlm_{pdf_hash[:8]}_p{pnum}_dt_{idx}",
                original_text=f"{ev}: {d_val}",
                interpreted_meaning=f"Schedule milestone {ev}",
                source_filename=filename,
                source_page_number=pnum,
                section_name=str(qwen.get("document_section") or "KEY DATES"),
                requirement_category=RequirementCategory.DELIVERY_TIMELINES,
                extracted_value=d_val,
                confidence=rp["confidence"],
                status=status_enum,
                contradiction_flag=bool(rp["conflicts"]),
            )
            reqs.append(req)
            store.all_requirements.append(req)

        store.page_understandings[pnum] = PageUnderstandingResult(
            page_number=pnum,
            filename=filename,
            page_purpose=str(qwen.get("page_heading") or qwen.get("document_section") or "Tender Page"),
            section_name=str(qwen.get("document_section") or "GENERAL"),
            has_tables=bool(rp["native_tables"] or qwen.get("tables")),
            requirements=reqs,
        )

    return store


def to_enriched_document_payload(
    pdf_path: str,
    filename: str,
    pdf_hash: str,
    reconciled_pages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Builds a document dict preserving native text, pipe tables, OCR, and Qwen2-VL annotations."""
    pages_payload: List[Dict[str, Any]] = []
    full_parts: List[str] = []

    for rp in reconciled_pages:
        pnum = rp["page_number"]
        qwen = rp.get("qwen_output") or {}
        parts: List[str] = []
        if rp["native_text"]:
            parts.append(rp["native_text"])
        if rp["table_markdown"]:
            parts.append(rp["table_markdown"])
        if rp["ocr_text"]:
            parts.append(rp["ocr_text"])

        # Append reconciled Qwen2-VL visual annotations without replacing native text
        vlm_notes: List[str] = []
        if qwen.get("diagram_components"):
            vlm_notes.append(f"Diagram Components: {qwen['diagram_components']}")
        if qwen.get("diagram_relationships"):
            vlm_notes.append(f"Diagram Relationships: {qwen['diagram_relationships']}")
        if rp["visual_only"]:
            vlm_notes.append(f"Visual-Only Findings: {rp['visual_only']}")
        if rp["conflicts"]:
            vlm_notes.append(f"VLM Conflicts (NEEDS_REVIEW): {rp['conflicts']}")
        if vlm_notes:
            parts.append("[QWEN2_VL_VISUAL_EVIDENCE]\n" + "\n".join(vlm_notes))

        combined = "\n\n".join(parts).strip()
        full_parts.append(f"--- Page {pnum} ---\n{combined}")
        pages_payload.append({
            "page_number": pnum,
            "text": combined,
            "native_text": rp["native_text"],
            "tables": rp["native_tables"],
            "is_ocr": bool(rp["ocr_text"]),
            "extraction_method": f"reconciled_vlm:{rp['conflict_status']}",
            "extraction_status": "SUCCESS" if combined else "EMPTY_PAGE",
        })

    return {
        "document_id": pdf_hash[:16],
        "filename": filename,
        "file_path": pdf_path,
        "file_hash": pdf_hash,
        "raw_text": "\n\n".join(full_parts),
        "pages": pages_payload,
    }


def run_experimental_end_to_end(
    pdf_path: str,
    max_pages: int | None = None,
    force_refresh_vlm: bool = False,
    run_gemma_11d: bool = True,
) -> Dict[str, Any]:
    """Runs Stage 2-5: Qwen2-VL full-page -> Reconcile -> Unload VLM -> CanonicalStore -> RAG + Gemma."""
    from backend.app.services.experimental_vlm.qwen_page_processor import QwenFullPageProcessor
    from backend.app.services.experimental_vlm.evidence_reconciler import EvidenceReconciler

    proc = psutil.Process(os.getpid())
    t_all = time.time()

    processor = QwenFullPageProcessor(max_dim=560, max_tokens=420)
    vlm_res = processor.process_pdf(pdf_path, max_pages=max_pages, force_refresh=force_refresh_vlm)

    # Critical RAM safety: unload Qwen2-VL before loading BGE/FAISS/Gemma
    vision_model.unload()

    reconciler = EvidenceReconciler()
    reconciled = reconciler.reconcile_pages(vlm_res["pages"])

    store = build_canonical_store(
        document_id=vlm_res["pdf_hash"][:16],
        filename=vlm_res["filename"],
        pdf_hash=vlm_res["pdf_hash"],
        total_pages=vlm_res["total_pages"],
        reconciled_pages=reconciled,
    )
    doc_payload = to_enriched_document_payload(
        pdf_path=pdf_path,
        filename=vlm_res["filename"],
        pdf_hash=vlm_res["pdf_hash"],
        reconciled_pages=reconciled,
    )

    ext_25f = tender_extractor.extract_from_documents([doc_payload], use_llm=False)
    rep_11d = None
    if run_gemma_11d:
        rep_11d = tender_intelligence_engine.evaluate_tender([doc_payload], force_refresh=True)

    peak_rss = max(
        vlm_res["telemetry"]["peak_rss_mb"],
        round(proc.memory_info().rss / (1024 * 1024), 1),
    )

    return {
        "filename": vlm_res["filename"],
        "pdf_hash": vlm_res["pdf_hash"],
        "total_pages": vlm_res["total_pages"],
        "processed_pages": vlm_res["processed_pages"],
        "vlm_telemetry": vlm_res["telemetry"],
        "reconciliation_summary": {
            "agreed_pages": sum(1 for r in reconciled if r["conflict_status"] == "AGREED"),
            "conflict_pages": sum(1 for r in reconciled if r["conflict_status"] == "CONFLICT"),
            "visual_only_pages": sum(1 for r in reconciled if r["conflict_status"] == "VISUAL_ONLY"),
            "needs_review_pages": sum(1 for r in reconciled if r["review_status"] == "NEEDS_REVIEW"),
        },
        "canonical_requirements_count": len(store.all_requirements),
        "extraction_25f": ext_25f.all_fields_flat(),
        "report_11d": rep_11d,
        "total_pipeline_seconds": round(time.time() - t_all, 2),
        "peak_rss_mb": peak_rss,
    }

