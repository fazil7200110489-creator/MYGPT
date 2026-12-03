"""Evidence Reconciliation Stage for Experimental VLM Pipeline.

Maintains PyMuPDF native text, PyMuPDF structured tables, OCR text, and Qwen2-VL
visual understanding separately per page. Cross-checks numeric values and dates
to detect corroboration vs conflicts without silently overwriting original text.
"""

import re
from typing import Any, Dict, List


def _extract_tokens_for_match(val: str) -> List[str]:
    """Extracts normalized numeric/date tokens for cross-source corroboration."""
    s = re.sub(r"[,₹Rs.\s]+", "", str(val or ""), flags=re.IGNORECASE)
    return re.findall(r"\d{2,}", s)


class EvidenceReconciler:
    """Reconciles PyMuPDF native text/tables, OCR, and Qwen2-VL output per page."""

    def reconcile_pages(self, raw_pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        reconciled: List[Dict[str, Any]] = []
        for p in raw_pages:
            page_num = p["page_number"]
            native_text = p.get("native_text") or ""
            native_tables = p.get("native_tables") or []
            ocr_text = p.get("ocr_text") or ""
            qwen = p.get("qwen_output") or {}

            # Combined authoritative text baseline (native + structured tables + OCR)
            table_lines: List[str] = []
            for tbl in native_tables:
                hdrs = tbl.get("headers") or []
                if hdrs:
                    table_lines.append("| " + " | ".join(hdrs) + " |")
                    table_lines.append("|" + "|".join(["---"] * len(hdrs)) + "|")
                for row in tbl.get("rows") or []:
                    table_lines.append("| " + " | ".join(row) + " |")
            table_md = "\n".join(table_lines)

            baseline_blob = f"{native_text}\n{table_md}\n{ocr_text}".strip()
            baseline_compact = re.sub(r"[,₹\s]+", "", baseline_blob).lower()

            agreed_items: List[Dict[str, Any]] = []
            conflicts: List[Dict[str, Any]] = []
            visual_only: List[Dict[str, Any]] = []

            # Reconcile financial values
            for fv in qwen.get("financial_values") or []:
                val_str = str(fv.get("value") or fv if isinstance(fv, dict) else fv)
                toks = _extract_tokens_for_match(val_str)
                if not toks:
                    continue
                if all(t in baseline_compact for t in toks):
                    agreed_items.append({"type": "financial", "item": fv, "page": page_num})
                elif baseline_compact:
                    conflicts.append({
                        "type": "financial",
                        "page": page_num,
                        "qwen_claim": fv,
                        "reason": "Numeric value from Qwen2-VL not corroborated verbatim in PyMuPDF/OCR text on this page.",
                    })
                else:
                    visual_only.append({"type": "financial", "item": fv, "page": page_num})

            # Reconcile dates & times
            for dt in qwen.get("dates_and_times") or []:
                if isinstance(dt, dict):
                    d_str = str(dt.get("date") or "")
                    t_str = str(dt.get("time") or "")
                else:
                    d_str, t_str = str(dt), ""
                d_toks = _extract_tokens_for_match(d_str)
                if not d_toks:
                    continue
                date_ok = all(t in baseline_compact for t in d_toks)
                time_toks = _extract_tokens_for_match(t_str)
                time_ok = (not time_toks) or all(t in baseline_compact for t in time_toks)
                if date_ok and time_ok:
                    agreed_items.append({"type": "date_time", "item": dt, "page": page_num})
                elif baseline_compact:
                    conflicts.append({
                        "type": "date_time",
                        "page": page_num,
                        "qwen_claim": dt,
                        "reason": "Date or time from Qwen2-VL differs from or is absent in PyMuPDF/OCR text on this page.",
                    })
                else:
                    visual_only.append({"type": "date_time", "item": dt, "page": page_num})

            if conflicts or not p.get("qwen_ok"):
                conflict_status = "CONFLICT" if conflicts else "NATIVE_ONLY"
                review_status = "NEEDS_REVIEW"
            elif visual_only and not agreed_items:
                conflict_status = "VISUAL_ONLY"
                review_status = "NEEDS_REVIEW"
            elif agreed_items:
                conflict_status = "AGREED"
                review_status = "VERIFIED"
            else:
                conflict_status = "AGREED" if baseline_compact else "NATIVE_ONLY"
                review_status = str(qwen.get("review_status") or "VERIFIED")

            reconciled.append({
                "pdf_hash": p["pdf_hash"],
                "page_number": page_num,
                "native_text": native_text,
                "native_tables": native_tables,
                "table_markdown": table_md,
                "ocr_text": ocr_text,
                "qwen_output": qwen,
                "qwen_ok": p.get("qwen_ok", False),
                "agreed_items": agreed_items,
                "conflicts": conflicts,
                "visual_only": visual_only,
                "conflict_status": conflict_status,
                "review_status": review_status,
                "confidence": float(qwen.get("confidence") or (0.85 if review_status == "VERIFIED" else 0.45)),
            })

        return reconciled

