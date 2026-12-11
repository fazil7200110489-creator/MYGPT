"""Isolated General-Purpose Document Understanding & Capability Execution Package (Path B)."""

from backend.app.services.general_document.capabilities import (
    GeneralDocumentCapabilities,
    general_document_capabilities,
)
from backend.app.services.general_document.context_resolver import (
    ContextResolution,
    DocumentContextResolver,
    document_context_resolver,
)
from backend.app.services.general_document.orchestrator import (
    GeneralDocumentOrchestrator,
    general_document_orchestrator,
)
from backend.app.services.general_document.request_understanding import (
    GeneralRequestUnderstandingService,
    UnderstoodDocumentRequest,
    general_request_understanding,
)

__all__ = [
    "ContextResolution",
    "DocumentContextResolver",
    "document_context_resolver",
    "GeneralDocumentCapabilities",
    "general_document_capabilities",
    "GeneralDocumentOrchestrator",
    "general_document_orchestrator",
    "GeneralRequestUnderstandingService",
    "UnderstoodDocumentRequest",
    "general_request_understanding",
]

