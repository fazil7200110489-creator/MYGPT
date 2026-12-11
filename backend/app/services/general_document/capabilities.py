"""Modular capability handlers for general-purpose document understanding."""

import json
import os
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from backend.app.core.config import settings
from backend.app.schemas.capability import CapabilityResult, TaskTypeEnum
from backend.app.services.llm.answer_model_service import answer_model_service
from backend.app.services.tender.tender_section_retriever import (
    collect_page_records,
    format_pages_for_prompt,
    retrieve_evidence_for_query,
)


def _extract_doc_tables(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collects structured tables from parsed pages or Excel sheets across docs."""
    collected: List[Dict[str, Any]] = []
    for doc in docs:
        fname = str(doc.get("filename") or "document")
        for p in doc.get("pages") or []:
            if not isinstance(p, dict):
                continue
            pnum = p.get("page_number") or 1
            for tbl in p.get("tables") or []:
                if isinstance(tbl, list) and tbl:
                    collected.append({"filename": fname, "page": pnum, "rows": tbl})
                elif isinstance(tbl, dict) and tbl.get("rows"):
                    collected.append({"filename": fname, "page": pnum, "rows": tbl["rows"]})
        has_dict_sheet = False
        for sh in doc.get("sheets") or []:
            if isinstance(sh, dict) and sh.get("rows"):
                has_dict_sheet = True
                collected.append({
                    "filename": fname,
                    "page": f"Sheet: {sh.get('name', 'Sheet1')}",
                    "rows": sh["rows"],
                })
        fpath = str(doc.get("file_path") or doc.get("path") or "")
        if not has_dict_sheet and fpath.lower().endswith((".xlsx", ".xlsm")) and os.path.exists(fpath):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(fpath, read_only=True, data_only=True)
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    rows = []
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                        if r_idx >= 120:
                            break
                        if any(c is not None and str(c).strip() != "" for c in row):
                            rows.append([c if c is not None else "" for c in row])
                    if rows:
                        collected.append({"filename": fname, "page": f"Sheet: {sname}", "rows": rows})
                wb.close()
            except Exception as e:
                logger.debug(f"Excel table load fallback failed for '{fname}': {e}")
    return collected


def _tables_to_markdown(tables: List[Dict[str, Any]], max_rows: int = 40) -> str:
    parts: List[str] = []
    for idx, tbl in enumerate(tables, 1):
        rows = tbl.get("rows") or []
        if not rows:
            continue
        header = [str(c if c is not None else "").strip() for c in rows[0]]
        if not any(header) and len(rows) > 1:
            header = [str(c if c is not None else "").strip() for c in rows[1]]
            body = rows[2 : 2 + max_rows]
        else:
            body = rows[1 : 1 + max_rows]
        lines = [
            f"### Table {idx} ({tbl.get('filename')}, Page {tbl.get('page')})",
            "| " + " | ".join(h or f"Col{i+1}" for i, h in enumerate(header)) + " |",
            "| " + " | ".join("---" for _ in header) + " |",
        ]
        for r in body:
            cells = [str(c if c is not None else "").replace("\n", " ").strip() for c in r]
            while len(cells) < len(header):
                cells.append("")
            lines.append("| " + " | ".join(cells[: len(header)]) + " |")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _safe_num(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    cleaned = re.sub(r"[^\d.\-]", "", s.replace(",", ""))
    if not cleaned or cleaned in {"-", "."}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


class GeneralDocumentCapabilities:
    """Reusable, evidence-grounded document processing capabilities."""

    CAPABILITY_NAME = "DOCUMENT"

    @staticmethod
    def _style_instruction(response_style: str) -> Tuple[str, int]:
        st = (response_style or "standard").lower()
        if st == "detailed":
            return (
                "Provide a thorough, detailed explanation covering all relevant sections, specifics, and supporting facts. ",
                480,
            )
        if st == "simple":
            return (
                "Explain in simple, plain, easy-to-understand words without technical jargon, while staying accurate. ",
                300,
            )
        if st == "concise":
            return (
                "Provide a short, concise summary in 3-5 crisp bullet points covering only the core takeaways. ",
                180,
            )
        return ("", 340)

    def _enrich_excel_context(self, docs: List[Dict[str, Any]], base_context: str) -> str:
        tables = _extract_doc_tables(docs)
        if not tables:
            return base_context
        is_excel = any(
            str(d.get("filename") or "").lower().endswith((".xlsx", ".xls", ".xlsm", ".csv"))
            for d in docs
        )
        if not is_excel and base_context.strip():
            return base_context
        tbl_md = _tables_to_markdown(tables, max_rows=35)[:2400]
        return f"{base_context}\n\n{tbl_md}".strip() if base_context.strip() else tbl_md

    def summarize(self, docs: List[Dict[str, Any]], query: str, response_style: str = "standard") -> CapabilityResult:
        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        records = collect_page_records(docs)
        if not records and not _extract_doc_tables(docs):
            return self._empty_text_result(filename)

        context_text = format_pages_for_prompt(records, max_chars=2800) if records else ""
        context_text = self._enrich_excel_context(docs, context_text)
        style_instr, max_tok = self._style_instruction(response_style)
        prompt = (
            f"Summarize the following document clearly with main sections, key facts, and page/sheet citations. "
            f"{style_instr}"
            "Do not invent information not present in the document.\n\n"
            f"Document: {filename}\n"
            f"User request: {query}\n\n"
            f"Content:\n{context_text}"
        )
        ans = answer_model_service.generate_general_response(prompt, max_tokens=max_tok)
        cited = [{"source": filename, "page": getattr(r, "page_number", 1)} for r in records[:5]]
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="SUMMARY",
            task_type=TaskTypeEnum.DOCUMENT_SUMMARY.value,
            answer=ans,
            answer_type="text",
            structured_data={"cited_sources": cited, "operation": "SUMMARIZE", "response_style": response_style},
            sources=[str(d.get("filename") or "document") for d in docs],
            confidence=0.93,
        )

    def extract(
        self, docs: List[Dict[str, Any]], query: str, target_info: str = "", response_style: str = "standard"
    ) -> CapabilityResult:
        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        records = collect_page_records(docs)
        if not records and not _extract_doc_tables(docs):
            return self._empty_text_result(filename)

        search_q = f"{query} {target_info}".strip()
        relevant_context, cited = retrieve_evidence_for_query(records, search_q, max_pages=6, max_chars=3000) if records else ("", [])
        if not relevant_context.strip() and records:
            relevant_context = format_pages_for_prompt(records, max_chars=3000)
        relevant_context = self._enrich_excel_context(docs, relevant_context)
        style_instr, max_tok = self._style_instruction(response_style)

        prompt = (
            "Extract ONLY the requested information strictly from the supplied document context. "
            f"{style_instr}"
            "Cite page or sheet references for every extracted item. If any requested detail is missing from the document, "
            "state explicitly that it is not present in the document.\n\n"
            f"Document: {filename}\n"
            f"Requested information: {target_info or query}\n\n"
            f"Content:\n{relevant_context}\n\n"
            f"User Request: {query}"
        )
        ans = answer_model_service.generate_general_response(prompt, max_tokens=max(max_tok, 360))
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="EXTRACT",
            task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
            answer=ans,
            answer_type="text",
            structured_data={"cited_sources": cited, "target_information": target_info or query, "response_style": response_style},
            sources=[str(d.get("filename") or "document") for d in docs],
            confidence=0.92,
        )

    def answer_qa(self, docs: List[Dict[str, Any]], query: str, response_style: str = "standard") -> CapabilityResult:
        style_instr, max_tok = self._style_instruction(response_style)
        if len(docs) > 1:
            doc_blocks: List[str] = []
            all_cited: List[Dict[str, Any]] = []
            source_names: List[str] = []
            per_budget = max(850, 3000 // len(docs))
            for d in docs[:5]:
                fname = str(d.get("filename") or "document")
                source_names.append(fname)
                recs = collect_page_records([d])
                snippet, cited = retrieve_evidence_for_query(recs, query, max_pages=4, max_chars=per_budget) if recs else ("", [])
                if not snippet.strip() and recs:
                    snippet = format_pages_for_prompt(recs, max_chars=per_budget)
                snippet = self._enrich_excel_context([d], snippet)
                if not snippet.strip():
                    continue
                all_cited.extend(cited)
                doc_blocks.append(f"=== DOCUMENT: {fname} ===\n{snippet}")
            if not doc_blocks:
                return self._empty_text_result(str(docs[0].get("filename") or "document"))
            prompt = (
                "Answer the user question strictly using the supplied documents below. "
                f"{style_instr}"
                "Cite the exact document name and page or sheet reference for every fact. "
                "If information is missing from a document, state that clearly.\n\n"
                + "\n\n".join(doc_blocks)
                + f"\n\nUser Question: {query}"
            )
            ans = answer_model_service.generate_general_response(prompt, max_tokens=max(max_tok, 360))
            return CapabilityResult(
                success=True,
                capability=self.CAPABILITY_NAME,
                operation="DOCUMENT_QA",
                task_type=TaskTypeEnum.DOCUMENT_QA.value,
                answer=ans,
                answer_type="text",
                structured_data={"cited_sources": all_cited, "response_style": response_style},
                sources=source_names,
                confidence=0.92,
            )

        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        records = collect_page_records(docs)
        if not records and not _extract_doc_tables(docs):
            return self._empty_text_result(filename)

        relevant_context, cited = retrieve_evidence_for_query(records, query, max_pages=5, max_chars=2800) if records else ("", [])
        if not relevant_context.strip() and records:
            relevant_context = format_pages_for_prompt(records, max_chars=2600)
        relevant_context = self._enrich_excel_context(docs, relevant_context)

        prompt = (
            "Answer the user question strictly using the supplied document context and cite page or sheet references. "
            f"{style_instr}"
            "If the answer is not in the document, state clearly that the document does not contain that information.\n\n"
            f"Document: {filename}\n\n"
            f"Content:\n{relevant_context}\n\n"
            f"User Question: {query}"
        )
        ans = answer_model_service.generate_general_response(prompt, max_tokens=max_tok)
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="DOCUMENT_QA",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=ans,
            answer_type="text",
            structured_data={"cited_sources": cited},
            sources=[str(d.get("filename") or "document") for d in docs],
            confidence=0.92,
        )

    def extract_tables(self, docs: List[Dict[str, Any]], query: str) -> CapabilityResult:
        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        tables = _extract_doc_tables(docs)
        if tables:
            md = _tables_to_markdown(tables)
            return CapabilityResult(
                success=True,
                capability=self.CAPABILITY_NAME,
                operation="TABLE_EXTRACT",
                task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
                answer=f"Extracted structured table data from `{filename}`:\n\n{md}",
                answer_type="text",
                structured_data={"tables": tables},
                sources=[str(d.get("filename") or "document") for d in docs],
                confidence=0.95,
            )

        # Fallback: extract structured line items / table rows from page text via LLM
        records = collect_page_records(docs)
        if not records:
            return self._empty_text_result(filename)
        relevant_context, cited = retrieve_evidence_for_query(records, query, max_pages=6, max_chars=3200)
        if not relevant_context.strip():
            relevant_context = format_pages_for_prompt(records, max_chars=3200)
        prompt = (
            "Extract all structured line items, materials, or tabular entries from the document below as a clean Markdown table. "
            "Include page citations and do not invent any values.\n\n"
            f"Document: {filename}\n"
            f"Request: {query}\n\n"
            f"Content:\n{relevant_context}"
        )
        ans = answer_model_service.generate_general_response(prompt, max_tokens=400)
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="TABLE_EXTRACT",
            task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
            answer=ans,
            answer_type="text",
            structured_data={"cited_sources": cited},
            sources=[str(d.get("filename") or "document") for d in docs],
            confidence=0.90,
        )

    @staticmethod
    def _doc_type_label(doc: Dict[str, Any]) -> str:
        cls = doc.get("classification") if isinstance(doc.get("classification"), dict) else {}
        raw = cls.get("document_type") or doc.get("document_type") or "general_document"
        val = raw.value if hasattr(raw, "value") else str(raw)
        return val.upper()

    @staticmethod
    def _comparison_field_hints(doc_types: List[str]) -> str:
        tset = set(doc_types)
        if tset == {"INVOICE"}:
            return "Invoice Number, Vendor/Seller, Invoice Date, Due Date, Items/Quantities, Tax/GST, Subtotal, Total Amount"
        if tset == {"RESUME"}:
            return "Candidate Name, Technical Skills, Years/Roles of Experience, Education, Certifications, Key Projects"
        if tset == {"AGREEMENT"}:
            return "Parties, Effective/Duration, Payment Terms, Key Obligations, Termination Clauses, Liability/Governing Law"
        if tset == {"BOQ"}:
            return "Material/Item Descriptions, Quantities, Units, Unit Rates, Total Amounts"
        return "Document Type, Key Entities/Parties, Dates, Amounts/Quantities, Key Terms/Topics, Differences"

    def compare(self, docs: List[Dict[str, Any]], query: str) -> CapabilityResult:
        if len(docs) < 2:
            return self.clarify(
                "At least two uploaded documents are required for comparison. Please upload or specify the second document."
            )

        target_docs = docs[:5]
        doc_blocks: List[str] = []
        all_cited: List[Dict[str, Any]] = []
        source_names: List[str] = []
        doc_types: List[str] = []
        per_doc_budget = max(750, 3200 // len(target_docs))

        for d in target_docs:
            fname = str(d.get("filename") or "document")
            dtype = self._doc_type_label(d)
            source_names.append(fname)
            doc_types.append(dtype)
            recs = collect_page_records([d])
            snippet, cited = retrieve_evidence_for_query(recs, query, max_pages=4, max_chars=per_doc_budget)
            if not snippet.strip():
                snippet = format_pages_for_prompt(recs, max_chars=per_doc_budget)
            all_cited.extend(cited)
            doc_blocks.append(f"=== DOCUMENT: {fname} (Type: {dtype}) ===\n{snippet}")

        field_hints = self._comparison_field_hints(doc_types)
        n_docs = len(target_docs)
        prompt = (
            "Compare the uploaded documents strictly using their actual content below. "
            "Do NOT invent any missing information; write \"Not found\" if a field is absent in a document.\n"
            f"Suggested comparison fields: {field_hints}.\n\n"
            "Return ONLY a valid JSON object with this structure:\n"
            "{\n"
            '  "summary": "Brief overall comparison summary",\n'
            f'  "rows": [{{"field": "Field Name", "values": ["val_for_doc1", ... ({n_docs} items)], "status": "Match|Different|Missing", "sources": "doc1 p.1; doc2 p.1"}}],\n'
            '  "differences": ["Key difference 1 with source & page"],\n'
            '  "similarities": ["Key similarity 1 with source & page"],\n'
            '  "missing_info": ["Missing or uncertain info"]\n'
            "}\n\n"
            f"Comparison request: {query}\n\n"
            + "\n\n".join(doc_blocks)
        )
        raw = answer_model_service.generate_general_response(prompt, max_tokens=1000)
        parsed = self._parse_json_object(raw)

        if parsed and isinstance(parsed.get("rows"), list) and parsed["rows"]:
            headers = ["Field"] + source_names + ["Status", "Source & Page"]
            table_rows: List[List[str]] = []
            md_lines = [
                f"### Documents Compared ({n_docs})",
                *[f"- `{name}` ({dtype.replace('_', ' ').title()})" for name, dtype in zip(source_names, doc_types)],
                "",
                "### Overall Summary",
                str(parsed.get("summary") or "Side-by-side comparison across the uploaded documents."),
                "",
                "### Side-by-Side Comparison",
                "| " + " | ".join(headers) + " |",
                "| " + " | ".join("---" for _ in headers) + " |",
            ]
            for r in parsed["rows"]:
                if not isinstance(r, dict):
                    continue
                fld = str(r.get("field") or "Attribute").strip()
                vals = [str(v if v is not None else "Not found").strip() or "Not found" for v in (r.get("values") or [])]
                while len(vals) < n_docs:
                    vals.append("Not found")
                vals = vals[:n_docs]
                st = str(r.get("status") or ("Missing" if any(v == "Not found" for v in vals) else ("Match" if len(set(vals)) == 1 else "Different")))
                srcs = str(r.get("sources") or ", ".join(f"{n} (Page 1)" for n in source_names))
                row_cells = [fld] + vals + [st, srcs]
                table_rows.append(row_cells)
                md_lines.append("| " + " | ".join(c.replace("\n", " ") for c in row_cells) + " |")

            diffs = [str(x) for x in (parsed.get("differences") or []) if x]
            sims = [str(x) for x in (parsed.get("similarities") or []) if x]
            missing = [str(x) for x in (parsed.get("missing_info") or []) if x]

            if diffs:
                md_lines += ["", "### Important Differences", *[f"- {d}" for d in diffs]]
            if sims:
                md_lines += ["", "### Similarities", *[f"- {s}" for s in sims]]
            if missing:
                md_lines += ["", "### Missing / Uncertain Information", *[f"- {m}" for m in missing]]

            comp_data = {
                "headers": headers,
                "rows": table_rows,
                "differences": diffs,
                "similarities": sims,
                "missing_info": missing,
                "sources": source_names,
            }
            return CapabilityResult(
                success=True,
                capability=self.CAPABILITY_NAME,
                operation="COMPARE",
                task_type=TaskTypeEnum.DOCUMENT_QA.value,
                answer="\n".join(md_lines),
                answer_type="comparison",
                structured_data={
                    "compared_documents": source_names,
                    "comparison_data": comp_data,
                    "cited_sources": all_cited,
                },
                sources=source_names,
                confidence=0.93,
            )

        # Fallback if LLM returned prose instead of JSON
        fallback_prompt = (
            "Compare the uploaded documents strictly based on their actual content below. "
            "Include: 1) Documents Compared, 2) Overall Summary, 3) Side-by-Side Comparison Table (marking 'Not found' if absent), "
            "4) Important Differences, 5) Similarities, 6) Missing Information, 7) Source & Page References.\n\n"
            f"Comparison request: {query}\n\n"
            + "\n\n".join(doc_blocks)
        )
        is_broken_json = bool(raw and ("```json" in raw or raw.lstrip().startswith("{")))
        ans = raw if (raw and len(raw.strip()) > 30 and not is_broken_json) else answer_model_service.generate_general_response(fallback_prompt, max_tokens=600)
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="COMPARE",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=ans,
            answer_type="comparison",
            structured_data={"compared_documents": source_names, "cited_sources": all_cited},
            sources=source_names,
            confidence=0.90,
        )

    def calculate(self, docs: List[Dict[str, Any]], query: str) -> CapabilityResult:
        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        tables = _extract_doc_tables(docs)

        # 1. Deterministic table-based calculation when structured tables exist
        if tables:
            calc_summary = self._compute_from_tables(tables, query, filename)
            if calc_summary is not None:
                return calc_summary

        # 2. Extract numeric line items from text and compute exact Python totals
        records = collect_page_records(docs)
        if not records:
            return self._empty_text_result(filename)
        relevant_context, cited = retrieve_evidence_for_query(records, query, max_pages=6, max_chars=3200)
        if not relevant_context.strip():
            relevant_context = format_pages_for_prompt(records, max_chars=3200)

        extract_prompt = (
            "Extract the numeric items relevant to the user's calculation request as a JSON array of objects "
            "[{\"item\":\"...\",\"quantity\":number_or_null,\"amount\":number_or_null,\"unit\":\"...\",\"page\":1}]. "
            "Return ONLY valid JSON array, no markdown.\n\n"
            f"Document: {filename}\n"
            f"Request: {query}\n\n"
            f"Content:\n{relevant_context}"
        )
        raw = answer_model_service.generate_general_response(extract_prompt, max_tokens=320)
        items = self._parse_json_array(raw)
        if items:
            qtys = [float(x["quantity"]) for x in items if _safe_num(x.get("quantity")) is not None]
            amts = [float(x["amount"]) for x in items if _safe_num(x.get("amount")) is not None]
            lines = [f"### Calculation Breakdown (`{filename}`)", ""]
            for it in items:
                q_str = f"Qty: {it.get('quantity')} {it.get('unit') or ''}".strip() if it.get("quantity") is not None else ""
                a_str = f"Amount: {it.get('amount')}" if it.get("amount") is not None else ""
                meta = " | ".join(p for p in (q_str, a_str, f"Page {it.get('page', 1)}") if p)
                lines.append(f"- **{it.get('item', 'Item')}** ({meta})")
            lines.append("")
            if qtys:
                total_q = sum(qtys)
                lines.append(f"**Total Quantity:** {int(total_q) if total_q.is_integer() else round(total_q, 4)} (across {len(qtys)} items)")
            if amts:
                total_a = sum(amts)
                lines.append(f"**Total Amount:** {round(total_a, 2):,.2f} (across {len(amts)} items)")
            return CapabilityResult(
                success=True,
                capability=self.CAPABILITY_NAME,
                operation="CALCULATE",
                task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
                answer="\n".join(lines),
                answer_type="calculation",
                structured_data={"items": items, "cited_sources": cited},
                sources=[filename],
                confidence=0.91,
            )

        # 3. Direct grounded explanation fallback
        prompt = (
            "Perform the requested calculation strictly using the numbers present in the document below. "
            "Show each extracted number with its page citation and the final result.\n\n"
            f"Document: {filename}\n"
            f"Request: {query}\n\n"
            f"Content:\n{relevant_context}"
        )
        ans = answer_model_service.generate_general_response(prompt, max_tokens=320)
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="CALCULATE",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=ans,
            answer_type="calculation",
            structured_data={"cited_sources": cited},
            sources=[filename],
            confidence=0.88,
        )

    def _compute_from_tables(
        self, tables: List[Dict[str, Any]], query: str, filename: str
    ) -> Optional[CapabilityResult]:
        q_lower = query.lower()
        prefer_qty = any(w in q_lower for w in ("quantit", "qty", "units", "nos", "count", "pieces"))
        prefer_amt = any(w in q_lower for w in ("amount", "price", "cost", "total value", "subtotal", "sum"))

        totals_lines: List[str] = [f"### Calculated Totals from Tables (`{filename}`)", ""]
        found_any = False
        for t_idx, tbl in enumerate(tables, 1):
            rows = tbl.get("rows") or []
            if len(rows) < 2:
                continue
            headers = [str(c or "").strip() for c in rows[0]]
            for c_idx, h in enumerate(headers):
                hl = h.lower()
                is_qty_col = any(k in hl for k in ("qty", "quantity", "nos", "count"))
                is_amt_col = any(k in hl for k in ("amount", "total", "price", "rate", "value", "cost"))
                if prefer_qty and not is_qty_col:
                    continue
                if prefer_amt and not is_amt_col:
                    continue
                if not (is_qty_col or is_amt_col):
                    continue
                vals = []
                for r in rows[1:]:
                    if c_idx < len(r):
                        # Skip existing "Total" summary rows
                        row_label = " ".join(str(x or "").lower() for x in r[:2])
                        if "total" in row_label or "grand total" in row_label:
                            continue
                        n = _safe_num(r[c_idx])
                        if n is not None:
                            vals.append(n)
                if vals:
                    found_any = True
                    s = sum(vals)
                    s_fmt = str(int(s)) if s.is_integer() else f"{s:,.2f}"
                    totals_lines.append(
                        f"- **Table {t_idx} (Page {tbl.get('page')}) — {h}:** **{s_fmt}** (sum of {len(vals)} rows)"
                    )
        if not found_any:
            return None
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="CALCULATE",
            task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
            answer="\n".join(totals_lines),
            answer_type="calculation",
            structured_data={"tables": tables},
            sources=[filename],
            confidence=0.95,
        )

    def export_excel(
        self,
        docs: List[Dict[str, Any]],
        query: str,
        comparison_data: Optional[Dict[str, Any]] = None,
    ) -> CapabilityResult:
        import openpyxl

        primary = docs[0]
        filename = str(primary.get("filename") or "document")
        source_names = [str(d.get("filename") or "document") for d in docs]

        # Comparison Excel export path (reusing existing Excel workbook export)
        if comparison_data or len(docs) > 1 or re.search(r"\b(compar|difference|side[- ]by[- ]side)\b", query.lower()):
            if not comparison_data and len(docs) > 1:
                cmp_res = self.compare(docs, query)
                comparison_data = (cmp_res.structured_data or {}).get("comparison_data")

            if isinstance(comparison_data, dict) and comparison_data.get("headers") and comparison_data.get("rows"):
                rows_to_write = [comparison_data["headers"]] + comparison_data["rows"]
                sheet_title = "Side_by_Side_Comparison"
                out_dir = os.path.join(os.path.dirname(getattr(settings, "UPLOAD_DIR", os.path.join(os.getcwd(), "data", "uploads"))), "generated")
                os.makedirs(out_dir, exist_ok=True)
                file_id = f"doc_cmp_{uuid.uuid4().hex[:10]}"
                out_filename = f"comparison_{len(source_names)}_documents.xlsx"
                out_path = os.path.join(out_dir, f"{file_id}_{out_filename}")

                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = sheet_title
                for r in rows_to_write:
                    ws.append(r if isinstance(r, list) else [str(r)])

                ws2 = wb.create_sheet(title="Differences_and_Missing")
                ws2.append(["Category", "Detail"])
                for d in comparison_data.get("differences") or []:
                    ws2.append(["Difference", str(d)])
                for s in comparison_data.get("similarities") or []:
                    ws2.append(["Similarity", str(s)])
                for m in comparison_data.get("missing_info") or []:
                    ws2.append(["Missing / Uncertain", str(m)])
                wb.save(out_path)

                file_meta = {
                    "file_id": file_id,
                    "filename": out_filename,
                    "file_path": out_path,
                    "download_url": f"/api/company/files/{file_id}/download",
                    "role_required": "EMPLOYEE",
                    "row_count": len(comparison_data["rows"]),
                }
                try:
                    from backend.app.services.company_ai_service import company_ai_service
                    company_ai_service._generated_files_db[file_id] = file_meta
                except Exception:
                    pass
                return CapabilityResult(
                    success=True,
                    capability=self.CAPABILITY_NAME,
                    operation="EXCEL_EXPORT",
                    task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
                    answer=(
                        f"Created comparison Excel workbook `{out_filename}` covering "
                        f"{', '.join(f'`{n}`' for n in source_names)} with {len(comparison_data['rows'])} comparison row(s)."
                    ),
                    answer_type="excel_analysis",
                    files=[file_meta],
                    structured_data={"exported_file": file_meta, "comparison_data": comparison_data},
                    sources=source_names,
                    confidence=0.95,
                )

        tables = _extract_doc_tables(docs)

        rows_to_write: List[List[Any]] = []
        sheet_title = "Extracted_Data"

        if tables:
            first_tbl = tables[0]["rows"]
            rows_to_write = [[str(c if c is not None else "").strip() for c in r] for r in first_tbl]
        else:
            records = collect_page_records(docs)
            if not records:
                return self._empty_text_result(filename)
            context_text = format_pages_for_prompt(records, max_chars=3200)
            prompt = (
                "Extract structured data from the document below for Excel export based on the user's request. "
                "Return ONLY a JSON object with keys \"headers\" (list of column names) and \"rows\" (list of lists of values). "
                "Do not invent information.\n\n"
                f"Document: {filename}\n"
                f"User Request: {query}\n\n"
                f"Content:\n{context_text}"
            )
            raw = answer_model_service.generate_general_response(prompt, max_tokens=450)
            parsed = self._parse_json_object(raw)
            if parsed and isinstance(parsed.get("headers"), list) and isinstance(parsed.get("rows"), list):
                rows_to_write = [parsed["headers"]] + parsed["rows"]
            else:
                # Clean deterministic key-value fallback from document lines
                rows_to_write = [["Page", "Extracted Detail"]]
                for r in records[:10]:
                    pnum = getattr(r, "page_number", 1)
                    for line in str(getattr(r, "text", "") or "").splitlines():
                        ln = line.strip()
                        if ln:
                            rows_to_write.append([pnum, ln])

        upload_dir = getattr(settings, "UPLOAD_DIR", os.path.join(os.getcwd(), "data", "uploads"))
        out_dir = os.path.join(os.path.dirname(upload_dir), "generated")
        os.makedirs(out_dir, exist_ok=True)
        file_id = f"doc_export_{uuid.uuid4().hex[:10]}"
        stem = re.sub(r"[^a-zA-Z0-9_\-]+", "_", filename.rsplit(".", 1)[0])[:40] or "document"
        out_filename = f"{stem}_extracted.xlsx"
        out_path = os.path.join(out_dir, f"{file_id}_{out_filename}")

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title
        for r in rows_to_write:
            ws.append(r if isinstance(r, list) else [str(r)])
        wb.save(out_path)

        file_meta = {
            "file_id": file_id,
            "filename": out_filename,
            "file_path": out_path,
            "download_url": f"/api/company/files/{file_id}/download",
            "role_required": "EMPLOYEE",
            "row_count": max(0, len(rows_to_write) - 1),
        }
        try:
            from backend.app.services.company_ai_service import company_ai_service
            company_ai_service._generated_files_db[file_id] = file_meta
        except Exception:
            pass
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="EXCEL_EXPORT",
            task_type=TaskTypeEnum.DOCUMENT_EXTRACTION.value,
            answer=(
                f"Created Excel file `{out_filename}` from `{filename}` "
                f"with {max(0, len(rows_to_write) - 1)} data row(s)."
            ),
            answer_type="excel_analysis",
            files=[file_meta],
            structured_data={"exported_file": file_meta, "preview_rows": rows_to_write[:10]},
            sources=[filename],
            confidence=0.94,
        )

    def unsupported(self, query: str, reason: Optional[str] = None) -> CapabilityResult:
        msg = reason or "This operation is not currently supported."
        return CapabilityResult(
            success=False,
            capability=self.CAPABILITY_NAME,
            operation="UNSUPPORTED",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=(
                f"I cannot complete that request: {msg} "
                "I can summarize documents, extract information or tables, answer document questions, "
                "compare uploaded documents, calculate totals from extracted data, and export extracted details to Excel."
            ),
            answer_type="error",
            confidence=0.95,
        )

    def clarify(self, question: str) -> CapabilityResult:
        return CapabilityResult(
            success=True,
            capability=self.CAPABILITY_NAME,
            operation="CLARIFY",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=question,
            answer_type="text",
            confidence=0.95,
        )

    def _empty_text_result(self, filename: str) -> CapabilityResult:
        return CapabilityResult(
            success=False,
            capability=self.CAPABILITY_NAME,
            operation="EMPTY_TEXT",
            task_type=TaskTypeEnum.DOCUMENT_QA.value,
            answer=f"Could not extract readable text from `{filename}`.",
            answer_type="error",
            confidence=0.9,
        )

    @staticmethod
    def _parse_json_array(raw: str) -> Optional[List[Dict[str, Any]]]:
        if not raw:
            return None
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
            return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else None
        except Exception:
            return None

    @staticmethod
    def _parse_json_object(raw: str) -> Optional[Dict[str, Any]]:
        if not raw:
            return None
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else None
        except Exception:
            return None


general_document_capabilities = GeneralDocumentCapabilities()

