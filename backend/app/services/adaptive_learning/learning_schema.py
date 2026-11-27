"""Schema definitions for MYGPT Adaptive Learning and Error Detection System."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ErrorStatus(str, Enum):
    CONFIRMED_ERROR = "CONFIRMED_ERROR"
    AUTO_CORRECTED = "AUTO_CORRECTED"
    POSSIBLE_ERROR = "POSSIBLE_ERROR"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    UNVERIFIABLE = "UNVERIFIABLE"
    VERIFIED_CORRECT = "VERIFIED_CORRECT"


class RootCauseType(str, Enum):
    EXTRACTION_FAILURE = "EXTRACTION_FAILURE"
    TABLE_EXTRACTION_FAILURE = "TABLE_EXTRACTION_FAILURE"
    OCR_FAILURE = "OCR_FAILURE"
    PREPROCESSING_FAILURE = "PREPROCESSING_FAILURE"
    CHUNKING_FAILURE = "CHUNKING_FAILURE"
    QUERY_GENERATION_FAILURE = "QUERY_GENERATION_FAILURE"
    RETRIEVAL_FAILURE = "RETRIEVAL_FAILURE"
    RANKING_FAILURE = "RANKING_FAILURE"
    EVIDENCE_SELECTION_FAILURE = "EVIDENCE_SELECTION_FAILURE"
    CONTEXT_CONSTRUCTION_FAILURE = "CONTEXT_CONSTRUCTION_FAILURE"
    MODEL_INTERPRETATION_FAILURE = "MODEL_INTERPRETATION_FAILURE"
    VALIDATION_FAILURE = "VALIDATION_FAILURE"
    OUTPUT_MAPPING_FAILURE = "OUTPUT_MAPPING_FAILURE"
    UNKNOWN_ROOT_CAUSE = "UNKNOWN_ROOT_CAUSE"


class PipelineDiagnostics(BaseModel):
    extraction: str = "PASSED"
    preprocessing_chunking: str = "PASSED"
    query_generation: str = "PASSED"
    retrieval: str = "PASSED"
    ranking_selection: str = "PASSED"
    context_construction: str = "PASSED"
    model_interpretation: str = "PASSED"
    validation_mapping: str = "PASSED"


class CorrectionRecord(BaseModel):
    field_name: str
    original_value: str
    corrected_value: str
    status: ErrorStatus = ErrorStatus.AUTO_CORRECTED
    reason: str
    root_cause: RootCauseType = RootCauseType.UNKNOWN_ROOT_CAUSE
    source_page: Optional[int] = None
    source_file: Optional[str] = None
    source_evidence: Optional[str] = None
    confidence: float = 1.0
    verified_at: Optional[str] = None
    applied_to_consultant: bool = False


class DetectedIssue(BaseModel):
    stage: str
    field_or_dimension: str
    error_type: str
    status: ErrorStatus
    root_cause: RootCauseType
    raw_value: Optional[str] = None
    verified_value: Optional[str] = None
    source_page: Optional[int] = None
    source_evidence: Optional[str] = None
    confidence: float = 0.0
    recommendation: Optional[str] = None


class AdaptiveDiagnosticReport(BaseModel):
    document_id: str
    file_hash: str
    filename: str
    overall_status: str = "VERIFIED_CORRECT"
    pipeline_diagnostics: PipelineDiagnostics = Field(default_factory=PipelineDiagnostics)
    detected_errors: List[DetectedIssue] = Field(default_factory=list)
    corrections_applied: List[CorrectionRecord] = Field(default_factory=list)
    learning_recommendations: List[Dict[str, Any]] = Field(default_factory=list)
    audit_trail: List[Dict[str, Any]] = Field(default_factory=list)

