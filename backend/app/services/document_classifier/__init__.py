"""General Document Understanding, Classification & Routing Package."""

from .schemas import (
    DocumentClassificationResult,
    DocumentRouteDecision,
    DocumentType,
    PageTypeSummary,
)
from .classifier import GeneralDocumentClassifier, general_document_classifier
from .router import DocumentRouter, general_document_router

__all__ = [
    "DocumentType",
    "PageTypeSummary",
    "DocumentClassificationResult",
    "DocumentRouteDecision",
    "GeneralDocumentClassifier",
    "general_document_classifier",
    "DocumentRouter",
    "general_document_router",
]

