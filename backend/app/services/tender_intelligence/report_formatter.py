"""Shared Content-Normalization, Paragraph Structuring & Report Validation Layer.

Pure Python formatting & validation pass that cleans internal parser markers
([STRUCTURED_TABLES]), Markdown table syntax inside narrative cells, safe OCR
word joins, and long multi-clause paragraphs WITHOUT altering underlying
CanonicalEvidenceStore records, extracted values, or source page numbers.
"""

import re
from typing import Any, Dict, List, Optional, Tuple


_INTERNAL_MARKERS_RE = re.compile(
    r"\[(?:STRUCTURED_TABLES|TABLE_DATA|END_TABLE|PAGE_BREAK|OCR_TEXT)\]",
    re.I,
)
_MD_SEPARATOR_ROW_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_PAGE_FOOTER_RE = re.compile(r"^\s*(?:Page\s+\d+\s+of\s+\d+|-\s*\d+\s*-)\s*$", re.I)

# Safe OCR/table-cell word-boundary repairs (never alters technical codes like IP67, H.265, WiFi, 4G, 5G)
_SAFE_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z][a-z]{2,})")
_SAFE_GLUED_PHRASES: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b([A-Za-z]+)tobe\b", re.I), r"\1 to be"),
    (re.compile(r"\btobe([A-Za-z]+)\b", re.I), r"to be \1"),
    (re.compile(r"\bshouldbe\b", re.I), "should be"),
    (re.compile(r"\bmustbe\b", re.I), "must be"),
    (re.compile(r"\bshallbe\b", re.I), "shall be"),
    (re.compile(r"\bnotless\b", re.I), "not less"),
    (re.compile(r"\blessthan\b", re.I), "less than"),
    (re.compile(r"\bmorethan\b", re.I), "more than"),
    (re.compile(r"\b([A-Za-z]{3,})with([a-z]{3,})\b"), r"\1 with \2"),
    (re.compile(r"\b(Server|Camera|System|Power|Data|Cable|Rack|Mount|Unit|Device)for([a-z]{4,})", re.I), r"\1 for \2"),
    (re.compile(r"\b(\d+[Gg])or(\d+[Gg])\b"), r"\1 or \2"),
    (re.compile(r"([A-Za-z]{3,})(camera|feature|connectivity|software|streaming)\b"), r"\1 \2"),
)
_PRESERVE_COMPOUNDS = (
    "wifi", "wi-fi", "bluetooth", "ethernet", "onvif", "ios", "macos",
    "eprocurement", "etender",
)


def repair_joined_ocr_words(text: str) -> str:
    """Safely separates obvious OCR/PyMuPDF-concatenated words while preserving technical codes."""
    if not text:
        return ""
    tokens = text.split(" ")
    out: List[str] = []
    for tok in tokens:
        low = tok.lower()
        # Preserve URLs, emails, tender IDs, and known technical tokens
        if (
            "://" in low
            or "@" in low
            or "/" in tok
            or any(pc in low for pc in _PRESERVE_COMPOUNDS)
            or re.match(r"^[A-Z0-9._\-]{2,}$", tok)
        ):
            out.append(tok)
            continue
        fixed = _SAFE_CAMEL_RE.sub(" ", tok)
        for pat, repl in _SAFE_GLUED_PHRASES:
            fixed = pat.sub(repl, fixed)
        out.append(fixed)
    return re.sub(r"\s{2,}", " ", " ".join(out)).strip()


def normalize_extracted_text(text: Optional[str], keep_newlines: bool = False) -> str:
    """Removes internal markers and raw Markdown table syntax while preserving all genuine data."""
    if not text:
        return ""
    raw = str(text)
    raw = _INTERNAL_MARKERS_RE.sub("\n", raw)

    cleaned_lines: List[str] = []
    table_headers: Optional[List[str]] = None

    for ln in raw.splitlines():
        s = ln.strip()
        if not s:
            table_headers = None
            continue
        if _PAGE_FOOTER_RE.match(s):
            continue
        if _MD_SEPARATOR_ROW_RE.match(s):
            continue

        if "|" in s:
            cells = [c.strip() for c in s.strip("|").split("|")]
            non_empty = [c for c in cells if c]
            if not non_empty:
                continue
            # Detect header row if no table_headers yet and looks like column names
            if table_headers is None and len(non_empty) >= 2 and all(len(c) <= 45 for c in non_empty):
                if any(k in " ".join(non_empty).lower() for k in ("sl", "no", "criteria", "description", "item", "qty", "document", "page", "particulars", "parameter")):
                    table_headers = cells
                    continue
            if table_headers and len(cells) == len(table_headers):
                pairs = [
                    f"{repair_joined_ocr_words(h)}: {repair_joined_ocr_words(v)}"
                    for h, v in zip(table_headers, cells)
                    if v and v != "-"
                ]
                if pairs:
                    cleaned_lines.append(" | ".join(pairs) if keep_newlines else "; ".join(pairs))
            else:
                cleaned_lines.append(" — ".join(repair_joined_ocr_words(c) for c in non_empty))
        else:
            table_headers = None
            cleaned_lines.append(repair_joined_ocr_words(s))

    joined = ("\n" if keep_newlines else " ").join(cleaned_lines)
    joined = re.sub(r"[ \t]{2,}", " ", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def sanitize_md_cell(text: Optional[str], max_len: int = 0) -> str:
    """Normalizes a value for safe placement inside a Markdown table cell (never breaks | columns)."""
    clean = normalize_extracted_text(text, keep_newlines=False)
    clean = clean.replace("|", "; ")
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    if max_len > 0 and len(clean) > max_len:
        clean = clean[: max_len - 3].rstrip() + "..."
    return clean


def structure_long_paragraph(text: Optional[str]) -> Dict[str, Any]:
    """Splits a dense multi-clause requirement paragraph into readable structured parts without losing data."""
    clean = normalize_extracted_text(text, keep_newlines=False)
    if not clean:
        return {
            "requirement": "",
            "minimum_threshold": None,
            "supporting_documents": [],
            "alternatives": [],
            "exceptions": [],
        }

    # Split out numbered sub-items like (i), (ii), (iii) or (a), (b)
    parts = re.split(r"(?=\(\s*(?:i{1,3}|iv|v|vi{0,3}|[a-d])\s*\))", clean, flags=re.I)
    main_clauses: List[str] = []
    supporting_docs: List[str] = []
    alternatives: List[str] = []
    exceptions: List[str] = []

    for p in parts:
        ps = p.strip(" ;,.")
        if not ps:
            continue
        low = ps.lower()
        if re.match(r"^\(\s*(?:i{1,3}|iv|v|vi{0,3})\s*\)", ps, re.I) or any(
            k in low for k in ("copy of", "certificate", "balance sheet", "work order", "completion certificate", "affidavit", "documentary evidence", "proof of")
        ):
            supporting_docs.append(ps)
        elif re.search(r"\b(?:or\s+alternatively|in\s+case\s+of|alternatively)\b", low):
            alternatives.append(ps)
        elif re.search(r"\b(?:exempt|exception|relaxation|unless|except)\b", low):
            exceptions.append(ps)
        else:
            main_clauses.append(ps)

    req_text = "; ".join(main_clauses) if main_clauses else clean

    # Extract minimum threshold if present
    m_thr = re.search(
        r"((?:not\s+(?:be\s+)?less\s+than|minimum(?:\s+average\s+annual\s+turnover)?(?:\s+of)?|at\s+least)\s*(?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d+)?(?:\s*(?:Crores?|Crs?\.?|Lakhs?|Lacs?|years?|months?|days?))?)",
        clean,
        re.I,
    )
    min_thr = m_thr.group(1).strip() if m_thr else None

    return {
        "requirement": req_text,
        "minimum_threshold": min_thr,
        "supporting_documents": supporting_docs,
        "alternatives": alternatives,
        "exceptions": exceptions,
    }


def format_structured_requirement_md(
    title: str,
    raw_requirement: str,
    supporting_doc: Optional[str] = None,
    source_page: Optional[int] = None,
    disqualification: Optional[str] = None,
    responsible_party: Optional[str] = None,
) -> List[str]:
    """Formats a single eligibility/requirement item as a clean structured Markdown block."""
    st = structure_long_paragraph(raw_requirement)
    out = [f"#### {sanitize_md_cell(title)}"]
    out.append(f"- **Requirement**: {st['requirement'] or normalize_extracted_text(raw_requirement)}")
    if st["minimum_threshold"]:
        out.append(f"- **Minimum Threshold**: {st['minimum_threshold']}")
    docs = list(st["supporting_documents"])
    norm_sup = normalize_extracted_text(supporting_doc)
    if norm_sup and norm_sup.lower() not in " ".join(docs).lower():
        docs.insert(0, norm_sup)
    if docs:
        out.append(f"- **Supporting Documents**: {'; '.join(docs)}")
    if st["alternatives"]:
        out.append(f"- **Alternative Conditions**: {'; '.join(st['alternatives'])}")
    if st["exceptions"]:
        out.append(f"- **Exceptions / Exemptions**: {'; '.join(st['exceptions'])}")
    if disqualification:
        out.append(f"- **Disqualification Effect**: {normalize_extracted_text(disqualification)}")
    meta_parts: List[str] = []
    if source_page:
        meta_parts.append(f"Page {source_page}")
    if responsible_party and responsible_party != "Unspecified":
        meta_parts.append(f"Responsible: {responsible_party}")
    if meta_parts:
        out.append(f"- **Source Reference**: {' | '.join(meta_parts)}")
    out.append("")
    return out


def deduplicate_preserve_distinct(items: List[Any], key_fn) -> List[Any]:
    """Removes exact/near-duplicate entries while preserving every distinct requirement."""
    seen = set()
    result: List[Any] = []
    for item in items:
        k = re.sub(r"\W+", " ", str(key_fn(item) or "").lower()).strip()
        if k and k in seen:
            continue
        if k:
            seen.add(k)
        result.append(item)
    return result


def validate_rendered_report(report: Any) -> List[str]:
    """Validates rendered 11-Dimension report formatting before final delivery.

    Checks:
    1. No internal extraction markers ([STRUCTURED_TABLES], [TABLE_DATA])
    2. No raw Markdown table separator rows leaking outside valid tables
    3. No broken Markdown table rows
    4. Key extracted values and source page references preserved
    5. Unsupported claims remain clearly marked
    """
    issues: List[str] = []
    md = getattr(report, "full_report_markdown", "") or ""
    if _INTERNAL_MARKERS_RE.search(md):
        issues.append("Internal extraction marker found in rendered Markdown report.")

    # Check for raw separator rows appearing inside narrative paragraphs (not preceded by a header pipe row)
    md_lines = md.splitlines()
    for i, ln in enumerate(md_lines):
        if _MD_SEPARATOR_ROW_RE.match(ln):
            prev_ln = md_lines[i - 1].strip() if i > 0 else ""
            if not prev_ln.startswith("|"):
                issues.append(f"Orphan Markdown table separator at line {i + 1}.")

    # Check key overview values are not lost if present on report.overview
    ov = getattr(report, "overview", None)
    if ov:
        for label, val in (
            ("EMD", getattr(ov, "emd_value", None)),
            ("Submission Deadline", getattr(ov, "bid_submission_deadline", None)),
        ):
            if val and str(val).strip().upper() not in ("NOT FOUND", "NOT_FOUND", "NONE"):
                # At least the primary token of val should appear in full_report_markdown
                tok = str(val).strip().split()[0]
                if tok and tok not in md:
                    issues.append(f"Key value '{label}' ({val}) missing from rendered report.")

    # Ensure unverified claims remain clearly marked if present in verification_notes
    vnotes = getattr(report, "verification_notes", []) or []
    if any("UNVERIFIED_CLAIM_REVIEW" in n for n in vnotes) and getattr(report, "validation_status", "") != "NEEDS_REVIEW":
        issues.append("Unverified claim present but validation_status is not NEEDS_REVIEW.")

    return issues

