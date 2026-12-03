"""Schemas and data models for Layer 1 Document Understanding Engine.

Enforces strict provenance, ground-truth verification, and structured requirement
representation for both Python deterministic extractors and Gemma 4 semantic understanding.
"""

from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class RequirementClassification(str, Enum):
    MANDATORY = "MANDATORY"
    OPTIONAL = "OPTIONAL"
    CONDITIONAL = "CONDITIONAL"
    INFORMATIONAL = "INFORMATIONAL"


class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"


class RequirementCategory(str, Enum):
    TENDER_DETAILS = "Tender Details & Authority"
    ELIGIBILITY_PQ = "Eligibility & PQ Criteria"
    FINANCIAL_TURNOVER = "Financial Standing & Turnover"
    TECHNICAL_SPECIFICATIONS = "Technical Specifications"
    BOQ_QUANTITIES = "BOQ & Quantities"
    COMMERCIAL_PAYMENT = "Commercial Terms & Payments"
    EMD_SECURITY = "EMD, Fees & Security Deposit"
    PBG_PERFORMANCE = "Performance Security & PBG"
    DELIVERY_TIMELINES = "Delivery & Implementation Timelines"
    WARRANTY_MAINTENANCE = "Warranty & Comprehensive Maintenance"
    SLA_PENALTIES = "SLA, Penalties & Liquidated Damages"
    LEGAL_STATUTORY = "Legal & Statutory Compliance"
    SUBMISSION_CONDITIONS = "Bid Submission & Instructions"
    ANNEXURES_FORMS = "Annexures, Formats & Checklists"
    OTHER = "Other Tender Requirement"


class DocumentUnderstandingRequirement(BaseModel):
    """Canonical representation of an individual requirement extracted from tender pages."""
    requirement_id: str = Field(description="Unique requirement ID (e.g. req_bwc_p6_01)")
    original_text: str = Field(description="Verbatim supporting text excerpt from the document")
    interpreted_meaning: str = Field(description="Semantic interpretation / explanation of the requirement")
    source_filename: str = Field(description="Filename of the source document")
    source_page_number: int = Field(description="1-based page number where this requirement appears")
    section_name: str = Field(default="GENERAL", description="Document section name")
    table_identifier: Optional[str] = Field(default=None, description="Table identifier if inside a table")
    requirement_category: RequirementCategory = Field(description="Category of the requirement")
    extracted_value: str = Field(description="Normalized or extracted exact value")
    unit: Optional[str] = Field(default=None, description="Unit of measurement or currency")
    classification: RequirementClassification = Field(default=RequirementClassification.MANDATORY)
    related_clause_references: List[str] = Field(default_factory=list, description="Cross-referenced clauses or annexures")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Confidence score")
    status: VerificationStatus = Field(default=VerificationStatus.NEEDS_REVIEW, description="Ground-truth verification status")
    contradiction_flag: bool = Field(default=False, description="True if this requirement conflicts with another section")
    conflict_notes: Optional[str] = Field(default=None, description="Description of any detected contradiction")


class ConflictRecord(BaseModel):
    """Represents a conflict between two requirements from different sections."""
    field_or_topic: str
    requirement_a: DocumentUnderstandingRequirement
    requirement_b: DocumentUnderstandingRequirement
    discrepancy_explanation: str
    recommended_action: str = "NEEDS_HUMAN_REVIEW"


class PageUnderstandingResult(BaseModel):
    """Semantic and structural understanding of a single tender page or page cluster."""
    page_number: int
    filename: str
    page_purpose: str = Field(description="Concise description of the page purpose (e.g. NIT details, Eligibility Criteria)")
    section_name: str = Field(description="Identified section name")
    has_tables: bool = False
    is_continuation: bool = False
    continuation_from_page: Optional[int] = None
    requirements: List[DocumentUnderstandingRequirement] = Field(default_factory=list)
    raw_clauses_detected: List[str] = Field(default_factory=list)
    cross_references: List[str] = Field(default_factory=list)
    processing_time_seconds: float = 0.0
    cache_hit: bool = False


class CanonicalEvidenceStore(BaseModel):
    """Canonical store holding all verified requirements, page understandings, and conflicts."""
    document_id: str
    filename: str
    total_pages: int
    file_hash: str
    page_understandings: Dict[int, PageUnderstandingResult] = Field(default_factory=dict)
    all_requirements: List[DocumentUnderstandingRequirement] = Field(default_factory=list)
    conflicts: List[ConflictRecord] = Field(default_factory=list)
    
    # Fast category indexing
    requirements_by_category: Dict[str, List[DocumentUnderstandingRequirement]] = Field(default_factory=dict)

    def get_verified_requirements(self, category: Optional[RequirementCategory] = None) -> List[DocumentUnderstandingRequirement]:
        """Retrieves only VERIFIED requirements, optionally filtered by category."""
        reqs = [r for r in self.all_requirements if r.status == VerificationStatus.VERIFIED]
        if category:
            reqs = [r for r in reqs if r.requirement_category == category]
        return reqs

    def get_requirements_for_page(self, page_number: int) -> List[DocumentUnderstandingRequirement]:
        return [r for r in self.all_requirements if r.source_page_number == page_number]

