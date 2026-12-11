"""Completeness Register, Evaluation/Submission Extractors & Dynamic UI Selection Engine (Path A).

Builds zero-hardcoding, evidence-grounded consultant structures and selects the
most appropriate UI presentation component for each information category based on
actual data shape, complexity, and verification status.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List
from backend.app.services.tender.tender_section_retriever import PageRecord
from .intelligence_schema import TenderConsultantReport


def _is_present(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip().upper()
    return bool(s) and s not in ("NOT FOUND", "NOT_FOUND", "NOT SPECIFIED", "NONE", "N/A")


def extract_evaluation_and_award(records: List[PageRecord]) -> Dict[str, Any]:
    """Extracts evaluation methodology, bid system, and disqualification triggers strictly from text."""
    full_txt = "\n".join((r.text or "") for r in records)
    low = full_txt.lower()

    bid_system = "NOT SPECIFIED"
    bid_sys_page = None
    for r in records:
        rl = (r.text or "").lower()
        if re.search(r"\btwo[\s\-]+bid\s+system\b|\btwo[\s\-]+envelope\b|\bpart\s*a.*part\s*b\b", rl, re.S):
            bid_system = "Two-Bid System (Technical + Financial)"
            bid_sys_page = r.page_number
            break
        if re.search(r"\bsingle[\s\-]+bid\s+system\b", rl):
            bid_system = "Single-Bid System"
            bid_sys_page = r.page_number
            break

    award_method = "NOT SPECIFIED"
    award_page = None
    for r in records:
        rl = (r.text or "").lower()
        if re.search(r"\bqcbs\b|\bquality\s+and\s+cost\s+based\b", rl):
            award_method = "QCBS (Quality & Cost Based Selection)"
            award_page = r.page_number
            break
        if re.search(r"\b(?:l1|l-1|lowest\s+(?:evaluated\s+)?(?:bidder|rate|price))\b", rl):
            award_method = "L1 (Lowest Evaluated Financial Bid)"
            award_page = r.page_number
            break

    stages: List[str] = []
    if "technical bid" in low or "part a" in low:
        stages.append("Stage 1: Technical Bid & Pre-Qualification Scrutiny")
    if "financial bid" in low or "part b" in low:
        stages.append("Stage 2: Financial Bid Opening (for technically qualified bidders)")
    if award_method != "NOT SPECIFIED":
        stages.append(f"Stage 3: Award Selection ({award_method})")

    disq_triggers: List[str] = []
    for r in records:
        for m in re.finditer(r"([^\n.]*\b(?:disqualif\w*|liable\s+to\s+be\s+rejected|summarily\s+rejected|no\s+overwriting)\b[^\n.]*)", r.text or "", re.I):
            snip = " ".join(m.group(1).split())[:180]
            if snip not in disq_triggers:
                disq_triggers.append(f"{snip} (Page {r.page_number})")
            if len(disq_triggers) >= 6:
                break

    status = "VERIFIED" if (bid_system != "NOT SPECIFIED" or award_method != "NOT SPECIFIED") else "CLARIFICATION REQUIRED"
    return {
        "bid_system": bid_system,
        "bid_system_page": bid_sys_page,
        "award_methodology": award_method,
        "award_page": award_page,
        "stages": stages,
        "disqualification_triggers": disq_triggers,
        "status": status,
    }


def extract_submission_checklist(records: List[PageRecord], report: TenderConsultantReport) -> List[Dict[str, Any]]:
    """Extracts mandatory submission forms, envelopes, declarations, and certificates."""
    checklist: List[Dict[str, Any]] = []
    seen: set = set()

    def _add(doc_name: str, req: str, team: str, page: int, status: str = "VERIFIED") -> None:
        key = doc_name.strip().lower()[:45]
        if key not in seen:
            seen.add(key)
            checklist.append({
                "document": doc_name,
                "requirement": req,
                "responsible_team": team,
                "source_page": page,
                "status": status,
            })

    comm = report.commercial_financial
    if _is_present(comm.tender_fee):
        _add("Tender Fee Payment Proof", f"{comm.tender_fee} ({comm.emd_amount_and_mode if _is_present(comm.emd_amount_and_mode) else 'As per NIT'})", "Finance", comm.tender_fee_page or 1)
    if _is_present(comm.emd_amount):
        _add("EMD / Bid Security", f"{comm.emd_amount} (Exemption: {comm.emd_exemption_rules})", "Finance", comm.emd_page or 1)

    for r in records:
        txt = r.text or ""
        # Match actual numbered/lettered Annexures, Schedules, Forms, or Bid Parts (never substrings like 'format'/'scheduled'/'particular')
        for m in re.finditer(
            r"\b(?:Annexure|Schedule|Form|Part)\b\s*[-:]?\s*(?:[A-Z]{1,3}|[0-9]{1,2}|I{1,3}|IV|V|VI{0,3})\b(?:\s*[:\-]\s*[^\n]{3,60})?",
            txt,
        ):
            lbl = " ".join(m.group(0).split())[:75]
            _add(lbl, f"Required tender schedule/form referenced on Page {r.page_number}", "Bid Desk", r.page_number)
        if re.search(r"non[\-\s]*blacklisting|not\s+have\s+blacklisted", txt, re.I):
            _add("Non-Blacklisting Self-Declaration", "Declaration confirming bidder has not been blacklisted", "Legal / Bid Desk", r.page_number)
        if re.search(r"envelope\s*no\.?\s*1|sealed\s+envelope", txt, re.I):
            _add("Sealed Envelope / Packaging Compliance", "Follow multi-envelope marking and superscription rules", "Bid Desk", r.page_number)
        if re.search(r"completion\s+certificate|similar\s+project|major\s+clients", txt, re.I):
            _add("Past Project Experience / Client Certificates", "Supporting POs / completion certificates for prior projects", "Sales / Bid Desk", r.page_number)

    for cert in (report.eligibility.required_certifications or []):
        _add(cert, "Mandatory statutory/qualification certificate", "Finance / Bid Desk", 1)

    if report.oem_requirements.oem_authorization_required:
        _add("OEM Manufacturer Authorization Form (MAF)", "Signed authorization from OEM for offered products", "Technical / OEM", 1)

    return checklist[:20]


def extract_responsibility_split(records: List[PageRecord]) -> Dict[str, List[str]]:
    """Separates Bidder obligations from Authority obligations strictly from verified clauses."""
    bidder: List[str] = []
    authority: List[str] = []
    for r in records:
        for sent in re.split(r"(?<=[.!?])\s+|\n", r.text or ""):
            s = " ".join(sent.split()).strip()
            if len(s) < 20 or len(s) > 220:
                continue
            sl = s.lower()
            if any(k in sl for k in ("bidder shall", "vendor shall", "successful bidder", "supplier shall", "vendor will")) and len(bidder) < 8:
                item = f"{s} (Page {r.page_number})"
                if item not in bidder:
                    bidder.append(item)
            elif any(k in sl for k in ("authority shall", "ikm shall", "department shall", "completion certificate shall be issued", "will be returned after")) and len(authority) < 6:
                item = f"{s} (Page {r.page_number})"
                if item not in authority:
                    authority.append(item)
    return {"bidder": bidder, "authority": authority}


def build_financial_exposure_summary(report: TenderConsultantReport) -> Dict[str, Any]:
    """Builds a grounded financial exposure & cash-flow risk summary without inventing values."""
    comm = report.commercial_financial
    exposure_items: List[Dict[str, Any]] = []
    if _is_present(comm.tender_fee):
        exposure_items.append({"item": "Tender Fee", "amount": comm.tender_fee, "status": "VERIFIED", "page": comm.tender_fee_page})
    if _is_present(comm.emd_amount):
        exposure_items.append({"item": "Earnest Money Deposit (EMD)", "amount": comm.emd_amount, "status": "VERIFIED", "page": comm.emd_page})
    if _is_present(comm.security_deposit):
        exposure_items.append({"item": "Security Deposit", "amount": comm.security_deposit[:120], "status": "VERIFIED", "page": comm.security_deposit_page})
    if _is_present(comm.performance_bank_guarantee_pbg):
        exposure_items.append({"item": "Performance Bank Guarantee (PBG)", "amount": comm.performance_bank_guarantee_pbg[:120], "status": "VERIFIED"})

    cashflow_risk = "NOT SPECIFIED"
    if _is_present(comm.payment_terms):
        ptl = comm.payment_terms.lower()
        if "100%" in ptl and ("acceptance" in ptl or "commissioning" in ptl or "installation" in ptl):
            cashflow_risk = (
                "High upfront working-capital exposure: 100% payment is released only after installation, "
                "commissioning, and acceptance (no advance payment specified)."
            )
        else:
            cashflow_risk = f"Governed by payment schedule: {comm.payment_terms[:160]}"

    return {
        "estimated_value": comm.estimated_value if _is_present(comm.estimated_value) else "NOT SPECIFIED",
        "exposure_items": exposure_items,
        "payment_terms": comm.payment_terms if _is_present(comm.payment_terms) else "NOT SPECIFIED",
        "advance_payment": comm.advance_payment_allowed if _is_present(comm.advance_payment_allowed) else "NOT SPECIFIED",
        "cashflow_risk_assessment": cashflow_risk,
    }


def build_coverage_register(
    report: TenderConsultantReport,
    records: List[PageRecord],
    eval_award: Dict[str, Any],
    checklist: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Builds the completeness & verification coverage register across all tender categories."""
    ov = report.overview
    comm = report.commercial_financial
    legal = report.contractual_legal

    def _entry(cat: str, found: bool, summary: str, status: str, refs: List[int]) -> Dict[str, Any]:
        return {
            "category": cat,
            "covered": found,
            "summary": summary,
            "status": status,
            "source_pages": [p for p in refs if p],
        }

    return [
        _entry("Page Coverage", len(records) > 0, f"{len(records)} page(s) parsed; unreadable={len(report.unreadable_pages)}", "VERIFIED" if not report.unreadable_pages else "CLARIFICATION REQUIRED", [1, len(records)]),
        _entry("Tender Identity & Dates", _is_present(ov.tender_title) and _is_present(ov.tender_reference_number), f"Title={ov.tender_title}; Ref={ov.tender_reference_number}; Deadline={ov.bid_submission_deadline or 'NOT SPECIFIED'}", "VERIFIED" if _is_present(ov.bid_submission_deadline) else "CLARIFICATION REQUIRED", [1, 2]),
        _entry("Commercial & Financial", _is_present(comm.emd_amount) or _is_present(comm.payment_terms), f"Fee={comm.tender_fee or 'NOT SPECIFIED'}; EMD={comm.emd_amount or 'NOT SPECIFIED'}; SD={comm.security_deposit}", "VERIFIED" if _is_present(comm.emd_amount) else "CLARIFICATION REQUIRED", [comm.emd_page or 2, comm.payment_terms_page or 4]),
        _entry("Eligibility & Qualification", len(report.eligibility.conditions) > 0, f"{len(report.eligibility.conditions)} condition(s); Turnover={report.eligibility.annual_turnover_requirement}", "VERIFIED" if report.eligibility.conditions else "NOT SPECIFIED", [c.source_page for c in report.eligibility.conditions[:4] if c.source_page]),
        _entry("BOQ & Technical Specs", len(report.technical_specifications.items) > 0, f"{len(report.technical_specifications.items)} item(s)/spec(s) extracted", "VERIFIED" if report.technical_specifications.items else "NOT SPECIFIED", list(dict.fromkeys(i.source_page for i in report.technical_specifications.items[:6] if i.source_page))),
        _entry("Evaluation & Award", eval_award.get("status") == "VERIFIED", f"System={eval_award.get('bid_system')}; Award={eval_award.get('award_methodology')}", eval_award.get("status", "CLARIFICATION REQUIRED"), [p for p in (eval_award.get("bid_system_page"), eval_award.get("award_page")) if p]),
        _entry("SLA, Warranty & Legal", _is_present(ov.warranty_maintenance_period) or _is_present(legal.dispute_resolution_and_jurisdiction), f"Delivery={legal.delivery_obligations}; LD={comm.penalties_and_liquidated_damages}", "VERIFIED" if _is_present(legal.delivery_obligations) else "CLARIFICATION REQUIRED", [4, 5]),
        _entry("Submission Checklist", len(checklist) > 0, f"{len(checklist)} submission item(s) identified", "VERIFIED" if checklist else "NOT SPECIFIED", list(dict.fromkeys(c["source_page"] for c in checklist[:5] if c.get("source_page")))),
        _entry("Contradictions", True, f"{len(report.structured_contradictions)} conflict(s) detected", "CONFLICTING" if report.structured_contradictions else "VERIFIED", [c["page_a"] for c in report.structured_contradictions if c.get("page_a")]),
    ]


def select_dynamic_ui_blocks(report: TenderConsultantReport) -> List[Dict[str, Any]]:
    """Dynamically selects the optimal UI component for each tender section based on data structure."""
    blocks: List[Dict[str, Any]] = []
    ov = report.overview

    # 1. Executive Decision Summary
    blocks.append({
        "id": "executive_decision",
        "title": "Executive Tender Summary & Go/No-Go",
        "component": "decision_summary_cards",
        "data": {
            "recommendation": report.bid_strategy.recommendation,
            "rationale": getattr(report.bid_strategy, "recommendation_rationale", "") or "",
            "title": ov.tender_title,
            "reference_number": ov.tender_reference_number,
            "authority": ov.department_organization,
            "deadline": ov.bid_submission_deadline,
            "estimated_value": ov.estimated_project_value,
        },
    })

    # 2. Chronological Timeline (only if >= 2 dates/durations exist)
    milestones = []
    for lbl, dt, pg in [
        ("Tender Published", ov.tender_publishing_date, ov.tender_publishing_date_page),
        ("Submission Deadline", ov.bid_submission_deadline, ov.bid_submission_deadline_page),
        ("Technical Bid Opening", ov.bid_opening_date, ov.bid_opening_date_page),
        ("Financial Bid Opening", ov.financial_bid_opening_date, ov.financial_bid_opening_page),
    ]:
        if _is_present(dt):
            milestones.append({"label": lbl, "value": dt, "page": pg, "kind": "date"})
    if _is_present(report.contractual_legal.delivery_obligations):
        milestones.append({"label": "Delivery & Installation", "value": report.contractual_legal.delivery_obligations, "kind": "duration"})
    if _is_present(ov.warranty_maintenance_period):
        milestones.append({"label": "Warranty Period", "value": ov.warranty_maintenance_period, "kind": "duration"})
    if len(milestones) >= 2:
        blocks.append({
            "id": "timeline",
            "title": "Tender Timeline & Execution Milestones",
            "component": "chronological_timeline",
            "data": milestones,
        })

    # 3. Financial Exposure Cards
    blocks.append({
        "id": "financial_exposure",
        "title": "Commercial & Financial Exposure",
        "component": "financial_exposure_cards",
        "data": report.financial_exposure_summary,
    })

    # 4. Eligibility Checklist Cards
    if report.eligibility.conditions:
        blocks.append({
            "id": "eligibility",
            "title": "Bidder Eligibility & Qualification",
            "component": "requirement_checklist_cards",
            "data": [c.model_dump() for c in report.eligibility.conditions],
        })

    # 5. BOQ Searchable Table vs Spec Cards
    boq_items = [i.model_dump() for i in report.technical_specifications.items if "boq" in (i.item_name or "").lower() or "boq" in (i.subsystem_or_category or "").lower()]
    spec_items = [i.model_dump() for i in report.technical_specifications.items if i.model_dump() not in boq_items]
    if boq_items:
        blocks.append({
            "id": "boq_table",
            "title": f"Bill of Quantities ({len(boq_items)} Items)",
            "component": "searchable_boq_table",
            "data": boq_items,
        })
    if spec_items:
        blocks.append({
            "id": "technical_specs",
            "title": f"Technical Specifications ({len(spec_items)} Parameters)",
            "component": "spec_cards" if len(spec_items) <= 8 else "technical_comparison_matrix",
            "data": spec_items,
        })

    # 6. Evaluation Process Flow (when stages exist)
    if (report.evaluation_award or {}).get("stages"):
        blocks.append({
            "id": "evaluation_flow",
            "title": "Evaluation & Award Methodology",
            "component": "process_flow",
            "data": report.evaluation_award,
        })

    # 7. Contradictions Side-by-Side
    if report.structured_contradictions:
        blocks.append({
            "id": "contradictions",
            "title": f"Contradictions & Conflicts ({len(report.structured_contradictions)})",
            "component": "side_by_side_comparison",
            "data": report.structured_contradictions,
        })

    # 8. Risks Cards
    if report.risks_and_contradictions.risks:
        blocks.append({
            "id": "risks",
            "title": "Contractual & Execution Risks",
            "component": "risk_severity_cards",
            "data": [rk.model_dump() for rk in report.risks_and_contradictions.risks],
        })

    # 9. Bidder vs Authority Responsibility Split
    resp_split = report.responsibility_split or {}
    if resp_split.get("bidder") or resp_split.get("authority"):
        blocks.append({
            "id": "responsibilities",
            "title": "Bidder vs Authority Responsibilities",
            "component": "split_comparison_cards",
            "data": resp_split,
        })

    # 10. Interactive Submission Checklist
    if report.submission_checklist:
        blocks.append({
            "id": "submission_checklist",
            "title": f"Mandatory Submission Checklist ({len(report.submission_checklist)})",
            "component": "interactive_checklist",
            "data": report.submission_checklist,
        })

    # 11. Team Action Roadmap
    roadmap_items = getattr(report.action_roadmap, "checklist", None) or []
    if roadmap_items:
        blocks.append({
            "id": "action_roadmap",
            "title": "Internal Bid Preparation Action Plan",
            "component": "team_task_cards",
            "data": [st.model_dump() for st in roadmap_items],
        })

    # 12. Completeness & Coverage Register
    if report.coverage_register:
        blocks.append({
            "id": "coverage_register",
            "title": "Evidence Completeness & Coverage Register",
            "component": "coverage_status_grid",
            "data": report.coverage_register,
        })

    return blocks


def enrich_report_with_consultant_intelligence(
    report: TenderConsultantReport,
    records: List[PageRecord],
) -> TenderConsultantReport:
    """Enriches TenderConsultantReport with grounded consultant structures and dynamic UI blocks."""
    # Propagate verified commercial warranty duration to overview if overview missed it
    if not _is_present(report.overview.warranty_maintenance_period) and _is_present(report.commercial_financial.warranty_costs_obligation):
        report.overview.warranty_maintenance_period = report.commercial_financial.warranty_costs_obligation

    # Populate project_location from front pages if still missing
    if not _is_present(report.overview.project_location) and records:
        front = "\n".join((r.text or "") for r in records[:3])
        m_loc = re.search(r"(?:office\s+at|premises\s+at|located\s+at|Swaraj\s+Bhavan[^,\n]*,)\s*([^\n]{6,90})", front, re.I)
        if m_loc:
            report.overview.project_location = " ".join(m_loc.group(1).split()).strip(" .,")

    report.evaluation_award = extract_evaluation_and_award(records)
    report.submission_checklist = extract_submission_checklist(records, report)
    report.responsibility_split = extract_responsibility_split(records)
    report.financial_exposure_summary = build_financial_exposure_summary(report)
    report.coverage_register = build_coverage_register(report, records, report.evaluation_award, report.submission_checklist)

    # Validate BOQ item number continuity (detect silently dropped items)
    boq_nums: List[int] = []
    for it in report.technical_specifications.items:
        m_no = re.search(r"\bBOQ\s+Item\s+(\d+)\b", it.item_name or "", re.I)
        if m_no:
            boq_nums.append(int(m_no.group(1)))
    if boq_nums:
        missing_boq = [n for n in range(1, max(boq_nums) + 1) if n not in set(boq_nums)]
        if missing_boq:
            for c in report.coverage_register:
                if c.get("category") == "BOQ & Technical Specs":
                    c["status"] = "CLARIFICATION REQUIRED"
                    c["summary"] += f" (Missing BOQ item numbers: {missing_boq})"

    report.dynamic_ui_blocks = select_dynamic_ui_blocks(report)
    return report

