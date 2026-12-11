"""Orchestrator for Path B: General-purpose request-based document processing."""

import os
from typing import Any, Dict, List, Optional
from loguru import logger

from backend.app.schemas.capability import CapabilityResult
from backend.app.services.document_manager import document_manager
from backend.app.services.document_parser import document_parser
from backend.app.services.general_document.capabilities import general_document_capabilities
from backend.app.services.general_document.context_resolver import document_context_resolver
from backend.app.services.general_document.request_understanding import general_request_understanding


class GeneralDocumentOrchestrator:
    """Executes general-purpose document understanding and capability selection (Path B)."""

    def _hydrate_doc(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        if doc.get("pages") or doc.get("sheets") or doc.get("extracted_text"):
            return doc
        doc_id = str(doc.get("document_id") or doc.get("id") or "")
        meta = document_manager.get_document(doc_id) if doc_id else None
        merged = dict(meta) if isinstance(meta, dict) else dict(doc)
        if merged.get("pages") or merged.get("sheets") or merged.get("extracted_text"):
            return merged
        fpath = str(merged.get("file_path") or "")
        if fpath and os.path.exists(fpath):
            try:
                parsed = document_parser.parse(fpath, max_pages=None)
                merged["extracted_text"] = parsed.get("text", "")
                merged["pages"] = parsed.get("pages", [])
                merged["sheets"] = parsed.get("sheets", [])
            except Exception as e:
                logger.warning(f"[GENERAL_DOC] Failed to parse '{fpath}': {e}")
        return merged

    def execute(
        self,
        query: str,
        context: Optional[Any],
        request: Optional[Any] = None,
        use_llm_nlu: bool = True,
    ) -> CapabilityResult:
        session_docs = document_context_resolver.get_session_documents(context, request)
        active_doc = getattr(context, "active_document", None) if context else None
        history = getattr(context, "history", None) if context else None

        understood = general_request_understanding.understand(
            query=query,
            session_docs=session_docs,
            active_doc=active_doc if isinstance(active_doc, dict) else None,
            history=history if isinstance(history, list) else None,
            use_llm=use_llm_nlu,
        )
        logger.info(
            f"[GENERAL_DOC_ORCH] op={understood.operation} multi={understood.is_multi_document} "
            f"source={understood.source} target='{understood.target_information[:60]}'"
        )

        if understood.operation == "UNSUPPORTED":
            return general_document_capabilities.unsupported(query, understood.unsupported_reason)

        resolution = document_context_resolver.resolve(
            query=query,
            context=context,
            request=request,
            wants_multiple=understood.is_multi_document or understood.operation == "COMPARE",
        )
        if resolution.needs_clarification and resolution.clarification_question:
            return general_document_capabilities.clarify(resolution.clarification_question)

        if not resolution.docs:
            return general_document_capabilities.clarify(
                "Please upload a document first so I can help you with it."
            )

        hydrated_docs = [self._hydrate_doc(d) for d in resolution.docs]
        style = getattr(understood, "response_style", "standard") or "standard"

        # Lock active_document on context when single-doc resolution switched or selected a doc
        if context is not None and len(hydrated_docs) == 1 and understood.operation != "COMPARE":
            try:
                sel = hydrated_docs[0]
                sel_id = str(sel.get("document_id") or sel.get("id") or "")
                if sel_id and sel_id != str(getattr(context, "active_document_id", "") or ""):
                    context.active_document = sel
                    context.active_document_id = sel_id
                    context.active_document_name = sel.get("filename") or sel.get("name")
            except Exception:
                pass

        op = understood.operation
        if op == "EXCEL_EXPORT":
            comp_data = getattr(context, "last_comparison_data", None) if context is not None else None
            return general_document_capabilities.export_excel(hydrated_docs, query, comparison_data=comp_data)
        if op == "COMPARE":
            res = general_document_capabilities.compare(hydrated_docs, query)
            if context is not None and res.success:
                try:
                    setattr(
                        context,
                        "last_compared_doc_ids",
                        [str(d.get("document_id") or d.get("id") or "") for d in hydrated_docs if d.get("document_id") or d.get("id")],
                    )
                    comp_data = (res.structured_data or {}).get("comparison_data") if isinstance(res.structured_data, dict) else None
                    if comp_data:
                        setattr(context, "last_comparison_data", comp_data)
                except Exception:
                    pass
            return res
        if op == "CALCULATE":
            return general_document_capabilities.calculate(hydrated_docs, query)
        if op == "TABLE_EXTRACT":
            return general_document_capabilities.extract_tables(hydrated_docs, query)
        if op == "SUMMARIZE":
            return general_document_capabilities.summarize(hydrated_docs, query, response_style=style)
        if op == "EXTRACT":
            return general_document_capabilities.extract(hydrated_docs, query, understood.target_information, response_style=style)
        return general_document_capabilities.answer_qa(hydrated_docs, query, response_style=style)


general_document_orchestrator = GeneralDocumentOrchestrator()

