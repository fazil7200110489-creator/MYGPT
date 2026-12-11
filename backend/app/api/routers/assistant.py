"""FastAPI Router for MYGPT Personal AI Assistant.

Provides REST endpoints for:
1. Core Requirement 1: Administrator Conversational Q&A (/chat)
2. Core Requirement 2: Tender + OEM + Project + Price Intelligence (/analyze-tender)
3. Core Requirement 3: Automatic Tender Deadline Intelligence (/deadlines)
4. I-Bid Catalog Exploration (/tenders, /oems)
"""

import os
import re
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, HTTPException, Header, Query, Body, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.app.services.assistant.ibid_api_client import ibid_api_client
from backend.app.services.assistant.qa_service import assistant_qa_service
from backend.app.services.assistant.tender_intelligence_service import tender_intelligence_service
from backend.app.services.assistant.deadline_intelligence_service import deadline_intelligence_service
from backend.app.services.assistant.proactive_intelligence_service import proactive_intelligence_service

router = APIRouter()


class ChatRequest(BaseModel):
    question: str = Field(..., description="Administrator natural-language query")
    session_id: Optional[str] = Field("default_admin", description="Conversation session ID")
    context: Optional[Any] = Field(None, description="Optional page context")


class AnalyzeTenderRequest(BaseModel):
    tender_id: str = Field(..., description="Tender Reference ID or Bcid")
    document_path: Optional[str] = Field(None, description="Optional local file path to uploaded tender document")


class TenderConsultantRequest(BaseModel):
    tender_id: Optional[str] = Field(None, description="Tender Reference ID or Bcid")
    bcid: Optional[int] = Field(None, description="Canonical I-Bid Bid Creation ID")
    document_ref: Optional[str] = Field(None, description="Persistent MYGPT document reference from original upload")
    document_path: Optional[str] = Field(None, description="Direct document path if tender is newly uploaded")
    doc_path: Optional[str] = Field(None, description="Alias for document_path")


class TenderFactsheetRequest(BaseModel):
    tender_id: Optional[str] = Field(None, description="Tender Reference ID or Bcid")
    document_path: Optional[str] = Field(None, description="Direct document path if tender is newly uploaded")
    doc_path: Optional[str] = Field(None, description="Alias for document_path")
    tender_intelligence: Optional[Dict[str, Any]] = Field(None, description="Optional pre-computed 11-dimension output")
    fields_25: Optional[Dict[str, Any]] = Field(None, description="Optional 25-field extraction output")
    force_regenerate: bool = Field(False, description="Force regeneration of factsheet")
    generate_pdf: bool = Field(True, description="Whether to generate downloadable PDF")


class OemRecommendationsRequest(BaseModel):
    tender_id: str = Field(..., description="Tender Reference ID or Bcid")


@router.get("/status")
async def get_assistant_status():
    """Health status and configuration of Personal AI Assistant."""
    return {
        "status": "online",
        "service": "MYGPT Personal AI Assistant for I-Bid Administrators",
        "mode": "Isolated Assistant Module",
        "database_access": "REST API Only (Zero Direct DB Connections)",
        "timezone": "Asia/Kolkata (IST)"
    }


@router.post("/chat")
async def chat_with_assistant(req: ChatRequest):
    """Core Requirement 1: Answer administrator questions using authorized I-Bid data."""
    if not req.question or not req.question.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question cannot be empty.")
    
    ctx = req.context if isinstance(req.context, dict) else {}
    result = await run_in_threadpool(assistant_qa_service.ask, question=req.question, session_id=req.session_id, context=ctx)
    return result


@router.get("/tenders")
async def list_tenders(
    status_filter: Optional[str] = Query(None, alias="status"),
    search: Optional[str] = Query(None)
):
    """Retrieves list of authorized tenders from I-Bid."""
    tenders = await run_in_threadpool(ibid_api_client.get_tenders, status=status_filter, search=search)
    return {"success": True, "count": len(tenders), "tenders": tenders}


@router.get("/tenders/{tender_id}")
async def get_tender_detail(tender_id: str):
    """Retrieves full tender details by ID."""
    tender = await run_in_threadpool(ibid_api_client.get_tender_by_id, tender_id=tender_id)
    if not tender:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Tender '{tender_id}' not found.")
    return {"success": True, "tender": tender}


@router.post("/analyze-tender")
async def analyze_tender(req: AnalyzeTenderRequest):
    """Core Requirement 2: Tender Analysis + OEM + Project + Price Intelligence."""
    if not req.tender_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tender ID is required.")
    
    report = await run_in_threadpool(tender_intelligence_service.analyze_tender, tender_id=req.tender_id)
    if not report.get("success"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=report.get("error"))
    return report


@router.post("/tender-consultant-report")
async def get_tender_consultant_report(
    req: TenderConsultantRequest,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    x_client_id: Optional[str] = Header(default=None, alias="X-Client-Id"),
):
    """Dedicated Endpoint: Generates or retrieves the 11-dimension consultant report without OEM matching."""
    from backend.app.services.tender.tender_job_store import TenderJobStore

    tid = req.tender_id or (str(req.bcid) if req.bcid is not None else "")
    doc_ref = (req.document_ref or "").strip() or None
    doc_path = req.document_path or req.doc_path or None
    if not tid and not doc_ref and not doc_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tender ID, document_ref, or document_path is required.")

    owner_hash = TenderJobStore.hash_owner(x_api_key, x_client_id) if x_api_key else None
    report = await run_in_threadpool(
        tender_intelligence_service.get_tender_consultant_report,
        tender_id=tid,
        doc_path_override=doc_path,
        document_ref=doc_ref,
        bcid=req.bcid,
        owner_hash=owner_hash,
    )
    if not report.get("success"):
        err_code = int(report.get("status_code") or status.HTTP_404_NOT_FOUND)
        raise HTTPException(status_code=err_code, detail=report.get("error"))
    return report


@router.post("/tender-factsheet")
async def generate_tender_factsheet(req: TenderFactsheetRequest):
    """Generates the 12-section Bank of Baroda-style Tender Factsheet and PDF from 11-dim + 25-field data."""
    from backend.app.services.factsheet import factsheet_service

    tid = req.tender_id or ""
    doc_path = req.document_path or req.doc_path or None
    if not tid and not doc_path and not req.tender_intelligence:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tender ID, document_path, or tender_intelligence payload is required.",
        )

    result = await run_in_threadpool(
        factsheet_service.generate_factsheet,
        tender_id=tid,
        document_path=doc_path,
        tender_intelligence=req.tender_intelligence,
        fields_25=req.fields_25,
        force_regenerate=req.force_regenerate,
        generate_pdf=req.generate_pdf,
    )
    if not result.get("success"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=result.get("error"))
    return result


FACTSHEETS_DIR = os.path.abspath("D:/MYGPT/data/factsheets")


@router.get("/factsheet/download/{pdf_id}")
async def download_factsheet_pdf(pdf_id: str, filename: Optional[str] = Query(None)):
    """Secure endpoint to download generated Tender Factsheet PDF."""
    if not re.match(r"^fs_[a-f0-9]{16}$", pdf_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid factsheet PDF identifier.")

    filepath = os.path.join(FACTSHEETS_DIR, f"{pdf_id}.pdf")
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factsheet PDF not found or expired.")

    safe_filename = filename if (filename and re.match(r"^[\w\-. ]+\.pdf$", filename)) else f"Tender_Factsheet_{pdf_id}.pdf"
    return FileResponse(
        filepath,
        media_type="application/pdf",
        filename=safe_filename,
    )


@router.post("/oem-recommendations")
async def get_oem_recommendations(req: OemRecommendationsRequest):
    """Dedicated Endpoint: User-triggered OEM & Product recommendations using BOQ + 11-dim context."""
    if not req.tender_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tender ID is required.")

    report = await run_in_threadpool(
        tender_intelligence_service.get_oem_recommendations,
        tender_id=req.tender_id
    )
    if not report.get("success"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=report.get("error"))
    return report


@router.get("/deadlines")
async def get_deadlines(days: int = Query(30, ge=1, le=365)):
    """Core Requirement 3: Automatic Tender Deadline Intelligence."""
    report = await run_in_threadpool(deadline_intelligence_service.get_deadline_overview, days_ahead=days)
    return report


@router.get("/proactive-notifications")
async def get_proactive_notifications(admin_id: Optional[str] = Query("1")):
    """Core Requirement 3: Proactive AI Intelligence & Autonomous Notifications."""
    report = await run_in_threadpool(proactive_intelligence_service.evaluate_proactive_notifications, admin_id=admin_id)
    return report


@router.get("/oems")
async def list_oems(search: Optional[str] = Query(None)):
    """Retrieves registered OEM directory."""
    oems = ibid_api_client.get_oems(search=search)
    return {"success": True, "count": len(oems), "oems": oems}


@router.get("/oems/{oem_id}/history")
async def get_oem_history(oem_id: int):
    """Retrieves historical project participation and materials supplied for an OEM."""
    oem = ibid_api_client.get_oem_by_id(oem_id)
    if not oem:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"OEM #{oem_id} not found.")
    
    projects = ibid_api_client.get_oem_project_history(oem_id)
    return {
        "success": True,
        "oem_id": oem_id,
        "oem_name": oem.get("name"),
        "project_count": len(projects),
        "projects": projects
    }


@router.get("/prices")
async def get_price_history(
    product: Optional[str] = Query(None),
    oem_id: Optional[int] = Query(None)
):
    """Retrieves historical quotation records."""
    prices = ibid_api_client.get_price_history(product_name=product, oem_id=oem_id)
    return {"success": True, "count": len(prices), "prices": prices}


EXPORTS_DIR = os.path.abspath("D:/MYGPT/data/exports")

@router.get("/export/download/{file_id}")
async def download_exported_file(file_id: str, filename: Optional[str] = Query(None)):
    """Secure endpoint to download dynamically generated Excel spreadsheets."""
    # Strict validation: file_id must be alphanumeric/hyphen/underscore (UUID safe)
    if not re.match(r"^[a-zA-Z0-9_\-]+$", file_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file ID format.")

    filepath = os.path.join(EXPORTS_DIR, f"{file_id}.xlsx")
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Export file not found or expired.")

    safe_filename = filename if (filename and re.match(r"^[\w\-. ]+\.xlsx$", filename)) else f"{file_id}.xlsx"
    return FileResponse(
        filepath,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=safe_filename
    )


