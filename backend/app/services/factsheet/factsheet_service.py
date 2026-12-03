"""Tender Factsheet Orchestration Service (Hybrid Architecture).

Pipeline:
1. Reuse existing 25-field extraction + 11-Dimension Tender Intelligence.
2. Retrieve structured facts & citations (FactsheetDataRetriever).
3. Gemma (gemma-4-E2B-it-Q4_K_M) selects & summarizes key decision-making facts
   matching the Bank of Baroda reference template (GemmaFactsheetSelector).
4. Map into exact 12 reference sections (FactsheetMapper).
5. Validate evidence, numbers, dates & contradictions in Python (FactsheetValidator).
6. Render concise Bank of Baroda-style PDF (FactsheetPdfGenerator).
"""

import os
import time
from typing import Any, Dict, Optional
from loguru import logger

from backend.app.services.factsheet.factsheet_data_retriever import FactsheetDataRetriever
from backend.app.services.factsheet.factsheet_gemma_selector import gemma_factsheet_selector
from backend.app.services.factsheet.factsheet_mapper import FactsheetMapper
from backend.app.services.factsheet.factsheet_validator import FactsheetValidator
from backend.app.services.factsheet.factsheet_pdf_generator import FactsheetPdfGenerator


class FactsheetService:
    """Orchestrates hybrid Gemma + Python 12-section Tender Factsheet generation."""

    def __init__(self) -> None:
        self.retriever = FactsheetDataRetriever()
        self.selector = gemma_factsheet_selector
        self.mapper = FactsheetMapper()
        self.validator = FactsheetValidator()
        self.pdf_generator = FactsheetPdfGenerator()

    def generate_factsheet(
        self,
        tender_id: str = "",
        document_path: Optional[str] = None,
        tender_intelligence: Optional[Dict[str, Any]] = None,
        fields_25: Optional[Dict[str, Any]] = None,
        force_regenerate: bool = False,
        generate_pdf: bool = True,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()

        resolved_doc_name = ""
        if not tender_intelligence:
            from backend.app.services.assistant.tender_intelligence_service import tender_intelligence_service

            if force_regenerate and document_path:
                from backend.app.services.tender_intelligence import tender_intelligence_engine

                resolved_path = document_path
                if not os.path.isabs(resolved_path):
                    candidate = os.path.join("C:/xampp/htdocs/ibid", resolved_path.replace("\\", "/").lstrip("/"))
                    if os.path.exists(candidate):
                        resolved_path = os.path.abspath(candidate)
                if not os.path.exists(resolved_path):
                    return {
                        "success": False,
                        "status": "FAILED",
                        "error": f"Tender document not found on disk for '{tender_id or resolved_path}'.",
                    }
                docs = [{"file_path": resolved_path, "filename": os.path.basename(resolved_path)}]
                report = tender_intelligence_engine.evaluate_tender(docs, force_refresh=True)
                tender_intelligence = report.model_dump()
                resolved_doc_name = os.path.basename(resolved_path)
            else:
                res = tender_intelligence_service.get_tender_consultant_report(
                    tender_id=tender_id or "",
                    doc_path_override=document_path,
                )
                if not res.get("success"):
                    return {
                        "success": False,
                        "status": "FAILED",
                        "error": res.get("error") or "Failed to retrieve 11-dimension intelligence for factsheet.",
                    }
                tender_intelligence = res.get("tender_intelligence")
                resolved_doc_name = res.get("document_name") or ""
                document_path = res.get("document_path") or document_path

        # Stage 2: Retrieve structured bundle
        bundle = self.retriever.retrieve(
            tender_intelligence=tender_intelligence,
            fields_25=fields_25,
            tender_id=tender_id,
            document_name=resolved_doc_name,
            document_path=document_path or "",
        )

        # Stage 3: Gemma intelligent selection & concise summarization
        gemma_selection = self.selector.select_factsheet_content(
            bundle=bundle,
            force_regenerate=force_regenerate,
        )

        # Stage 4 & 5: Dynamic Reference Field Mapping + Python Evidence Validation
        mapped = self.mapper.map_to_12_sections(bundle, gemma_selection=gemma_selection)
        validated = self.validator.validate(mapped, bundle=bundle)

        # Stage 6: PDF Generation
        pdf_info = None
        if generate_pdf:
            try:
                pdf_info = self.pdf_generator.generate_pdf(validated)
            except Exception as pdf_err:
                logger.error(f"[FACTSHEET] PDF generation failed: {pdf_err}")
                validated.setdefault("validation", {}).setdefault("warnings", []).append(
                    f"PDF rendering encountered an issue: {pdf_err}"
                )

        elapsed = round(time.perf_counter() - t0, 3)
        return {
            "success": True,
            "status": "COMPLETED",
            "tender_id": validated["meta"]["tender_id"],
            "document_name": validated["meta"]["document_name"],
            "gemma_used": bool(gemma_selection.get("gemma_used")),
            "factsheet": validated,
            "pdf_id": pdf_info["pdf_id"] if pdf_info else None,
            "pdf_page_count": pdf_info["page_count"] if pdf_info else 0,
            "validation_warnings": validated.get("validation", {}).get("warnings", []),
            "elapsed_seconds": elapsed,
        }


factsheet_service = FactsheetService()
