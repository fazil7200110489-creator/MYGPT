"""API Router for Company AI Central Platform.
Provides endpoints for natural-language request routing, department metadata, and capability discovery.
"""

import re
import time
import json
from typing import Dict, Any, List, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Body, HTTPException, status, UploadFile, File, Form, Query, Request
from fastapi.responses import StreamingResponse
from loguru import logger

from backend.app.schemas.department import (
    RoutingDecision, RouteRequest, DepartmentInfo
)
from backend.app.schemas.security import KnowledgeSearchRequest
from backend.app.schemas.company_ai import (
    CompanyAIChatRequest, CompanyAIChatResponse, AIStatusResponse, RenameConversationRequest
)
from backend.app.services.routing.intent_router import intent_router
from backend.app.departments.department_registry import department_registry
from backend.app.services.rag.department_rag import department_rag
from backend.app.services.company_ai_service import company_ai_service
from backend.app.services.document_manager import document_manager
from backend.app.services.document_parser import document_parser
from backend.app.services.processing_progress_tracker import processing_progress_tracker
from backend.app.services.conversation_context_manager import conversation_context_manager
from backend.app.services.excel.workbook_detector import workbook_detector
from backend.app.services.excel.excel_aggregator import excel_aggregator

router = APIRouter(prefix="/company", tags=["Company AI"])


@router.post("/route", response_model=RoutingDecision)
async def route_company_request(req: RouteRequest) -> RoutingDecision:
    """Analyzes a natural language user request and determines target department,
    specific intent, required tools, and permission level without executing any tools.
    """
    try:
        decision = intent_router.route(req)
        logger.info(
            f"Company AI Route Decision: Dept={decision.department}, "
            f"Intent={decision.intent}, Confidence={decision.confidence:.2f}"
        )
        return decision
    except Exception as e:
        logger.error(f"Error in Company AI router: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Intent routing failure: {str(e)}"
        )


@router.post("/chat", response_model=CompanyAIChatResponse)
async def chat_with_company_ai(req: CompanyAIChatRequest) -> CompanyAIChatResponse:
    """Primary chat endpoint for Company AI.
    Executes: MYGPT Router -> RBAC Permission Check -> Department Workflow / Deterministic Tools ->
    Verified Result Contract -> Local Qwen Answer Formatting -> Final Response.
    """
    try:
        return company_ai_service.process_chat(req)
    except Exception as e:
        logger.error(f"Company AI chat error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Company AI processing failed: {str(e)}"
        )


@router.get("/ai/status", response_model=AIStatusResponse)
async def get_ai_status() -> AIStatusResponse:
    """Returns local AI status and answer model availability."""
    return company_ai_service.get_ai_status()


@router.get("/departments", response_model=List[DepartmentInfo])
async def list_company_departments() -> List[DepartmentInfo]:
    """Returns metadata for legacy company departments (deprecated compatibility)."""
    return department_registry.list_departments()


@router.get("/capabilities")
async def list_capabilities() -> List[Dict[str, Any]]:
    """Returns metadata for all available general-purpose AI capabilities."""
    from backend.app.services.capabilities import capability_registry
    return [
        {
            "name": cap.capability_name,
            "description": cap.__doc__.strip().split("\n")[0] if cap.__doc__ else cap.capability_name
        }
        for cap in capability_registry.get_all()
    ]


@router.post("/knowledge/search")
async def search_department_knowledge(req: KnowledgeSearchRequest) -> List[Dict[str, Any]]:
    """(Development/Test Endpoint) Performs department-scoped, permission-filtered knowledge retrieval."""
    try:
        results = department_rag.retrieve(
            query=req.query,
            department=req.department,
            user_role=req.user_role or "EMPLOYEE",
            user_id=req.user_id or "dev_user",
            top_k=req.top_k
        )
        return results
    except Exception as e:
        logger.error(f"Error searching department knowledge: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Knowledge retrieval failed: {str(e)}"
        )


@router.get("/conversations")
async def list_company_conversations() -> List[Dict[str, Any]]:
    """Retrieves all persistent conversations sorted by most recent."""
    return company_ai_service.list_conversations()


@router.get("/conversations/{conversation_id}")
async def get_company_conversation(conversation_id: str) -> Dict[str, Any]:
    """Retrieves details, messages, and document references for a specific conversation."""
    return company_ai_service.get_conversation(conversation_id)


@router.delete("/conversations/{conversation_id}")
async def delete_company_conversation(conversation_id: str) -> Dict[str, Any]:
    """Deletes a conversation and its persisted history."""
    success = company_ai_service.delete_conversation(conversation_id)
    return {"success": success, "conversation_id": conversation_id}


@router.patch("/conversations/{conversation_id}")
async def rename_company_conversation_patch(conversation_id: str, req: RenameConversationRequest) -> Dict[str, Any]:
    """Renames a conversation (PATCH)."""
    return company_ai_service.rename_conversation(conversation_id, req.title)


@router.post("/conversations/{conversation_id}/rename")
async def rename_company_conversation_post(conversation_id: str, req: RenameConversationRequest) -> Dict[str, Any]:
    """Renames a conversation (POST alias for frontend ease)."""
    return company_ai_service.rename_conversation(conversation_id, req.title)


@router.get("/chat/history")
async def get_chat_history(session_id: str = "default_session") -> List[Dict[str, Any]]:
    """Retrieves conversation history for a specific session."""
    return company_ai_service.get_history(session_id)


@router.post("/chat/reset")
async def reset_chat_history(session_id: str = "default_session") -> Dict[str, Any]:
    """Clears conversation history for a specific session."""
    company_ai_service.clear_history(session_id)
    return {"success": True, "message": f"Session '{session_id}' reset successfully."}


def _is_tender_document(text_lower: str, file_lower: str, file_type: str) -> bool:
    """Detects whether an uploaded file (PDF, DOCX, XLSX, scanned image, etc.) belongs to a tender."""
    tender_cues = [
        "notice inviting tender", "notice inviting e-tender", "notice inviting",
        "e-tender", "earnest money", "emd", "bid submission", "tender no",
        "tender id", "nit no", "pre-bid", "corrigendum", "technical bid",
        "financial bid", "bill of quantities", "boq", "tender value",
        "bid security", "eprocure", "wbtenders", "tender fee", "opening of bid",
    ]
    hits = sum(1 for cue in tender_cues if cue in text_lower)
    strong_fname = any(k in file_lower for k in ("tender", "nit_", "nit-", "corrigendum", "boq", "rfp"))
    if hits >= 2:
        return True
    if strong_fname and (hits >= 1 or len(text_lower.strip()) > 30):
        return True
    return False


def _process_single_upload(
    filename: str,
    content_bytes: bytes,
    session_id: str,
    user_role: str = "EMPLOYEE",
    user_id: str = "dev_user",
    department: Optional[str] = None,
    nas_path: Optional[str] = None,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Internal helper to save, parse once (with hash caching), classify, and register an uploaded file."""
    t_save0 = time.perf_counter()
    if task_id:
        processing_progress_tracker.update_stage(
            task_id, "receiving_document", f"Receiving tender document '{filename}'", status="completed", session_id=session_id
        )

    # 1. Save document once without redundant pre-parse (we parse cleanly right below)
    doc_meta = document_manager.upload_document(filename, content_bytes, pre_parse=False)
    doc_id = doc_meta["id"]
    filepath = doc_meta["file_path"]
    file_type = doc_meta["file_type"]
    file_hash = doc_meta.get("file_hash")
    save_ms = round((time.perf_counter() - t_save0) * 1000, 2)

    if task_id:
        mb_size = round(len(content_bytes) / (1024 * 1024), 2)
        processing_progress_tracker.update_stage(
            task_id, "upload_completed", f"Upload completed ({mb_size} MB)", status="completed", session_id=session_id, document_id=doc_id
        )
        processing_progress_tracker.update_stage(
            task_id, "extracting_pdf", f"Extracting PDF content from '{filename}'...", status="running", session_id=session_id, document_id=doc_id
        )

    # 2. Extract text + full per-page/sheet metadata via document_parser (single pass + cache)
    t_parse0 = time.perf_counter()
    extracted_text = ""
    parsed: Dict[str, Any] = {}
    parse_error: Optional[str] = None
    try:
        parsed = document_parser.parse(filepath, file_hash=file_hash)
        extracted_text = parsed.get("text", "")
        pages_count = parsed.get("total_pages") or len(parsed.get("pages") or [])
        if task_id:
            processing_progress_tracker.update_stage(
                task_id, "extracting_pdf", f"Extracted content from '{filename}'", status="completed", session_id=session_id, document_id=doc_id
            )
            processing_progress_tracker.update_stage(
                task_id, "reading_pages", f"Reading document pages and tables ({pages_count} pages extracted)", status="completed", session_id=session_id, document_id=doc_id
            )
    except Exception as parse_err:
        parse_error = str(parse_err)
        if task_id:
            processing_progress_tracker.fail_task(
                task_id, "extracting_pdf", f"Unable to extract the document content: {parse_err}", document_id=doc_id
            )
        logger.warning(f"document_parser failed on {filename}: {parse_err}, attempting fallback")
        if file_type in [".txt", ".md", ".csv", ".json"] or file_type in {
            ".php", ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".cs",
            ".cpp", ".c", ".sql", ".html", ".css", ".xml", ".yaml", ".yml"
        }:
            extracted_text = content_bytes.decode("utf-8", errors="ignore")
        elif file_type in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".svg"}:
            extracted_text = f"[Image attachment: {filename}]"
        elif file_type == ".pdf":
            try:
                from pypdf import PdfReader
                import io
                reader = PdfReader(io.BytesIO(content_bytes))
                extracted_text = "\n".join([p.extract_text() or "" for p in reader.pages])
            except Exception:
                extracted_text = f"Uploaded PDF document: {filename}"
        else:
            extracted_text = f"[Unreadable document '{filename}': {parse_err}]"
    parse_ms = round((time.perf_counter() - t_parse0) * 1000, 2)

    # 3. Classify document type and extract structured fields purely from authentic text
    from backend.app.core.config import settings
    text_lower = extracted_text.lower()
    file_lower = filename.lower()
    doc_type = "GENERAL_DOCUMENT"
    structured_data: Dict[str, Any] = {}
    classification_payload: Optional[Dict[str, Any]] = None
    routing_payload: Optional[Dict[str, Any]] = None

    if settings.ENABLE_GENERAL_DOC_CLASSIFICATION:
        from backend.app.services.document_classifier import (
            DocumentType,
            general_document_classifier,
            general_document_router,
        )

        cls_res = general_document_classifier.classify(
            extracted_text=extracted_text,
            pages=parsed.get("pages"),
            sheets=parsed.get("sheets"),
            filename=filename,
            file_type=file_type,
            use_gemma=False,
        )
        route_res = general_document_router.route(cls_res)
        classification_payload = cls_res.model_dump()
        routing_payload = route_res.model_dump()

        _dt_map = {
            DocumentType.TENDER: "TENDER",
            DocumentType.RESUME: "RESUME",
            DocumentType.INVOICE: "INVOICE",
            DocumentType.PURCHASE_ORDER: "PURCHASE_ORDER",
            DocumentType.BOQ: "BOQ",
            DocumentType.TECHNICAL_DATASHEET: "TECHNICAL_DATASHEET",
            DocumentType.AGREEMENT: "AGREEMENT",
            DocumentType.SPREADSHEET: "EXCEL",
            DocumentType.MIXED: "MIXED",
            DocumentType.UNKNOWN: "UNKNOWN",
            DocumentType.GENERAL_DOCUMENT: "GENERAL_DOCUMENT",
        }
        doc_type = _dt_map.get(cls_res.document_type, "GENERAL_DOCUMENT")
        is_excel_ext = file_type in [".xlsx", ".xls", ".csv"] or filename.lower().endswith((".xlsx", ".xls", ".csv"))
        if doc_type == "GENERAL_DOCUMENT" and is_excel_ext:
            doc_type = "EXCEL"
        structured_data = {
            "document_name": filename,
            "document_type": doc_type,
            "total_pages": parsed.get("total_pages", len(parsed.get("pages", [])) or 1),
            "sheets": parsed.get("sheets", []),
            "ocr_pages": parsed.get("ocr_pages", []),
            "unreadable_pages": parsed.get("unreadable_pages", []),
            "supporting_evidence": cls_res.supporting_evidence,
            "requires_confirmation": cls_res.requires_confirmation,
        }
        if is_excel_ext:
            try:
                from backend.app.services.excel.data_profiler import dynamic_excel_profiler
                schema_profile = dynamic_excel_profiler.profile_workbook(filepath, filename=filename)
                structured_data["schema_profile"] = schema_profile
                structured_data["worksheet_names"] = schema_profile.get("worksheet_names", [])
                first_sheet_prof = next(iter((schema_profile.get("sheets") or {}).values()), {})
                structured_data["headers"] = first_sheet_prof.get("columns", [])
                structured_data["total_rows"] = sum(s.get("total_rows", 0) for s in (schema_profile.get("sheets") or {}).values())
            except Exception as prof_err:
                logger.warning(f"dynamic_excel_profiler failed for {filename}: {prof_err}")
            try:
                inspection = excel_aggregator.inspect_workbook(filepath)
                wb_type = inspection.get("workbook_type", "GENERIC")
                structured_data.update({
                    "workbook_type": wb_type,
                    "worksheet_names": structured_data.get("worksheet_names") or inspection.get("worksheet_names", []),
                    "headers": structured_data.get("headers") or inspection.get("headers", []),
                    "owners": inspection.get("owners", []),
                    "total_rows": structured_data.get("total_rows") or inspection.get("total_rows", 0),
                    "total_valid_rows": inspection.get("total_valid_rows", 0),
                    "summary": inspection.get("text_summary", ""),
                })
                if inspection.get("text_summary"):
                    extracted_text = (
                        f"Excel Workbook ({wb_type}): {filename}\n"
                        f"Worksheets: {', '.join(structured_data.get('worksheet_names', []))}\n"
                        f"Columns: {', '.join(structured_data.get('headers', []))[:200]}\n"
                        f"Total Records: {structured_data.get('total_rows', 0)}\n\n"
                        f"{inspection.get('text_summary', '')}"
                    )
            except Exception as excel_err:
                logger.warning(f"excel_aggregator inspection failed for {filename}: {excel_err}")
    elif _is_tender_document(text_lower, file_lower, file_type):
        doc_type = "TENDER"
        structured_data = {
            "document_name": filename,
            "document_type": "TENDER",
            "total_pages": parsed.get("total_pages", len(parsed.get("pages", [])) or 1),
            "sheets": parsed.get("sheets", []),
            "ocr_pages": parsed.get("ocr_pages", []),
            "unreadable_pages": parsed.get("unreadable_pages", []),
        }
    # Excel / Spreadsheet detection
    elif file_type in [".xlsx", ".xls", ".csv"] or filename.lower().endswith((".xlsx", ".xls", ".csv")) or "sprint" in file_lower or "spreadsheet" in file_lower:
        doc_type = "EXCEL"
        try:
            inspection = excel_aggregator.inspect_workbook(filepath)
            wb_type = inspection.get("workbook_type", "GENERIC")
            structured_data = {
                "document_type": "EXCEL",
                "workbook_type": wb_type,
                "worksheet_names": inspection.get("worksheet_names", []),
                "headers": inspection.get("headers", []),
                "owners": inspection.get("owners", []),
                "total_rows": inspection.get("total_rows", 0),
                "total_valid_rows": inspection.get("total_valid_rows", 0),
                "summary": inspection.get("text_summary", "")
            }
            extracted_text = (
                f"Excel Workbook ({wb_type}): {filename}\n"
                f"Worksheets: {', '.join(inspection.get('worksheet_names', []))}\n"
                f"Columns: {', '.join(inspection.get('headers', []))[:200]}\n"
                f"Total Records: {inspection.get('total_valid_rows', inspection.get('total_rows', 0))}\n\n"
                f"{inspection.get('text_summary', '')}"
            )
        except Exception as excel_err:
            logger.warning(f"excel_aggregator inspection failed for {filename}: {excel_err}")
            structured_data = {
                "document_type": "EXCEL",
                "workbook_type": "GENERIC",
                "worksheet_names": [],
                "headers": [],
                "owners": [],
                "total_rows": 0,
                "total_valid_rows": 0
            }
    # Resume / CV detection
    elif any(k in file_lower for k in ["resume", "cv", "curriculum_vitae"]) or "curriculum vitae" in text_lower or (
        any(k in text_lower for k in ["work experience", "professional experience", "career summary"]) and
        any(k in text_lower for k in ["education", "academic background", "qualifications"])
    ):
        doc_type = "RESUME"
        name_m = re.search(r'^(?:name[\s:]*)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)', extracted_text.strip())
        email_m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', extracted_text)
        phone_m = re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', extracted_text)
        
        structured_data = {
            "document_type": "RESUME",
            "candidate_name": name_m.group(1).strip() if name_m else filename.rsplit('.', 1)[0],
            "email": email_m.group(0) if email_m else None,
            "phone": phone_m.group(0) if phone_m else None,
        }
    elif any(k in text_lower for k in ["invoice", "inv-", "bill to", "due date", "amount due", "subtotal", "tax"]):
        doc_type = "INVOICE"
        inv_num_m = re.search(r'(?:invoice\s*#?|inv[\s#:]*)([a-zA-Z0-9\-]+)', extracted_text, re.IGNORECASE)
        vendor_m = re.search(r'(?:from|vendor|company|billed by)[\s:]*([^\n,]+)', extracted_text, re.IGNORECASE)
        subtotal_m = re.search(r'\b(?:subtotal|sub-total)\b[\s:]*\$?([0-9,]+\.?[0-9]*)', extracted_text, re.IGNORECASE)
        tax_m = re.search(r'\b(?:tax|vat|gst)\b[\s:]*\$?([0-9,]+\.?[0-9]*)', extracted_text, re.IGNORECASE)
        total_m = re.search(r'\b(?:total amount|grand total|total due|amount due|balance due|total)\b[\s:]*\$?([0-9,]+\.?[0-9]*)', extracted_text, re.IGNORECASE)
        date_m = re.search(r'(?:date|invoice date)[\s:]*([0-9]{1,4}[-/\.][0-9]{1,2}[-/\.][0-9]{1,4}|[A-Za-z]+ \d{1,2},? \d{4})', extracted_text, re.IGNORECASE)

        inv_num = inv_num_m.group(1).strip() if inv_num_m else None
        vendor = vendor_m.group(1).strip() if vendor_m else None
        date_val = date_m.group(1).strip() if date_m else None

        total_val = None
        if total_m:
            try:
                total_val = float(total_m.group(1).replace(",", ""))
            except Exception:
                pass

        subtotal_val = None
        if subtotal_m:
            try:
                subtotal_val = float(subtotal_m.group(1).replace(",", ""))
            except Exception:
                pass

        tax_val = None
        if tax_m:
            try:
                tax_val = float(tax_m.group(1).replace(",", ""))
            except Exception:
                pass

        structured_data = {
            "invoice_number": inv_num,
            "vendor": vendor,
            "date": date_val,
            "total_amount": total_val,
            "subtotal": subtotal_val,
            "tax": tax_val,
            "document_type": "INVOICE"
        }
    elif any(k in text_lower for k in ["offer of employment", "we are pleased to offer you the position of", "employment offer letter", "offer letter template"]):
        doc_type = "OFFER_LETTER_TEMPLATE"
        cand_m = re.search(r'(?:dear|candidate|name)[\s:]*([A-Za-z\s]+)(?:,|\n)', extracted_text, re.IGNORECASE)
        role_m = re.search(r'(?:position|role|title)[\s:]*([^\n,]+)', extracted_text, re.IGNORECASE)
        sal_m = re.search(r'(?:salary|compensation|annual base)[\s:]*\$?([0-9,]+)', extracted_text, re.IGNORECASE)
        start_m = re.search(r'(?:start date|joining date|effective date)[\s:]*([^\n,]+)', extracted_text, re.IGNORECASE)

        structured_data = {
            "candidate_name": cand_m.group(1).strip() if cand_m else None,
            "position": role_m.group(1).strip() if role_m else None,
            "salary": sal_m.group(1).strip() if sal_m else None,
            "start_date": start_m.group(1).strip() if start_m else None,
            "document_type": "OFFER_LETTER_TEMPLATE"
        }
    elif any(k in text_lower for k in ["expense report", "travel expense", "reimbursement", "expenditure report"]):
        doc_type = "EXPENSE_REPORT"
        structured_data = {
            "report_type": "Expense Report",
            "document_type": "EXPENSE_REPORT"
        }
    elif any(k in text_lower for k in ["leave policy", "pto policy", "code of conduct", "attendance policy", "employee handbook", "hr policy", "casual leave", "sick leave", "earned leave", "hr operations", "human resources policy", "leave management"]) or any(k in filename.lower() for k in ["hr_ops", "hr_policy", "leave_policy", "handbook"]):
        doc_type = "HR_POLICY"
        structured_data = {
            "policy_name": filename,
            "document_type": "HR_POLICY"
        }
    elif file_type in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".svg"}:
        doc_type = "IMAGE"
        structured_data = {
            "document_name": filename,
            "document_type": "IMAGE",
            "extension": file_type
        }
    elif file_type in {
        ".php", ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".cs",
        ".cpp", ".c", ".sql", ".html", ".css", ".json", ".xml", ".yaml",
        ".yml", ".md", ".txt"
    }:
        doc_type = "CODE"
        code_lang = file_type.lstrip(".").upper() or "TEXT"
        structured_data = {
            "document_name": filename,
            "document_type": "CODE",
            "extension": file_type,
            "language": code_lang
        }
        doc_meta["language"] = code_lang
    else:
        if file_type == ".pdf":
            doc_type = "PDF"
        elif file_type in (".docx", ".doc"):
            doc_type = "DOCX"
        elif file_type in (".pptx", ".ppt"):
            doc_type = "PPTX"
        elif file_type in (".txt", ".md"):
            doc_type = "TEXT"
        else:
            doc_type = "GENERAL_DOCUMENT"
        structured_data = {
            "document_name": filename,
            "document_type": doc_type
        }

    # 4. Save enhanced metadata (including per-page, OCR coverage, hash & stage timings)
    t_meta0 = time.perf_counter()
    doc_meta["document_id"] = doc_id
    doc_meta["document_type"] = doc_type
    doc_meta["extracted_text"] = extracted_text
    doc_meta["pages"] = parsed.get("pages") or [{"page_number": 1, "text": extracted_text}]
    doc_meta["total_pages"] = parsed.get("total_pages") or len(doc_meta["pages"])
    doc_meta["ocr_pages"] = parsed.get("ocr_pages", [])
    doc_meta["unreadable_pages"] = parsed.get("unreadable_pages", [])
    doc_meta["sheets"] = parsed.get("sheets", [])
    doc_meta["ocr_engine"] = parsed.get("ocr_engine")
    if file_hash or parsed.get("file_hash"):
        doc_meta["file_hash"] = file_hash or parsed.get("file_hash")
    if parse_error:
        doc_meta["parse_error"] = parse_error
    if nas_path:
        doc_meta["nas_path"] = nas_path
    doc_meta["structured_data"] = structured_data
    if classification_payload is not None:
        doc_meta["classification"] = classification_payload
    if routing_payload is not None:
        doc_meta["routing"] = routing_payload
    doc_meta["conversation_id"] = session_id
    doc_meta["filename"] = filename
    doc_meta["extension"] = file_type
    doc_meta["size"] = len(content_bytes)
    doc_meta["path"] = filepath
    doc_meta["upload_timestamp"] = doc_meta.get("upload_timestamp") or time.time()

    stage_timings = {
        "save_ms": save_ms,
        "parse_ms": parse_ms,
        "cache_hit": parsed.get("cache_hit"),
        "parse_details": parsed.get("stage_timings") or {},
    }
    doc_meta["stage_timings"] = stage_timings

    # Persist updated doc metadata
    db = document_manager._read_metadata()
    db[doc_id] = doc_meta
    document_manager._write_metadata(db)
    stage_timings["metadata_write_ms"] = round((time.perf_counter() - t_meta0) * 1000, 2)
    stage_timings["total_upload_ms"] = round(save_ms + parse_ms + stage_timings["metadata_write_ms"], 2)

    # 5. Set as active document in conversation state
    conversation_context_manager.set_active_document(session_id, doc_meta)
    logger.info(
        f"Successfully processed upload: {filename} (ID: {doc_id}, Type: {doc_type}, "
        f"cache={stage_timings['cache_hit']}, total={stage_timings['total_upload_ms']}ms) for session {session_id}"
    )

    return {
        "success": True,
        "doc_id": doc_id,
        "id": doc_id,
        "filename": filename,
        "file_type": file_type,
        "document_type": doc_type,
        "file_hash": doc_meta.get("file_hash"),
        "total_pages": doc_meta["total_pages"],
        "ocr_pages": doc_meta["ocr_pages"],
        "unreadable_pages": doc_meta["unreadable_pages"],
        "structured_data": structured_data,
        "classification": classification_payload,
        "routing": routing_payload,
        "stage_timings": stage_timings,
        "extracted_text_preview": extracted_text[:300] if extracted_text else "",
        "message": f"Document '{filename}' uploaded and indexed successfully."
    }


@router.post("/upload-multiple")
async def upload_multiple_company_documents(
    files: List[UploadFile] = File(...),
    session_id: str = Form("default_session"),
    user_role: str = Form("EMPLOYEE"),
    user_id: str = Form("dev_user"),
    department: Optional[str] = Form(None),
    nas_path: Optional[str] = Form(None),
    is_tender_package: bool = Form(False),
    package_name: Optional[str] = Form(None),
    task_id: Optional[str] = Form(None),
) -> Dict[str, Any]:
    """Uploads multiple company documents and registers them with strict document isolation."""
    try:
        if task_id:
            processing_progress_tracker.start_task(
                task_id,
                task_type="tender_upload",
                session_id=session_id,
                initial_stage="receiving_document",
                initial_message=f"Receiving {len(files)} document(s)...",
            )
        results = []
        failed_count = 0
        for file in files:
            fname = file.filename or "uploaded_file.bin"
            try:
                content_bytes = await file.read()
                if not content_bytes:
                    raise ValueError("Uploaded file is empty (0 bytes).")
                res = _process_single_upload(
                    fname, content_bytes, session_id, user_role, user_id, department, nas_path=nas_path, task_id=task_id
                )
                res["success"] = True
                res["status"] = "processed"
                results.append(res)
            except Exception as file_err:
                failed_count += 1
                logger.warning(f"upload-multiple failed for '{fname}': {file_err}")
                results.append({
                    "success": False,
                    "status": "failed",
                    "filename": fname,
                    "error": str(file_err),
                })

        batch_ids = [r["doc_id"] for r in results if r.get("success") and r.get("doc_id")]
        db = document_manager._read_metadata()
        batch_metas = [db[did] for did in batch_ids if did in db]

        if batch_ids:
            if is_tender_package:
                # User explicitly declared these files belong to the same tender package
                conversation_context_manager.set_tender_package(
                    session_id, batch_metas, package_name=package_name
                )
            else:
                # Register EVERY succeeded document independently in the session's document stack
                for meta_item in batch_metas:
                    conversation_context_manager.set_active_document(
                        session_id, meta_item, is_explicit_package=False
                    )

        if task_id:
            if batch_ids:
                processing_progress_tracker.complete_task(
                    task_id,
                    message=f"Uploaded {len(batch_ids)} document(s)" + (f" ({failed_count} failed)." if failed_count else " successfully.")
                )
            else:
                processing_progress_tracker.fail_task(
                    task_id, "upload_completed", "All uploaded files failed to process."
                )

        return {
            "success": len(batch_ids) > 0,
            "count": len(batch_ids),
            "failed_count": failed_count,
            "documents": results,
            "batch_document_ids": batch_ids,
            "session_id": session_id,
            "task_id": task_id,
            "message": (
                f"Successfully uploaded and indexed {len(batch_ids)} document(s) for session '{session_id}'."
                if not failed_count
                else f"Uploaded {len(batch_ids)} document(s); {failed_count} file(s) failed."
            ),
        }
    except Exception as e:
        logger.error(f"Failed in upload-multiple: {e}")
        if task_id:
            processing_progress_tracker.fail_task(task_id, "upload_completed", f"Multiple upload failed: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Multiple upload failed: {str(e)}"
        )


@router.post("/upload")
async def upload_company_document(
    file: UploadFile = File(...),
    session_id: str = Form("default_session"),
    user_role: str = Form("EMPLOYEE"),
    user_id: str = Form("dev_user"),
    department: Optional[str] = Form(None),
    nas_path: Optional[str] = Form(None),
    task_id: Optional[str] = Form(None),
) -> Dict[str, Any]:
    """Uploads a single company document and registers it in the active conversation context."""
    try:
        if task_id:
            processing_progress_tracker.start_task(
                task_id,
                task_type="tender_upload",
                session_id=session_id,
                initial_stage="receiving_document",
                initial_message=f"Receiving {file.filename or 'document'}...",
            )
        content_bytes = await file.read()
        filename = file.filename or "uploaded_file.bin"
        res = _process_single_upload(
            filename, content_bytes, session_id, user_role, user_id, department, nas_path=nas_path, task_id=task_id
        )
        if task_id:
            processing_progress_tracker.complete_task(
                task_id, message=f"Uploaded and indexed {filename} successfully."
            )
        return res
    except Exception as e:
        logger.error(f"Failed to upload document: {e}")
        if task_id:
            processing_progress_tracker.fail_task(task_id, "upload_completed", f"Upload failed: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Upload processing failed: {str(e)}"
        )


# =========================================================================
# REAL-TIME TASK PROCESSING PROGRESS ENDPOINTS (SSE + SNAPSHOT)
# =========================================================================

@router.get("/tasks/{task_id}/events")
async def stream_task_events(task_id: str, request: Request):
    """Server-Sent Events (SSE) progress stream for real-time AI processing stages."""
    async def event_generator():
        async for event in processing_progress_tracker.subscribe(task_id, request):
            if event.get("type") == "ping":
                yield ": keepalive\n\n"
            else:
                yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/tasks/{task_id}/status")
async def get_task_status_endpoint(task_id: str) -> Dict[str, Any]:
    """Returns a snapshot of the current processing status and completed stage history."""
    status_data = processing_progress_tracker.get_task_status(task_id)
    if not status_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found or has expired.",
        )
    return status_data


@router.get("/sessions/{session_id}/status")
async def get_session_task_status_endpoint(session_id: str) -> Dict[str, Any]:
    """Retrieves current processing progress for a session ID."""
    tid = processing_progress_tracker._session_to_task.get(session_id)
    if not tid:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No active task found for session '{session_id}'.",
        )
    status_data = processing_progress_tracker.get_task_status(tid)
    if not status_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task for session '{session_id}' has expired.",
        )
    return status_data


@router.post("/tender/extract")
async def extract_tender_fields(
    document_ids: Optional[List[str]] = None,
    session_id: str = "default_session",
    nas_path: Optional[str] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """Extracts the fixed 25-field tender schema from specified document IDs or session tender bundle."""
    try:
        from backend.app.services.tender.tender_extractor import tender_extractor

        db = document_manager._read_metadata()
        docs: List[Dict[str, Any]] = []
        if document_ids:
            for did in document_ids:
                if did in db:
                    docs.append(db[did])
        else:
            state = conversation_context_manager.get_state(session_id)
            for did in (state.active_document_ids or []):
                if did in db:
                    docs.append(db[did])
            if not docs and state.active_document:
                docs.append(state.active_document)

        if not docs:
            raise HTTPException(status_code=404, detail="No uploaded tender documents found for extraction.")

        from backend.app.services.tender_intelligence.document_validator import is_authentic_tender_document
        is_tender, val_reason = is_authentic_tender_document(docs)
        if not is_tender:
            logger.warning(f"[EXTRACTION_ENDPOINT] Rejected non-tender document: {val_reason}")
            for d in docs:
                did = str(d.get("document_id") or d.get("id") or "")
                fname = d.get("filename") or ""
                if did and fname not in document_manager.PROTECTED_FILENAMES:
                    document_manager.delete_document(did)
            raise HTTPException(
                status_code=400,
                detail="This document does not appear to be a tender document. Please upload a valid tender or bid document."
            )

        eff_nas = nas_path or next((d.get("nas_path") for d in docs if d.get("nas_path")), None)
        result = tender_extractor.extract_from_documents(docs, nas_path=eff_nas, use_llm=use_llm)
        return {"success": True, "tender_extraction": result.model_dump()}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Tender extraction endpoint error: {e}")
        raise HTTPException(status_code=500, detail=f"Tender extraction failed: {str(e)}")


class TenderConsultantRequest(BaseModel):
    document_ids: Optional[List[str]] = None
    session_id: str = "default_session"
    force_refresh: bool = False
    is_tender_package: bool = False
    package_name: Optional[str] = None


@router.post("/tender/consultant")
async def evaluate_tender_consultant_endpoint(
    request: Optional[TenderConsultantRequest] = None,
    document_ids: Optional[List[str]] = Query(None),
    session_id: str = Query("default_session"),
    force_refresh: bool = Query(False),
    is_tender_package: bool = Query(False),
) -> Dict[str, Any]:
    """Generates a comprehensive AI Tender Consultant evaluation and bid strategy report with strict document isolation."""
    try:
        from backend.app.services.tender_intelligence import tender_intelligence_engine, TenderEvaluationBusyError

        eff_doc_ids = request.document_ids if (request and request.document_ids is not None) else document_ids
        eff_session_id = request.session_id if request else session_id
        eff_force_refresh = request.force_refresh if request else force_refresh
        eff_is_pkg = request.is_tender_package if (request and hasattr(request, "is_tender_package")) else is_tender_package
        eff_pkg_name = request.package_name if request else None

        db = document_manager._read_metadata()
        docs: List[Dict[str, Any]] = []
        if eff_doc_ids:
            for did in eff_doc_ids:
                if did in db:
                    docs.append(db[did])
            # Strict isolation: Never combine unrelated documents automatically unless explicitly confirmed as a tender package
            if len(docs) > 1 and not eff_is_pkg:
                logger.warning(
                    f"[DOCUMENT_ISOLATION] Multiple documents ({len(docs)}) requested without explicit package flag. "
                    f"Isolating evaluation strictly to primary document '{docs[0].get('filename')}'."
                )
                docs = [docs[0]]
        else:
            state = conversation_context_manager.get_state(eff_session_id)
            if getattr(state, "is_explicit_package", False) and state.active_document_ids:
                for did in state.active_document_ids:
                    if did in db:
                        docs.append(db[did])
            elif state.active_document_id and state.active_document_id in db:
                docs.append(db[state.active_document_id])
            elif state.active_document:
                docs.append(state.active_document)

        if not docs:
            raise HTTPException(status_code=404, detail="No uploaded tender documents found for consultant evaluation.")

        from backend.app.services.tender_intelligence.document_validator import is_authentic_tender_document
        is_tender, val_reason = is_authentic_tender_document(docs)
        if not is_tender:
            logger.warning(f"[CONSULTANT_ENDPOINT] Rejected non-tender document: {val_reason}")
            for d in docs:
                did = str(d.get("document_id") or d.get("id") or "")
                fname = d.get("filename") or ""
                if did and fname not in document_manager.PROTECTED_FILENAMES:
                    document_manager.delete_document(did)
            raise HTTPException(
                status_code=400,
                detail="This document does not appear to be a tender document. Please upload a valid tender or bid document."
            )

        report = tender_intelligence_engine.evaluate_tender(
            docs, force_refresh=eff_force_refresh, is_multi_document_package=eff_is_pkg, package_name=eff_pkg_name
        )
        return {
            "success": True,
            "tender_intelligence": report.model_dump(),
            "executive_summary": report.executive_summary_markdown,
            "full_report_markdown": report.full_report_markdown,
        }
    except TenderEvaluationBusyError as be:
        logger.warning(f"Tender consultant request rejected (busy): {be.message}")
        raise HTTPException(
            status_code=429,
            detail=be.message,
        )
    except HTTPException:
        raise
    except ValueError as ve:
        if "not appear to be a tender" in str(ve).lower():
            raise HTTPException(
                status_code=400,
                detail="This document does not appear to be a tender document. Please upload a valid tender or bid document."
            )
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Tender consultant endpoint error: {e}")
        raise HTTPException(status_code=500, detail=f"Tender consultant evaluation failed: {str(e)}")


@router.post("/documents/{doc_id}/confirm-type")
async def confirm_document_type(doc_id: str, document_type: str = Body(..., embed=True)) -> Dict[str, Any]:
    """Allows user confirmation of an uncertain/mixed document type before routing."""
    from backend.app.services.document_classifier import (
        DocumentClassificationResult,
        DocumentType,
        general_document_router,
    )

    db = document_manager._read_metadata()
    if doc_id not in db:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found.")

    try:
        confirmed = DocumentType(document_type.strip().lower())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unsupported document_type '{document_type}'.")

    meta = db[doc_id]
    prev_cls = meta.get("classification") or {}
    cls_obj = DocumentClassificationResult(
        document_type=confirmed,
        supporting_evidence=list(prev_cls.get("supporting_evidence") or []) + [f"User confirmed type: {confirmed.value}"],
        alternative_types=[],
        requires_confirmation=False,
        page_breakdown=prev_cls.get("page_breakdown") or [],
        used_gemma=bool(prev_cls.get("used_gemma")),
        classification_time_ms=float(prev_cls.get("classification_time_ms") or 0.0),
        validation_notes=["Confirmed manually by user."],
    )
    route_obj = general_document_router.route(cls_obj)
    meta["document_type"] = confirmed.value.upper()
    meta["classification"] = cls_obj.model_dump()
    meta["routing"] = route_obj.model_dump()
    if isinstance(meta.get("structured_data"), dict):
        meta["structured_data"]["document_type"] = meta["document_type"]
        meta["structured_data"]["requires_confirmation"] = False
    db[doc_id] = meta
    document_manager._write_metadata(db)
    return {
        "success": True,
        "doc_id": doc_id,
        "document_type": meta["document_type"],
        "classification": meta["classification"],
        "routing": meta["routing"],
    }


@router.get("/files/{file_id}/download")
async def download_company_file(
    file_id: str,
    user_role: str = Query("EMPLOYEE"),
    user_id: str = Query("dev_user")
):
    """Downloads a system-generated or uploaded file after verifying RBAC permissions."""
    import os
    from fastapi.responses import FileResponse

    # 1. Check generated files
    meta = company_ai_service.get_generated_file(file_id)
    if meta:
        required_role = meta.get("role_required", "EMPLOYEE")
        filepath = meta.get("file_path", "")
        filename = meta.get("filename", f"{file_id}.xlsx")
        
        # Enforce RBAC for role-restricted files (e.g. Finance expense reports)
        if required_role in ["FINANCE_MANAGER", "ADMIN"] and user_role not in ["FINANCE_MANAGER", "ADMIN"]:
            logger.warning(f"Download denied for file {file_id}: User role {user_role} lacks {required_role}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Downloading this file requires {required_role} role."
            )
            
        if not os.path.exists(filepath):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"File binary not found on disk."
            )

        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if filename.endswith(".xlsx") else "application/octet-stream"
        return FileResponse(
            path=filepath,
            filename=filename,
            media_type=media_type
        )

    # 2. Check uploaded documents
    doc_meta = document_manager.get_document(file_id)
    if doc_meta:
        filepath = doc_meta.get("file_path", "")
        filename = doc_meta.get("filename", f"{file_id}")
        if not os.path.exists(filepath):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Uploaded document not found on disk."
            )
        return FileResponse(
            path=filepath,
            filename=filename,
            media_type="application/octet-stream"
        )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"File ID '{file_id}' not found."
    )


@router.get("/files/{file_id}/preview")
async def preview_company_file(
    file_id: str,
    user_role: str = Query("EMPLOYEE"),
    user_id: str = Query("dev_user"),
    max_rows: int = Query(25, ge=1, le=100)
):
    """Returns structured metadata and sample rows for in-browser Excel preview without full file download."""
    import os
    import openpyxl

    # 1. Check generated files
    filepath = ""
    filename = ""
    required_role = "EMPLOYEE"

    meta = company_ai_service.get_generated_file(file_id)
    if meta:
        required_role = meta.get("role_required", "EMPLOYEE")
        filepath = meta.get("file_path", "")
        filename = meta.get("filename", f"{file_id}.xlsx")
    else:
        doc_meta = document_manager.get_document(file_id)
        if doc_meta:
            filepath = doc_meta.get("file_path", "")
            filename = doc_meta.get("filename", f"{file_id}")
        else:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"File ID '{file_id}' not found.")

    if required_role in ["FINANCE_MANAGER", "ADMIN"] and user_role not in ["FINANCE_MANAGER", "ADMIN"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    if not os.path.exists(filepath):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found on disk.")

    if not filename.lower().endswith((".xlsx", ".xls")):
        return {
            "file_id": file_id,
            "filename": filename,
            "file_type": "generic",
            "sheets": [],
            "row_count": 0,
            "column_count": 0,
            "columns": [],
            "preview_rows": []
        }

    try:
        wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
        sheet_names = wb.sheetnames
        active_sheet_name = sheet_names[0] if sheet_names else "Sheet1"
        ws = wb[active_sheet_name]

        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)

        if not header_row:
            wb.close()
            return {
                "file_id": file_id,
                "filename": filename,
                "file_type": "xlsx",
                "sheets": sheet_names,
                "active_sheet": active_sheet_name,
                "row_count": 0,
                "column_count": 0,
                "columns": [],
                "preview_rows": []
            }

        headers = [str(h).strip() if h is not None else f"Col_{i+1}" for i, h in enumerate(header_row)]
        preview_rows = []
        total_rows = 0

        for r in rows_iter:
            total_rows += 1
            if len(preview_rows) < max_rows and any(v is not None for v in r):
                row_dict = {}
                for col_idx, col_name in enumerate(headers):
                    val = r[col_idx] if col_idx < len(r) else ""
                    row_dict[col_name] = str(val) if val is not None else ""
                preview_rows.append(row_dict)

        wb.close()

        return {
            "file_id": file_id,
            "filename": filename,
            "file_type": "xlsx",
            "sheets": sheet_names,
            "active_sheet": active_sheet_name,
            "row_count": total_rows,
            "column_count": len(headers),
            "columns": headers,
            "preview_rows": preview_rows
        }
    except Exception as e:
        logger.error(f"Failed to generate file preview for {file_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Preview generation failed: {str(e)}")
