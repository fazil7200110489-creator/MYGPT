"""AI-Powered Dynamic Excel Request Planner & Deterministic Validator (Path B).

Uses the existing local Gemma 4 E2B model (via answer_model_service) to convert
natural-language Excel/CSV requests into a structured execution plan, validates
every plan deterministically against actual uploaded workbook schemas and
allowed capabilities, and safely falls back if model output is unavailable or
malformed.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple
from loguru import logger

from backend.app.services.excel.data_profiler import dynamic_excel_profiler
from backend.app.services.llm.answer_model_service import answer_model_service


ALLOWED_INTENTS: Set[str] = {
    "reconcile_datasets",
    "filter_previous_reconciliation",
    "calculate_totals",
    "find_duplicates",
    "summarize_datasets",
    "export_results",
    "legacy_flight_comparison",
    "clarify",
}

ALLOWED_OPERATIONS: Set[str] = {
    "discover_matching_identifier",
    "find_matched_records",
    "find_missing_records",
    "find_amount_differences",
    "compare_dates_and_statuses",
    "slice_missing_records",
    "slice_mismatched_records",
    "slice_matched_records",
    "identify_relevant_numeric_columns",
    "calculate_totals",
    "calculate_average",
    "count_records",
    "find_top_records",
    "detect_duplicates",
    "profile_workbooks",
    "export_to_excel",
    "legacy_flight_analysis",
    "request_clarification",
}

ALLOWED_SCOPES: Set[str] = {"single_dataset", "both_datasets", "previous_result"}

ALLOWED_OUTPUT_TYPES: Set[str] = {
    "reconciliation_report",
    "calculation_summary",
    "duplicate_report",
    "profile_summary",
    "excel_export",
    "clarification",
}

ALLOWED_AGG_OPS: Set[str] = {"sum", "avg", "median", "min", "max", "count", "top_n", "duplicates"}

ALLOWED_FILTER_ASPECTS: Set[str] = {
    "all",
    "missing",
    "matched",
    "amount_differences",
    "dates_and_statuses",
    "mismatches",
}


@dataclass
class ExcelExecutionPlan:
    """Validated structured execution plan for ExcelCapability."""

    intent: str
    operations: List[str] = field(default_factory=list)
    scope: str = "single_dataset"
    output_type: str = "profile_summary"
    target_datasets: List[str] = field(default_factory=list)
    target_column: Optional[str] = None
    agg_op: str = "sum"
    filter_aspect: str = "all"
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    plan_source: str = "gemma_planner"
    validation_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "operations": list(self.operations),
            "scope": self.scope,
            "output_type": self.output_type,
            "target_datasets": list(self.target_datasets),
            "target_column": self.target_column,
            "agg_op": self.agg_op,
            "filter_aspect": self.filter_aspect,
            "needs_clarification": self.needs_clarification,
            "clarification_question": self.clarification_question,
            "plan_source": self.plan_source,
            "validation_notes": list(self.validation_notes),
        }


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Extracts the first valid JSON object from raw LLM text safely."""
    if not raw_text or not isinstance(raw_text, str):
        return None
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            parsed = json.loads(candidate)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


class ExcelRequestPlanner:
    """Gemma 4 E2B request planner + deterministic plan validator for Path B Excel."""

    def _collect_dataset_summaries(
        self, excel_docs: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Set[str]], bool]:
        """Profiles uploaded Excel documents concisely for planner prompt & validation."""
        summaries: List[Dict[str, Any]] = []
        columns_by_file: Dict[str, Set[str]] = {}
        has_flight_sheet = False

        for d in excel_docs[-4:]:
            fpath = str(d.get("file_path") or d.get("path") or "")
            fname = str(d.get("filename") or os.path.basename(fpath) or "workbook.xlsx")
            if not fpath or not os.path.exists(fpath):
                continue
            try:
                prof = dynamic_excel_profiler.profile_workbook(fpath, filename=fname)
                sheets_info = []
                file_cols: Set[str] = set()
                for sname, sp in (prof.get("sheets") or {}).items():
                    cols = list(sp.get("columns") or [])
                    file_cols.update(cols)
                    if any("flight" in c.lower() or "corpzee" in c.lower() for c in cols):
                        has_flight_sheet = True
                    sheets_info.append({
                        "sheet": sname,
                        "rows": sp.get("total_rows", 0),
                        "columns": cols[:15],
                        "id_candidates": (sp.get("candidate_identifiers") or [])[:4],
                        "monetary_candidates": (sp.get("candidate_monetary_fields") or [])[:4],
                        "date_candidates": (sp.get("candidate_date_fields") or [])[:3],
                        "status_candidates": (sp.get("candidate_status_fields") or [])[:3],
                    })
                columns_by_file[fname] = file_cols
                summaries.append({"filename": fname, "sheets": sheets_info})
            except Exception as e:
                logger.warning(f"[EXCEL_PLANNER] Failed to profile {fname}: {e}")
                summaries.append({"filename": fname, "sheets": []})
                columns_by_file[fname] = set()

        return summaries, columns_by_file, has_flight_sheet

    def _build_planner_prompt(
        self,
        query: str,
        dataset_summaries: List[Dict[str, Any]],
        context: Optional[Any],
    ) -> List[Dict[str, str]]:
        """Builds a concise, zero-hardcoding system+user prompt for Gemma 4 E2B."""
        last_recon = getattr(context, "last_reconciliation_data", None) if context else None
        last_mcalc = getattr(context, "last_multi_calc_data", None) if context else None
        last_intent = getattr(context, "last_intent", None) if context else None

        ctx_state = {
            "uploaded_dataset_count": len(dataset_summaries),
            "has_previous_reconciliation": bool(last_recon),
            "has_previous_calculation": bool(last_mcalc),
            "last_intent": last_intent,
        }

        system_msg = (
            "Return ONLY one JSON object planning how to handle the user's Excel request.\n"
            "intents: reconcile_datasets | filter_previous_reconciliation | calculate_totals | "
            "find_duplicates | summarize_datasets | export_results | clarify\n"
            "ops: discover_matching_identifier, find_matched_records, find_missing_records, "
            "find_amount_differences, compare_dates_and_statuses, slice_missing_records, "
            "slice_mismatched_records, slice_matched_records, identify_relevant_numeric_columns, "
            "calculate_totals, calculate_average, count_records, find_top_records, "
            "detect_duplicates, profile_workbooks, export_to_excel, request_clarification\n"
            'Schema: {"intent":"...","operations":["..."],"scope":"single_dataset|both_datasets|previous_result",'
            '"output_type":"reconciliation_report|calculation_summary|duplicate_report|profile_summary|excel_export|clarification",'
            '"target_datasets":[],"target_column":null,"agg_op":"sum|avg|median|min|max|count|top_n|duplicates",'
            '"filter_aspect":"all|missing|matched|amount_differences|dates_and_statuses|mismatches",'
            '"needs_clarification":false,"clarification_question":null}'
        )

        user_msg = (
            f"Ctx: {json.dumps(ctx_state, ensure_ascii=False)}\n"
            f"Data: {json.dumps(dataset_summaries, ensure_ascii=False)}\n"
            f"Q: {query}"
        )
        return [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ]

    def _invoke_gemma(self, messages: List[Dict[str, str]]) -> Optional[str]:
        """Invokes the existing local Gemma 4 E2B model safely."""
        try:
            provider = getattr(answer_model_service, "_provider", answer_model_service)
            if not hasattr(provider, "_run_completion_with_fallback"):
                return None
            comp = provider._run_completion_with_fallback(
                messages=messages,
                max_tokens=160,
                temperature=0.0,
                top_p=0.9,
                stage="excel_planner",
            )
            if not comp:
                return None
            response, _elapsed, _model_name = comp
            choices = response.get("choices") or []
            if not choices:
                return None
            return (choices[0].get("message") or {}).get("content") or ""
        except Exception as e:
            logger.warning(f"[EXCEL_PLANNER] Gemma invocation failed: {e}")
            return None

    def _safe_fallback_plan(
        self,
        query: str,
        excel_docs: List[Dict[str, Any]],
        context: Optional[Any],
        reason: str,
    ) -> ExcelExecutionPlan:
        """Minimal safe fallback when Gemma is unavailable or returns invalid JSON."""
        last_recon = getattr(context, "last_reconciliation_data", None) if context else None
        last_mcalc = getattr(context, "last_multi_calc_data", None) if context else None
        ql = query.lower()

        if any(w in ql for w in ("export", "download", "xlsx")) and (last_recon or last_mcalc):
            return ExcelExecutionPlan(
                intent="export_results",
                operations=["export_to_excel"],
                scope="previous_result",
                output_type="excel_export",
                plan_source="fallback",
                validation_notes=[reason],
            )
        if len(excel_docs) >= 2:
            return ExcelExecutionPlan(
                intent="summarize_datasets",
                operations=["profile_workbooks"],
                scope="both_datasets",
                output_type="profile_summary",
                target_datasets=[str(d.get("filename") or "") for d in excel_docs[-2:]],
                plan_source="fallback",
                validation_notes=[reason],
            )
        return ExcelExecutionPlan(
            intent="summarize_datasets",
            operations=["profile_workbooks"],
            scope="single_dataset",
            output_type="profile_summary",
            target_datasets=[str(excel_docs[-1].get("filename") or "")] if excel_docs else [],
            plan_source="fallback",
            validation_notes=[reason],
        )

    def validate_plan(
        self,
        raw_plan: Optional[Dict[str, Any]],
        query: str,
        excel_docs: List[Dict[str, Any]],
        dataset_summaries: List[Dict[str, Any]],
        columns_by_file: Dict[str, Set[str]],
        has_flight_sheet: bool,
        context: Optional[Any] = None,
    ) -> ExcelExecutionPlan:
        """Deterministically validates an AI-generated plan against capabilities and schemas."""
        if not isinstance(raw_plan, dict):
            return self._safe_fallback_plan(query, excel_docs, context, "invalid_or_empty_json")

        notes: List[str] = []
        intent = str(raw_plan.get("intent") or "").strip()
        if intent not in ALLOWED_INTENTS:
            # Map valid operation names if Gemma placed an operation in the intent field
            op_to_intent = {
                "find_amount_differences": "reconcile_datasets",
                "find_missing_records": "reconcile_datasets",
                "find_matched_records": "reconcile_datasets",
                "compare_dates_and_statuses": "reconcile_datasets",
                "discover_matching_identifier": "reconcile_datasets",
                "slice_missing_records": "filter_previous_reconciliation",
                "slice_mismatched_records": "filter_previous_reconciliation",
                "slice_matched_records": "filter_previous_reconciliation",
                "detect_duplicates": "find_duplicates",
                "export_to_excel": "export_results",
                "profile_workbooks": "summarize_datasets",
            }
            if intent in op_to_intent:
                notes.append(f"mapped_op_intent:{intent}")
                intent = op_to_intent[intent]
            else:
                logger.warning(f"[EXCEL_PLANNER] Unsupported intent from Gemma: {intent!r}")
                return self._safe_fallback_plan(query, excel_docs, context, f"unsupported_intent:{intent}")

        # Legacy flight-sheet preservation when applicable
        if has_flight_sheet and intent in ("reconcile_datasets", "summarize_datasets"):
            ql = query.lower()
            if any(w in ql for w in ("flight", "fare", "availability", "price", "difference", "mismatch")):
                return ExcelExecutionPlan(
                    intent="legacy_flight_comparison",
                    operations=["legacy_flight_analysis"],
                    scope="single_dataset",
                    output_type="reconciliation_report",
                    target_datasets=[str(excel_docs[-1].get("filename") or "")],
                    plan_source="gemma_planner",
                    validation_notes=["legacy_flight_sheet_preserved"],
                )

        # Validate operations against allowlist
        raw_ops = raw_plan.get("operations")
        ops: List[str] = []
        if isinstance(raw_ops, list):
            for op in raw_ops:
                s_op = str(op).strip()
                if s_op in ALLOWED_OPERATIONS:
                    ops.append(s_op)
                else:
                    notes.append(f"dropped_unsupported_op:{s_op}")
        if not ops:
            ops = ["profile_workbooks"]
            notes.append("defaulted_empty_operations")

        scope = str(raw_plan.get("scope") or "").strip()
        if scope not in ALLOWED_SCOPES:
            scope = "both_datasets" if len(excel_docs) >= 2 else "single_dataset"
            notes.append("normalized_scope")

        output_type = str(raw_plan.get("output_type") or "").strip()
        if output_type not in ALLOWED_OUTPUT_TYPES:
            output_type = "profile_summary"
            notes.append("normalized_output_type")

        agg_op = str(raw_plan.get("agg_op") or "sum").strip().lower()
        if agg_op not in ALLOWED_AGG_OPS:
            agg_op = "sum"

        filter_aspect = str(raw_plan.get("filter_aspect") or "all").strip().lower()
        if filter_aspect not in ALLOWED_FILTER_ASPECTS:
            filter_aspect = "all"

        # Validate target_datasets actually exist
        known_files = {str(d.get("filename") or "") for d in excel_docs if d.get("filename")}
        raw_targets = raw_plan.get("target_datasets")
        valid_targets: List[str] = []
        if isinstance(raw_targets, list):
            for tf in raw_targets:
                s_tf = str(tf).strip()
                if s_tf in known_files:
                    valid_targets.append(s_tf)
                elif s_tf:
                    notes.append(f"ignored_unknown_dataset:{s_tf}")

        # Validate target_column actually exists across known columns
        all_known_cols = {c for cols in columns_by_file.values() for c in cols}
        raw_col = raw_plan.get("target_column")
        valid_col: Optional[str] = None
        if isinstance(raw_col, str) and raw_col.strip():
            cand_col = raw_col.strip()
            if cand_col in all_known_cols:
                valid_col = cand_col
            else:
                low_map = {c.lower(): c for c in all_known_cols}
                if cand_col.lower() in low_map:
                    valid_col = low_map[cand_col.lower()]
                else:
                    notes.append(f"rejected_hallucinated_column:{cand_col}")

        needs_clarification = bool(raw_plan.get("needs_clarification", False))
        clarification_question = (
            str(raw_plan.get("clarification_question")).strip()
            if raw_plan.get("clarification_question")
            else None
        )

        last_recon = getattr(context, "last_reconciliation_data", None) if context else None
        last_mcalc = getattr(context, "last_multi_calc_data", None) if context else None

        # Enforce dataset & state preconditions safely
        if intent == "reconcile_datasets" and len(excel_docs) < 2:
            return ExcelExecutionPlan(
                intent="clarify",
                operations=["request_clarification"],
                scope="single_dataset",
                output_type="clarification",
                needs_clarification=True,
                clarification_question=(
                    "Comparing or reconciling datasets requires at least two uploaded Excel/CSV files. "
                    "Please upload a second spreadsheet to compare against."
                ),
                plan_source="gemma_planner",
                validation_notes=notes + ["missing_second_dataset_for_reconcile"],
            )

        if intent == "filter_previous_reconciliation" and not last_recon:
            if len(excel_docs) >= 2:
                intent = "reconcile_datasets"
                scope = "both_datasets"
                output_type = "reconciliation_report"
                notes.append("adapted_followup_to_reconcile")
            else:
                return ExcelExecutionPlan(
                    intent="clarify",
                    operations=["request_clarification"],
                    scope="single_dataset",
                    output_type="clarification",
                    needs_clarification=True,
                    clarification_question=(
                        "There is no previous reconciliation in this conversation yet. "
                        "Please upload two spreadsheets and ask to compare them first."
                    ),
                    plan_source="gemma_planner",
                    validation_notes=notes + ["no_previous_reconciliation"],
                )

        if intent == "export_results" and not (last_recon or last_mcalc):
            return ExcelExecutionPlan(
                intent="clarify",
                operations=["request_clarification"],
                scope="single_dataset",
                output_type="clarification",
                needs_clarification=True,
                clarification_question=(
                    "There are no processed reconciliation or calculation results to export yet. "
                    "Please compare datasets or calculate totals first, then ask to export."
                ),
                plan_source="gemma_planner",
                validation_notes=notes + ["no_previous_results_to_export"],
            )

        if intent == "find_duplicates":
            agg_op = "duplicates"

        # If model flagged clarification for totals/calculations, ensure question is present
        if intent == "clarify" or (needs_clarification and not clarification_question):
            needs_clarification = True
            if not clarification_question:
                mon_cols = sorted(
                    {
                        c
                        for ds in dataset_summaries
                        for sh in ds.get("sheets", [])
                        for c in sh.get("monetary_candidates", [])
                    }
                )
                if mon_cols:
                    clarification_question = (
                        f"Which column should I use? Available numeric/monetary columns: {', '.join(f'`{c}`' for c in mon_cols)}."
                    )
                else:
                    clarification_question = "Could you clarify which dataset or column you want me to analyze?"

        return ExcelExecutionPlan(
            intent=intent,
            operations=ops,
            scope=scope,
            output_type=output_type,
            target_datasets=valid_targets,
            target_column=valid_col,
            agg_op=agg_op,
            filter_aspect=filter_aspect,
            needs_clarification=needs_clarification,
            clarification_question=clarification_question,
            plan_source="gemma_planner",
            validation_notes=notes,
        )

    def plan_and_validate(
        self,
        query: str,
        excel_docs: List[Dict[str, Any]],
        context: Optional[Any] = None,
    ) -> ExcelExecutionPlan:
        """Generates a structured execution plan via Gemma 4 E2B and validates it."""
        dataset_summaries, columns_by_file, has_flight_sheet = self._collect_dataset_summaries(excel_docs)
        messages = self._build_planner_prompt(query, dataset_summaries, context)
        raw_text = self._invoke_gemma(messages)
        if not raw_text:
            logger.info("[EXCEL_PLANNER] Empty/unavailable Gemma response; using safe fallback plan.")
            return self._safe_fallback_plan(query, excel_docs, context, "gemma_unavailable")

        raw_json = _extract_json_object(raw_text)
        if raw_json is None:
            logger.warning(f"[EXCEL_PLANNER] Invalid JSON from Gemma: {raw_text[:200]!r}")
            return self._safe_fallback_plan(query, excel_docs, context, "invalid_json_output")

        plan = self.validate_plan(
            raw_plan=raw_json,
            query=query,
            excel_docs=excel_docs,
            dataset_summaries=dataset_summaries,
            columns_by_file=columns_by_file,
            has_flight_sheet=has_flight_sheet,
            context=context,
        )
        logger.info(
            f"[EXCEL_PLANNER] Validated plan: intent={plan.intent} scope={plan.scope} "
            f"ops={plan.operations} source={plan.plan_source} clarify={plan.needs_clarification}"
        )
        return plan


excel_request_planner = ExcelRequestPlanner()

