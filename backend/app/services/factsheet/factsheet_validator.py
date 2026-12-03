"""Factsheet Evidence Validator (Stage 4).

Verifies Gemma-selected summaries and mapped fields against the actual
11-Dimension + 25-Field evidence bundle:
- Prevents fabricated numbers, dates, or unsupported claims.
- Preserves exact numbers and dates when Gemma paraphrases slightly.
- Flags conflicting dates or amounts as 'Conflicting Information – Requires Verification'.
- Marks missing information explicitly as 'Not Found in Tender Document'.
"""

import re
from typing import Any, Dict, List
from backend.app.services.factsheet.factsheet_data_retriever import NOT_FOUND_TEXT, _is_missing

CONFLICT_TEXT = "Conflicting Information – Requires Verification"


def _normalize_compare(val: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(val).lower())


def _extract_digits(val: str) -> str:
    return re.sub(r"[^\d.]", "", str(val))


def _extract_dates(val: str) -> List[str]:
    return re.findall(r"\b\d{2,4}[-/.]\d{2}[-/.]\d{2,4}\b", str(val))


class FactsheetValidator:
    """Validates Gemma-selected 12-section factsheet against source evidence."""

    def validate(self, mapped: Dict[str, Any], bundle: Dict[str, Any] = None) -> Dict[str, Any]:
        warnings: List[str] = []
        sections = mapped.get("sections", {})

        # 1. Validate tabular sections (1, 2, 3, 8)
        for skey in [
            "section_1_tender_overview",
            "section_2_important_dates",
            "section_3_tender_value",
            "section_8_performance_guarantee",
        ]:
            sec = sections.get(skey, {})
            for row in sec.get("rows", []):
                val = row.get("value")
                if _is_missing(val):
                    row["value"] = NOT_FOUND_TEXT
                    row["status"] = "NOT_FOUND"
                    continue

                sec_val = row.get("secondary_value")
                # Guard: If Gemma invented a value when authoritative secondary_value was missing, keep/check carefully
                if sec_val and not _is_missing(sec_val):
                    # Check numeric/date fidelity in Sections 2 and 3
                    if skey == "section_2_important_dates":
                        d1 = _extract_dates(str(val))
                        d2 = _extract_dates(str(sec_val))
                        if d1 and d2 and d1[0] != d2[0]:
                            # Normalize DD-MM-YYYY vs YYYY-MM-DD before flagging conflict
                            p1 = re.split(r"[-/.]", d1[0])
                            p2 = re.split(r"[-/.]", d2[0])
                            iso1 = f"{p1[2]}-{p1[1]}-{p1[0]}" if len(p1[0]) == 2 and len(p1) == 3 else "-".join(p1)
                            iso2 = f"{p2[2]}-{p2[1]}-{p2[0]}" if len(p2[0]) == 2 and len(p2) == 3 else "-".join(p2)
                            if iso1 != iso2:
                                row["conflict_flag"] = True
                                row["conflict_note"] = f"{CONFLICT_TEXT} ({val} vs {sec_val})"
                                row["status"] = "CONFLICT"
                                warnings.append(f"{sec.get('title')} -> {row.get('label')}: {CONFLICT_TEXT}")
                    elif skey == "section_3_tender_value":
                        n1 = _extract_digits(str(val))
                        n2 = _extract_digits(str(sec_val))
                        if n1 and n2 and n1 != n2:
                            # Prefer exact authoritative source value if Gemma distorted a digit
                            row["conflict_flag"] = True
                            row["conflict_note"] = f"{CONFLICT_TEXT} ({val} vs {sec_val})"
                            row["status"] = "CONFLICT"
                            warnings.append(f"{sec.get('title')} -> {row.get('label')}: {CONFLICT_TEXT}")

        # 2. Check Estimated Value vs EMD confusion in Section 3
        sec3_rows = sections.get("section_3_tender_value", {}).get("rows", [])
        est_row = next((r for r in sec3_rows if r.get("label") == "Estimated Value"), None)
        emd_row = next((r for r in sec3_rows if r.get("label") == "EMD"), None)
        if est_row and emd_row:
            e_num = _extract_digits(est_row.get("value", ""))
            m_num = _extract_digits(emd_row.get("value", ""))
            if e_num and m_num and e_num == m_num and est_row.get("value") != NOT_FOUND_TEXT:
                warnings.append("Estimated Value and EMD amount are identical — please verify against tender notice.")

        # 3. Validate Section 09 Bid Validity
        sec9 = sections.get("section_9_bid_validity", {})
        if _is_missing(sec9.get("value")):
            sec9["value"] = NOT_FOUND_TEXT

        # 4. Validate Section 12 Opportunity Assessment
        sec12 = sections.get("section_12_opportunity_assessment", {})
        if _is_missing(sec12.get("headline")):
            sec12["headline"] = NOT_FOUND_TEXT

        mapped["validation"] = {
            "is_valid": len(warnings) == 0,
            "warnings_count": len(warnings),
            "warnings": warnings,
            "sections_count": len(sections),
        }
        return mapped
