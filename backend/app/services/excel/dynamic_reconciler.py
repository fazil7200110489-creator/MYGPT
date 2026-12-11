"""Zero-hardcoding deterministic Excel calculation and multi-workbook reconciliation engine."""

import os
import re
import statistics
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
import openpyxl
from loguru import logger

from backend.app.core.config import settings
from backend.app.services.excel.data_profiler import (
    dynamic_excel_profiler,
    normalize_date_str,
    normalize_identifier,
    parse_decimal_value,
)


def _fmt_decimal(d: Decimal) -> str:
    if d == int(d):
        return f"{int(d):,}"
    return f"{d.quantize(Decimal('0.01')):,}"


def _pick_primary_sheet(sheets_data: Dict[str, Dict[str, Any]], sheet_hint: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
    if sheet_hint:
        for sname, sdata in sheets_data.items():
            if sname.lower() == sheet_hint.lower() or sheet_hint.lower() in sname.lower():
                return sname, sdata
    # Pick sheet with the most data rows
    best_name = max(sheets_data.keys(), key=lambda k: sheets_data[k].get("total_rows", 0))
    return best_name, sheets_data[best_name]


def _match_column_by_name(headers: List[str], hint: Optional[str]) -> Optional[str]:
    if not hint:
        return None
    hl = hint.strip().lower()
    for h in headers:
        if h.lower() == hl:
            return h
    for h in headers:
        if hl in h.lower() or h.lower() in hl:
            return h
    return None


class DynamicExcelService:
    """Reusable, schema-agnostic Excel profiling, calculation, reconciliation, and export service."""

    def select_amount_column(
        self,
        sheet_profile: Dict[str, Any],
        query: str,
        col_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dynamically selects a monetary/numeric column or asks for clarification if ambiguous."""
        headers = sheet_profile.get("columns", [])
        if col_hint:
            matched = _match_column_by_name(headers, col_hint)
            if matched:
                return {"found": True, "column": matched}

        # Check if query explicitly mentions one of the columns
        ql = query.lower()
        explicit_hits = [h for h in headers if len(h.strip()) >= 2 and re.search(rf"\b{re.escape(h.lower())}\b", ql)]
        if len(explicit_hits) == 1:
            return {"found": True, "column": explicit_hits[0]}

        monetary = sheet_profile.get("candidate_monetary_fields") or []
        if len(monetary) == 1:
            return {"found": True, "column": monetary[0]}
        if len(monetary) > 1:
            # Check if one column is clearly closer to query keywords
            q_words = set(re.findall(r"[a-z]{3,}", ql)) - {"total", "sum", "both", "file", "files", "excel", "calculate", "what", "the"}
            scored = []
            for m in monetary:
                m_words = set(re.findall(r"[a-z]{3,}", m.lower()))
                scored.append((len(q_words & m_words), m))
            scored.sort(key=lambda x: x[0], reverse=True)
            if scored[0][0] > scored[1][0]:
                return {"found": True, "column": scored[0][1]}
            return {
                "found": False,
                "needs_clarification": True,
                "candidates": monetary,
                "message": (
                    f"Multiple numeric/monetary columns exist in `{sheet_profile.get('filename')}` "
                    f"({', '.join(f'`{c}`' for c in monetary)}). Which column should I calculate?"
                ),
            }

        # Fallback to any decimal/integer column
        numeric_cols = [
            cp["name"] for cp in (sheet_profile.get("column_profiles") or [])
            if cp.get("inferred_type") in ("currency", "decimal", "integer")
        ]
        if len(numeric_cols) == 1:
            return {"found": True, "column": numeric_cols[0]}
        if len(numeric_cols) > 1:
            return {
                "found": False,
                "needs_clarification": True,
                "candidates": numeric_cols,
                "message": (
                    f"Multiple numeric columns found in `{sheet_profile.get('filename')}` "
                    f"({', '.join(f'`{c}`' for c in numeric_cols)}). Which column would you like me to use?"
                ),
            }
        return {
            "found": False,
            "needs_clarification": False,
            "message": f"No numeric or monetary columns were found in `{sheet_profile.get('filename')}`.",
        }

    def calculate_single(
        self,
        file_path: str,
        filename: str,
        query: str,
        agg_op: str = "sum",
        col_hint: Optional[str] = None,
        group_by: Optional[str] = None,
        filter_col: Optional[str] = None,
        filter_val: Optional[str] = None,
        sheet_hint: Optional[str] = None,
        top_n: int = 5,
    ) -> Dict[str, Any]:
        """Performs deterministic Decimal calculations on a single workbook."""
        profile = dynamic_excel_profiler.profile_workbook(file_path, filename=filename)
        sheets_data = dynamic_excel_profiler.load_workbook_sheets(file_path)
        if not sheets_data:
            return {"success": False, "error": f"`{filename}` has no readable worksheets or data rows."}

        sname, sdata = _pick_primary_sheet(sheets_data, sheet_hint)
        sprof = profile["sheets"][sname]
        rows = sdata["rows"]
        headers = sdata["headers"]

        # Optional row filtering (e.g., status == "Success")
        filtered_rows = rows
        applied_filter = None
        if filter_col and filter_val:
            fcol_real = _match_column_by_name(headers, filter_col)
            if fcol_real:
                fv_low = filter_val.strip().lower()
                filtered_rows = [
                    r for r in rows
                    if fv_low in str(r.get(fcol_real) or "").strip().lower()
                ]
                applied_filter = f"{fcol_real} ~ '{filter_val}'"
        elif re.search(r"\b(success(?:ful)?|failed|pending|completed|matched)\b", query, re.I):
            m_st = re.search(r"\b(success(?:ful)?|failed|pending|completed|matched)\b", query, re.I)
            status_cols = sprof.get("candidate_status_fields") or []
            if m_st and status_cols:
                scol = status_cols[0]
                tok = m_st.group(1).lower()
                if tok == "successful":
                    tok = "success"
                filtered_rows = [
                    r for r in rows
                    if tok in str(r.get(scol) or "").strip().lower()
                ]
                applied_filter = f"{scol} ~ '{tok}'"

        # Count / Duplicate / Missing-value operations do not require an amount column
        if agg_op == "count":
            return {
                "success": True,
                "operation": "CALCULATION",
                "filename": filename,
                "worksheet": sname,
                "agg_op": "count",
                "record_count": len(filtered_rows),
                "total_rows_in_sheet": len(rows),
                "applied_filter": applied_filter,
            }

        if agg_op == "duplicates":
            id_cols = sprof.get("candidate_identifiers") or []
            key_col = _match_column_by_name(headers, col_hint) or (id_cols[0] if id_cols else None)
            if not key_col:
                return {
                    "success": True,
                    "operation": "CALCULATION",
                    "filename": filename,
                    "worksheet": sname,
                    "agg_op": "duplicates",
                    "duplicate_row_count": sprof.get("duplicate_row_count", 0),
                    "record_count": len(rows),
                }
            counts: Dict[str, int] = {}
            for r in rows:
                k = normalize_identifier(r.get(key_col))
                if k:
                    counts[k] = counts.get(k, 0) + 1
            dups = {k: c for k, c in counts.items() if c > 1}
            return {
                "success": True,
                "operation": "CALCULATION",
                "filename": filename,
                "worksheet": sname,
                "agg_op": "duplicates",
                "column": key_col,
                "duplicate_keys": dups,
                "duplicate_key_count": len(dups),
                "record_count": len(rows),
            }

        # Numeric / Monetary aggregation
        sel = self.select_amount_column(sprof, query, col_hint=col_hint)
        if not sel.get("found"):
            return {
                "success": False,
                "needs_clarification": bool(sel.get("needs_clarification")),
                "clarification_question": sel.get("message"),
                "error": sel.get("message"),
            }

        target_col = sel["column"]
        valid_pairs: List[Tuple[Decimal, Dict[str, Any]]] = []
        invalid_count = 0
        for r in filtered_rows:
            d = parse_decimal_value(r.get(target_col))
            if d is not None:
                valid_pairs.append((d, r))
            else:
                invalid_count += 1

        if not valid_pairs:
            return {
                "success": False,
                "error": f"Column `{target_col}` in `{filename}` ({sname}) contains no valid numeric values.",
            }

        vals = [p[0] for p in valid_pairs]
        total = sum(vals, Decimal("0"))
        avg = total / Decimal(len(vals))
        med = Decimal(str(statistics.median([float(v) for v in vals])))
        min_v = min(vals)
        max_v = max(vals)

        # Grouped summary if requested or status/date grouping detected
        grouped_rows: List[Dict[str, Any]] = []
        g_col = _match_column_by_name(headers, group_by) if group_by else None
        if g_col:
            buckets: Dict[str, List[Decimal]] = {}
            for d, r in valid_pairs:
                gv = str(r.get(g_col) if r.get(g_col) is not None else "(Blank)").strip() or "(Blank)"
                buckets.setdefault(gv, []).append(d)
            for gk, gvals in sorted(buckets.items(), key=lambda kv: sum(kv[1], Decimal("0")), reverse=True):
                gtot = sum(gvals, Decimal("0"))
                grouped_rows.append({
                    "group": gk,
                    "count": len(gvals),
                    "total": str(gtot),
                    "total_formatted": _fmt_decimal(gtot),
                })

        top_records: List[Dict[str, Any]] = []
        if agg_op == "top_n":
            sorted_pairs = sorted(valid_pairs, key=lambda p: p[0], reverse=True)[:top_n]
            for d, r in sorted_pairs:
                row_clean = {k: (str(v) if v is not None else "") for k, v in r.items() if k != "_row_num"}
                row_clean["_row_num"] = r.get("_row_num")
                top_records.append(row_clean)

        return {
            "success": True,
            "operation": "CALCULATION",
            "filename": filename,
            "worksheet": sname,
            "column": target_col,
            "agg_op": agg_op,
            "record_count": len(vals),
            "invalid_or_blank_count": invalid_count,
            "total": total,
            "total_formatted": _fmt_decimal(total),
            "average_formatted": _fmt_decimal(avg),
            "median_formatted": _fmt_decimal(med),
            "min_formatted": _fmt_decimal(min_v),
            "max_formatted": _fmt_decimal(max_v),
            "applied_filter": applied_filter,
            "group_by": g_col,
            "grouped_rows": grouped_rows,
            "top_records": top_records,
            "inferred_type": next(
                (cp["inferred_type"] for cp in sprof["column_profiles"] if cp["name"] == target_col),
                "decimal",
            ),
        }

    def calculate_multi(
        self,
        docs: List[Dict[str, Any]],
        query: str,
        agg_op: str = "sum",
        col_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Calculates totals across 2+ Excel workbooks independently and combines only if semantically compatible."""
        per_file: List[Dict[str, Any]] = []
        for d in docs:
            fpath = str(d.get("file_path") or d.get("path") or "")
            fname = str(d.get("filename") or os.path.basename(fpath))
            res = self.calculate_single(fpath, fname, query, agg_op=agg_op, col_hint=col_hint)
            if not res.get("success"):
                return res
            per_file.append(res)

        # Check semantic compatibility before computing combined total
        types = {r.get("inferred_type") for r in per_file}
        compatible = len(per_file) >= 2 and (
            types.issubset({"currency", "decimal", "integer"})
        )
        combined_total = sum((r["total"] for r in per_file), Decimal("0")) if compatible and all("total" in r for r in per_file) else None

        return {
            "success": True,
            "operation": "MULTI_CALCULATION",
            "per_file": per_file,
            "compatible_for_combined": compatible,
            "combined_total": combined_total,
            "combined_total_formatted": _fmt_decimal(combined_total) if combined_total is not None else None,
        }

    def discover_matching_keys(
        self,
        rows_a: List[Dict[str, Any]],
        sprof_a: Dict[str, Any],
        rows_b: List[Dict[str, Any]],
        sprof_b: Dict[str, Any],
        user_key_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Discovers matching identifier columns using uniqueness, format, semantics, and actual value overlap."""
        headers_a = sprof_a.get("columns", [])
        headers_b = sprof_b.get("columns", [])

        if user_key_hint:
            ka = _match_column_by_name(headers_a, user_key_hint)
            kb = _match_column_by_name(headers_b, user_key_hint)
            if ka and kb:
                return {"found": True, "key_a": ka, "key_b": kb, "confidence": "HIGH", "method": "user_specified"}

        # Exclude clear monetary/date/status columns from being chosen as join keys
        def _eligible(sprof: Dict[str, Any]) -> List[str]:
            exclude = set(sprof.get("candidate_monetary_fields") or []) | set(sprof.get("candidate_date_fields") or []) | set(sprof.get("candidate_status_fields") or [])
            return [h for h in sprof.get("columns", []) if h not in exclude]

        cols_a = _eligible(sprof_a) or headers_a
        cols_b = _eligible(sprof_b) or headers_b

        sets_a = {
            ca: {normalize_identifier(r.get(ca)) for r in rows_a if normalize_identifier(r.get(ca))}
            for ca in cols_a
        }
        sets_b = {
            cb: {normalize_identifier(r.get(cb)) for r in rows_b if normalize_identifier(r.get(cb))}
            for cb in cols_b
        }

        id_set_a = set(sprof_a.get("candidate_identifiers") or [])
        id_set_b = set(sprof_b.get("candidate_identifiers") or [])

        candidates: List[Tuple[float, str, str, int, float]] = []
        for ca, sa in sets_a.items():
            if not sa:
                continue
            uniq_a = len(sa) / max(len(rows_a), 1)
            for cb, sb in sets_b.items():
                if not sb:
                    continue
                uniq_b = len(sb) / max(len(rows_b), 1)
                overlap = len(sa & sb)
                if overlap == 0:
                    continue
                overlap_ratio = overlap / max(min(len(sa), len(sb)), 1)
                score = overlap_ratio * 100.0
                if ca in id_set_a and cb in id_set_b:
                    score += 35.0
                elif ca in id_set_a or cb in id_set_b:
                    score += 15.0
                if uniq_a >= 0.7 and uniq_b >= 0.7:
                    score += 25.0
                if ca.strip().lower() == cb.strip().lower():
                    score += 15.0
                candidates.append((score, ca, cb, overlap, overlap_ratio))

        candidates.sort(key=lambda x: x[0], reverse=True)
        if not candidates:
            return {
                "found": False,
                "needs_clarification": True,
                "candidate_a": cols_a[:6],
                "candidate_b": cols_b[:6],
                "message": (
                    "Could not find any overlapping identifier values between the two workbooks to match records safely. "
                    f"Available columns in `{sprof_a.get('filename')}`: {', '.join(f'`{c}`' for c in cols_a[:6])}; "
                    f"in `{sprof_b.get('filename')}`: {', '.join(f'`{c}`' for c in cols_b[:6])}. "
                    "Which columns should be used to match records?"
                ),
            }

        best = candidates[0]
        # If top two distinct pairs are nearly tied with low confidence, ask user
        if len(candidates) > 1 and abs(candidates[0][0] - candidates[1][0]) < 3.0 and candidates[0][4] < 0.5:
            return {
                "found": False,
                "needs_clarification": True,
                "message": (
                    f"Multiple potential matching keys found: `{candidates[0][1]}` ↔ `{candidates[0][2]}` "
                    f"({candidates[0][3]} overlap) vs `{candidates[1][1]}` ↔ `{candidates[1][2]}` ({candidates[1][3]} overlap). "
                    "Which key pair should I use?"
                ),
            }

        return {
            "found": True,
            "key_a": best[1],
            "key_b": best[2],
            "overlap_count": best[3],
            "overlap_ratio": round(best[4], 3),
            "confidence": "HIGH" if best[4] >= 0.5 else "MEDIUM",
            "method": "dynamic_value_overlap",
        }

    def _align_comparison_columns(
        self,
        sprof_a: Dict[str, Any],
        sprof_b: Dict[str, Any],
        key_a: str,
        key_b: str,
    ) -> List[Tuple[str, str, str]]:
        """Dynamically aligns monetary, status, date, and identically named columns between two sheets."""
        aligned: List[Tuple[str, str, str]] = []
        used_a = {key_a}
        used_b = {key_b}

        # 1. Align primary monetary columns
        mon_a = [c for c in (sprof_a.get("candidate_monetary_fields") or []) if c not in used_a]
        mon_b = [c for c in (sprof_b.get("candidate_monetary_fields") or []) if c not in used_b]
        if mon_a and mon_b:
            aligned.append((mon_a[0], mon_b[0], "amount"))
            used_a.add(mon_a[0])
            used_b.add(mon_b[0])

        # 2. Align primary status columns
        st_a = [c for c in (sprof_a.get("candidate_status_fields") or []) if c not in used_a]
        st_b = [c for c in (sprof_b.get("candidate_status_fields") or []) if c not in used_b]
        if st_a and st_b:
            aligned.append((st_a[0], st_b[0], "status"))
            used_a.add(st_a[0])
            used_b.add(st_b[0])

        # 3. Align primary date columns
        dt_a = [c for c in (sprof_a.get("candidate_date_fields") or []) if c not in used_a]
        dt_b = [c for c in (sprof_b.get("candidate_date_fields") or []) if c not in used_b]
        if dt_a and dt_b:
            aligned.append((dt_a[0], dt_b[0], "date"))
            used_a.add(dt_a[0])
            used_b.add(dt_b[0])

        # 4. Align any remaining columns with matching normalized names
        b_by_low = {c.strip().lower(): c for c in sprof_b.get("columns", []) if c not in used_b}
        for ca in sprof_a.get("columns", []):
            if ca in used_a:
                continue
            cl = ca.strip().lower()
            if cl in b_by_low:
                cb = b_by_low[cl]
                aligned.append((ca, cb, "field"))
                used_a.add(ca)
                used_b.add(cb)

        return aligned

    def reconcile(
        self,
        file_path_a: str,
        filename_a: str,
        file_path_b: str,
        filename_b: str,
        user_key_hint: Optional[str] = None,
        sheet_hint_a: Optional[str] = None,
        sheet_hint_b: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reconciles two arbitrary Excel workbooks dynamically with zero hardcoded column assumptions."""
        prof_a = dynamic_excel_profiler.profile_workbook(file_path_a, filename=filename_a)
        prof_b = dynamic_excel_profiler.profile_workbook(file_path_b, filename=filename_b)
        sheets_a = dynamic_excel_profiler.load_workbook_sheets(file_path_a)
        sheets_b = dynamic_excel_profiler.load_workbook_sheets(file_path_b)

        if not sheets_a or not sheets_b:
            return {"success": False, "error": "One or both workbooks contain no readable worksheets or data rows."}

        sname_a, sdata_a = _pick_primary_sheet(sheets_a, sheet_hint_a)
        sname_b, sdata_b = _pick_primary_sheet(sheets_b, sheet_hint_b)
        sprof_a = prof_a["sheets"][sname_a]
        sprof_b = prof_b["sheets"][sname_b]
        rows_a = sdata_a["rows"]
        rows_b = sdata_b["rows"]

        key_info = self.discover_matching_keys(rows_a, sprof_a, rows_b, sprof_b, user_key_hint=user_key_hint)
        if not key_info.get("found"):
            return {
                "success": False,
                "needs_clarification": True,
                "clarification_question": key_info.get("message"),
                "error": key_info.get("message"),
            }

        key_a = key_info["key_a"]
        key_b = key_info["key_b"]

        # Index rows by normalized key, tracking duplicates & missing identifiers
        map_a: Dict[str, Dict[str, Any]] = {}
        dups_a: List[Dict[str, Any]] = []
        missing_id_a = 0
        for r in rows_a:
            k = normalize_identifier(r.get(key_a))
            if not k:
                missing_id_a += 1
                continue
            if k in map_a:
                dups_a.append({"id": r.get(key_a), "file": filename_a, "sheet": sname_a, "row": r.get("_row_num")})
            else:
                map_a[k] = r

        map_b: Dict[str, Dict[str, Any]] = {}
        dups_b: List[Dict[str, Any]] = []
        missing_id_b = 0
        for r in rows_b:
            k = normalize_identifier(r.get(key_b))
            if not k:
                missing_id_b += 1
                continue
            if k in map_b:
                dups_b.append({"id": r.get(key_b), "file": filename_b, "sheet": sname_b, "row": r.get("_row_num")})
            else:
                map_b[k] = r

        keys_a = set(map_a.keys())
        keys_b = set(map_b.keys())
        common = sorted(keys_a & keys_b)
        only_in_a = sorted(keys_a - keys_b)
        only_in_b = sorted(keys_b - keys_a)

        aligned_cols = self._align_comparison_columns(sprof_a, sprof_b, key_a, key_b)

        mismatches: List[Dict[str, Any]] = []
        exact_matches = 0
        amount_mismatch_count = 0
        status_mismatch_count = 0
        date_mismatch_count = 0

        for k in common:
            ra = map_a[k]
            rb = map_b[k]
            orig_id = ra.get(key_a) or rb.get(key_b)
            row_has_diff = False

            for ca, cb, ctype in aligned_cols:
                va = ra.get(ca)
                vb = rb.get(cb)
                diff_found = False

                if ctype == "amount":
                    da = parse_decimal_value(va)
                    db = parse_decimal_value(vb)
                    if da is not None and db is not None:
                        if da != db:
                            diff_found = True
                            amount_mismatch_count += 1
                    elif str(va or "").strip() != str(vb or "").strip():
                        diff_found = True
                        amount_mismatch_count += 1
                elif ctype == "date":
                    na = normalize_date_str(va)
                    nb = normalize_date_str(vb)
                    if na != nb:
                        diff_found = True
                        date_mismatch_count += 1
                else:
                    na = re.sub(r"\s+", " ", str(va or "").strip().lower())
                    nb = re.sub(r"\s+", " ", str(vb or "").strip().lower())
                    if na != nb:
                        diff_found = True
                        if ctype == "status":
                            status_mismatch_count += 1

                if diff_found:
                    row_has_diff = True
                    mismatches.append({
                        "identifier": str(orig_id),
                        "mismatch_type": f"{ctype}_mismatch",
                        "column_a": ca,
                        "value_a": str(va if va is not None else "Missing"),
                        "column_b": cb,
                        "value_b": str(vb if vb is not None else "Missing"),
                        "file_a": filename_a,
                        "sheet_a": sname_a,
                        "row_a": ra.get("_row_num"),
                        "file_b": filename_b,
                        "sheet_b": sname_b,
                        "row_b": rb.get("_row_num"),
                        "explanation": f"{ca} ({va}) in {filename_a} row {ra.get('_row_num')} differs from {cb} ({vb}) in {filename_b} row {rb.get('_row_num')}.",
                    })

            if not row_has_diff:
                exact_matches += 1

        missing_in_b_records = [
            {
                "identifier": str(map_a[k].get(key_a)),
                "source_file": filename_a,
                "worksheet": sname_a,
                "row": map_a[k].get("_row_num"),
                "data": {h: (str(map_a[k].get(h)) if map_a[k].get(h) is not None else "") for h in sprof_a["columns"][:6]},
            }
            for k in only_in_a
        ]
        missing_in_a_records = [
            {
                "identifier": str(map_b[k].get(key_b)),
                "source_file": filename_b,
                "worksheet": sname_b,
                "row": map_b[k].get("_row_num"),
                "data": {h: (str(map_b[k].get(h)) if map_b[k].get(h) is not None else "") for h in sprof_b["columns"][:6]},
            }
            for k in only_in_b
        ]

        return {
            "success": True,
            "operation": "EXCEL_RECONCILIATION",
            "file_a": filename_a,
            "sheet_a": sname_a,
            "file_b": filename_b,
            "sheet_b": sname_b,
            "key_a": key_a,
            "key_b": key_b,
            "key_confidence": key_info.get("confidence", "MEDIUM"),
            "aligned_columns": [{"col_a": ca, "col_b": cb, "type": ct} for ca, cb, ct in aligned_cols],
            "total_records_a": len(rows_a),
            "total_records_b": len(rows_b),
            "matched_count": len(common),
            "exact_match_count": exact_matches,
            "missing_in_b_count": len(missing_in_b_records),
            "missing_in_a_count": len(missing_in_a_records),
            "value_mismatch_count": len(mismatches),
            "amount_mismatch_count": amount_mismatch_count,
            "status_mismatch_count": status_mismatch_count,
            "date_mismatch_count": date_mismatch_count,
            "duplicate_count_a": len(dups_a),
            "duplicate_count_b": len(dups_b),
            "missing_id_count_a": missing_id_a,
            "missing_id_count_b": missing_id_b,
            "mismatches": mismatches,
            "missing_in_b_records": missing_in_b_records,
            "missing_in_a_records": missing_in_a_records,
            "duplicates_a": dups_a,
            "duplicates_b": dups_b,
        }

    def export_dynamic_workbook(self, payload: Dict[str, Any], export_title: str = "Dynamic_Analysis") -> Dict[str, Any]:
        """Exports any reconciliation, missing-records, or multi-file calculation result to a downloadable .xlsx."""
        wb = openpyxl.Workbook()
        ws_sum = wb.active
        ws_sum.title = "Summary"

        op = payload.get("operation", "")
        if op == "EXCEL_RECONCILIATION":
            ws_sum.append(["Metric", "Value"])
            for k, label in [
                ("file_a", "Dataset A"),
                ("sheet_a", "Worksheet A"),
                ("file_b", "Dataset B"),
                ("sheet_b", "Worksheet B"),
                ("key_a", "Matched Key (A)"),
                ("key_b", "Matched Key (B)"),
                ("total_records_a", "Total Records (A)"),
                ("total_records_b", "Total Records (B)"),
                ("matched_count", "Matched Identifiers"),
                ("exact_match_count", "Exact Matches"),
                ("value_mismatch_count", "Value Mismatches"),
                ("missing_in_b_count", "Only in Dataset A (Missing in B)"),
                ("missing_in_a_count", "Only in Dataset B (Missing in A)"),
                ("duplicate_count_a", "Duplicate Keys (A)"),
                ("duplicate_count_b", "Duplicate Keys (B)"),
            ]:
                ws_sum.append([label, payload.get(k)])

            ws_mis = wb.create_sheet("Mismatches")
            ws_mis.append(["Identifier", "Type", "Column A", "Value A", "Row A", "Column B", "Value B", "Row B", "Explanation"])
            for m in payload.get("mismatches") or []:
                ws_mis.append([
                    m.get("identifier"), m.get("mismatch_type"),
                    m.get("column_a"), m.get("value_a"), m.get("row_a"),
                    m.get("column_b"), m.get("value_b"), m.get("row_b"),
                    m.get("explanation"),
                ])

            ws_ma = wb.create_sheet("Only_In_Dataset_A")
            ws_ma.append(["Identifier", "Source File", "Worksheet", "Row", "Sample Fields"])
            for r in payload.get("missing_in_b_records") or []:
                ws_ma.append([r.get("identifier"), r.get("source_file"), r.get("worksheet"), r.get("row"), str(r.get("data"))])

            ws_mb = wb.create_sheet("Only_In_Dataset_B")
            ws_mb.append(["Identifier", "Source File", "Worksheet", "Row", "Sample Fields"])
            for r in payload.get("missing_in_a_records") or []:
                ws_mb.append([r.get("identifier"), r.get("source_file"), r.get("worksheet"), r.get("row"), str(r.get("data"))])

        elif op == "MULTI_CALCULATION":
            ws_sum.append(["Filename", "Worksheet", "Column", "Included Records", "Blank/Invalid", "Total", "Average", "Min", "Max"])
            for pf in payload.get("per_file") or []:
                ws_sum.append([
                    pf.get("filename"), pf.get("worksheet"), pf.get("column"),
                    pf.get("record_count"), pf.get("invalid_or_blank_count"),
                    pf.get("total_formatted"), pf.get("average_formatted"),
                    pf.get("min_formatted"), pf.get("max_formatted"),
                ])
            if payload.get("combined_total_formatted") is not None:
                ws_sum.append(["COMBINED TOTAL", "-", "-", "-", "-", payload.get("combined_total_formatted"), "-", "-", "-"])

        else:
            ws_sum.append(["Field", "Value"])
            for k, v in payload.items():
                if not isinstance(v, (list, dict)):
                    ws_sum.append([str(k), str(v)])

        upload_dir = getattr(settings, "UPLOAD_DIR", os.path.join(os.getcwd(), "data", "uploads"))
        out_dir = os.path.join(os.path.dirname(upload_dir), "generated")
        os.makedirs(out_dir, exist_ok=True)
        file_id = f"xl_dyn_{uuid.uuid4().hex[:10]}"
        safe_title = re.sub(r"[^a-zA-Z0-9_\-]+", "_", export_title)[:36] or "Export"
        out_filename = f"{safe_title}.xlsx"
        out_path = os.path.join(out_dir, f"{file_id}_{out_filename}")
        wb.save(out_path)

        file_meta = {
            "file_id": file_id,
            "filename": out_filename,
            "file_path": out_path,
            "download_url": f"/api/company/files/{file_id}/download",
            "role_required": "EMPLOYEE",
        }
        try:
            from backend.app.services.company_ai_service import company_ai_service
            company_ai_service._generated_files_db[file_id] = file_meta
        except Exception:
            pass
        return file_meta


dynamic_excel_service = DynamicExcelService()

