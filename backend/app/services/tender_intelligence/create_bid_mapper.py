"""Deterministic Python Mapper: 11-Dimension Report -> I-Bid Create Bid Fields.

Maps an already-generated TenderConsultantReport (11-Dimension Intelligence)
into the structured `create_bid_fields` dictionary expected by I-Bid's
CreateBids.php form.

Rules:
- Zero additional Gemma / LLM calls.
- Zero second extraction engine or RAG pipeline.
- Zero tender-specific hardcoding.
- Normalizes Indian currency strings (Crore, Lakh, comma-separated INR) to numeric strings.
- Normalizes dates/times into YYYY-MM-DD and optional HH:MM for datetime-local inputs.
- Leaves unavailable values empty ("") instead of inventing information.
- Flags cross-dimension conflicts safely.
"""

import re
from typing import Any, Dict, List, Optional, Tuple


INDIAN_STATES = [
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chandigarh",
    "Chhattisgarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Lakshadweep",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
]

_MISSING_TOKENS = {
    "",
    "not_found",
    "not found",
    "not specified",
    "not specified in document",
    "not found in tender document",
    "n/a",
    "none",
    "null",
    "will be intimated later",
    "to be intimated",
}


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    s = str(val).strip()
    return s.lower() in _MISSING_TOKENS


def _clean_text(val: Any) -> str:
    if _is_missing(val):
        return ""
    return re.sub(r"\s+", " ", str(val).strip())


def normalize_indian_currency(raw: Any) -> Tuple[str, str]:
    """Converts currency text (e.g. 'Rs. 3.16 Crore', '₹16,00,000.00 (Sixteen Lacs Only)') to numeric string.
    Returns (numeric_str, raw_str). Returns ('', '') if not parseable or <= 0.
    """
    raw_str = _clean_text(raw)
    if not raw_str:
        return "", ""

    lower = raw_str.lower()
    # Handle explicit "exempt" / "nil" for EMD
    if any(k in lower for k in ("exempt", "nil", "no emd", "not applicable")):
        return "0", raw_str

    # Strip parenthetical word descriptions like "(Sixteen Lacs Only)" before numeric+unit parsing
    # so words inside parentheses never multiply an already-expanded rupee figure.
    head_str = re.sub(r"\([^)]*\)", " ", raw_str).strip() or raw_str
    cleaned = head_str.replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(crore|crores|cr|lakh|lakhs|lac|lacs|thousand|k)?\b", cleaned, re.IGNORECASE)
    if not m:
        return "", raw_str

    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("crore", "crores", "cr"):
        num *= 10_000_000.0
    elif unit in ("lakh", "lakhs", "lac", "lacs"):
        num *= 100_000.0
    elif unit in ("thousand", "k"):
        num *= 1_000.0

    if num <= 0:
        return "", raw_str

    if abs(num - round(num)) < 1e-6:
        return str(int(round(num))), raw_str
    return f"{num:.2f}", raw_str


def normalize_date_and_time(raw: Any) -> Tuple[str, str]:
    """Extracts (YYYY-MM-DD, HH:MM) from tender date strings.
    Returns ('', '') if no valid date is found.
    """
    s = _clean_text(raw)
    if not s:
        return "", ""

    date_iso = ""
    # YYYY-MM-DD
    m_iso = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            date_iso = f"{y:04d}-{mo:02d}-{d:02d}"
    else:
        # DD-MM-YYYY or DD/MM/YYYY or DD.MM.YYYY
        m_dmy = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b", s)
        if m_dmy:
            d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
            if y < 100:
                y += 2000
            if 1 <= mo <= 12 and 1 <= d <= 31:
                date_iso = f"{y:04d}-{mo:02d}-{d:02d}"

    if not date_iso:
        return "", ""

    time_hhmm = ""
    m_time = re.search(r"\b(\d{1,2})(?::|\.)(\d{2})(?::\d{2})?\s*(AM|PM)?\b", s, re.IGNORECASE)
    if m_time:
        hh = int(m_time.group(1))
        mm = int(m_time.group(2))
        ampm = (m_time.group(3) or "").upper()
        if ampm == "PM" and hh < 12:
            hh += 12
        elif ampm == "AM" and hh == 12:
            hh = 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            time_hhmm = f"{hh:02d}:{mm:02d}"
    else:
        m_hr = re.search(r"\b(\d{1,2})\s*(AM|PM)\b", s, re.IGNORECASE)
        if m_hr:
            hh = int(m_hr.group(1))
            ampm = m_hr.group(2).upper()
            if ampm == "PM" and hh < 12:
                hh += 12
            elif ampm == "AM" and hh == 12:
                hh = 0
            if 0 <= hh <= 23:
                time_hhmm = f"{hh:02d}:00"

    return date_iso, time_hhmm


def match_indian_state(text: Any) -> str:
    s = _clean_text(text).lower()
    if not s:
        return ""
    for st in INDIAN_STATES:
        if st.lower() in s:
            return st
    if "new delhi" in s or "ncr" in s:
        return "Delhi"
    return ""


class CreateBidFieldMapper:
    """Maps structured 11-Dimension TenderConsultantReport into CreateBids.php fields."""

    @staticmethod
    def _field(
        value: str,
        source_dimension: str,
        source_page: Optional[int] = None,
        confidence: int = 88,
        raw_value: Optional[str] = None,
        time_value: str = "",
        conflict_note: str = "",
    ) -> Dict[str, Any]:
        is_found = bool(value)
        status = "conflict" if conflict_note else ("found" if is_found else "not_found")
        out: Dict[str, Any] = {
            "value": value,
            "source_dimension": source_dimension if is_found else "",
            "source_page": source_page if (is_found and isinstance(source_page, int) and source_page > 0) else None,
            "confidence": confidence if is_found else 0,
            "status": status,
        }
        if raw_value:
            out["raw_value"] = raw_value
        if time_value:
            out["time_value"] = time_value
        if conflict_note:
            out["conflict_note"] = conflict_note
        return out

    def map_report_to_create_bid_fields(self, report: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """Maps 11-dimension dict into canonical I-Bid Create Bid field keys."""
        r = report if isinstance(report, dict) else {}
        ov = r.get("overview") if isinstance(r.get("overview"), dict) else {}
        ts = r.get("technical_scope") if isinstance(r.get("technical_scope"), dict) else {}
        oem = r.get("oem_requirements") if isinstance(r.get("oem_requirements"), dict) else {}
        cf = r.get("commercial_financial") if isinstance(r.get("commercial_financial"), dict) else {}
        rc = r.get("risks_and_contradictions") if isinstance(r.get("risks_and_contradictions"), dict) else {}
        bs = r.get("bid_strategy") if isinstance(r.get("bid_strategy"), dict) else {}

        fields: Dict[str, Dict[str, Any]] = {}

        # 1. Bid Type (OEM vs Service)
        cat_txt = f"{_clean_text(ov.get('contract_type'))} {_clean_text(ov.get('tender_category'))} {_clean_text(ov.get('tender_title'))}".lower()
        bid_type = ""
        if "service" in cat_txt or "amc" in cat_txt or "maintenance" in cat_txt or "installation" in cat_txt or "system integrator" in cat_txt:
            bid_type = "Service"
        elif "oem" in cat_txt or oem.get("oem_authorization_required"):
            bid_type = "OEM"
        fields["bid_type"] = self._field(bid_type, "Overview / Technical Scope", confidence=82)

        # 2. Bid Title
        fields["bid_title"] = self._field(_clean_text(ov.get("tender_title")), "Overview", source_page=1, confidence=92)

        # 3. Department / Organization
        dept = _clean_text(ov.get("department_organization")) or _clean_text(ov.get("tender_inviting_authority"))
        fields["department_organization"] = self._field(dept, "Overview", source_page=1, confidence=90)

        # 4. State
        loc_blob = " ".join(filter(None, [
            _clean_text(ov.get("project_location")),
            _clean_text(ov.get("department_organization")),
            _clean_text(ov.get("sub_department_consignee")),
        ]))
        state_val = match_indian_state(loc_blob)
        fields["state"] = self._field(state_val, "Overview", confidence=86)

        # 5. Customer Name
        cust_name = (
            _clean_text(ov.get("end_user_beneficiary"))
            or _clean_text(ov.get("sub_department_consignee"))
            or _clean_text(ov.get("tender_inviting_authority"))
            or dept
        )
        fields["customer_name"] = self._field(cust_name, "Overview", confidence=85)

        # 6. Customer Address
        cust_addr = _clean_text(ov.get("project_location"))
        fields["customer_address"] = self._field(cust_addr, "Overview", confidence=82)

        # 7. Category
        cat_val = _clean_text(ov.get("tender_category")) or _clean_text(ov.get("contract_type"))
        fields["category"] = self._field(cat_val, "Overview", confidence=85)

        # 8. Tender ID
        tid_val = _clean_text(ov.get("tender_reference_number"))
        fields["tender_id"] = self._field(tid_val, "Overview", source_page=1, confidence=92)

        # 9. Estimated Tender Value (check conflict between Dim 1 and Dim 7)
        est_cf, est_cf_raw = normalize_indian_currency(cf.get("estimated_value"))
        est_ov, est_ov_raw = normalize_indian_currency(ov.get("estimated_project_value"))
        est_val = est_cf or est_ov
        est_raw = est_cf_raw or est_ov_raw
        est_page = cf.get("estimated_value_page") or ov.get("estimated_project_value_page")
        est_conflict = ""
        if est_cf and est_ov and est_cf != est_ov:
            est_conflict = f"Overview ({est_ov_raw}) differs from Commercial ({est_cf_raw})"
        fields["estimated_tender_value"] = self._field(
            est_val,
            "Commercial / Financial" if est_cf else "Overview",
            source_page=est_page,
            confidence=90,
            raw_value=est_raw,
            conflict_note=est_conflict,
        )

        # 10. Bid EMD Value (check conflict between Dim 1 and Dim 7)
        emd_cf, emd_cf_raw = normalize_indian_currency(cf.get("emd_amount") or cf.get("emd_amount_and_mode"))
        emd_ov, emd_ov_raw = normalize_indian_currency(ov.get("emd_value"))
        emd_val = emd_cf or emd_ov
        emd_raw = emd_cf_raw or emd_ov_raw
        emd_page = cf.get("emd_page") or ov.get("emd_page")
        emd_conflict = ""
        if emd_cf and emd_ov and emd_cf != emd_ov:
            emd_conflict = f"Overview ({emd_ov_raw}) differs from Commercial ({emd_cf_raw})"
        fields["bid_emd_value"] = self._field(
            emd_val,
            "Commercial / Financial" if emd_cf else "Overview",
            source_page=emd_page,
            confidence=90,
            raw_value=emd_raw,
            conflict_note=emd_conflict,
        )

        # 11. Dates from 11-Dimension Overview & Commercial
        pub_d, pub_t = normalize_date_and_time(ov.get("tender_publishing_date"))
        fields["tender_publication_date"] = self._field(
            pub_d, "Overview", source_page=ov.get("tender_publishing_date_page"), confidence=90, time_value=pub_t
        )

        sub_d, sub_t = normalize_date_and_time(ov.get("bid_submission_deadline"))
        fields["bid_submission_end"] = self._field(
            sub_d, "Overview", source_page=ov.get("bid_submission_deadline_page"), confidence=92, time_value=sub_t
        )

        open_d, open_t = normalize_date_and_time(ov.get("bid_opening_date"))
        fields["technical_bid_opening_date"] = self._field(
            open_d, "Overview", source_page=ov.get("bid_opening_date_page"), confidence=90, time_value=open_t
        )

        fin_raw = cf.get("financial_bid_opening_date") or ov.get("financial_bid_opening_date")
        fin_d, fin_t = normalize_date_and_time(fin_raw)
        fields["financial_bid_opening_date"] = self._field(
            fin_d,
            "Commercial / Financial" if cf.get("financial_bid_opening_date") else "Overview",
            source_page=cf.get("financial_bid_opening_page") or ov.get("financial_bid_opening_page"),
            confidence=88,
            time_value=fin_t,
        )

        # 12. Keywords for Summary (from Overview + Technical Scope)
        kw_parts: List[str] = []
        if not _is_missing(ov.get("scope_of_work_summary")):
            kw_parts.append(_clean_text(ov.get("scope_of_work_summary"))[:220])
        elif not _is_missing(ts.get("overview")):
            kw_parts.append(_clean_text(ts.get("overview"))[:220])
        for item in (ts.get("scope_items") or [])[:4]:
            if isinstance(item, dict) and not _is_missing(item.get("area")):
                kw_parts.append(_clean_text(item.get("area")))
        kw_str = "; ".join(dict.fromkeys([p for p in kw_parts if p]))
        fields["keywords_for_summary"] = self._field(kw_str, "Overview / Technical Scope", confidence=86)

        # 13. Remarks (from Overview + Bid Strategy)
        rem_parts: List[str] = []
        if not _is_missing(ov.get("overall_understanding")):
            rem_parts.append(_clean_text(ov.get("overall_understanding"))[:240])
        if not _is_missing(bs.get("recommendation")):
            rem_parts.append(f"AI Recommendation: {_clean_text(bs.get('recommendation'))}")
        if rc.get("contradictions_found"):
            rem_parts.append(f"Contradictions detected: {len(rc['contradictions_found'])}")
        fields["remarks"] = self._field(" | ".join(rem_parts), "Overview / Bid Strategy", confidence=85)

        return fields


create_bid_field_mapper = CreateBidFieldMapper()
