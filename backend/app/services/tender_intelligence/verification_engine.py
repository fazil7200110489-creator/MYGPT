"""Deterministic Verification Engine & Gemma Report Grounding for MYGPT.

Pure Python verification pass (zero extra LLM, zero duplicate RAG/evidence store)
that cross-checks extracted 11-Dimension facts against PageRecord sources and
CanonicalEvidenceStore, detects cross-page conflicts, prevents Gemma from
overwriting verified facts, and generates evidence-backed pre-bid queries.
"""

from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from loguru import logger

from backend.app.services.tender.tender_section_retriever import PageRecord, TenderDocumentIndex
from .intelligence_schema import TenderConsultantReport, TenderEvidenceCitation


_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_GENERIC_PREBID_PREFIXES = (
    "clarify milestone acceptance timeline from the date of physical delivery",
    "clarify whether equivalent certifications are acceptable for technical compliance",
)


def parse_tender_date_with_status(date_str: Optional[str]) -> Tuple[Optional[datetime], str, Optional[str]]:
    """Parses tender dates without guessing ambiguous numeric or partial formats.

    Returns (parsed_datetime, status, reason) where status is
    'VERIFIED', 'NEEDS_REVIEW', or 'NOT_FOUND'.
    """
    if not date_str or not date_str.strip():
        return None, "NOT_FOUND", "Empty date string"
    clean = re.sub(r"\s+", " ", date_str.strip())
    if clean.upper() in ("NOT FOUND", "NOT_FOUND", "NONE", "N/A", "NOT SPECIFIED"):
        return None, "NOT_FOUND", "Date not found"

    if re.search(r"\b(to be intimated|will be notified|to be announced|tbd|as per portal|corrigendum)\b", clean, re.I):
        return None, "NEEDS_REVIEW", f"Uncertain/placeholder date '{clean}'; original text preserved"

    # 1. Text-month dates are unambiguous (e.g., 22-Sep-2026, 14 March 2025, Sep 22, 2026)
    m_txt1 = re.search(
        r"\b(\d{1,2})[\s\-/]*(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[,\s\-/]*(\d{4})\b",
        clean,
        re.I,
    )
    if m_txt1:
        d = int(m_txt1.group(1))
        m = _MONTH_MAP.get(m_txt1.group(2).lower(), 0)
        y = int(m_txt1.group(3))
        if m:
            try:
                return datetime(y, m, d), "VERIFIED", None
            except ValueError:
                return None, "NEEDS_REVIEW", f"Invalid calendar date '{clean}'"

    m_txt2 = re.search(
        r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2})[,\s]+(\d{4})\b",
        clean,
        re.I,
    )
    if m_txt2:
        m = _MONTH_MAP.get(m_txt2.group(1).lower(), 0)
        d = int(m_txt2.group(2))
        y = int(m_txt2.group(3))
        if m:
            try:
                return datetime(y, m, d), "VERIFIED", None
            except ValueError:
                return None, "NEEDS_REVIEW", f"Invalid calendar date '{clean}'"

    # 2. ISO YYYY-MM-DD is unambiguous
    m_num2 = re.search(r"\b(\d{4})([-/.])(\d{1,2})\2(\d{1,2})\b", clean)
    if m_num2:
        y, m, d = int(m_num2.group(1)), int(m_num2.group(3)), int(m_num2.group(4))
        try:
            return datetime(y, m, d), "VERIFIED", None
        except ValueError:
            return None, "NEEDS_REVIEW", f"Invalid ISO date '{clean}'"

    # 3. Numeric DD-MM-YYYY / MM-DD-YYYY: do NOT guess when both parts <= 12 and distinct
    m_num1 = re.search(r"\b(\d{1,2})([-/.])(\d{1,2})\2(\d{4})\b", clean)
    if m_num1:
        p1, p2, y = int(m_num1.group(1)), int(m_num1.group(3)), int(m_num1.group(4))
        if p1 > 12 and 1 <= p2 <= 12:
            try:
                return datetime(y, p2, p1), "VERIFIED", None
            except ValueError:
                return None, "NEEDS_REVIEW", f"Invalid calendar date '{clean}'"
        if p2 > 12 and 1 <= p1 <= 12:
            try:
                return datetime(y, p1, p2), "VERIFIED", None
            except ValueError:
                return None, "NEEDS_REVIEW", f"Invalid calendar date '{clean}'"
        if p1 == p2 and 1 <= p1 <= 12:
            try:
                return datetime(y, p2, p1), "VERIFIED", None
            except ValueError:
                return None, "NEEDS_REVIEW", f"Invalid calendar date '{clean}'"
        if 1 <= p1 <= 12 and 1 <= p2 <= 12 and p1 != p2:
            return None, "NEEDS_REVIEW", f"Ambiguous numeric date '{clean}' (DD-MM vs MM-DD); original text preserved"
        return None, "NEEDS_REVIEW", f"Out-of-range numeric date '{clean}'"

    # 4. Two-digit year (e.g. 22-09-26) or partial date
    if re.search(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2}\b", clean):
        return None, "NEEDS_REVIEW", f"Ambiguous 2-digit year date '{clean}'; original text preserved"

    return None, "NEEDS_REVIEW", f"Unrecognized date format '{clean}'; original text preserved"


def parse_tender_date(date_str: Optional[str]) -> Optional[datetime]:
    """Parses unambiguous tender dates; returns None for ambiguous or unparseable formats."""
    dt, _, _ = parse_tender_date_with_status(date_str)
    return dt


def _normalize_inr_amount(val: Optional[str]) -> Optional[float]:
    """Converts an Indian currency string (Lakhs/Crores/raw INR) into float rupees for conflict comparison."""
    if not val or val.strip().upper() in ("NOT FOUND", "NOT_FOUND", "NONE", "N/A", "NOT SPECIFIED"):
        return None
    s = val.strip()
    m = re.search(r"([\d,]+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    low = s.lower()
    if any(u in low for u in ("crore", "cr.", "crs")):
        return num * 10_000_000.0
    if any(u in low for u in ("lakh", "lac")):
        return num * 100_000.0
    if "thousand" in low:
        return num * 1_000.0
    return num


_ABBR_DOT_RE = re.compile(r"\b(Rs|No|Sl|Sr|Cr|Crs|Lakhs?|etc|approx|vs|i\.e|e\.g)\.\s+", re.I)


def _split_clauses(text: str) -> List[str]:
    """Splits text into clause/sentence units without breaking decimals, Indian abbreviations, or soft PDF line-wraps."""
    if not text:
        return []
    # Rejoin soft PDF line-wraps where a non-table line doesn't end with sentence punctuation
    raw_lines = (text or "").splitlines()
    merged_lines: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        if not s:
            continue
        if (
            merged_lines
            and not s.startswith("|")
            and not merged_lines[-1].startswith("|")
            and not re.match(r"^(?:\d+(?:\.\d+)*[.)]|\d{1,3}\s+[A-Z]|\(?[a-zA-Z0-9]\)|[-•*]|SECTION|CLAUSE|SCHEDULE|ANNEXURE|CHAPTER|PART)\b", s, re.I)
            and not re.search(r"[.;:!?]$", merged_lines[-1])
        ):
            merged_lines[-1] = f"{merged_lines[-1]} {s}"
        else:
            merged_lines.append(s)
    joined = "\n".join(merged_lines)
    masked = _ABBR_DOT_RE.sub(lambda m: f"{m.group(1)}__ABBRDOT__ ", joined)
    parts = re.split(r"(?<!\d)\.(?!\d)\s+|[\r\n]+|;\s+", masked)
    return [p.replace("__ABBRDOT__", ".").strip() for p in parts if p and p.strip()]


def _extract_entity_only(text: str) -> Optional[str]:
    """Extracts explicit financial entity role from text, or None if no entity cue is present."""
    low = (text or "").lower()
    if any(k in low for k in ("lead member", "lead partner")):
        return "Lead Member"
    if any(k in low for k in ("consortium member", "jv partner", "joint venture partner", "each member", "consortium")):
        return "Consortium"
    if any(k in low for k in ("oem", "original equipment manufacturer", "manufacturer")):
        return "OEM"
    if any(k in low for k in ("subcontractor", "sub-contractor", "cloud service provider", "csp")):
        return "CSP/Subcontractor"
    if any(k in low for k in ("bidder", "system integrator", "contractor", "vendor", "msi", "applicant", "tenderer")):
        return "Bidder"
    return None


def _extract_entity_and_lot(clause: str, inherited_entity: Optional[str] = None) -> Tuple[str, str]:
    """Extracts the financial entity role (inheriting from heading/parent context if omitted) and lot/category scope."""
    entity = _extract_entity_only(clause) or inherited_entity or "Bidder"
    m_lot = re.search(r"\b(category|lot|schedule|package|group|zone)\s*[-:]?\s*([A-Z0-9]{1,4})\b", clause, re.I)
    lot = f"{m_lot.group(1).title()} {m_lot.group(2).upper()}" if m_lot else "General"
    return entity, lot


_SECTION_ENTITY_HEADING_RE = re.compile(
    r"^(?:section|part|chapter|annexure|schedule|\d+(?:\.\d+)*[.)])?\s*(?:bidder(?:'s)?\s+eligibility|eligibility\s+criteria|qualifying\s+requirements?|pre-?qualification(?:\s+criteria)?|criteria\s+for\s+[^.]{0,60}\b(?:oem|bidder|consortium|manufacturer)\b)",
    re.I,
)


def _is_entity_section_heading(clause: str) -> Optional[str]:
    """Returns explicit entity role only if clause is a genuine section/eligibility heading."""
    s = (clause or "").strip()
    if not s or len(s) > 110 or s.startswith("|"):
        return None
    if _SECTION_ENTITY_HEADING_RE.search(s):
        return _extract_entity_only(s)
    return None


_ADVISORY_PREFIXES = (
    "recommend", "suggest", "consider", "advise", "clarify", "confirm",
    "ensure", "obtain", "prepare", "lock in", "verify", "review",
    "proceed", "participate", "bid with", "avoid", "no material ambiguities",
)


def _is_advisory_only(sentence: str) -> bool:
    """Returns True for pure AI recommendations/questions without specific tender-metric assertions."""
    s = (sentence or "").strip()
    low = s.lower()
    if s.endswith("?"):
        return True
    has_metric = bool(
        re.search(r"(?:₹|Rs\.?|INR)\s*[\d,]+", s, re.I)
        or re.search(r"\b\d+(?:\.\d+)?\s*(?:%|percent|crores?|crs?\.?|lakhs?|lacs?|years?|months?|days?|weeks?)\b", s, re.I)
    )
    if not has_metric and any(low.startswith(p) or f" {p}" in low for p in _ADVISORY_PREFIXES):
        return True
    return False


def _ground_narrative_claims(
    report: TenderConsultantReport,
    records: List[PageRecord],
    index: Optional[TenderDocumentIndex],
    notes: List[str],
) -> bool:
    """Grounds factual claims in narrative 11-Dimension sections against PageRecords and CanonicalEvidenceStore.

    Returns True if any claim is unverified and requires NEEDS_REVIEW.
    """
    needs_review = False

    # Build document-wide currency & text evidence pools
    doc_amounts: Dict[int, Tuple[int, str, str]] = {}  # norm_inr -> (page, filename, snippet)
    for rec in records:
        for m in re.finditer(
            r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?(?:\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?|Thousand))?)",
            rec.text or "",
            re.I,
        ):
            norm = _normalize_inr_amount(m.group(1))
            if norm is not None and norm >= 100:
                key = int(round(norm))
                if key not in doc_amounts:
                    start = max(0, m.start() - 40)
                    end = min(len(rec.text), m.end() + 60)
                    doc_amounts[key] = (rec.page_number, rec.filename, rec.text[start:end].strip())

    # Include CanonicalEvidenceStore items
    ce_items: List[Tuple[str, int, str, str]] = []  # (combined_text_low, page, filename, source_text)
    ce = getattr(index, "canonical_evidence", None) if index else None
    if ce and getattr(ce, "all_requirements", None):
        for req in ce.all_requirements:
            comb = f"{req.extracted_value or ''} {req.interpreted_meaning or ''} {req.source_text or ''}".strip()
            pg = getattr(req, "source_page_number", None) or 1
            fn = getattr(req, "source_file", None) or (records[0].filename if records else "tender.pdf")
            ce_items.append((comb.lower(), pg, fn, (req.source_text or comb)[:200]))
            for m in re.finditer(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?(?:\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?|Thousand))?)", comb, re.I):
                norm = _normalize_inr_amount(m.group(1))
                if norm is not None and norm >= 100:
                    key = int(round(norm))
                    if key not in doc_amounts:
                        doc_amounts[key] = (pg, fn, (req.source_text or comb)[:150])

    def _find_evidence_for_claim(claim: str) -> Tuple[bool, Optional[int], Optional[str], Optional[str]]:
        # 1. Check currency amounts across entire document + CanonicalEvidenceStore
        amt_matches = list(re.finditer(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?(?:\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?|Thousand))?)", claim, re.I))
        if amt_matches:
            for am in amt_matches:
                norm = _normalize_inr_amount(am.group(1))
                if norm is not None and norm >= 100:
                    k = int(round(norm))
                    if k in doc_amounts:
                        pg, fn, snip = doc_amounts[k]
                        return True, pg, fn, snip
            return False, None, None, None

        # 2. Check numeric metrics (percentages / durations) across records & CanonicalEvidenceStore
        metric_matches = list(re.finditer(r"\b(\d+(?:\.\d+)?)\s*(%|percent|years?|months?|days?|weeks?)\b", claim, re.I))
        if metric_matches:
            for mm in metric_matches:
                num_str = mm.group(1)
                unit_prefix = mm.group(2)[:3].lower()
                pat = re.compile(rf"\b{re.escape(num_str)}\s*(?:%|percent|{unit_prefix}[a-z]*)\b", re.I)
                for comb_low, pg, fn, src in ce_items:
                    if pat.search(comb_low):
                        return True, pg, fn, src
                for rec in records:
                    m_hit = pat.search(rec.text or "")
                    if m_hit:
                        st = max(0, m_hit.start() - 40)
                        en = min(len(rec.text), m_hit.end() + 60)
                        return True, rec.page_number, rec.filename, rec.text[st:en].strip()
            return False, None, None, None

        # 3. Keyword overlap across CanonicalEvidenceStore and all records (no single-sentence restriction)
        tokens = [w for w in re.findall(r"[A-Za-z0-9]{4,}", claim.lower()) if w not in ("tender", "bidder", "should", "shall", "must", "with", "that", "this", "from", "have", "required", "require")]
        if not tokens:
            return True, None, None, None
        needed = min(2, len(tokens))
        for comb_low, pg, fn, src in ce_items:
            if sum(1 for t in tokens if t in comb_low) >= needed:
                return True, pg, fn, src
        for rec in records:
            txt_low = (rec.text or "").lower()
            if sum(1 for t in tokens if t in txt_low) >= needed:
                return True, rec.page_number, rec.filename, (rec.text or "")[:160].strip()
        return False, None, None, None

    def _add_citation(section_label: str, pg: int, fn: str, src: str, status: str) -> None:
        if any(c.page_number == pg and c.clause_or_section == section_label and c.verification_status == status for c in report.overview.citations):
            return
        report.overview.citations.append(
            TenderEvidenceCitation(
                filename=fn or "tender.pdf",
                page_number=pg,
                clause_or_section=section_label,
                source_text=(src or "")[:220],
                verification_status=status,
            )
        )

    strat = report.bid_strategy
    narrative_targets: List[Tuple[str, str]] = [
        ("Executive Summary / Overall Understanding", report.overview.overall_understanding or ""),
        ("Overall Tender Assessment", strat.overall_tender_assessment or ""),
        ("Recommendation Rationale", strat.recommendation_rationale or ""),
    ]
    for h in (strat.key_qualification_hurdles or []):
        narrative_targets.append(("Qualification Hurdle", str(h)))
    for q in (strat.prebid_clarification_questions or []):
        narrative_targets.append(("Pre-Bid Clarification", str(q)))

    if not records and not ce_items:
        return False

    for sec_label, text_block in narrative_targets:
        if not text_block or text_block.strip().upper() in ("NOT FOUND", "NOT_FOUND"):
            continue
        for sent in _split_clauses(text_block):
            if len(sent) < 15 or _is_advisory_only(sent):
                continue
            # Only verify claims containing concrete tender metrics or explicit requirement assertions
            has_metric = bool(
                re.search(r"(?:₹|Rs\.?|INR)\s*[\d,]+", sent, re.I)
                or re.search(r"\b\d+(?:\.\d+)?\s*(?:%|percent|crores?|crs?\.?|lakhs?|lacs?|years?|months?|days?|weeks?)\b", sent, re.I)
            )
            if not has_metric:
                continue
            ok, pg, fn, snip = _find_evidence_for_claim(sent)
            if ok:
                if pg is not None:
                    _add_citation(sec_label, pg, fn or "tender.pdf", snip or sent, "VERIFIED")
            else:
                needs_review = True
                notes.append(f"[UNVERIFIED_CLAIM_REVIEW] ({sec_label}) Claim '{sent[:140]}' could not be grounded in tender text or CanonicalEvidenceStore.")
                _add_citation(sec_label, 1, records[0].filename if records else "tender.pdf", sent, "NEEDS_REVIEW")

    return needs_review


class VerificationEngine:
    """Deterministic cross-verification & Gemma grounding engine."""

    def verify_and_ground(
        self,
        report: TenderConsultantReport,
        records: List[PageRecord],
        index: Optional[TenderDocumentIndex] = None,
    ) -> TenderConsultantReport:
        """Runs deterministic checks, flags conflicts/gaps, and grounds Gemma outputs."""
        notes: List[str] = list(report.verification_notes or [])
        contradictions: List[str] = list(report.risks_and_contradictions.contradictions_found or [])
        gaps_for_prebid: List[str] = []
        needs_review = report.validation_status == "NEEDS_REVIEW"

        # 1. EMD & Estimated Value Integrity (never reject EMD > Est. Value; flag NEEDS_REVIEW)
        emd_str = report.overview.emd_value or report.commercial_financial.emd_amount
        est_str = report.overview.estimated_project_value
        emd_num = _normalize_inr_amount(emd_str)
        est_num = _normalize_inr_amount(est_str)

        if emd_str and emd_num is not None and emd_num < 100 and not re.search(r"\b(?:lakh|lac|crore|cr|thousand)\b", emd_str, re.I):
            msg = f"[EMD_UNIT_REVIEW] Extracted EMD '{emd_str}' appears to be a bare small number missing its unit (Lakhs/Crores)."
            notes.append(msg)
            needs_review = True
            gaps_for_prebid.append(f"Clarify exact EMD amount and unit (extracted '{emd_str}' on Page {report.overview.emd_page or 1}).")

        if emd_num is not None and est_num is not None and est_num > 0 and emd_num > est_num:
            msg = f"[EMD_EXCEEDS_ESTIMATE] EMD ({emd_str}) exceeds Estimated Value ({est_str}); retained for review without rejection."
            notes.append(msg)
            needs_review = True
            gaps_for_prebid.append(f"Clarify EMD ({emd_str}) relative to Estimated Tender Value ({est_str}).")

        if not emd_str or str(emd_str).strip().upper() in ("NOT FOUND", "NOT_FOUND", "NONE"):
            gaps_for_prebid.append("Confirm applicable EMD / Bid Security amount, mode, and MSE/Startup exemption rules.")
            needs_review = True

        # Cross-page EMD conflict detection (clause-bounded, entity- & category-aware, decimal-artifact guarded)
        # Map (entity, lot) -> {norm_amount: (page, raw_snippet)}
        emd_groups: Dict[Tuple[str, str], Dict[int, Tuple[int, str]]] = {}
        _emd_disqualifiers = (
            "tender fee", "processing fee", "document fee", "cost of tender",
            "estimated value", "estimated cost", "turnover", "performance security",
            "performance bank guarantee", "pbg", "solvency", "net worth",
        )
        section_entity: Optional[str] = None
        for rec in records:
            page_clean_decimals: Set[int] = set()
            for m_dec in re.finditer(r"(?:₹|Rs\.?|INR)\s*([\d,]+\.\d{2})\b", rec.text or "", re.I):
                n_dec = _normalize_inr_amount(m_dec.group(1))
                if n_dec is not None and n_dec >= 1000:
                    page_clean_decimals.add(int(round(n_dec)))

            prev_clause_entity: Optional[str] = None
            for clause in _split_clauses(rec.text or ""):
                hd_ent = _is_entity_section_heading(clause)
                if hd_ent:
                    section_entity = hd_ent
                cl_ent = _extract_entity_only(clause)

                cl_low = clause.lower()
                if not any(k in cl_low for k in ("emd", "earnest money", "bid security")):
                    prev_clause_entity = cl_ent
                    continue
                for m in re.finditer(
                    r"(?:EMD|Earnest\s+Money(?:\s+Deposit)?|Bid\s+Security)[^\n\r]{0,90}?(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?(?:\s*(?:Lakhs?|Lacs?|Crores?|Crs?\.?|Thousand))?)",
                    clause,
                    re.I,
                ):
                    between = clause[m.start():m.end()].lower()
                    if any(dq in between for dq in _emd_disqualifiers):
                        continue
                    raw_amt = m.group(1).strip()
                    norm = _normalize_inr_amount(raw_amt)
                    if norm is not None and norm >= 1000:
                        key = int(round(norm))
                        # Guard against pipe-table OCR/formatting artifact where "94,500.00" loses its dot -> "9450000"
                        if (
                            "|" in clause
                            and "." not in raw_amt
                            and "," not in raw_amt
                            and key % 100 == 0
                            and (key // 100) in page_clean_decimals
                        ):
                            continue
                        entity, lot = _extract_entity_and_lot(clause, cl_ent or prev_clause_entity or section_entity)
                        grp = emd_groups.setdefault((entity, lot), {})
                        if key not in grp:
                            grp[key] = (rec.page_number, clause[:120])
                prev_clause_entity = cl_ent
        for (entity, lot), emd_mentions in emd_groups.items():
            if len(emd_mentions) > 1:
                summary_parts = [f"Rs. {k:,} (Page {pg})" for k, (pg, _) in list(emd_mentions.items())[:3]]
                scope_lbl = f"{entity}/{lot}" if lot != "General" else entity
                c_msg = f"[EMD Conflict - {scope_lbl}] Multiple distinct EMD amounts found across pages: {', '.join(summary_parts)}. Do not assume; verify authoritative corrigendum/BDS."
                if c_msg not in contradictions:
                    contradictions.append(c_msg)
                notes.append(c_msg)
                needs_review = True
                gaps_for_prebid.append(f"Clarify conflicting EMD figures for {scope_lbl} across pages: {', '.join(summary_parts)}.")

        # 2. Turnover Conflict Check (clause-bounded, entity- & category-aware with heading/parent inheritance)
        turnover_groups: Dict[Tuple[str, str], Dict[int, Tuple[int, str]]] = {}
        section_entity = None
        for rec in records:
            prev_clause_entity = None
            for clause in _split_clauses(rec.text or ""):
                hd_ent = _is_entity_section_heading(clause)
                if hd_ent:
                    section_entity = hd_ent
                cl_ent = _extract_entity_only(clause)
                if "turnover" not in clause.lower():
                    prev_clause_entity = cl_ent
                    continue
                row_inherited = None if clause.lstrip().startswith("|") else prev_clause_entity
                for pat in (
                    r"(?:average\s+annual\s+turnover|annual\s+turnover|turnover)[^\n\r]{0,80}?(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?))",
                    r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?))\s*(?:average\s+|annual\s+)?turnover",
                ):
                    for m in re.finditer(pat, clause, re.I):
                        norm = _normalize_inr_amount(m.group(1))
                        if norm is not None and norm >= 100_000:
                            local_span = clause[max(0, m.start() - 160):m.end()]
                            local_ent = _extract_entity_only(local_span)
                            entity, lot = _extract_entity_and_lot(local_span, local_ent or row_inherited or section_entity)
                            grp = turnover_groups.setdefault((entity, lot), {})
                            k = int(round(norm))
                            if k not in grp:
                                grp[k] = (rec.page_number, m.group(1).strip())
                prev_clause_entity = cl_ent
        for (entity, lot), turnover_vals in turnover_groups.items():
            if len(turnover_vals) > 1:
                parts = [f"{raw} (Page {pg})" for _, (pg, raw) in list(turnover_vals.items())[:3]]
                scope_lbl = f"{entity}/{lot}" if lot != "General" else entity
                c_msg = f"[Turnover Conflict - {scope_lbl}] Conflicting turnover thresholds detected: {', '.join(parts)}."
                if c_msg not in contradictions:
                    contradictions.append(c_msg)
                notes.append(c_msg)
                needs_review = True
                gaps_for_prebid.append(f"Clarify authoritative minimum annual turnover requirement for {scope_lbl} ({' vs '.join(parts)}).")

        # 3. Date Parse & Ambiguity Check (preserve original date text; never guess ambiguous dates)
        dl_str = report.overview.bid_submission_deadline
        if not dl_str or str(dl_str).strip().upper() in ("NOT FOUND", "NOT_FOUND"):
            needs_review = True
            gaps_for_prebid.append("Confirm official bid submission deadline date and time (not found in uploaded PDF).")
        else:
            _, dl_status, dl_reason = parse_tender_date_with_status(dl_str)
            if dl_status == "NEEDS_REVIEW":
                notes.append(f"[DEADLINE_PARSE_REVIEW] {dl_reason or f'Submission deadline {dl_str!r} needs review'}.")
                needs_review = True
                gaps_for_prebid.append(f"Confirm exact unambiguous Bid Submission Deadline (extracted '{dl_str}' on Page {report.overview.bid_submission_deadline_page or 1}).")

        for d_label, d_val, d_pg in (
            ("Publishing Date", report.overview.tender_publishing_date, report.overview.tender_publishing_date_page),
            ("Bid Opening Date", report.overview.bid_opening_date, report.overview.bid_opening_date_page),
            ("Financial Bid Opening Date", report.overview.financial_bid_opening_date, report.overview.financial_bid_opening_page),
        ):
            if d_val and str(d_val).strip().upper() not in ("NOT FOUND", "NOT_FOUND", "NONE", "N/A", "NOT SPECIFIED"):
                _, d_status, d_reason = parse_tender_date_with_status(d_val)
                if d_status == "NEEDS_REVIEW":
                    notes.append(f"[DATE_AMBIGUOUS_REVIEW] {d_label} '{d_val}' (Page {d_pg or 1}): {d_reason}.")
                    needs_review = True

        # 4. BOQ Continuity Check (supports integer, decimal 1.1/1.2, alphanumeric A1/1A, and schedule-prefixed IDs)
        int_groups: Dict[str, List[int]] = {}
        dec_groups: Dict[str, List[int]] = {}
        alpha_groups: Dict[str, List[str]] = {}
        for it in report.technical_specifications.items:
            raw_name = (it.item_name or "").strip()
            sched = "Default"
            m_sched = re.match(r"^(Schedule\s+[A-Za-z0-9]+|Part\s+[A-Za-z0-9]+|Lot\s+[A-Za-z0-9]+)\s*[-:]\s*(.+)$", raw_name, re.I)
            if m_sched:
                sched = m_sched.group(1).strip()
                raw_name = m_sched.group(2).strip()

            m_dec = re.match(r"^(?:BOQ\s+Item\s+|Item\s+|Sl\.?\s*No\.?\s*)?(\d+)\.(\d+)\b", raw_name, re.I)
            if m_dec:
                dec_groups.setdefault(f"{sched}:{m_dec.group(1)}", []).append(int(m_dec.group(2)))
                continue

            m_anum = re.match(r"^(?:BOQ\s+Item\s+|Item\s+|Sl\.?\s*No\.?\s*)?([A-Za-z]+)(\d+)\b", raw_name, re.I)
            if m_anum and m_anum.group(1).lower() not in ("boq", "item", "sl"):
                int_groups.setdefault(f"{sched}:{m_anum.group(1).upper()}", []).append(int(m_anum.group(2)))
                continue

            m_numa = re.match(r"^(?:BOQ\s+Item\s+|Item\s+|Sl\.?\s*No\.?\s*)?(\d+)([A-Za-z])\b", raw_name, re.I)
            if m_numa:
                alpha_groups.setdefault(f"{sched}:{m_numa.group(1)}", []).append(m_numa.group(2).upper())
                continue

            m_int = re.match(r"^(?:BOQ\s+Item\s+|Item\s+|Sl\.?\s*No\.?\s*)?(\d+)\b", raw_name, re.I)
            if m_int:
                int_groups.setdefault(sched, []).append(int(m_int.group(1)))

        missing_labels: List[str] = []
        for grp_key, nums in int_groups.items():
            if len(nums) >= 2:
                s_nums = sorted(set(nums))
                gaps = [n for n in range(s_nums[0], s_nums[-1] + 1) if n not in s_nums]
                if gaps and len(gaps) <= 10:
                    prefix = "" if grp_key == "Default" else (grp_key.split(":", 1)[1] if grp_key.startswith("Default:") else f"{grp_key} ")
                    missing_labels.extend(f"{prefix}{g}" for g in gaps)
        for grp_key, subs in dec_groups.items():
            if len(subs) >= 2:
                s_subs = sorted(set(subs))
                gaps = [n for n in range(s_subs[0], s_subs[-1] + 1) if n not in s_subs]
                if gaps and len(gaps) <= 10:
                    sched_part, parent = grp_key.split(":", 1)
                    prefix = "" if sched_part == "Default" else f"{sched_part} "
                    missing_labels.extend(f"{prefix}{parent}.{g}" for g in gaps)
        for grp_key, letters in alpha_groups.items():
            if len(letters) >= 2:
                ords = sorted(set(ord(ch) for ch in letters))
                gaps = [chr(o) for o in range(ords[0], ords[-1] + 1) if o not in ords]
                if gaps and len(gaps) <= 10:
                    sched_part, parent = grp_key.split(":", 1)
                    prefix = "" if sched_part == "Default" else f"{sched_part} "
                    missing_labels.extend(f"{prefix}{parent}{g}" for g in gaps)

        if missing_labels:
            msg = f"[BOQ_CONTINUITY_REVIEW] Sequential BOQ item gap detected; missing item identifier(s): {missing_labels[:12]}."
            notes.append(msg)
            needs_review = True
            gaps_for_prebid.append(f"Confirm BOQ schedule completeness for item identifier(s) {missing_labels[:12]}.")

        # 5. Legal Clause Completeness Check (inspects ALL records across the complete document)
        term_pages = [r.page_number for r in records if "termination" in (r.text or "").lower()]
        arb_pages = [r.page_number for r in records if "arbitration" in (r.text or "").lower()]
        ld_pages = [r.page_number for r in records if "liquidated damages" in (r.text or "").lower()]
        if (not report.contractual_legal.termination_conditions or report.contractual_legal.termination_conditions == "NOT FOUND") and term_pages:
            notes.append(f"[LEGAL_REVIEW] 'termination' keyword exists in document (Page {term_pages[0]}) but termination clause was not extracted cleanly.")
            needs_review = True
        if (not report.contractual_legal.dispute_resolution_and_jurisdiction or report.contractual_legal.dispute_resolution_and_jurisdiction == "NOT FOUND") and arb_pages:
            notes.append(f"[LEGAL_REVIEW] 'arbitration' keyword exists in document (Page {arb_pages[0]}) but dispute resolution clause was not extracted cleanly.")
            needs_review = True
        if (not report.contractual_legal.delay_penalties or report.contractual_legal.delay_penalties == "NOT FOUND") and ld_pages:
            notes.append(f"[LEGAL_REVIEW] 'liquidated damages' keyword exists in document (Page {ld_pages[0]}) but LD/delay penalty clause was not extracted cleanly.")
            needs_review = True

        # 6. Gemma Statement Grounding (prevent overwriting/contradicting verified facts)
        strat = report.bid_strategy
        verified_facts = {
            "emd": (emd_str, report.overview.emd_page or 1),
            "turnover": (report.eligibility.main_bidder_turnover or report.eligibility.annual_turnover_requirement, report.eligibility.annual_turnover_page or 1),
            "deadline": (dl_str, report.overview.bid_submission_deadline_page or 1),
        }
        for attr in ("recommendation_rationale", "overall_tender_assessment"):
            txt = getattr(strat, attr, "") or ""
            if verified_facts["emd"][0] and str(verified_facts["emd"][0]).upper() not in ("NOT FOUND", "NOT_FOUND"):
                if re.search(r"emd\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)", txt, re.I):
                    txt = re.sub(
                        r"emd\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)[^.]*",
                        f"EMD is verified as {verified_facts['emd'][0]} [Page {verified_facts['emd'][1]}]",
                        txt,
                        flags=re.I,
                    )
            if verified_facts["deadline"][0] and str(verified_facts["deadline"][0]).upper() not in ("NOT FOUND", "NOT_FOUND"):
                if re.search(r"(?:submission\s+)?deadline\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)", txt, re.I):
                    txt = re.sub(
                        r"(?:submission\s+)?deadline\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)[^.]*",
                        f"Submission deadline is {verified_facts['deadline'][0]} [Page {verified_facts['deadline'][1]}]",
                        txt,
                        flags=re.I,
                    )
            if verified_facts["turnover"][0] and str(verified_facts["turnover"][0]).upper() not in ("NOT FOUND", "NOT_FOUND"):
                if re.search(r"(?:annual\s+)?turnover\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)", txt, re.I):
                    txt = re.sub(
                        r"(?:annual\s+)?turnover\s+(?:is\s+)?(?:not\s+specified|missing|not\s+found)[^.]*",
                        f"Minimum annual turnover is {verified_facts['turnover'][0]} [Page {verified_facts['turnover'][1]}]",
                        txt,
                        flags=re.I,
                    )
            setattr(strat, attr, txt)

        # 7. Ground Pre-Bid Queries strictly in actual evidence gaps / contradictions (no generic placeholders)
        existing_queries = [
            q for q in (strat.prebid_clarification_questions or [])
            if q and not any(g in q.lower() for g in _GENERIC_PREBID_PREFIXES)
        ]
        # Merge verified gap queries if Gemma queries were empty or generic
        merged_queries: List[str] = []
        seen_q: Set[str] = set()
        for q in gaps_for_prebid + existing_queries:
            ql = q.strip().lower()
            if ql and ql not in seen_q:
                seen_q.add(ql)
                merged_queries.append(q.strip())
        if not merged_queries:
            merged_queries = [
                f"No material ambiguities detected across extracted clauses; confirm any corrigenda published prior to {dl_str or 'bid submission'}."
            ]
        strat.prebid_clarification_questions = merged_queries[:5]

        # 7b. Narrative Report Claim Grounding (Executive Summary, Assessment, Rationale, Hurdles, Pre-Bid)
        if _ground_narrative_claims(report, records, index, notes):
            needs_review = True

        # 8. Update report verification metadata & enrich with completeness/dynamic UI blocks
        try:
            from .contradiction_engine import contradiction_engine
            report.structured_contradictions = contradiction_engine.analyze_contradictions_structured(
                report.overview,
                report.eligibility,
                report.technical_specifications,
                report.commercial_financial,
                report.contractual_legal,
                records,
            )
        except Exception as e:
            logger.warning(f"[VERIFICATION_ENGINE] Structured contradiction enrichment failed: {e}")

        merged_contras = list(contradictions)
        for sc in (report.structured_contradictions or []):
            desc = sc.get("description") or sc.get("title") or ""
            if desc and not any(desc[:40].lower() in existing.lower() for existing in merged_contras):
                merged_contras.append(f"[{sc.get('title', 'Conflict')}] {desc}")
        report.risks_and_contradictions.contradictions_found = merged_contras

        try:
            from .dynamic_ui_selector import enrich_report_with_consultant_intelligence
            enrich_report_with_consultant_intelligence(report, records)
        except Exception as e:
            logger.warning(f"[VERIFICATION_ENGINE] Dynamic UI enrichment failed: {e}")

        report.verification_notes = list(dict.fromkeys(notes))
        if needs_review:
            report.validation_status = "NEEDS_REVIEW"

        logger.info(
            f"[VERIFICATION_ENGINE] Completed deterministic checks: status={report.validation_status}, "
            f"notes={len(report.verification_notes)}, contradictions={len(contradictions)}, prebid_queries={len(strat.prebid_clarification_questions)}"
        )
        return report


verification_engine = VerificationEngine()
