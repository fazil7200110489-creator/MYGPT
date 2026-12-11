"""General-purpose natural-language request understanding for uploaded documents."""

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from loguru import logger

from backend.app.services.llm.answer_model_service import answer_model_service


SUPPORTED_OPERATIONS = {
    "SUMMARIZE",
    "EXTRACT",
    "QA",
    "TABLE_EXTRACT",
    "COMPARE",
    "CALCULATE",
    "EXCEL_EXPORT",
    "UNSUPPORTED",
}

_UNSUPPORTED_PATTERNS = [
    (re.compile(r"\b(send|email|mail|forward|whatsapp|sms|text|call|notify)\b.*\b(candidate|vendor|client|hr|team|manager|them|him|her|email)\b", re.I),
     "Sending emails, messages, or notifications to external recipients is not supported."),
    (re.compile(r"\b(digitally\s+sign|e-?sign|notarize|approve\s+payment|pay\s+this|transfer\s+funds|wire\s+money)\b", re.I),
     "Digital signing and payment execution are not supported."),
    (re.compile(r"\b(delete|drop|modify|update)\b.*\b(database|erp|sap|tally|portal|remote\s+server)\b", re.I),
     "Modifying external databases or ERP systems is not supported."),
    (re.compile(r"\b(generate\s+audio|read\s+aloud|convert\s+to\s+mp3|text\s+to\s+speech|tts)\b", re.I),
     "Audio/speech generation is not supported."),
    (re.compile(r"\b(book\s+flight|schedule\s+meeting|calendar\s+invite|zoom\s+call)\b", re.I),
     "External calendar scheduling and booking are not supported."),
    (re.compile(r"\b(create|build|generate|make|design)\b.*\b(dashboard|interactive\s+chart|power\s*bi|tableau)\b", re.I),
     "Dynamic dashboard generation is not yet implemented."),
]


@dataclass
class UnderstoodDocumentRequest:
    operation: str
    target_information: str = ""
    is_multi_document: bool = False
    response_style: str = "standard"
    unsupported_reason: Optional[str] = None
    source: str = "llm"


class GeneralRequestUnderstandingService:
    """Interprets natural-language requests over one or more uploaded documents."""

    def understand(
        self,
        query: str,
        session_docs: List[Dict[str, Any]],
        active_doc: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        use_llm: bool = True,
    ) -> UnderstoodDocumentRequest:
        q = (query or "").strip()

        # 1. Honest unsupported-action check before executing anything
        for pattern, reason in _UNSUPPORTED_PATTERNS:
            if pattern.search(q):
                return UnderstoodDocumentRequest(
                    operation="UNSUPPORTED",
                    target_information=q,
                    is_multi_document=False,
                    unsupported_reason=reason,
                    source="capability_guard",
                )

        # 2. Try local LLM semantic understanding (Gemma 4 E2B via answer_model_service)
        if use_llm:
            parsed = self._llm_understand(q, session_docs, active_doc, history)
            if parsed is not None:
                return parsed

        # 3. Deterministic semantic fallback when LLM is unavailable or returns invalid JSON
        return self._fallback_understand(q, session_docs)

    def _llm_understand(
        self,
        query: str,
        session_docs: List[Dict[str, Any]],
        active_doc: Optional[Dict[str, Any]],
        history: Optional[List[Dict[str, Any]]],
    ) -> Optional[UnderstoodDocumentRequest]:
        try:
            doc_lines = []
            for d in session_docs[-6:]:
                fname = d.get("filename") or "document"
                cls = d.get("classification") if isinstance(d.get("classification"), dict) else {}
                dtype = cls.get("document_type") or d.get("document_type") or "general_document"
                doc_lines.append(f"- {fname} (type: {dtype})")
            active_name = active_doc.get("filename") if isinstance(active_doc, dict) else None

            hist_snippet = ""
            if history:
                recent = history[-4:]
                hist_snippet = "\nRecent conversation:\n" + "\n".join(
                    f"- {m.get('role', 'user')}: {str(m.get('content', ''))[:140]}"
                    for m in recent
                )

            prompt = (
                "You are a document request interpreter. Classify the user's request into ONE operation "
                "and extract what information they want. Return ONLY compact JSON, no markdown.\n\n"
                "Operations:\n"
                "- EXCEL_EXPORT: user wants to create/export/download an Excel (.xlsx) or spreadsheet file from document data\n"
                "- COMPARE: user wants to compare or find differences/similarities across two or more documents\n"
                "- CALCULATE: user wants to sum, total, count, average, or compute numeric values from document data\n"
                "- TABLE_EXTRACT: user wants tables, line items, or structured rows extracted\n"
                "- SUMMARIZE: user wants an overview, summary, or explanation of the document\n"
                "- EXTRACT: user wants specific fields, clauses, skills, dates, amounts, or entities extracted\n"
                "- QA: user is asking a specific question about the document\n"
                "- UNSUPPORTED: user asks for an external action MYGPT cannot do (send email, digitally sign, modify ERP, audio, etc.)\n\n"
                f"Uploaded documents in session:\n{chr(10).join(doc_lines) or '- None'}\n"
                f"Currently active document: {active_name or 'None'}"
                f"{hist_snippet}\n\n"
                f"User request: \"{query}\"\n\n"
                "JSON format: "
                "{\"operation\":\"<OP>\",\"target_information\":\"<short phrase>\",\"is_multi_document\":false,\"unsupported_reason\":null}"
            )
            raw = answer_model_service.generate_general_response(prompt, max_tokens=120)
            if not raw:
                return None
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if not m:
                return None
            data = json.loads(m.group(0))
            op = str(data.get("operation") or "QA").strip().upper()
            if op not in SUPPORTED_OPERATIONS:
                op = "QA"
            target_info = str(data.get("target_information") or query).strip()
            is_multi = bool(data.get("is_multi_document", False))
            if op == "COMPARE":
                is_multi = True
            unsupported_reason = data.get("unsupported_reason")
            if op == "UNSUPPORTED" and not unsupported_reason:
                unsupported_reason = "The requested operation is outside MYGPT's supported document capabilities."
            return UnderstoodDocumentRequest(
                operation=op,
                target_information=target_info,
                is_multi_document=is_multi,
                response_style=self._detect_response_style(query),
                unsupported_reason=str(unsupported_reason) if unsupported_reason else None,
                source="llm",
            )
        except Exception as e:
            logger.debug(f"[GENERAL_REQ_UNDERSTAND] LLM parse fallback: {e}")
            return None

    @staticmethod
    def _detect_response_style(query: str) -> str:
        q = (query or "").lower()
        if re.search(r"\b(in\s+detail|detailed|elaborate|thorough|comprehensive|deep\s+dive|expand\s+on)\b", q):
            return "detailed"
        if re.search(r"\b(simple\s+words|simply|plain\s+english|easy\s+words|layman|beginner|simplify)\b", q):
            return "simple"
        if re.search(r"\b(short\s+summary|brief\s+summary|concise|tldr|tl;dr|in\s+short|briefly)\b", q):
            return "concise"
        return "standard"

    def _fallback_understand(self, query: str, session_docs: List[Dict[str, Any]]) -> UnderstoodDocumentRequest:
        q = query.lower()
        style = self._detect_response_style(query)
        is_multi = bool(re.search(r"\b(compare|comparison|difference|differences|versus|vs\.?|between\s+these|both\s+|all\s+(?:three|four|five|\d+|uploaded|of\s+them))\b", q))

        if re.search(r"\b(excel|xlsx|spreadsheet|workbook|export\s+to\s+excel|create\s+an?\s+excel)\b", q):
            return UnderstoodDocumentRequest(
                operation="EXCEL_EXPORT",
                target_information=query,
                is_multi_document=is_multi,
                response_style=style,
                source="fallback",
            )
        if is_multi:
            return UnderstoodDocumentRequest(
                operation="COMPARE",
                target_information=query,
                is_multi_document=True,
                response_style=style,
                source="fallback",
            )
        if re.search(r"\b(calculate|total\s+quantit|sum\s+of|add\s+up|compute|grand\s+total\s+of|count\s+total)\b", q):
            return UnderstoodDocumentRequest(
                operation="CALCULATE",
                target_information=query,
                is_multi_document=False,
                response_style=style,
                source="fallback",
            )
        if re.search(r"\b(extract\s+all\s+(?:the\s+)?table|table\s+data|line\s+items|item\s+details|all\s+materials|boq\s+items)\b", q):
            return UnderstoodDocumentRequest(
                operation="TABLE_EXTRACT",
                target_information=query,
                is_multi_document=False,
                response_style=style,
                source="fallback",
            )
        if re.search(r"\b(summarize|summary|overview|brief\s+of|short\s+summary|concise\s+summary)\b", q):
            return UnderstoodDocumentRequest(
                operation="SUMMARIZE",
                target_information=query,
                is_multi_document=False,
                response_style=style,
                source="fallback",
            )
        if re.search(r"\b(find|extract|list|identify|show|important\s+issues|key\s+issues|main\s+issues)\b", q):
            return UnderstoodDocumentRequest(
                operation="EXTRACT",
                target_information=query,
                is_multi_document=False,
                response_style=style,
                source="fallback",
            )
        return UnderstoodDocumentRequest(
            operation="QA",
            target_information=query,
            is_multi_document=False,
            response_style=style,
            source="fallback",
        )


general_request_understanding = GeneralRequestUnderstandingService()

