"""Dynamic, zero-hardcoding spreadsheet data profiling engine."""

import csv
import datetime
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple
import openpyxl
from loguru import logger


_DATE_RE = re.compile(
    r"^(?:\d{1,4}[-/]\d{1,2}[-/]\d{1,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4})$"
)
_CURR_RE = re.compile(r"^[₹$€£¥]?\s*-?\d[\d,]*(?:\.\d+)?\s*(?:INR|USD|EUR|GBP|CR|LAC|LAKH)?$", re.I)


def parse_decimal_value(val: Any) -> Optional[Decimal]:
    """Safely parses numeric/currency values into Decimal without losing precision."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        try:
            return Decimal(str(val))
        except InvalidOperation:
            return None
    s = str(val).strip()
    if not s or s.lower() in {"na", "n/a", "null", "none", "-", "--"}:
        return None
    cleaned = re.sub(r"[₹$€£¥,\s]", "", s)
    cleaned = re.sub(r"(?:INR|USD|EUR|GBP)$", "", cleaned, flags=re.I).strip()
    if not cleaned or cleaned in {"-", "."}:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_identifier(val: Any) -> str:
    """Safely normalizes an identifier for matching without stripping meaningful characters."""
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val)).strip().lower()
    s = str(val).strip()
    if s.endswith(".0") and s[:-2].lstrip("-").isdigit():
        s = s[:-2]
    return re.sub(r"\s+", " ", s).lower()


def normalize_date_str(val: Any) -> str:
    """Normalizes common date objects/strings to YYYY-MM-DD when unambiguous."""
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m-%d")
    s = str(val or "").strip()
    if not s:
        return ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%m-%y", "%d/%m/%y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s.lower()


def _infer_column_type(values: List[Any], col_name: str) -> str:
    non_empty = [v for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "empty"

    sample = non_empty[:200]
    date_hits = 0
    int_hits = 0
    dec_hits = 0
    curr_hits = 0
    bool_hits = 0

    for v in sample:
        if isinstance(v, bool):
            bool_hits += 1
            continue
        if isinstance(v, (datetime.datetime, datetime.date)):
            date_hits += 1
            continue
        sv = str(v).strip()
        if sv.lower() in {"true", "false", "yes", "no"}:
            bool_hits += 1
            continue
        if _DATE_RE.match(sv):
            date_hits += 1
            continue
        if re.match(r"^[₹$€£¥]", sv) or ("," in sv and _CURR_RE.match(sv)):
            if parse_decimal_value(sv) is not None:
                curr_hits += 1
                continue
        d = parse_decimal_value(v)
        if d is not None:
            if d == int(d) and "." not in sv:
                int_hits += 1
            else:
                dec_hits += 1

    n = len(sample)
    if date_hits / n >= 0.7:
        return "date"
    if bool_hits / n >= 0.8:
        return "boolean"
    if curr_hits / n >= 0.5:
        return "currency"
    if (int_hits + dec_hits + curr_hits) / n >= 0.75:
        # Check if numeric column is actually an identifier (e.g. long IDs, phone, ref numbers)
        cl = col_name.lower()
        if any(k in cl for k in ("id", "ref", "utr", "rrn", "txn", "num", "no", "code", "key", "sr", "sl")):
            return "identifier"
        if dec_hits == 0 and curr_hits == 0:
            return "integer"
        return "decimal"

    uniq_ratio = len({str(v).strip().lower() for v in sample}) / max(n, 1)
    cl = col_name.lower()
    if uniq_ratio >= 0.65 and any(k in cl for k in ("id", "ref", "utr", "rrn", "txn", "code", "key", "number", "no")):
        return "identifier"
    if uniq_ratio <= 0.35 and n >= 4:
        return "categorical"
    return "text"


class DynamicExcelProfiler:
    """Inspects any spreadsheet (.xlsx/.xlsm/.xls/.csv) and builds a reusable schema & data profile."""

    def load_workbook_sheets(self, file_path: str, max_rows_per_sheet: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
        """Loads all non-empty worksheets into {sheet_name: {headers, rows, header_row_index, total_rows}}."""
        if not file_path or not os.path.exists(file_path):
            raise FileNotFoundError(f"Spreadsheet not found: {file_path}")

        ext = os.path.splitext(file_path)[1].lower()
        raw_sheets: Dict[str, List[List[Any]]] = {}

        if ext == ".csv":
            with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                reader = csv.reader(f)
                rows = []
                for idx, r in enumerate(reader):
                    if max_rows_per_sheet and idx >= max_rows_per_sheet + 10:
                        break
                    rows.append(list(r))
                raw_sheets["Sheet1"] = rows
        elif ext in (".xlsx", ".xlsm"):
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    rows = []
                    for idx, r in enumerate(ws.iter_rows(values_only=True)):
                        if max_rows_per_sheet and idx >= max_rows_per_sheet + 10:
                            break
                        rows.append(list(r))
                    raw_sheets[sname] = rows
            finally:
                wb.close()
        elif ext == ".xls":
            try:
                import xlrd  # type: ignore
                book = xlrd.open_workbook(file_path)
                for sname in book.sheet_names():
                    sh = book.sheet_by_name(sname)
                    rows = []
                    limit = min(sh.nrows, (max_rows_per_sheet + 10) if max_rows_per_sheet else sh.nrows)
                    for r_idx in range(limit):
                        rows.append([sh.cell_value(r_idx, c_idx) for c_idx in range(sh.ncols)])
                    raw_sheets[sname] = rows
            except ImportError as ie:
                raise ValueError("Legacy .xls format requires xlrd; please save as .xlsx or install xlrd.") from ie
        else:
            raise ValueError(f"Unsupported spreadsheet format '{ext}'. Supported formats: .xlsx, .xlsm, .csv" + ("" if ext == ".xls" else "."))

        parsed_sheets: Dict[str, Dict[str, Any]] = {}
        for sname, raw_rows in raw_sheets.items():
            # Trim completely empty leading/trailing columns & blank rows
            non_blank_rows = [
                (r_idx + 1, r) for r_idx, r in enumerate(raw_rows)
                if any(c is not None and str(c).strip() != "" for c in r)
            ]
            if not non_blank_rows:
                continue

            # Detect header row: first row with >=2 non-empty cells (or max non-empty in first 10 rows)
            best_pos = 0
            best_score = -1
            for pos, (_, r) in enumerate(non_blank_rows[:10]):
                non_empty = [c for c in r if c is not None and str(c).strip() != ""]
                str_cells = sum(1 for c in non_empty if parse_decimal_value(c) is None and not isinstance(c, (datetime.date, datetime.datetime)))
                score = len(non_empty) * 2 + str_cells
                if score > best_score:
                    best_score = score
                    best_pos = pos

            header_excel_row, raw_header = non_blank_rows[best_pos]
            # Determine active column indices (ignore completely empty columns across header + sample rows)
            sample_slice = [r for _, r in non_blank_rows[best_pos : best_pos + 50]]
            max_cols = max((len(r) for r in sample_slice), default=0)
            active_cols: List[int] = []
            for c_i in range(max_cols):
                if any(c_i < len(r) and r[c_i] is not None and str(r[c_i]).strip() != "" for r in sample_slice):
                    active_cols.append(c_i)

            # Build unique, non-empty headers
            headers: List[str] = []
            seen_h: Dict[str, int] = {}
            for pos_i, c_i in enumerate(active_cols, 1):
                raw_h = raw_header[c_i] if c_i < len(raw_header) else None
                h = str(raw_h).strip() if raw_h is not None and str(raw_h).strip() else f"Column_{pos_i}"
                h = re.sub(r"\s+", " ", h)
                if h in seen_h:
                    seen_h[h] += 1
                    h = f"{h} ({seen_h[h]})"
                else:
                    seen_h[h] = 1
                headers.append(h)

            data_records: List[Dict[str, Any]] = []
            for excel_row_num, r in non_blank_rows[best_pos + 1 :]:
                row_dict: Dict[str, Any] = {"_row_num": excel_row_num}
                has_val = False
                for h_name, c_i in zip(headers, active_cols):
                    val = r[c_i] if c_i < len(r) else None
                    if val is not None and str(val).strip() != "":
                        has_val = True
                    row_dict[h_name] = val
                if has_val:
                    data_records.append(row_dict)

            parsed_sheets[sname] = {
                "sheet_name": sname,
                "header_row": header_excel_row,
                "headers": headers,
                "rows": data_records,
                "total_rows": len(data_records),
                "total_columns": len(headers),
            }

        return parsed_sheets

    def profile_workbook(self, file_path: str, filename: Optional[str] = None) -> Dict[str, Any]:
        """Builds a complete dynamic schema and data profile for every worksheet in a workbook."""
        fname = filename or os.path.basename(file_path)
        sheets_data = self.load_workbook_sheets(file_path)

        sheet_profiles: Dict[str, Dict[str, Any]] = {}
        for sname, sdata in sheets_data.items():
            headers = sdata["headers"]
            rows = sdata["rows"]
            n_rows = len(rows)

            col_profiles: List[Dict[str, Any]] = []
            candidate_ids: List[str] = []
            candidate_monetary: List[str] = []
            candidate_dates: List[str] = []
            candidate_status: List[str] = []

            for h in headers:
                vals = [r.get(h) for r in rows]
                non_null = [v for v in vals if v is not None and str(v).strip() != ""]
                missing_cnt = n_rows - len(non_null)
                norm_vals = [normalize_identifier(v) for v in non_null]
                uniq_cnt = len(set(norm_vals))
                uniq_ratio = uniq_cnt / max(len(non_null), 1)
                inferred = _infer_column_type(vals, h)

                hl = h.lower()
                is_id = inferred == "identifier" or (
                    uniq_ratio >= 0.80 and len(non_null) >= 2 and inferred in ("text", "integer")
                    and not any(w in hl for w in ("amount", "total", "price", "fee", "tax", "balance", "date", "status", "remark"))
                )
                is_money = inferred in ("currency", "decimal") or (
                    inferred == "integer" and any(k in hl for k in ("amount", "amt", "total", "price", "rate", "fee", "value", "balance", "debit", "credit", "paid", "fare", "cost"))
                )
                is_date = inferred == "date" or ("date" in hl and inferred != "empty")
                is_status = (
                    inferred in ("categorical", "text", "boolean")
                    and uniq_cnt <= 20
                    and any(k in hl for k in ("status", "state", "result", "outcome", "flag", "remarks"))
                )

                if is_id:
                    candidate_ids.append(h)
                if is_money:
                    candidate_monetary.append(h)
                if is_date:
                    candidate_dates.append(h)
                if is_status:
                    candidate_status.append(h)

                col_profiles.append({
                    "name": h,
                    "inferred_type": inferred,
                    "missing_count": missing_cnt,
                    "unique_count": uniq_cnt,
                    "uniqueness_ratio": round(uniq_ratio, 3),
                    "sample_values": [str(v) for v in non_null[:5]],
                    "is_candidate_id": is_id,
                    "is_candidate_monetary": is_money,
                    "is_candidate_date": is_date,
                    "is_candidate_status": is_status,
                })

            # Detect duplicate rows
            row_sigs = [tuple(str(r.get(h) or "").strip() for h in headers) for r in rows]
            dup_rows = len(row_sigs) - len(set(row_sigs))

            sheet_profiles[sname] = {
                "filename": fname,
                "worksheet_name": sname,
                "total_rows": n_rows,
                "total_columns": len(headers),
                "columns": headers,
                "column_profiles": col_profiles,
                "candidate_identifiers": candidate_ids,
                "candidate_monetary_fields": candidate_monetary,
                "candidate_date_fields": candidate_dates,
                "candidate_status_fields": candidate_status,
                "duplicate_row_count": dup_rows,
            }

        return {
            "filename": fname,
            "file_path": file_path,
            "worksheet_names": list(sheet_profiles.keys()),
            "worksheet_count": len(sheet_profiles),
            "sheets": sheet_profiles,
        }


dynamic_excel_profiler = DynamicExcelProfiler()
