"""Document Workflow Router for MYGPT General Document Understanding."""

from .schemas import (
    DocumentClassificationResult,
    DocumentRouteDecision,
    DocumentType,
)


_ROUTE_MAP = {
    DocumentType.TENDER: (
        "tender_extraction_and_intelligence",
        "Analyze Tender",
        True,
        "Tender document identified. Ready for 25-field extraction and 11-dimension analysis.",
    ),
    DocumentType.RESUME: (
        "resume_future",
        "Resume extraction is not yet available.",
        False,
        "Detected Resume / CV. Dedicated resume extraction workflow is not yet available.",
    ),
    DocumentType.INVOICE: (
        "invoice_future",
        "Invoice extraction is not yet available.",
        False,
        "Detected Invoice. Dedicated invoice extraction workflow is not yet available.",
    ),
    DocumentType.PURCHASE_ORDER: (
        "purchase_order_future",
        "Purchase Order extraction is not yet available.",
        False,
        "Detected Purchase Order. Dedicated purchase order workflow is not yet available.",
    ),
    DocumentType.BOQ: (
        "boq_future",
        "BOQ extraction is not yet available.",
        False,
        "Detected standalone BOQ. Dedicated BOQ extraction workflow is not yet available.",
    ),
    DocumentType.TECHNICAL_DATASHEET: (
        "datasheet_future",
        "Technical Datasheet extraction is not yet available.",
        False,
        "Detected Technical Datasheet. Dedicated datasheet extraction workflow is not yet available.",
    ),
    DocumentType.AGREEMENT: (
        "agreement_future",
        "Agreement / Contract extraction is not yet available.",
        False,
        "Detected Agreement / Contract. Dedicated contract extraction workflow is not yet available.",
    ),
    DocumentType.GENERAL_DOCUMENT: (
        "general_qa",
        "Ask Questions (General Q&A)",
        True,
        "General document indexed for conversational Q&A.",
    ),
    DocumentType.SPREADSHEET: (
        "excel_analysis",
        "Analyze, Calculate & Reconcile",
        True,
        "Spreadsheet workbook profiled and ready for calculations, filtering, comparison, and Excel export.",
    ),
    DocumentType.MIXED: (
        "clarification_required",
        "Confirm Document Type",
        False,
        "Multiple document types detected across pages. Please confirm how you want to process this file.",
    ),
    DocumentType.UNKNOWN: (
        "clarification_required",
        "Confirm Document Type",
        False,
        "Could not reliably determine document type. Please confirm what type of document this is.",
    ),
}


class DocumentRouter:
    """Routes a validated DocumentClassificationResult to the appropriate workflow."""

    def route(self, classification: DocumentClassificationResult) -> DocumentRouteDecision:
        workflow, label, available, msg = _ROUTE_MAP.get(
            classification.document_type,
            _ROUTE_MAP[DocumentType.UNKNOWN],
        )
        return DocumentRouteDecision(
            document_type=classification.document_type,
            workflow=workflow,
            action_label=label,
            action_available=available,
            message=msg,
            requires_confirmation=classification.requires_confirmation,
            classification=classification,
        )


general_document_router = DocumentRouter()

