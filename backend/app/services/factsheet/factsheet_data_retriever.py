"""Factsheet Data Retriever.

Retrieves structured facts, citations, source pages, and confidence metadata
from existing 11-Dimension Tender Intelligence and 25-Field extraction outputs.
Never performs a second extraction or direct DB access.
"""

from typing import Any, Dict, List, Optional


NOT_FOUND_TEXT = "Not Found in Tender Document"


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        s = val.strip().lower()
        return s in ("", "not_found", "not found", "not specified", "not specified in document", "n/a", "none", "null")
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


class FactsheetDataRetriever:
    """Extracts and normalizes facts from 11-Dimension intelligence and 25-field outputs."""

    def retrieve(
        self,
        tender_intelligence: Optional[Dict[str, Any]] = None,
        fields_25: Optional[Dict[str, Any]] = None,
        tender_id: str = "",
        document_name: str = "",
        document_path: str = "",
    ) -> Dict[str, Any]:
        """Normalizes and consolidates raw 11-dim and 25-field data into a unified fact bundle."""
        ti = tender_intelligence if isinstance(tender_intelligence, dict) else {}
        f25 = fields_25 if isinstance(fields_25, dict) else {}

        overview = ti.get("overview") if isinstance(ti.get("overview"), dict) else {}
        eligibility = ti.get("eligibility") if isinstance(ti.get("eligibility"), dict) else {}
        tech_scope = ti.get("technical_scope") if isinstance(ti.get("technical_scope"), dict) else {}
        tech_specs = ti.get("technical_specifications") if isinstance(ti.get("technical_specifications"), dict) else {}
        oem_req = ti.get("oem_requirements") if isinstance(ti.get("oem_requirements"), dict) else {}
        compliance = ti.get("compliance_matrix") if isinstance(ti.get("compliance_matrix"), dict) else {}
        commercial = ti.get("commercial_financial") if isinstance(ti.get("commercial_financial"), dict) else {}
        contractual = ti.get("contractual_legal") if isinstance(ti.get("contractual_legal"), dict) else {}
        risks = ti.get("risks_and_contradictions") if isinstance(ti.get("risks_and_contradictions"), dict) else {}
        strategy = ti.get("bid_strategy") if isinstance(ti.get("bid_strategy"), dict) else {}
        roadmap = ti.get("action_roadmap") if isinstance(ti.get("action_roadmap"), dict) else {}

        # Build citation lookup by page/clause for quick evidence attachment
        citations: List[Dict[str, Any]] = []
        for c in (overview.get("citations") or []) + (commercial.get("citations") or []):
            if isinstance(c, dict):
                citations.append(c)

        source_files = ti.get("source_files") or ([document_name] if document_name else [])
        resolved_doc_name = document_name or (source_files[0] if source_files else "")
        resolved_tid = (
            tender_id
            or self._f25_val(f25, "tender_id")
            or (overview.get("tender_reference_number") if not _is_missing(overview.get("tender_reference_number")) else "")
        )

        return {
            "meta": {
                "tender_id": resolved_tid or NOT_FOUND_TEXT,
                "document_name": resolved_doc_name or NOT_FOUND_TEXT,
                "document_path": document_path or "",
                "total_pages_analyzed": ti.get("total_pages_analyzed") or 0,
                "report_id": ti.get("report_id") or "",
                "model_used": ti.get("model_used") or "Gemma-4-E2B-It-Q4_K_M",
                "validation_status": ti.get("validation_status") or "VERIFIED",
                "has_11_dim": bool(ti),
                "has_25_fields": bool(f25),
            },
            "dimensions": {
                "overview": overview,
                "eligibility": eligibility,
                "technical_scope": tech_scope,
                "technical_specifications": tech_specs,
                "oem_requirements": oem_req,
                "compliance_matrix": compliance,
                "commercial_financial": commercial,
                "contractual_legal": contractual,
                "risks_and_contradictions": risks,
                "bid_strategy": strategy,
                "action_roadmap": roadmap,
            },
            "fields_25": f25,
            "citations": citations,
        }

    @staticmethod
    def _f25_val(f25: Dict[str, Any], key: str) -> Optional[str]:
        entry = f25.get(key)
        if isinstance(entry, dict):
            val = entry.get("value")
            if not _is_missing(val):
                return str(val).strip()
        elif not _is_missing(entry):
            return str(entry).strip()
        return None

    @staticmethod
    def f25_fact(f25: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
        """Returns normalized fact dict from 25-field extraction if found."""
        entry = f25.get(key)
        if not isinstance(entry, dict):
            return None
        val = entry.get("value")
        if _is_missing(val):
            return None
        return {
            "value": str(val).strip(),
            "source_page": entry.get("source_page"),
            "source_text": entry.get("source_text"),
            "confidence": entry.get("confidence"),
            "status": entry.get("status") or "VERIFIED",
            "source": "25-Field Extraction",
        }

    @staticmethod
    def dim_fact(
        dim: Dict[str, Any],
        key: str,
        page_key: Optional[str] = None,
        source_label: str = "11-Dimension Intelligence",
    ) -> Optional[Dict[str, Any]]:
        """Returns normalized fact dict from an 11-dimension dict if present."""
        val = dim.get(key)
        if _is_missing(val):
            return None
        page = dim.get(page_key) if page_key else None
        return {
            "value": str(val).strip() if not isinstance(val, (list, dict)) else val,
            "source_page": page if isinstance(page, int) and page > 0 else None,
            "source_text": None,
            "confidence": None,
            "status": "VERIFIED",
            "source": source_label,
        }

