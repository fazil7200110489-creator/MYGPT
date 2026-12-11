"""Excel and Tabular Data Analysis Capability (Zero-Hardcoding Path B)."""

import os
import re
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from backend.app.schemas.company_ai import StructuredRequest
from backend.app.schemas.capability import CapabilityEnum, CapabilityResult, TaskTypeEnum
from backend.app.services.capabilities.base_capability import BaseCapability
from backend.app.services.document_manager import document_manager
from backend.app.services.excel.data_profiler import dynamic_excel_profiler
from backend.app.services.excel.dynamic_reconciler import dynamic_excel_service
from backend.app.services.excel.excel_aggregator import excel_aggregator
from backend.app.services.excel.excel_request_planner import excel_request_planner
from backend.app.services.excel.excel_service import excel_service
from backend.app.services.excel.semantic_excel_resolver import semantic_excel_resolver

_EXCEL_EXTS = (".xlsx", ".xls", ".csv", ".xlsm")


class ExcelCapability(BaseCapability):
    """Spreadsheet, CSV, and Tabular Data Intelligence Specialist."""

    def __init__(self):
        super().__init__(CapabilityEnum.EXCEL_DATA.value)

    def can_handle(self, request: StructuredRequest, context: Optional[Any] = None) -> bool:
        cap = (request.capability or "").upper()
        if cap in ("EXCEL_DATA", "EXCEL"):
            return True
        if request.operation in (
            "EXCEL_COMPARISON", "EXCEL_CALCULATION", "EXCEL_FILTER",
            "EXCEL_OVERVIEW", "EXCEL_RECONCILIATION", "COMPARISON", "AGGREGATION"
        ):
            return True
        if request.task_type in (
            TaskTypeEnum.EXCEL_COMPARISON.value,
            TaskTypeEnum.EXCEL_CALCULATION.value,
            TaskTypeEnum.EXCEL_FILTER.value,
            TaskTypeEnum.EXCEL_OVERVIEW.value,
        ):
            return True

        active_doc = request.active_document or (context.active_document if context else None)
        if isinstance(active_doc, dict):
            ext = (active_doc.get("extension") or active_doc.get("file_type") or "").lower()
            if ext in _EXCEL_EXTS:
                return True
        elif isinstance(active_doc, str) and any(active_doc.lower().endswith(ext) for ext in _EXCEL_EXTS):
            return True
        return False

    def _is_excel_meta(self, meta: Dict[str, Any]) -> bool:
        fname = str(meta.get("filename") or meta.get("name") or "").lower()
        ext = str(meta.get("extension") or meta.get("file_type") or "").lower()
        return ext in _EXCEL_EXTS or any(fname.endswith(e) for e in _EXCEL_EXTS)

    def _resolve_excel_docs(self, request: StructuredRequest, context: Optional[Any]) -> List[Dict[str, Any]]:
        """Resolves all relevant Excel documents from request and conversation context."""
        docs: List[Dict[str, Any]] = []
        seen: set = set()

        def _add(m: Optional[Dict[str, Any]]) -> None:
            if not isinstance(m, dict):
                return
            did = str(m.get("document_id") or m.get("id") or "")
            fpath = str(m.get("file_path") or m.get("path") or "")
            if not fpath and did:
                fresh = document_manager.get_document(did)
                if fresh:
                    m = fresh
                    fpath = str(m.get("file_path") or m.get("path") or "")
            if fpath and os.path.exists(fpath) and self._is_excel_meta(m):
                key = did or fpath
                if key not in seen:
                    seen.add(key)
                    docs.append(m)

        # 1. Explicit document IDs on request
        req_ids = list(getattr(request, "source_documents", None) or []) + list(
            (getattr(request, "parameters", None) or {}).get("document_ids") or []
        )
        for did in req_ids:
            if did:
                _add(document_manager.get_document(str(did)))

        # 2. Conversation context Excel documents in upload order
        if context is not None:
            for d in getattr(context, "conversation_documents", None) or []:
                _add(d)
            for d in getattr(context, "documents", None) or []:
                _add(d)
            for uid in getattr(context, "uploaded_document_ids", None) or []:
                _add(document_manager.get_document(str(uid)))
            _add(getattr(context, "active_document", None))

        # 3. Active document fallback
        req_active = getattr(request, "active_document", None)
        if isinstance(req_active, dict):
            _add(req_active)
        elif isinstance(req_active, str) and req_active.strip():
            _add(document_manager.get_document(req_active.strip()))

        return docs

    def _select_target_docs(
        self, excel_docs: List[Dict[str, Any]], target_datasets: List[str]
    ) -> List[Dict[str, Any]]:
        """Selects target workbooks matching validated planner filenames, defaulting to latest."""
        if target_datasets:
            wanted = {t.lower() for t in target_datasets}
            matched = [d for d in excel_docs if str(d.get("filename") or "").lower() in wanted]
            if matched:
                return matched
        return excel_docs

    def _attach_plan(self, res: CapabilityResult, plan: Any) -> CapabilityResult:
        """Attaches the validated execution plan metadata to structured_data."""
        if res.structured_data is None:
            res.structured_data = {}
        if isinstance(res.structured_data, dict):
            res.structured_data["execution_plan"] = plan.to_dict()
        return res

    def _calculate_previous_recon_totals(
        self, recon: Dict[str, Any], target_col: Optional[str] = None
    ) -> Optional[CapabilityResult]:
        """Deterministically sums numeric values across missing records from the previous reconciliation."""
        from decimal import Decimal
        from backend.app.services.excel.data_profiler import parse_decimal_value

        records = (recon.get("missing_in_b_records") or []) + (recon.get("missing_in_a_records") or [])
        if not records:
            return None

        col_sums: Dict[str, Tuple[Decimal, int]] = {}
        for rec in records:
            row_data = rec.get("data") or {}
            for k, v in row_data.items():
                if target_col and k.lower() != target_col.lower():
                    continue
                dval = parse_decimal_value(v)
                if dval is not None:
                    prev_sum, prev_cnt = col_sums.get(k, (Decimal("0"), 0))
                    col_sums[k] = (prev_sum + dval, prev_cnt + 1)

        if not col_sums:
            return None

        # Pick the column with highest matched record count (or target_col)
        best_col, (total_dec, count) = max(col_sums.items(), key=lambda kv: kv[1][1])
        total_fmt = f"{total_dec:,.2f}"
        ans = (
            f"### Missing Records Total (`{recon['file_a']}` ↔ `{recon['file_b']}`)\n"
            f"- **Missing Records Evaluated:** **{len(records):,}**\n"
            f"- **Column:** `{best_col}` ({count} numeric value(s))\n"
            f"- **Total Amount:** **{total_fmt}**"
        )
        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_CALCULATION",
            task_type=TaskTypeEnum.EXCEL_CALCULATION.value,
            answer=ans,
            answer_type="calculation",
            structured_data={
                "calculation_data": {
                    "operation": "PREVIOUS_RECON_TOTAL",
                    "column": best_col,
                    "record_count": count,
                    "total": str(total_dec),
                    "total_formatted": total_fmt,
                }
            },
            sources=[recon["file_a"], recon["file_b"]],
            confidence=0.95,
        )

    def execute(self, request: StructuredRequest, context: Optional[Any] = None) -> CapabilityResult:
        query = (request.user_request or request.normalized_message or "").strip()
        logger.info(f"[EXCEL_CAPABILITY] Executing analytical query: {query!r}")

        excel_docs = self._resolve_excel_docs(request, context)
        if not excel_docs:
            return CapabilityResult(
                success=False,
                capability=self.capability_name,
                operation="NO_FILE",
                task_type=TaskTypeEnum.EXCEL_OVERVIEW.value,
                answer="No spreadsheet or CSV file is currently active. Please attach or upload an Excel file to analyze.",
                answer_type="error",
                confidence=1.0,
            )

        last_recon = getattr(context, "last_reconciliation_data", None) if context else None
        last_mcalc = getattr(context, "last_multi_calc_data", None) if context else None

        # AI-Powered Request Planning + Deterministic Validation (Gemma 4 E2B, Path B)
        plan = excel_request_planner.plan_and_validate(
            query=query,
            excel_docs=excel_docs,
            context=context,
        )

        # 0. Clarification required
        if plan.needs_clarification or plan.intent == "clarify":
            return self._attach_plan(
                CapabilityResult(
                    success=True,
                    capability=self.capability_name,
                    operation="CLARIFY",
                    task_type=TaskTypeEnum.EXCEL_OVERVIEW.value,
                    answer=plan.clarification_question or "Could you clarify which column or dataset you want to analyze?",
                    answer_type="text",
                    sources=[str(d.get("filename") or "workbook") for d in excel_docs],
                    confidence=0.90,
                ),
                plan,
            )

        # 1. Export follow-up on previous dynamic reconciliation / multi-calc
        if plan.intent == "export_results" and (last_recon or last_mcalc):
            payload = last_recon if (last_recon and plan.scope != "both_datasets") else (last_mcalc or last_recon)
            title = "Reconciliation_Report" if payload.get("operation") == "EXCEL_RECONCILIATION" else "Multi_Workbook_Totals"
            fmeta = dynamic_excel_service.export_dynamic_workbook(payload, export_title=title)
            return self._attach_plan(
                CapabilityResult(
                    success=True,
                    capability=self.capability_name,
                    operation="EXCEL_EXPORT",
                    task_type=TaskTypeEnum.EXCEL_OVERVIEW.value,
                    answer=f"Exported `{fmeta['filename']}` from the processed spreadsheet data.",
                    answer_type="excel_analysis",
                    files=[fmeta],
                    structured_data={"exported_file": fmeta},
                    sources=[str(d.get("filename") or "workbook") for d in excel_docs],
                    confidence=0.96,
                ),
                plan,
            )

        # 2. Multi-Excel follow-up slicing on previous reconciliation
        if plan.intent == "filter_previous_reconciliation" and last_recon:
            return self._attach_plan(
                self._format_reconciliation_followup(last_recon, query, filter_aspect=plan.filter_aspect),
                plan,
            )

        # 3. Reconcile two Excel datasets
        target_docs = self._select_target_docs(excel_docs, plan.target_datasets)
        if plan.intent == "reconcile_datasets" and len(target_docs) >= 2:
            doc_a, doc_b = target_docs[-2], target_docs[-1]
            recon = dynamic_excel_service.reconcile(
                file_path_a=str(doc_a.get("file_path") or doc_a.get("path")),
                filename_a=str(doc_a.get("filename")),
                file_path_b=str(doc_b.get("file_path") or doc_b.get("path")),
                filename_b=str(doc_b.get("filename")),
            )
            if not recon.get("success"):
                if recon.get("needs_clarification"):
                    return self._attach_plan(
                        CapabilityResult(
                            success=True,
                            capability=self.capability_name,
                            operation="CLARIFY",
                            task_type=TaskTypeEnum.EXCEL_COMPARISON.value,
                            answer=recon["clarification_question"],
                            answer_type="text",
                            sources=[str(doc_a.get("filename")), str(doc_b.get("filename"))],
                            confidence=0.90,
                        ),
                        plan,
                    )
                return self._attach_plan(
                    CapabilityResult(
                        success=False,
                        capability=self.capability_name,
                        operation="EXCEL_RECONCILIATION",
                        task_type=TaskTypeEnum.EXCEL_COMPARISON.value,
                        answer=recon.get("error", "Reconciliation failed."),
                        answer_type="error",
                        confidence=0.90,
                    ),
                    plan,
                )

            if context is not None:
                try:
                    context.last_reconciliation_data = recon
                except Exception:
                    pass
            return self._attach_plan(self._build_reconciliation_result(recon), plan)

        # 4. Calculations & Totals (previous_result, both_datasets, or single_dataset)
        if plan.intent == "calculate_totals":
            if plan.scope == "previous_result" and last_recon:
                prev_tot = self._calculate_previous_recon_totals(last_recon, target_col=plan.target_column)
                if prev_tot is not None:
                    return self._attach_plan(prev_tot, plan)

            if len(target_docs) >= 2 and plan.scope == "both_datasets":
                mcalc = dynamic_excel_service.calculate_multi(
                    target_docs[-2:], query, agg_op=plan.agg_op or "sum", col_hint=plan.target_column
                )
                if not mcalc.get("success"):
                    return self._attach_plan(
                        CapabilityResult(
                            success=not bool(mcalc.get("needs_clarification")),
                            capability=self.capability_name,
                            operation="CLARIFY" if mcalc.get("needs_clarification") else "EXCEL_CALCULATION",
                            task_type=TaskTypeEnum.EXCEL_CALCULATION.value,
                            answer=mcalc.get("clarification_question") or mcalc.get("error") or "Calculation failed.",
                            answer_type="text" if mcalc.get("needs_clarification") else "error",
                            confidence=0.90,
                        ),
                        plan,
                    )
                if context is not None:
                    try:
                        context.last_multi_calc_data = mcalc
                    except Exception:
                        pass
                return self._attach_plan(self._build_multi_calc_result(mcalc), plan)

        primary_doc = target_docs[-1]
        file_path = str(primary_doc.get("file_path") or primary_doc.get("path"))
        active_name = str(primary_doc.get("filename") or os.path.basename(file_path))

        # 5. Preserve legacy flight-test-case analysis ONLY for genuine flight test case workbooks
        if plan.intent == "legacy_flight_comparison":
            op = self._resolve_operation(query, request)
            entities = dict(request.entities or {})
            entities.update({"raw_query": query, "message": query, "operation": op})
            insp = excel_aggregator.inspect_workbook(file_path)
            resolved_schema = semantic_excel_resolver.resolve_schema_for_structured_request(
                request, insp.get("headers", []), available_sheets=insp.get("sheet_names", [])
            )
            entities.update(resolved_schema)
            excel_res = excel_service.process_excel_operation(
                intent=self._map_operation_to_intent(op), file_path=file_path, entities=entities
            )
            return self._attach_plan(
                CapabilityResult(
                    success=excel_res.success,
                    capability=self.capability_name,
                    operation=op,
                    task_type=TaskTypeEnum.EXCEL_COMPARISON.value,
                    answer=excel_res.summary or "\n".join(str(f) for f in excel_res.findings),
                    answer_type="comparison",
                    structured_data=excel_res.internal_metadata.get("structured_data") or excel_res.tool_results,
                    sources=[active_name],
                    files=excel_res.files,
                    confidence=excel_res.confidence,
                ),
                plan,
            )

        # 6. Single-workbook calculation or duplicate detection
        if plan.intent in ("calculate_totals", "find_duplicates"):
            agg_op = "duplicates" if plan.intent == "find_duplicates" else (plan.agg_op or "sum")
            calc = dynamic_excel_service.calculate_single(
                file_path, active_name, query, agg_op=agg_op, col_hint=plan.target_column
            )
            if not calc.get("success"):
                return self._attach_plan(
                    CapabilityResult(
                        success=not bool(calc.get("needs_clarification")),
                        capability=self.capability_name,
                        operation="CLARIFY" if calc.get("needs_clarification") else "EXCEL_CALCULATION",
                        task_type=TaskTypeEnum.EXCEL_CALCULATION.value,
                        answer=calc.get("clarification_question") or calc.get("error") or "Calculation failed.",
                        answer_type="text" if calc.get("needs_clarification") else "error",
                        sources=[active_name],
                        confidence=0.90,
                    ),
                    plan,
                )
            return self._attach_plan(self._build_single_calc_result(calc), plan)

        # 7. Dataset summary / profile fallback
        summary_docs = target_docs[-2:] if (len(target_docs) >= 2 and plan.scope == "both_datasets") else [primary_doc]
        return self._attach_plan(self._build_multi_profile_summary(summary_docs), plan)

    def _build_single_calc_result(self, calc: Dict[str, Any]) -> CapabilityResult:
        if calc.get("agg_op") == "count":
            filt = f" (filter: `{calc['applied_filter']}`)" if calc.get("applied_filter") else ""
            ans = (
                f"### Record Count (`{calc['filename']}`)\n"
                f"- **Worksheet:** `{calc['worksheet']}`\n"
                f"- **Matching Records:** **{calc['record_count']:,}** (out of {calc['total_rows_in_sheet']:,} total rows){filt}"
            )
        elif calc.get("agg_op") == "duplicates":
            ans = (
                f"### Duplicate Check (`{calc['filename']}`)\n"
                f"- **Worksheet:** `{calc['worksheet']}`\n"
                f"- **Duplicate Keys Found:** **{calc.get('duplicate_key_count', calc.get('duplicate_row_count', 0))}**"
            )
        elif calc.get("agg_op") == "top_n" and calc.get("top_records"):
            lines = [f"### Highest Records (`{calc['filename']}` — `{calc['worksheet']}`, Column `{calc['column']}`)", ""]
            for idx, r in enumerate(calc["top_records"], 1):
                preview = ", ".join(f"{k}: {v}" for k, v in list(r.items())[:5] if k != "_row_num")
                lines.append(f"{idx}. Row {r.get('_row_num')}: {preview}")
            ans = "\n".join(lines)
        else:
            ans = (
                f"### Calculation Summary (`{calc['filename']}`)\n"
                f"- **Worksheet:** `{calc['worksheet']}`\n"
                f"- **Selected Column:** `{calc['column']}`\n"
                f"- **Included Records:** **{calc['record_count']:,}** (blank/invalid excluded: {calc['invalid_or_blank_count']})\n"
                f"- **Total:** **{calc['total_formatted']}**\n"
                f"- **Average:** {calc['average_formatted']} | **Median:** {calc['median_formatted']} | **Min:** {calc['min_formatted']} | **Max:** {calc['max_formatted']}"
            )
        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_CALCULATION",
            task_type=TaskTypeEnum.EXCEL_CALCULATION.value,
            answer=ans,
            answer_type="calculation",
            structured_data={"calculation_data": {k: (str(v) if k == "total" else v) for k, v in calc.items()}},
            sources=[calc["filename"]],
            confidence=0.96,
        )

    def _build_multi_calc_result(self, mcalc: Dict[str, Any]) -> CapabilityResult:
        lines = ["### Multi-Workbook Calculation Summary", ""]
        for pf in mcalc["per_file"]:
            lines.append(
                f"- **`{pf['filename']}`** (Sheet: `{pf['worksheet']}`, Column: `{pf['column']}`, "
                f"Records: {pf['record_count']:,}, Excluded blank/invalid: {pf['invalid_or_blank_count']}): "
                f"**{pf['total_formatted']}**"
            )
        if mcalc.get("compatible_for_combined") and mcalc.get("combined_total_formatted") is not None:
            lines.append("")
            lines.append(f"**Combined Total:** **{mcalc['combined_total_formatted']}**")
        else:
            lines.append("")
            lines.append("*Note: Selected columns have incompatible types, so a combined total was not computed.*")
        serializable = {
            "operation": "MULTI_CALCULATION",
            "compatible_for_combined": mcalc.get("compatible_for_combined"),
            "combined_total_formatted": mcalc.get("combined_total_formatted"),
            "per_file": [
                {k: (str(v) if k == "total" else v) for k, v in pf.items()}
                for pf in mcalc["per_file"]
            ],
        }
        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_CALCULATION",
            task_type=TaskTypeEnum.EXCEL_CALCULATION.value,
            answer="\n".join(lines),
            answer_type="calculation",
            structured_data={"multi_calc_data": serializable},
            sources=[pf["filename"] for pf in mcalc["per_file"]],
            confidence=0.96,
        )

    def _build_reconciliation_result(self, recon: Dict[str, Any]) -> CapabilityResult:
        lines = [
            "### Dynamic Dataset Reconciliation",
            f"- **Datasets:** `{recon['file_a']}` (`{recon['sheet_a']}`, {recon['total_records_a']:,} rows) ↔ `{recon['file_b']}` (`{recon['sheet_b']}`, {recon['total_records_b']:,} rows)",
            f"- **Matched Key Columns:** `{recon['key_a']}` ↔ `{recon['key_b']}` (Confidence: {recon['key_confidence']})",
            f"- **Matched Identifiers:** **{recon['matched_count']:,}** (Exact matches: {recon['exact_match_count']:,})",
            f"- **Value Mismatches:** **{recon['value_mismatch_count']:,}** (Amount: {recon['amount_mismatch_count']}, Status: {recon['status_mismatch_count']}, Date: {recon['date_mismatch_count']})",
            f"- **Only in `{recon['file_a']}` (Missing in `{recon['file_b']}`):** **{recon['missing_in_b_count']:,}**",
            f"- **Only in `{recon['file_b']}` (Missing in `{recon['file_a']}`):** **{recon['missing_in_a_count']:,}**",
        ]
        if recon.get("mismatches"):
            lines += ["", "#### Sample Mismatches"]
            for m in recon["mismatches"][:10]:
                lines.append(f"- **{m['identifier']}** ({m['mismatch_type']}): {m['explanation']}")
        if recon.get("missing_in_b_records") or recon.get("missing_in_a_records"):
            lines += ["", "#### Missing Records Preview"]
            for r in (recon.get("missing_in_b_records") or [])[:5]:
                lines.append(f"- `{r['identifier']}` present in `{r['source_file']}` (Row {r['row']}), missing in `{recon['file_b']}`")
            for r in (recon.get("missing_in_a_records") or [])[:5]:
                lines.append(f"- `{r['identifier']}` present in `{r['source_file']}` (Row {r['row']}), missing in `{recon['file_a']}`")

        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_RECONCILIATION",
            task_type=TaskTypeEnum.EXCEL_COMPARISON.value,
            answer="\n".join(lines),
            answer_type="reconciliation",
            structured_data={"reconciliation_data": recon},
            sources=[recon["file_a"], recon["file_b"]],
            confidence=0.96,
        )

    def _format_reconciliation_followup(
        self, recon: Dict[str, Any], query: str, filter_aspect: str = "all"
    ) -> CapabilityResult:
        if filter_aspect == "missing" or (filter_aspect == "all" and "missing" in query.lower()):
            ma = recon.get("missing_in_b_records") or []
            mb = recon.get("missing_in_a_records") or []
            lines = [
                f"### Missing Records (`{recon['file_a']}` ↔ `{recon['file_b']}`)",
                f"- **Only in `{recon['file_a']}`:** {len(ma)} record(s)",
                *[f"  - `{r['identifier']}` (Sheet `{r['worksheet']}`, Row {r['row']})" for r in ma[:25]],
                f"- **Only in `{recon['file_b']}`:** {len(mb)} record(s)",
                *[f"  - `{r['identifier']}` (Sheet `{r['worksheet']}`, Row {r['row']})" for r in mb[:25]],
            ]
        elif filter_aspect == "matched":
            lines = [
                f"### Matched Records (`{recon['file_a']}` ↔ `{recon['file_b']}`)",
                f"- **Matched Identifiers:** **{recon.get('matched_count', 0):,}**",
                f"- **Exact Matches (no differences):** **{recon.get('exact_match_count', 0):,}**",
                f"- **Matched with Mismatches:** **{recon.get('value_mismatch_count', 0):,}**",
            ]
        elif filter_aspect == "amount_differences":
            mis = [m for m in (recon.get("mismatches") or []) if m.get("mismatch_type") == "amount_mismatch"]
            lines = [
                f"### Amount Differences ({len(mis)} total)",
                *[f"- **{m['identifier']}**: {m['explanation']}" for m in mis[:25]],
            ]
        elif filter_aspect == "dates_and_statuses":
            mis = [
                m for m in (recon.get("mismatches") or [])
                if m.get("mismatch_type") in ("date_mismatch", "status_mismatch")
            ]
            lines = [
                f"### Date & Status Differences ({len(mis)} total)",
                *[f"- **{m['identifier']}** ({m.get('mismatch_type')}): {m['explanation']}" for m in mis[:25]],
            ]
        else:
            mis = recon.get("mismatches") or []
            lines = [
                f"### Mismatched Records ({len(mis)} total)",
                *[f"- **{m['identifier']}**: {m['explanation']}" for m in mis[:25]],
            ]
        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_RECONCILIATION",
            task_type=TaskTypeEnum.EXCEL_COMPARISON.value,
            answer="\n".join(lines),
            answer_type="reconciliation",
            structured_data={"reconciliation_data": recon},
            sources=[recon["file_a"], recon["file_b"]],
            confidence=0.95,
        )

    def _build_multi_profile_summary(self, docs: List[Dict[str, Any]]) -> CapabilityResult:
        lines = ["### Spreadsheet Structure & Data Profile", ""]
        profiles = []
        for d in docs:
            fpath = str(d.get("file_path") or d.get("path") or "")
            fname = str(d.get("filename") or os.path.basename(fpath))
            prof = dynamic_excel_profiler.profile_workbook(fpath, filename=fname)
            profiles.append(prof)
            lines.append(f"#### `{fname}` ({prof['worksheet_count']} worksheet(s))")
            for sname, sp in (prof.get("sheets") or {}).items():
                lines.append(
                    f"- **Worksheet `{sname}`:** {sp['total_rows']:,} rows × {sp['total_columns']} columns | "
                    f"Columns: {', '.join(f'`{c}`' for c in sp['columns'][:10])}"
                )
                if sp.get("candidate_identifiers"):
                    lines.append(f"  - Candidate IDs: {', '.join(f'`{c}`' for c in sp['candidate_identifiers'])}")
                if sp.get("candidate_monetary_fields"):
                    lines.append(f"  - Candidate Monetary Fields: {', '.join(f'`{c}`' for c in sp['candidate_monetary_fields'])}")
        return CapabilityResult(
            success=True,
            capability=self.capability_name,
            operation="EXCEL_OVERVIEW",
            task_type=TaskTypeEnum.EXCEL_OVERVIEW.value,
            answer="\n".join(lines),
            answer_type="text",
            structured_data={"profiles": profiles},
            sources=[str(d.get("filename") or "workbook") for d in docs],
            confidence=0.96,
        )

    def _resolve_operation(self, query: str, request: Optional[StructuredRequest] = None) -> str:
        ql = query.lower()
        if any(w in ql for w in ["difference", "mismatch", "compare", "reconcile", "discrepancy"]):
            return "EXCEL_COMPARISON"
        if any(w in ql for w in ["total", "sum", "average", "count", "how many"]):
            return "EXCEL_CALCULATION"
        return "EXCEL_OVERVIEW"

    def _map_operation_to_intent(self, op: str) -> str:
        return {
            "EXCEL_COMPARISON": "excel_comparison",
            "EXCEL_CALCULATION": "excel_calculation",
            "EXCEL_FILTER": "excel_filter",
        }.get(op, "excel_overview")
