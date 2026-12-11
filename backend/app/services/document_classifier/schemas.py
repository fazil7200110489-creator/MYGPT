"""Strict Pydantic schemas for General Document Understanding and Routing."""

from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class DocumentType(str, Enum):
    TENDER = "tender"
    RESUME = "resume"
    INVOICE = "invoice"
    PURCHASE_ORDER = "purchase_order"
    BOQ = "boq"
    TECHNICAL_DATASHEET = "technical_datasheet"
    AGREEMENT = "agreement"
    SPREADSHEET = "spreadsheet"
    GENERAL_DOCUMENT = "general_document"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class PageTypeSummary(BaseModel):
    page_number: int
    detected_type: DocumentType
    evidence: List[str] = Field(default_factory=list)


class DocumentClassificationResult(BaseModel):
    document_type: DocumentType
    supporting_evidence: List[str] = Field(default_factory=list)
    alternative_types: List[DocumentType] = Field(default_factory=list)
    requires_confirmation: bool = False
    page_breakdown: List[PageTypeSummary] = Field(default_factory=list)
    used_gemma: bool = False
    classification_time_ms: float = 0.0
    validation_notes: List[str] = Field(default_factory=list)


class DocumentRouteDecision(BaseModel):
    document_type: DocumentType
    workflow: str
    action_label: str
    action_available: bool = False
    message: str
    requires_confirmation: bool = False
    classification: DocumentClassificationResult

