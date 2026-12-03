"""Layer 1: Document Understanding Engine for MYGPT.

Integrates Gemma 4 E2B with Python extraction at the ingestion level
to understand page semantics, clause meanings, requirements, and tables
before downstream filtering.
"""

from .document_understanding_models import (
    RequirementClassification,
    VerificationStatus,
    RequirementCategory,
    DocumentUnderstandingRequirement,
    ConflictRecord,
    PageUnderstandingResult,
    CanonicalEvidenceStore,
)
from .document_understanding_service import document_understanding_service

__all__ = [
    "RequirementClassification",
    "VerificationStatus",
    "RequirementCategory",
    "DocumentUnderstandingRequirement",
    "ConflictRecord",
    "PageUnderstandingResult",
    "CanonicalEvidenceStore",
    "document_understanding_service",
]

