"""Factsheet Mapper (Stage 5).

Maps Gemma-selected concise summaries + authoritative retrieved evidence
into the exact 12 sections and fields of the Bank of Baroda reference template
(REFERENCE_SECTIONS). Never dumps full 11-dimension outputs.
"""

import re
from typing import Any, Dict, List, Optional
from backend.app.services.factsheet.factsheet_data_retriever import (
    FactsheetDataRetriever,
    NOT_FOUND_TEXT,
    _is_missing,
)
from backend.app.services.factsheet.factsheet_reference_template import REFERENCE_SECTIONS


def _dedupe_list(items: List[str], limit: int = 12) -> List[str]:
    seen = set()
    out = []
    for item in items:
        s = re.sub(r"\s+", " ", str(item).strip())
        if not s or _is_missing(s):
            continue
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
            if len(out) >= limit:
                break
    return out


def _gemma_entry_to_fact(entry: Any, fallback: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Converts a Gemma field entry ({v, pg, src} or str) into a normalized fact, falling back cleanly."""
    g_val = None
    g_pg = None
    g_src = None
    if isinstance(entry, dict):
        g_val = entry.get("v") or entry.get("summary") or entry.get("value")
        g_pg = entry.get("pg") or entry.get("source_page")
        g_src = entry.get("src") or entry.get("source_dimension")
    elif isinstance(entry, str):
        g_val = entry

    fb_val = fallback.get("value") if fallback else None
    fb_pg = fallback.get("source_page") if fallback else None
    fb_src = fallback.get("source") if fallback else None

    if not _is_missing(g_val):
        out = {
            "value": str(g_val).strip(),
            "original_value": fb_val if not _is_missing(fb_val) else str(g_val).strip(),
            "source_page": g_pg if isinstance(g_pg, int) and g_pg > 0 else fb_pg,
            "source": g_src or fb_src or "Gemma + 11-Dimension Intelligence",
            "status": "VERIFIED",
        }
        if not _is_missing(fb_val):
            out["secondary_value"] = fb_val
        return out

    if not _is_missing(fb_val):
        return {
            "value": str(fb_val).strip(),
            "original_value": str(fb_val).strip(),
            "source_page": fb_pg,
            "source": fb_src or "11-Dimension Intelligence",
            "status": "VERIFIED",
        }

    return {
        "value": NOT_FOUND_TEXT,
        "original_value": NOT_FOUND_TEXT,
        "source_page": None,
        "source": None,
        "status": "NOT_FOUND",
    }


def _pick(primary: Optional[Dict[str, Any]], fallback: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if primary and not _is_missing(primary.get("value")):
        out = dict(primary)
        if fallback and not _is_missing(fallback.get("value")):
            out["secondary_value"] = fallback["value"]
            if not out.get("source_page") and fallback.get("source_page"):
                out["source_page"] = fallback["source_page"]
        return out
    if fallback and not _is_missing(fallback.get("value")):
        return dict(fallback)
    return None


class FactsheetMapper:
    """Maps Gemma-selected + retrieved bundle into the exact 12 Bank of Baroda sections."""

    def map_to_12_sections(
        self,
        bundle: Dict[str, Any],
        gemma_selection: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        dims = bundle.get("dimensions", {})
        f25 = bundle.get("fields_25", {})
        meta = bundle.get("meta", {})
        g_sel = gemma_selection or {}
        b1 = g_sel.get("batch1") if isinstance(g_sel.get("batch1"), dict) else {}
        b2 = g_sel.get("batch2") if isinstance(g_sel.get("batch2"), dict) else {}

        ov = dims.get("overview", {})
        el = dims.get("eligibility", {})
        ts = dims.get("technical_scope", {})
        cf = dims.get("commercial_financial", {})
        cl = dims.get("contractual_legal", {})
        rc = dims.get("risks_and_contradictions", {})
        bs = dims.get("bid_strategy", {})
        R = FactsheetDataRetriever

        # Authoritative fallback facts per reference field
        fb_sec1 = {
            "Department": _pick(R.dim_fact(ov, "department_organization"), R.f25_fact(f25, "department_organization")),
            "Zone": _pick(R.f25_fact(f25, "state"), R.dim_fact(ov, "project_location")),
            "Tender Title": _pick(R.dim_fact(ov, "tender_title"), R.f25_fact(f25, "bid_title")),
            "Tender Type": _pick(R.dim_fact(ov, "tender_category"), R.f25_fact(f25, "category")),
            "Tender Reference No.": _pick(R.dim_fact(ov, "tender_reference_number"), R.f25_fact(f25, "tender_id")),
            "Tender Date": _pick(R.f25_fact(f25, "tender_publication_date"), R.dim_fact(ov, "tender_publishing_date", "tender_publishing_date_page")),
            "Project Value": _pick(R.dim_fact(ov, "estimated_project_value", "estimated_project_value_page"), R.f25_fact(f25, "estimated_tender_value")),
            "Contract Type": R.dim_fact(ov, "contract_type"),
            "Warranty + AMC": _pick(R.dim_fact(ov, "warranty_maintenance_period"), R.dim_fact(ts, "maintenance_and_amc_obligations")),
            "Bid System": R.dim_fact(ov, "tender_category"),
        }
        g_sec1 = b1.get("sec1") if isinstance(b1.get("sec1"), dict) else {}
        sec1_rows = [{"label": lbl, **_gemma_entry_to_fact(g_sec1.get(lbl), fb_sec1.get(lbl))} for lbl in REFERENCE_SECTIONS[0]["fields"]]

        # Section 2: Important Dates
        dl_start = R.f25_fact(f25, "document_download_start")
        dl_end = R.f25_fact(f25, "document_download_end")
        dl_combined = None
        if dl_start and dl_end:
            dl_combined = {"value": f"{dl_start['value']} – {dl_end['value']}", "source_page": dl_start.get("source_page") or dl_end.get("source_page"), "source": "25-Field Extraction"}
        elif dl_start or dl_end:
            dl_combined = dl_start or dl_end

        fb_sec2 = {
            "Tender Published": _pick(R.f25_fact(f25, "tender_publication_date"), R.dim_fact(ov, "tender_publishing_date", "tender_publishing_date_page")),
            "Tender Download": dl_combined,
            "Pre-Bid Query Submission": R.f25_fact(f25, "prebid_query_end"),
            "Pre-Bid Meeting": R.f25_fact(f25, "prebid_meeting_date"),
            "Bid Submission": _pick(R.f25_fact(f25, "bid_submission_end"), R.dim_fact(ov, "bid_submission_deadline", "bid_submission_deadline_page")),
            "Technical Bid Opening": _pick(R.f25_fact(f25, "technical_bid_opening_date"), R.dim_fact(ov, "bid_opening_date", "bid_opening_date_page")),
            "Financial Bid Opening": _pick(R.f25_fact(f25, "financial_bid_opening_date"), R.dim_fact(cf, "financial_bid_opening_date", "financial_bid_opening_page")),
        }
        g_sec2 = b1.get("sec2") if isinstance(b1.get("sec2"), dict) else {}
        sec2_rows = [{"label": lbl, **_gemma_entry_to_fact(g_sec2.get(lbl), fb_sec2.get(lbl))} for lbl in REFERENCE_SECTIONS[1]["fields"]]

        # Section 3: Tender Value
        fb_sec3 = {
            "Estimated Value": _pick(R.dim_fact(cf, "estimated_value", "estimated_value_page"), R.f25_fact(f25, "estimated_tender_value")),
            "EMD": _pick(R.dim_fact(cf, "emd_amount", "emd_page"), R.f25_fact(f25, "bid_emd_value")),
            "Performance Bank Guarantee": _pick(R.dim_fact(cf, "performance_bank_guarantee_pbg"), R.dim_fact(cf, "security_deposit", "security_deposit_page")),
            "Bid Validity": R.dim_fact(cf, "price_validity_period"),
        }
        g_sec3 = b1.get("sec3") if isinstance(b1.get("sec3"), dict) else {}
        sec3_rows = [{"label": lbl, **_gemma_entry_to_fact(g_sec3.get(lbl), fb_sec3.get(lbl))} for lbl in REFERENCE_SECTIONS[2]["fields"]]

        # Section 4: Scope of Work (concise bullets only)
        g_sec4 = b2.get("sec4") if isinstance(b2.get("sec4"), list) else []
        scope_bullets = _dedupe_list([str(x) for x in g_sec4], limit=12)
        if not scope_bullets:
            raw_scope = []
            for item in (ts.get("scope_items") or [])[:10]:
                if isinstance(item, dict) and not _is_missing(item.get("description")):
                    raw_scope.append(str(item["description"]).strip()[:140])
            if not raw_scope and not _is_missing(ov.get("scope_of_work_summary")):
                raw_scope.append(str(ov["scope_of_work_summary"]).strip()[:200])
            scope_bullets = _dedupe_list(raw_scope, limit=10)

        # Section 5: Areas Covered (Region | Coverage table)
        g_sec5 = b1.get("sec5") if isinstance(b1.get("sec5"), list) else []
        area_rows = []
        for row in g_sec5[:10]:
            if isinstance(row, dict) and not _is_missing(row.get("region") or row.get("coverage")):
                area_rows.append({
                    "region": str(row.get("region") or NOT_FOUND_TEXT).strip(),
                    "coverage": str(row.get("coverage") or row.get("region") or NOT_FOUND_TEXT).strip(),
                })
        if not area_rows:
            st = R.f25_fact(f25, "state")
            loc = _pick(R.dim_fact(ov, "project_location"), R.f25_fact(f25, "customer_address"))
            if st or loc:
                area_rows.append({
                    "region": st["value"] if st else "Project Region",
                    "coverage": loc["value"] if loc else (st["value"] if st else NOT_FOUND_TEXT),
                })

        # Section 6: Contract Period
        g_sec6 = b1.get("sec6") if isinstance(b1.get("sec6"), dict) else {}
        fb_init = _pick(R.dim_fact(cl, "contract_duration"), R.dim_fact(ov, "contract_duration"))
        fb_deliv = _pick(R.dim_fact(cl, "delivery_obligations"), R.dim_fact(ov, "delivery_implementation_period"))
        contract_period = {
            "initial_contract": g_sec6.get("Initial Contract") if not _is_missing(g_sec6.get("Initial Contract")) else (fb_init["value"] if fb_init else (fb_deliv["value"] if fb_deliv else NOT_FOUND_TEXT)),
            "extendable": g_sec6.get("Extendable") if not _is_missing(g_sec6.get("Extendable")) else NOT_FOUND_TEXT,
            "maximum_period": g_sec6.get("Maximum Period") if not _is_missing(g_sec6.get("Maximum Period")) else NOT_FOUND_TEXT,
            "note": g_sec6.get("note") if not _is_missing(g_sec6.get("note")) else "",
        }

        # Section 7: Award Criteria
        g_sec7 = b2.get("sec7") if isinstance(b2.get("sec7"), list) else []
        award_bullets = _dedupe_list([str(x) for x in g_sec7], limit=6)
        if not award_bullets:
            fb_award = []
            if not _is_missing(el.get("annual_turnover_requirement")):
                fb_award.append(f"Turnover: {str(el['annual_turnover_requirement']).strip()[:120]}")
            if not _is_missing(el.get("similar_work_experience")):
                fb_award.append(f"Experience: {str(el['similar_work_experience']).strip()[:120]}")
            if not _is_missing(el.get("summary_assessment")):
                fb_award.append(str(el["summary_assessment"]).strip()[:140])
            award_bullets = _dedupe_list(fb_award, limit=6)

        # Section 08: Performance Guarantee
        g_sec8 = b1.get("sec8") if isinstance(b1.get("sec8"), dict) else {}
        fb_pbg = _pick(R.dim_fact(cf, "performance_bank_guarantee_pbg"), R.dim_fact(cf, "security_deposit", "security_deposit_page"))
        fb_sub = R.dim_fact(cl, "agreement_requirements")
        sec8_rows = [
            {"label": "Amount", **_gemma_entry_to_fact(g_sec8.get("Amount"), fb_pbg)},
            {"label": "Validity", **_gemma_entry_to_fact(g_sec8.get("Validity"), None)},
            {"label": "Submission", **_gemma_entry_to_fact(g_sec8.get("Submission"), fb_sub)},
        ]

        # Section 09: Bid Validity
        g_sec9 = b1.get("sec9")
        fb_bv = R.dim_fact(cf, "price_validity_period")
        bid_validity_val = str(g_sec9).strip() if not _is_missing(g_sec9) else (fb_bv["value"] if fb_bv else NOT_FOUND_TEXT)

        # Section 10: Warranty
        g_sec10 = b1.get("sec10") if isinstance(b1.get("sec10"), list) else []
        warranty_bullets = _dedupe_list([str(x) for x in g_sec10], limit=8)
        if not warranty_bullets:
            fb_w = []
            if not _is_missing(ov.get("warranty_maintenance_period")):
                fb_w.append(str(ov["warranty_maintenance_period"]).strip())
            if not _is_missing(ts.get("maintenance_and_amc_obligations")):
                fb_w.append(str(ts["maintenance_and_amc_obligations"]).strip()[:140])
            if not _is_missing(ts.get("sla_requirements")):
                fb_w.append(str(ts["sla_requirements"]).strip()[:140])
            warranty_bullets = _dedupe_list(fb_w, limit=6)

        # Section 11: Risk Points (concise critical bullets)
        g_sec11 = b2.get("sec11") if isinstance(b2.get("sec11"), list) else []
        risk_bullets: List[Dict[str, Any]] = []
        for rk in g_sec11[:8]:
            if isinstance(rk, dict) and not _is_missing(rk.get("text")):
                risk_bullets.append({
                    "text": str(rk["text"]).strip(),
                    "level": rk.get("lvl") or "High",
                    "source_page": rk.get("pg"),
                })
            elif isinstance(rk, str) and not _is_missing(rk):
                risk_bullets.append({"text": rk.strip(), "level": "High", "source_page": None})
        if not risk_bullets:
            for r in (rc.get("risks") or [])[:6]:
                if isinstance(r, dict) and not _is_missing(r.get("description")):
                    risk_bullets.append({
                        "text": f"{r.get('risk_title', 'Risk')}: {str(r['description']).strip()[:140]}",
                        "level": r.get("risk_level") or "High",
                        "source_page": r.get("source_page"),
                    })
            for c in (rc.get("contradictions_found") or [])[:3]:
                if not _is_missing(c):
                    risk_bullets.append({"text": f"Contradiction: {str(c).strip()[:140]}", "level": "Critical", "source_page": None})

        # Section 12: Opportunity Assessment
        g_sec12 = b2.get("sec12") if isinstance(b2.get("sec12"), dict) else {}
        headline = g_sec12.get("headline") if not _is_missing(g_sec12.get("headline")) else (
            f"{bs.get('recommendation')}: {bs.get('recommendation_rationale')}"
            if not _is_missing(bs.get("recommendation")) else NOT_FOUND_TEXT
        )
        attn_list = _dedupe_list(
            [str(x) for x in (g_sec12.get("attention") or [])]
            or [str(x) for x in (bs.get("recommended_next_steps") or [])]
            or [str(x) for x in (bs.get("prebid_clarification_questions") or [])],
            limit=5,
        )

        return {
            "meta": {
                **meta,
                "gemma_used": bool(g_sel.get("gemma_used")),
            },
            "sections": {
                "section_1_tender_overview": {"number": "1", "title": "Tender Overview", "columns": ["Particular", "Details"], "rows": sec1_rows},
                "section_2_important_dates": {"number": "2", "title": "Important Dates", "columns": ["Activity", "Date"], "rows": sec2_rows},
                "section_3_tender_value": {"number": "3", "title": "Tender Value", "columns": ["Particular", "Amount"], "rows": sec3_rows},
                "section_4_scope_of_work": {"number": "4", "title": "Scope of Work", "intro": "Selected bidder shall provide:", "bullets": scope_bullets},
                "section_5_areas_covered": {"number": "5", "title": "Areas Covered", "intro": "The contract covers the following locations/regions:", "columns": ["Region", "Coverage"], "rows": area_rows},
                "section_6_contract_period": {"number": "6", "title": "Contract Period", **contract_period},
                "section_7_award_criteria": {"number": "7", "title": "Award Criteria", "intro": "The Tendering Authority shall determine:", "bullets": award_bullets},
                "section_8_performance_guarantee": {"number": "08", "title": "Performance Guarantee", "columns": ["Requirement", "Details"], "rows": sec8_rows},
                "section_9_bid_validity": {"number": "09", "title": "Bid Validity", "value": bid_validity_val},
                "section_10_warranty": {"number": "10", "title": "Warranty", "intro": "Supplier shall provide:", "bullets": warranty_bullets},
                "section_11_risk_points": {"number": "11", "title": "Risk Points", "bullets": risk_bullets},
                "section_12_opportunity_assessment": {"number": "12", "title": "Opportunity Assessment", "headline": str(headline).strip(), "attention_areas": attn_list},
            },
        }
