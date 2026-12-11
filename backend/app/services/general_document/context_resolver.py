"""Document context resolution for single, multi-document, and follow-up requests."""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ContextResolution:
    docs: List[Dict[str, Any]] = field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    reason: str = ""


_TYPE_ALIASES: Dict[str, List[str]] = {
    "RESUME": ["resume", "resumes", "cv", "cvs", "candidate", "candidates"],
    "INVOICE": ["invoice", "invoices", "bill", "bills"],
    "AGREEMENT": ["agreement", "agreements", "contract", "contracts"],
    "BOQ": ["boq", "boqs", "bill of quantities", "schedule of quantities"],
    "PURCHASE_ORDER": ["purchase order", "purchase orders", "po", "pos"],
    "TECHNICAL_DATASHEET": ["datasheet", "datasheets", "specification", "specs"],
    "TENDER": ["tender", "tenders", "rfp", "rfq", "nit"],
    "GENERAL_DOCUMENT": ["document", "documents", "file", "files", "pdf", "pdfs", "report", "policy"],
}

_ORDINAL_MAP: Dict[str, int] = {
    "first": 0, "1st": 0,
    "second": 1, "2nd": 1,
    "third": 2, "3rd": 2,
    "fourth": 3, "4th": 3,
    "fifth": 4, "5th": 4,
}


class DocumentContextResolver:
    """Resolves which uploaded document(s) in a session a natural-language request refers to."""

    def get_session_documents(self, context: Optional[Any], request: Optional[Any] = None) -> List[Dict[str, Any]]:
        docs: List[Dict[str, Any]] = []
        seen_ids = set()

        def _add(d: Any) -> None:
            if not isinstance(d, dict):
                return
            did = str(d.get("document_id") or d.get("id") or "")
            if did and did not in seen_ids:
                seen_ids.add(did)
                docs.append(d)

        if context is not None:
            for d in getattr(context, "conversation_documents", None) or []:
                _add(d)
            for d in getattr(context, "documents", None) or []:
                _add(d)
            _add(getattr(context, "active_document", None))
            for uid in getattr(context, "uploaded_document_ids", None) or []:
                if str(uid) not in seen_ids:
                    from backend.app.services.document_manager import document_manager
                    meta = document_manager.get_document(str(uid))
                    if meta:
                        _add(meta)

        if request is not None:
            for sd_id in (getattr(request, "source_documents", None) or []) + ((getattr(request, "parameters", None) or {}).get("document_ids") or []):
                if sd_id and str(sd_id) not in seen_ids:
                    from backend.app.services.document_manager import document_manager
                    meta = document_manager.get_document(str(sd_id))
                    if meta:
                        _add(meta)

        if not docs and request is not None:
            active_id = getattr(request, "active_document", None)
            if active_id:
                from backend.app.services.document_manager import document_manager
                meta = document_manager.get_document(str(active_id))
                if meta:
                    _add(meta)

        return docs

    def _doc_type_upper(self, doc: Dict[str, Any]) -> str:
        cls = doc.get("classification") if isinstance(doc.get("classification"), dict) else {}
        raw_dt = cls.get("document_type") or doc.get("document_type") or ""
        dtype = (raw_dt.value if hasattr(raw_dt, "value") else str(raw_dt)).upper()
        if not dtype or dtype in ("PDF", "DOCX", "DOC", "TXT", "XLSX", "GENERAL_DOCUMENT"):
            did = str(doc.get("document_id") or doc.get("id") or "")
            if did:
                try:
                    from backend.app.services.document_manager import document_manager
                    meta = document_manager.get_document(did)
                    if isinstance(meta, dict):
                        m_cls = meta.get("classification") if isinstance(meta.get("classification"), dict) else {}
                        m_raw = m_cls.get("document_type") or meta.get("document_type") or ""
                        m_dtype = (m_raw.value if hasattr(m_raw, "value") else str(m_raw)).upper()
                        if m_dtype:
                            dtype = m_dtype
                except Exception:
                    pass
        return dtype or "GENERAL_DOCUMENT"

    def _match_filenames(self, query_lower: str, session_docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        matched: List[Dict[str, Any]] = []
        for d in session_docs:
            fname = str(d.get("filename") or d.get("name") or "").strip()
            if not fname:
                continue
            stem = fname.rsplit(".", 1)[0].lower()
            if fname.lower() in query_lower or (len(stem) >= 3 and stem in query_lower):
                matched.append(d)
        return matched

    def _match_requested_type(self, query_lower: str) -> Optional[str]:
        for dtype, aliases in _TYPE_ALIASES.items():
            for alias in aliases:
                if re.search(rf"\b{re.escape(alias)}\b", query_lower):
                    return dtype
        return None

    def _match_ordinals(self, query_lower: str, pool: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if "first two" in query_lower and len(pool) >= 2:
            return pool[:2]
        if "last two" in query_lower and len(pool) >= 2:
            return pool[-2:]
        indices: List[int] = []
        for word, idx in _ORDINAL_MAP.items():
            if re.search(rf"\b{re.escape(word)}\b", query_lower) and idx not in indices:
                indices.append(idx)
        if len(indices) >= 2:
            return [pool[i] for i in indices if 0 <= i < len(pool)]
        return []

    def _wants_all_docs(self, query_lower: str) -> bool:
        return bool(re.search(
            r"\b(all\s+(?:the\s+|these\s+)?(?:two|three|four|five|\d+|uploaded|of\s+them|documents|files|resumes|candidates|invoices|agreements|boqs)|compare\s+all)\b",
            query_lower,
        ))

    def _get_last_compared_docs(
        self, context: Optional[Any], session_docs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if context is None:
            return []
        comp_ids = getattr(context, "last_compared_doc_ids", None) or []
        if not comp_ids:
            return []
        by_id = {str(d.get("document_id") or d.get("id") or ""): d for d in session_docs}
        return [by_id[str(cid)] for cid in comp_ids if str(cid) in by_id]

    def resolve(
        self,
        query: str,
        context: Optional[Any],
        request: Optional[Any] = None,
        wants_multiple: bool = False,
    ) -> ContextResolution:
        session_docs = self.get_session_documents(context, request)
        if not session_docs:
            return ContextResolution(docs=[], reason="no_session_documents")

        q_lower = (query or "").lower()

        # 1. Explicit filename mentions take highest priority
        fn_matches = self._match_filenames(q_lower, session_docs)
        if fn_matches:
            return ContextResolution(docs=fn_matches, reason="filename_match")

        # 2. Follow-up referencing an active comparison ("Which one has the higher tax?", "for this comparison")
        last_compared = self._get_last_compared_docs(context, session_docs)
        is_comparison_followup = bool(re.search(
            r"\b(which\s+one|which\s+candidate|which\s+invoice|which\s+document|between\s+them|among\s+them|this\s+comparison|for\s+this\s+comparison|compared\s+documents)\b",
            q_lower,
        ))
        if last_compared and (is_comparison_followup or wants_multiple):
            if not self._wants_all_docs(q_lower) and not self._match_ordinals(q_lower, session_docs):
                return ContextResolution(docs=last_compared, reason="comparison_followup")

        # 3. Multi-document requests (2, 3, or more uploaded documents)
        if wants_multiple:
            req_type = self._match_requested_type(q_lower)
            wants_all = self._wants_all_docs(q_lower)

            if req_type and req_type != "GENERAL_DOCUMENT":
                typed = [d for d in session_docs if self._doc_type_upper(d) == req_type]
                ord_docs = self._match_ordinals(q_lower, typed)
                if len(ord_docs) >= 2:
                    return ContextResolution(docs=ord_docs, reason="ordinal_type_match")
                if len(typed) == 2:
                    return ContextResolution(docs=typed, reason="type_pair_match")
                if len(typed) > 2:
                    if wants_all:
                        return ContextResolution(docs=typed, reason="all_typed_match")
                    names = ", ".join(f"`{d.get('filename')}`" for d in typed)
                    return ContextResolution(
                        docs=typed,
                        needs_clarification=True,
                        clarification_question=(
                            f"You have {len(typed)} {req_type.replace('_', ' ').lower()} documents uploaded "
                            f"({names}). Which two would you like me to compare, or should I compare all {len(typed)}?"
                        ),
                        reason="ambiguous_multi_type",
                    )
                if len(typed) < 2:
                    return ContextResolution(
                        docs=typed,
                        needs_clarification=True,
                        clarification_question=(
                            f"I found {len(typed)} {req_type.replace('_', ' ').lower()} document(s) in this conversation. "
                            f"Please upload or specify at least two documents to compare."
                        ),
                        reason="insufficient_typed_docs",
                    )

            # Generic multi-doc reference ("compare these two documents", "compare all 3", "first and second")
            ord_all = self._match_ordinals(q_lower, session_docs)
            if len(ord_all) >= 2:
                return ContextResolution(docs=ord_all, reason="ordinal_session_match")
            if len(session_docs) == 2:
                return ContextResolution(docs=session_docs, reason="two_session_docs")
            if len(session_docs) > 2:
                if wants_all:
                    return ContextResolution(docs=session_docs, reason="all_session_docs")
                if any(p in q_lower for p in ("last two", "latest two", "recent two")):
                    return ContextResolution(docs=session_docs[-2:], reason="latest_two_docs")
                names = ", ".join(f"`{d.get('filename')}`" for d in session_docs[-5:])
                return ContextResolution(
                    docs=session_docs,
                    needs_clarification=True,
                    clarification_question=(
                        f"You have {len(session_docs)} documents in this conversation ({names}). "
                        f"Which documents would you like me to compare, or should I compare all {len(session_docs)}?"
                    ),
                    reason="ambiguous_multi_docs",
                )
            return ContextResolution(
                docs=session_docs,
                needs_clarification=True,
                clarification_question="Only one document is currently uploaded. Please upload a second document to compare.",
                reason="single_doc_for_compare",
            )

        # 4. Single-document ordinal or "previous file" reference ("the second resume", "the previous file")
        if re.search(r"\b(previous\s+(?:file|document|doc|report|pdf)|earlier\s+(?:file|document|doc|report))\b", q_lower):
            if len(session_docs) >= 2:
                active_id = str((getattr(context, "active_document_id", None) if context else None) or "")
                prev = next((d for d in reversed(session_docs) if str(d.get("document_id") or d.get("id") or "") != active_id), session_docs[0])
                return ContextResolution(docs=[prev], reason="previous_doc_match")

        req_type = self._match_requested_type(q_lower)
        single_pool = (
            [d for d in session_docs if self._doc_type_upper(d) == req_type]
            if (req_type and req_type != "GENERAL_DOCUMENT")
            else session_docs
        )
        for word, idx in _ORDINAL_MAP.items():
            if re.search(rf"\b{re.escape(word)}\b", q_lower) and 0 <= idx < len(single_pool):
                return ContextResolution(docs=[single_pool[idx]], reason="single_ordinal_match")

        # 5. Single-document type reference (e.g., "from the invoice", "in the resume")
        if req_type and req_type != "GENERAL_DOCUMENT":
            typed = single_pool
            if len(typed) == 1:
                return ContextResolution(docs=typed, reason="single_type_match")
            if len(typed) > 1:
                active_doc = getattr(context, "active_document", None) if context else None
                if isinstance(active_doc, dict) and self._doc_type_upper(active_doc) == req_type:
                    return ContextResolution(docs=[active_doc], reason="active_doc_type_match")
                return ContextResolution(docs=[typed[-1]], reason="latest_type_match")

        # 5. Follow-up / active document in conversation context
        active_doc = getattr(context, "active_document", None) if context else None
        if isinstance(active_doc, dict):
            return ContextResolution(docs=[active_doc], reason="active_document")

        return ContextResolution(docs=[session_docs[-1]], reason="latest_session_doc")


document_context_resolver = DocumentContextResolver()
