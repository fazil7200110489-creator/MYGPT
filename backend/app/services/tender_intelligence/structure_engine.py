"""Dynamic Document Structure & Semantic Section Engine (Phase 1).

Discovers actual section headings, subsection boundaries, and clause hierarchies
in any tender document without relying on hardcoded section names or fixed page numbers.
Preserves both the verbatim 'original_section_name' and maps it to a normalized 'standard_section_name'.
"""

from enum import Enum
import hashlib
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from loguru import logger
from pydantic import BaseModel, Field


class StandardSectionType(str, Enum):
    """Normalized logical categories assigned by MYGPT adhering to the 16 primary tender categories."""

    # 1. Tender Overview
    TENDER_OVERVIEW = "TENDER_OVERVIEW"
    BASIC_INFORMATION_AND_NOTICE = "BASIC_INFORMATION_AND_NOTICE"
    # 2. Important Dates
    IMPORTANT_DATES = "IMPORTANT_DATES"
    BID_SUBMISSION_AND_SCHEDULE = "BID_SUBMISSION_AND_SCHEDULE"
    # 3. Tender Fee and EMD
    TENDER_FEE_AND_EMD = "TENDER_FEE_AND_EMD"
    # 4. Pre-Qualification Criteria
    PRE_QUALIFICATION_CRITERIA = "PRE_QUALIFICATION_CRITERIA"
    ELIGIBILITY_AND_QUALIFICATION = "ELIGIBILITY_AND_QUALIFICATION"
    # 5. Financial Eligibility
    FINANCIAL_ELIGIBILITY = "FINANCIAL_ELIGIBILITY"
    # 6. Technical Eligibility
    TECHNICAL_ELIGIBILITY = "TECHNICAL_ELIGIBILITY"
    # 7. Technical Specifications
    TECHNICAL_SPECIFICATIONS = "TECHNICAL_SPECIFICATIONS"
    # 8. Scope of Work
    SCOPE_OF_WORK = "SCOPE_OF_WORK"
    # 9. BOQ
    BILL_OF_QUANTITIES_BOQ = "BILL_OF_QUANTITIES_BOQ"
    # 10. Commercial Conditions
    COMMERCIAL_CONDITIONS = "COMMERCIAL_CONDITIONS"
    COMMERCIAL_AND_FINANCIAL_TERMS = "COMMERCIAL_AND_FINANCIAL_TERMS"
    # 11. Payment Milestones
    PAYMENT_MILESTONES = "PAYMENT_MILESTONES"
    # 12. SLA
    SERVICE_LEVEL_AGREEMENTS = "SERVICE_LEVEL_AGREEMENTS"
    SERVICE_LEVEL_AGREEMENTS_AND_WARRANTY = "SERVICE_LEVEL_AGREEMENTS_AND_WARRANTY"
    # 13. Warranty and Maintenance
    WARRANTY_AND_MAINTENANCE = "WARRANTY_AND_MAINTENANCE"
    # 14. Performance Security
    PERFORMANCE_SECURITY = "PERFORMANCE_SECURITY"
    # 15. Penalties and Liquidated Damages
    PENALTIES_AND_LIQUIDATED_DAMAGES = "PENALTIES_AND_LIQUIDATED_DAMAGES"
    # 16. Contract and Legal Conditions
    CONTRACT_AND_LEGAL_CONDITIONS = "CONTRACT_AND_LEGAL_CONDITIONS"
    CONTRACTUAL_AND_LEGAL_TERMS = "CONTRACTUAL_AND_LEGAL_TERMS"

    # Ancillary / Structure Support
    FORMS_TEMPLATES_AND_DECLARATIONS = "FORMS_TEMPLATES_AND_DECLARATIONS"
    PROJECT_LOCATIONS_AND_SITES = "PROJECT_LOCATIONS_AND_SITES"
    TABLE_OF_CONTENTS = "TABLE_OF_CONTENTS"
    PORTAL_AND_SUBMISSION_INSTRUCTIONS = "PORTAL_AND_SUBMISSION_INSTRUCTIONS"
    STARTUP_AND_MSE_EXEMPTIONS = "STARTUP_AND_MSE_EXEMPTIONS"
    BID_DATA_SHEET = "BID_DATA_SHEET"
    GENERAL_CONDITIONS_OF_CONTRACT = "GENERAL_CONDITIONS_OF_CONTRACT"
    SPECIAL_CONDITIONS_OF_CONTRACT = "SPECIAL_CONDITIONS_OF_CONTRACT"
    EVALUATION_AND_AWARD_CRITERIA = "EVALUATION_AND_AWARD_CRITERIA"
    CUSTOM_UNCLASSIFIED = "CUSTOM_UNCLASSIFIED"


class ClauseNode(BaseModel):
    """Numbered or unnumbered clause belonging to a document section."""

    clause_id: str
    clause_number: str
    clause_title: Optional[str] = None
    page_number: int
    text: str
    category: Optional[str] = Field(default=None, description="Primary classification from 16 categories")
    secondary_tags: List[str] = Field(default_factory=list, description="Secondary functional classifications")
    subclauses: List["ClauseNode"] = Field(default_factory=list)


class DocumentSection(BaseModel):
    """Hierarchical section node preserving original heading and semantic mapping."""

    section_id: str
    parent_section_id: Optional[str] = None
    clause_number: Optional[str] = None
    original_section_name: str
    standard_section_name: StandardSectionType = StandardSectionType.CUSTOM_UNCLASSIFIED
    start_page: int
    end_page: int
    heading_level: int = 1
    confidence: float = 0.90
    clauses: List[ClauseNode] = Field(default_factory=list)
    table_indices: List[int] = Field(default_factory=list)
    raw_headings_detected: List[str] = Field(default_factory=list)


class TenderStructureIndex(BaseModel):
    """Index of discovered document sections, procurement profile, and clause bodies."""

    document_id: str
    total_pages: int
    sections: List[DocumentSection] = Field(default_factory=list)
    page_to_section_id: Dict[int, str] = Field(default_factory=dict)
    toc_pages: List[int] = Field(default_factory=list)
    portal_instruction_pages: List[int] = Field(default_factory=list)
    exemption_pages: List[int] = Field(default_factory=list)
    procurement_type: str = "other"
    procurement_confidence: float = 0.0
    procurement_signals: List[str] = Field(default_factory=list)
    is_empanelment: bool = False
    is_rate_contract: bool = False
    has_conventional_boq: bool = False
    clause_reference_map: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

    def get_section_by_id(self, sec_id: str) -> Optional[DocumentSection]:
        for sec in self.sections:
            if sec.section_id == sec_id:
                return sec
        return None

    def get_sections_by_standard_type(
        self, std_type: StandardSectionType
    ) -> List[DocumentSection]:
        return [s for s in self.sections if s.standard_section_name == std_type]

    def get_section_for_page(self, page_number: int) -> Optional[DocumentSection]:
        sec_id = self.page_to_section_id.get(page_number)
        if sec_id:
            return self.get_section_by_id(sec_id)
        # Fallback to page range search
        for sec in self.sections:
            if sec.start_page <= page_number <= sec.end_page:
                return sec
        return None

    def is_toc_page(self, page_number: int) -> bool:
        return page_number in self.toc_pages

    def is_portal_instruction_page(self, page_number: int) -> bool:
        return page_number in self.portal_instruction_pages

    def resolve_clause_reference(self, ref_text: str) -> Optional[Dict[str, Any]]:
        """Resolves a reference like 'Clause 24 of GCC' or 'ITB 4.5' to its actual clause body."""
        if not ref_text or not self.clause_reference_map:
            return None
        low = ref_text.lower()
        scope = None
        if "scc" in low or "special condition" in low:
            scope = "scc"
        elif "gcc" in low or "general condition" in low:
            scope = "gcc"
        elif "itb" in low or "instruction" in low:
            scope = "itb"

        m = re.search(r"(?:clause|cl\.?|itb|gcc|scc)\s*(?:no\.?\s*)?(\d+(?:\.\d+)*)", low)
        if not m:
            return None
        num = m.group(1)
        norm_q = re.sub(r"\.0+$", "", num)
        candidates = []
        if scope:
            candidates.extend([f"{scope}:{num}", f"{scope}:{norm_q}", f"{scope}:{norm_q}.0"])
        candidates.extend([f"clause:{num}", f"clause:{norm_q}", f"clause:{norm_q}.0"])
        for key in candidates:
            if key in self.clause_reference_map:
                return self.clause_reference_map[key]
        # Prefix fallback (e.g. 24 matches 24.1)
        for k, val in self.clause_reference_map.items():
            if scope and not k.startswith(f"{scope}:"):
                continue
            c_num = re.sub(r"\.0+$", "", str(val.get("clause_number", "")))
            if c_num == norm_q:
                return val
        return None


# ---------------------------------------------------------------------------
# Robust Section Pattern Matchers
# ---------------------------------------------------------------------------

_ROMAN_NUMS = r"(?:I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XIII|XIV|XV|XVI|XVII|XVIII|XIX|XX)"


class TenderStructureEngine:
    """Discovers, delimits, and semantically classifies sections across any tender."""

    def __init__(self) -> None:
        pass

    def discover_structure(
        self,
        pages: Union[List[Any], str, Dict[str, Any]],
        document_id: str = "doc",
        filename: str = "tender.pdf",
    ) -> TenderStructureIndex:
        """Parses page texts and headings to construct an unambiguous TenderStructureIndex."""
        if isinstance(pages, str):
            # If path string was provided, parse document first
            try:
                try:
                    from app.services.document_parser import document_parser
                except ImportError:
                    from backend.app.services.document_parser import document_parser
                parsed = document_parser.parse(pages)
                pages = parsed.get("pages") or []
                filename = parsed.get("filename") or filename
                document_id = parsed.get("document_id") or document_id
            except Exception as e:
                logger.warning(f"Failed to parse document for structure discovery: {e}")
                return TenderStructureIndex(document_id=document_id, total_pages=0)
        elif isinstance(pages, dict):
            pages = pages.get("pages") or []

        if not pages:
            return TenderStructureIndex(document_id=document_id, total_pages=0)

        total_pages = len(pages)
        page_texts: List[Tuple[int, str]] = [
            self._extract_page_num_and_text(pg, idx) for idx, pg in enumerate(pages)
        ]

        # -------------------------------------------------------------------
        # Pass 0: Structural TOC, Portal Instruction & Exemption Page Detection
        # -------------------------------------------------------------------
        toc_pages = self._detect_toc_pages(page_texts)
        portal_pages = self._detect_portal_instruction_pages(page_texts, toc_pages)
        exemption_pages = self._detect_exemption_pages(page_texts, toc_pages)

        discovered_headings: List[Tuple[int, str, Optional[str], int]] = []  # (page, title, clause_no, level)

        # -------------------------------------------------------------------
        # Pass 1: Extract Document Outline / Table of Contents if present
        # -------------------------------------------------------------------
        toc_entries = self._discover_toc_entries(pages, toc_pages=toc_pages)
        if toc_entries:
            for p_num, title, clause_no in toc_entries:
                if 1 <= p_num <= total_pages and p_num not in toc_pages:
                    discovered_headings.append((p_num, title, clause_no, 1))

        # -------------------------------------------------------------------
        # Pass 2: Discover In-Body Visual Headings across body pages
        # -------------------------------------------------------------------
        for p_num, text in page_texts:
            # Never promote TOC pages as substantive section body headings
            if p_num in toc_pages:
                continue

            lines = [l.strip() for l in text.splitlines() if l.strip()]

            for i, line in enumerate(lines[:15]):  # Look in the top 15 lines of each page
                matched_sec = self._parse_heading(line, lines, i)
                if matched_sec:
                    clause_no, title = matched_sec
                    # Discard if title looks like prose
                    if title.endswith(",") or len(title.split()) > 15:
                        continue
                    # Avoid duplicate heading on exact same page
                    if not any(dh[0] == p_num and dh[1].lower() == title.lower() for dh in discovered_headings):
                        discovered_headings.append((p_num, title, clause_no, 1))
                        break  # Take primary section heading for page

        # Sort all discovered headings strictly by page number
        discovered_headings.sort(key=lambda x: x[0])

        # Filter out duplicates and false positives
        body_headings = self._deduplicate_and_filter_headings(discovered_headings, total_pages)

        # -------------------------------------------------------------------
        # Pass 3: Delimit Section Boundaries & Build Tree
        # -------------------------------------------------------------------
        sections: List[DocumentSection] = []
        page_to_section: Dict[int, str] = {}

        if not body_headings:
            fallback_sec = DocumentSection(
                section_id="sec_01_general",
                original_section_name="General Tender Notice & Document",
                standard_section_name=StandardSectionType.BASIC_INFORMATION_AND_NOTICE,
                start_page=1,
                end_page=total_pages,
            )
            sections.append(fallback_sec)
            for p in range(1, total_pages + 1):
                page_to_section[p] = fallback_sec.section_id
        else:
            if body_headings[0][0] > 1:
                init_sec = DocumentSection(
                    section_id="sec_00_preamble",
                    original_section_name="Notice Inviting Tender / Preamble",
                    standard_section_name=StandardSectionType.BASIC_INFORMATION_AND_NOTICE,
                    start_page=1,
                    end_page=body_headings[0][0] - 1,
                )
                sections.append(init_sec)
                for p in range(1, body_headings[0][0]):
                    page_to_section[p] = init_sec.section_id

            for idx, (start_p, title, clause_no, level) in enumerate(body_headings):
                if idx + 1 < len(body_headings):
                    next_start = body_headings[idx + 1][0]
                    end_p = max(start_p, next_start - 1) if next_start > start_p else start_p
                else:
                    end_p = total_pages

                std_type, conf = self.classify_section(title, clause_no)
                clean_slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")[:20]
                sec_id = f"sec_{len(sections)+1:02d}_{clean_slug}"

                sec_node = DocumentSection(
                    section_id=sec_id,
                    clause_number=clause_no,
                    original_section_name=title,
                    standard_section_name=std_type,
                    start_page=start_p,
                    end_page=end_p,
                    heading_level=level,
                    confidence=conf,
                )

                sec_node.clauses = self._extract_section_clauses(pages, start_p, end_p, parent_section_title=title)
                sections.append(sec_node)

                for p in range(start_p, end_p + 1):
                    page_to_section[p] = sec_id

        # Fill any remaining unassigned pages
        for p in range(1, total_pages + 1):
            if p not in page_to_section and sections:
                page_to_section[p] = sections[-1].section_id

        # Override section classification for verified TOC / Portal / Exemption pages
        for sec in sections:
            sec_pages = set(range(sec.start_page, sec.end_page + 1))
            if sec_pages and sec_pages.issubset(toc_pages):
                sec.standard_section_name = StandardSectionType.TABLE_OF_CONTENTS
            elif sec_pages and sec_pages.issubset(portal_pages):
                sec.standard_section_name = StandardSectionType.PORTAL_AND_SUBMISSION_INSTRUCTIONS
            elif sec_pages and sec_pages.issubset(exemption_pages):
                sec.standard_section_name = StandardSectionType.STARTUP_AND_MSE_EXEMPTIONS

        # Pass 4: Procurement-Type Classification & GCC/SCC/ITB Clause Reference Map
        proc_info = self.classify_procurement_type(page_texts, sections, toc_pages)
        clause_ref_map = self._build_clause_reference_map(page_texts, sections, toc_pages)

        return TenderStructureIndex(
            document_id=document_id,
            total_pages=total_pages,
            sections=sections,
            page_to_section_id=page_to_section,
            toc_pages=sorted(toc_pages),
            portal_instruction_pages=sorted(portal_pages),
            exemption_pages=sorted(exemption_pages),
            procurement_type=proc_info["procurement_type"],
            procurement_confidence=proc_info["confidence"],
            procurement_signals=proc_info["signals"],
            is_empanelment=proc_info["is_empanelment"],
            is_rate_contract=proc_info["is_rate_contract"],
            has_conventional_boq=proc_info["has_conventional_boq"],
            clause_reference_map=clause_ref_map,
        )

    # -----------------------------------------------------------------------
    # Helper Methods
    # -----------------------------------------------------------------------

    def _parse_heading(
        self, line: str, lines: List[str], line_idx: int
    ) -> Optional[Tuple[Optional[str], str]]:
        """Parses both single-line and adjacent two-line section headers."""
        line_clean = line.strip()
        if len(line_clean) < 3 or len(line_clean) > 130:
            return None

        # 1. Alphanumeric / Roman section marker on line alone e.g. "SECTION – I" or "SCHEDULE VII"
        m_alone = re.match(r"^(?:SECTION|SCHEDULE|PART)\s*[-–—:]?\s*([A-Z0-9]+|[IVXLCDM]+)$", line_clean, re.I)
        if m_alone:
            sec_num = m_alone.group(1).upper()
            title = ""
            if line_idx + 1 < len(lines):
                cand = lines[line_idx + 1].strip()
                # If cand is not another section marker or date header
                if cand and not re.match(r"^(?:SECTION|SCHEDULE|PAGE|DATE)\b", cand, re.I):
                    title = cand
            full_title = f"{line_clean}: {title}" if title else line_clean
            return sec_num, full_title

        # 2. Combined section marker + title on same line e.g. "SECTION – D BIDDER'S ELIGIBILITY CRITERIA"
        m_comb = re.match(r"^(?:SECTION|SCHEDULE|PART)\s*[-–—:]?\s*([A-Z0-9]+|[IVXLCDM]+)[\s.:\-–—]+([A-Z][^\n\r]+)", line_clean, re.I)
        if m_comb:
            return m_comb.group(1).upper(), line_clean

        # 3. Explicit Roman Schedule e.g. "II. PRE-QUALIFICATION CRITERIA:" or "VII. SCHEDULE FOR TECHNICAL SPECIFICATION"
        m_rom = re.match(rf"^({_ROMAN_NUMS})\.[\s.:\-–—]+([A-Z][^\n\r]+)", line_clean)
        if m_rom:
            return m_rom.group(1), line_clean

        # 4. Prominent Uppercase Headings e.g. "BIDDER'S ELIGIBILITY CRITERIA", "UN-PRICE BILL OF MATERIAL"
        m_prom = re.match(
            r"^(?:BIDDER(?:['’]S)?\s+ELIGIBILITY CRITERIA|PRE-QUALIFICATION CRITERIA|ELIGIBILITY CRITERIA|QUALIFYING REQUIREMENTS|SCOPE OF WORK|TECHNICAL SPECIFICATIONS?|UN-PRICE BILL OF MATERIAL|BILL OF (?:QUANTITIES|MATERIALS)|IMPORTANT CONDITIONS|INSTRUCTIONS? TO BIDDERS?|GENERAL CONDITIONS OF CONTRACT|SPECIAL CONDITIONS OF CONTRACT|BID FORM|FORMS AND TEMPLATES)\b[^\n\r]*",
            line_clean,
            re.I,
        )
        if m_prom:
            return None, line_clean

        return None

    def _extract_page_num_and_text(self, page: Any, idx: int) -> Tuple[int, str]:
        """Normalizes dict or PageRecord into (1-based page_number, text)."""
        if isinstance(page, dict):
            p_num = int(page.get("page_number") or (idx + 1))
            text = str(page.get("native_text") or page.get("text") or "")
        else:
            p_num = int(getattr(page, "page_number", idx + 1))
            text = str(getattr(page, "native_text", getattr(page, "text", str(page))))
        return p_num, text

    def _detect_toc_pages(self, page_texts: List[Tuple[int, str]]) -> Set[int]:
        """Detects Table of Contents / Index pages via structural layout density, not keywords alone."""
        toc_pages: Set[int] = set()
        for p_num, text in page_texts:
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            if len(lines) < 5:
                continue

            dot_leader_lines = 0
            trailing_num_lines = 0
            clause_ptr_lines = 0
            long_prose_lines = 0

            for line in lines:
                if re.search(r"\.{3,}\s*\d{1,3}\s*$", line):
                    dot_leader_lines += 1
                elif re.search(r"\s{2,}\d{1,3}\s*$", line) and len(line) < 120:
                    trailing_num_lines += 1
                if re.search(r"\bclause\s+\d+(?:\.\d+)?\s+of\s+(?:gcc|scc|itb)\b", line, re.I):
                    clause_ptr_lines += 1
                if len(line) > 140 and "." in line[:-1]:
                    long_prose_lines += 1

            total_l = max(len(lines), 1)
            structural_toc_ratio = (dot_leader_lines + trailing_num_lines) / total_l
            has_toc_header = any(
                re.search(r"\b(?:table of contents|contents of (?:the )?tender|index of (?:documents|sections)|section-wise index)\b", l, re.I)
                for l in lines[:8]
            )

            # Structural proof: either dense dot-leader/page-number rows with low prose,
            # or a TOC header paired with >=3 structural index lines, or dense GCC/SCC pointer index
            if (dot_leader_lines >= 4 and long_prose_lines <= 3) or (
                structural_toc_ratio >= 0.35 and (dot_leader_lines + trailing_num_lines) >= 5 and long_prose_lines <= 4
            ) or (has_toc_header and (dot_leader_lines + trailing_num_lines) >= 3) or (
                clause_ptr_lines >= 4 and long_prose_lines <= 3
            ):
                toc_pages.add(p_num)

        return toc_pages

    def _detect_portal_instruction_pages(
        self, page_texts: List[Tuple[int, str]], toc_pages: Set[int]
    ) -> Set[int]:
        """Detects e-procurement portal help/instruction pages via multi-signal context."""
        portal_pages: Set[int] = set()
        portal_cues = (
            "digital signature certificate",
            "other important documents",
            "e-tendering portal",
            "eprocure.gov.in",
            "nic e-procurement",
            "bidder enrollment",
            "browser settings",
            "java",
            "cover-1",
            "cover-2",
            "upload scanned copy",
            "boq_",
            "helpdesk",
            "packet",
            "dsc token",
            "decrypt",
            "my space",
        )
        substantive_cues = (
            "liquidated damages",
            "performance security",
            "warranty period",
            "annual turnover",
            "similar work",
            "technical specification",
            "arbitration",
            "force majeure",
        )
        for p_num, text in page_texts:
            if p_num in toc_pages:
                continue
            low = text.lower()
            portal_hits = sum(1 for cue in portal_cues if cue in low)
            substantive_hits = sum(1 for cue in substantive_cues if cue in low)
            has_portal_heading = bool(
                re.search(r"instruction(?:s)?\s+(?:for|to)\s+(?:online\s+bid\s+submission|e-?tendering|bidders?\s+on\s+portal)|guidance\s+for\s+e-?tendering", low)
            )
            if (portal_hits >= 4 and substantive_hits == 0) or (has_portal_heading and portal_hits >= 2 and substantive_hits <= 1):
                portal_pages.add(p_num)
        return portal_pages

    def _detect_exemption_pages(
        self, page_texts: List[Tuple[int, str]], toc_pages: Set[int]
    ) -> Set[int]:
        """Identifies pages primarily defining Startup / MSE / DPIIT / NSIC exemptions."""
        exemption_pages: Set[int] = set()
        for p_num, text in page_texts:
            if p_num in toc_pages:
                continue
            low = text.lower()
            cues = sum(
                1
                for k in (
                    "dpiit",
                    "startup",
                    "start-up",
                    "micro and small enterprise",
                    "mse",
                    "nsic",
                    "udyam",
                    "prior turnover",
                    "prior experience",
                    "not exceeding inr 25 crore",
                    "exemption from emd",
                )
                if k in low
            )
            if cues >= 3 and any(k in low for k in ("definition", "exemption", "relaxation", "eligibility for startup", "public procurement policy")):
                exemption_pages.add(p_num)
        return exemption_pages

    def _discover_toc_entries(
        self, pages: List[Any], toc_pages: Optional[Set[int]] = None
    ) -> List[Tuple[int, str, Optional[str]]]:
        """Scans verified TOC pages (or introductory pages) for Table of Contents entries."""
        entries: List[Tuple[int, str, Optional[str]]] = []
        scan_indices = (
            [i for i, pg in enumerate(pages) if self._extract_page_num_and_text(pg, i)[0] in toc_pages]
            if toc_pages
            else list(range(min(6, len(pages))))
        )
        for p_idx in scan_indices:
            _, text = self._extract_page_num_and_text(pages[p_idx], p_idx)
            if not toc_pages and not any(k in text.lower() for k in ("table of contents", "contents of the tender", "index of documents", "index")):
                continue

            lines = [l.strip() for l in text.splitlines() if l.strip()]
            for i, line in enumerate(lines):
                m_toc = re.search(
                    r"^(?:(?:SECTION|SCHEDULE|PART)\s*[-–—:]?\s*([A-Z0-9IVXLCDM]+)[\s.:\-–—]+|([IVXLCDM]+)\.\s*)([^\n\r]+?)(?:[\s\.]{2,}(\d{1,3}))?$",
                    line,
                    re.I,
                )
                if m_toc:
                    clause_no = m_toc.group(1) or m_toc.group(2)
                    title = m_toc.group(3).strip().rstrip(".")
                    page_str = m_toc.group(4)
                    if not page_str and i + 1 < len(lines) and re.fullmatch(r"\d{1,3}", lines[i + 1]):
                        page_str = lines[i + 1]

                    if page_str and str(page_str).isdigit():
                        p_val = int(page_str)
                        entries.append((p_val, f"{clause_no}. {title}" if clause_no else title, clause_no))

        return entries

    def _deduplicate_and_filter_headings(
        self,
        headings: List[Tuple[int, str, Optional[str], int]],
        total_pages: int,
    ) -> List[Tuple[int, str, Optional[str], int]]:
        """Filters duplicate headings and suppresses false positives."""
        cleaned: List[Tuple[int, str, Optional[str], int]] = []
        seen_pages = set()

        for p_num, title, clause_no, level in headings:
            if p_num > total_pages or p_num < 1:
                continue
            if p_num in seen_pages:
                continue
            seen_pages.add(p_num)
            cleaned.append((p_num, title, clause_no, level))

        return cleaned

    def _extract_section_clauses(
        self, pages: List[Dict[str, Any]], start_p: int, end_p: int, parent_section_title: Optional[str] = None
    ) -> List[ClauseNode]:
        """Extracts numbered subclauses within a section's page boundaries and assigns 16-category classification."""
        clauses: List[ClauseNode] = []
        for p in range(start_p, min(end_p + 1, len(pages) + 1)):
            text = str(pages[p - 1].get("native_text") or pages[p - 1].get("text") or "")
            lines = [l.strip() for l in text.splitlines() if l.strip()]

            for line in lines:
                m_cl = re.match(
                    r"^(\d+(?:\.\d+)*|[a-z]\))\s+([A-Z][^\n\r.]+)",
                    line,
                )
                if m_cl:
                    c_num = m_cl.group(1)
                    c_title = m_cl.group(2).strip()
                    cat, sec_tags = self.classify_clause(line, parent_section_title)
                    clauses.append(
                        ClauseNode(
                            clause_id=f"p{p}_cl_{c_num}",
                            clause_number=c_num,
                            clause_title=c_title,
                            page_number=p,
                            text=line,
                            category=cat,
                            secondary_tags=sec_tags,
                        )
                    )
        return clauses

    def classify_clause(self, text: str, parent_section_title: Optional[str] = None) -> Tuple[str, List[str]]:
        """Classifies a clause into one of the 16 primary categories plus secondary tags.

        Critical Rule:
        Do not classify all numbered clauses as pre-qualification criteria!
        - Turnover requirements -> Financial Eligibility
        - Camera resolution -> Technical Specifications
        - Installation at facilities -> Scope of Work
        - Camera quantities -> BOQ
        - Response within 4 hours -> SLA
        - Three-year warranty -> Warranty and Maintenance
        - Penalties / Liquidated damages -> Penalties and Liquidated Damages
        - PBG / Security Deposit -> Performance Security
        - Milestones / Payment -> Payment Milestones
        - Tender Fee / EMD -> Tender Fee and EMD
        - Dates / Submission -> Important Dates
        """
        t_low = text.lower()
        sec_low = (parent_section_title or "").lower()
        secondary_tags: List[str] = []

        # 1. Turnover / Net worth / Profit -> Financial Eligibility
        if any(k in t_low for k in ("turnover", "net worth", "profit-making", "profit making", "audited balance sheet", "annual turnover", "financial capability")):
            primary = "Financial Eligibility"
            if "eligibility" in sec_low or "pre-qualification" in sec_low:
                secondary_tags.append("Pre-Qualification Criteria")
            return primary, secondary_tags

        # 2. Performance Security / PBG / Security Deposit
        if any(k in t_low for k in ("performance security", "performance bank guarantee", "pbg", "security deposit", "retention money", "sd amount")):
            primary = "Performance Security"
            if "commercial" in sec_low:
                secondary_tags.append("Commercial Conditions")
            return primary, secondary_tags

        # 3. Penalties & Liquidated Damages
        if any(k in t_low for k in ("liquidated damages", "penalty for delay", "deduction for delay", "ld clause", "penalties")):
            primary = "Penalties and Liquidated Damages"
            if "contract" in sec_low or "legal" in sec_low:
                secondary_tags.append("Contract and Legal Conditions")
            return primary, secondary_tags

        # 4. Payment Milestones
        if any(k in t_low for k in ("payment terms", "payment milestone", "advance payment", "stage payment", "mobilization advance", "bill submission", "100% on acceptance", "60% on delivery", "payment schedule")):
            primary = "Payment Milestones"
            if "commercial" in sec_low:
                secondary_tags.append("Commercial Conditions")
            return primary, secondary_tags

        # 5. SLA (Service Level Agreement)
        if any(k in t_low for k in ("sla", "response time", "resolution time", "uptime", "downtime", "breakdown attendance", "fault restoration", "mean time to repair", "mttr")):
            primary = "SLA"
            if "warranty" in t_low or "maintenance" in t_low:
                secondary_tags.append("Warranty and Maintenance")
            return primary, secondary_tags

        # 6. Warranty and Maintenance
        if any(k in t_low for k in ("warranty", "comprehensive warranty", "amc", "camc", "maintenance period", "preventive maintenance", "onsite support")):
            primary = "Warranty and Maintenance"
            if "sla" in t_low:
                secondary_tags.append("SLA")
            return primary, secondary_tags

        # 7. BOQ (Quantities, Bill of Materials)
        if any(k in t_low for k in ("quantity", "qty", "nos.", "pcs", "schedule of items", "bill of quantities", "bill of material", "un-price boq")):
            primary = "BOQ"
            if "specification" in t_low or "technical" in t_low:
                secondary_tags.append("Technical Specifications")
            return primary, secondary_tags

        # 8. Technical Specifications (Resolution, megapixel, CPU, specs)
        if any(k in t_low for k in ("resolution", "megapixel", "fps", "sensor", "lens", "camera housing", "ip67", "ik10", "poe", "ethernet", "processor", "ram", "storage", "codec", "technical specification")):
            primary = "Technical Specifications"
            if "boq" in sec_low:
                secondary_tags.append("BOQ")
            return primary, secondary_tags

        # 9. Scope of Work (Installation, deployment at sites/facilities)
        if any(k in t_low for k in ("installation at", "deployment across", "commissioning of", "scope of work", "facilities", "site survey", "handing over", "implementation at")):
            primary = "Scope of Work"
            return primary, secondary_tags

        # 10. Tender Fee and EMD
        if any(k in t_low for k in ("earnest money", "emd", "bid security", "tender fee", "cost of tender", "document fee", "processing fee")):
            primary = "Tender Fee and EMD"
            return primary, secondary_tags

        # 11. Important Dates
        if any(k in t_low for k in ("last date", "submission deadline", "pre-bid meeting", "bid opening date", "closing date", "due date")):
            primary = "Important Dates"
            return primary, secondary_tags

        # 12. Technical Eligibility (Past Experience / Similar Work / MAF)
        if any(k in t_low for k in ("similar work", "similar project", "similar nature", "past experience", "work order", "maf", "manufacturer authorization", "oem authorization")):
            primary = "Technical Eligibility"
            secondary_tags.append("Pre-Qualification Criteria")
            return primary, secondary_tags

        # 13. Pre-Qualification Criteria (Registration, ISO, continuous business, blacklisting)
        if any(k in t_low for k in ("continuous business", "incorporation", "gstin", "pan", "non-blacklisting", "iso 9001", "pre-qualification", "eligibility criteria", "proprietorship", "joint venture", "consortium")):
            primary = "Pre-Qualification Criteria"
            return primary, secondary_tags

        # 14. Commercial Conditions
        if any(k in t_low for k in ("price bid", "commercial bid", "taxes and duties", "gst extra", "firm price", "currency")):
            primary = "Commercial Conditions"
            return primary, secondary_tags

        # 15. Contract and Legal Conditions
        if any(k in t_low for k in ("arbitration", "jurisdiction", "governing law", "termination", "force majeure", "indemnity", "confidentiality", "intellectual property", "corrupt practice")):
            primary = "Contract and Legal Conditions"
            return primary, secondary_tags

        # 16. Fallback from parent section
        if "scope" in sec_low:
            return "Scope of Work", secondary_tags
        elif "technical" in sec_low:
            return "Technical Specifications", secondary_tags
        elif "eligib" in sec_low or "qualif" in sec_low:
            return "Pre-Qualification Criteria", secondary_tags
        elif "commercial" in sec_low:
            return "Commercial Conditions", secondary_tags
        elif "contract" in sec_low or "legal" in sec_low or "general condition" in sec_low:
            return "Contract and Legal Conditions", secondary_tags

        return "Tender Overview", secondary_tags

    # -----------------------------------------------------------------------
    # Semantic Classification into Standard Section Types
    # -----------------------------------------------------------------------

    def classify_section(
        self, original_title: str, clause_number: Optional[str] = None
    ) -> Tuple[StandardSectionType, float]:
        """Maps an arbitrary original section name to a standard functional category."""
        title_norm = re.sub(r"\s+", " ", original_title.lower().replace("’", "'").replace("‘", "'"))

        # 1. Eligibility & Pre-Qualification
        if any(k in title_norm for k in ("eligibility", "pre-qualification", "qualification criteria", "qualifying requirement", "technical capability", "turnover statement")):
            return StandardSectionType.ELIGIBILITY_AND_QUALIFICATION, 0.98

        # 2. Bill of Quantities / Bill of Materials (BOQ / BOM)
        if any(k in title_norm for k in ("bill of material", "bill of quantit", "un-price bill", "schedule of quantit", "boq", "bom", "schedule of items")):
            return StandardSectionType.BILL_OF_QUANTITIES_BOQ, 0.98

        # 3. Technical Specifications
        if any(k in title_norm for k in ("technical specification", "technical requirement", "specifications & requirement", "equipment specification")):
            return StandardSectionType.TECHNICAL_SPECIFICATIONS, 0.97

        # 4. Scope of Work & Objectives
        if any(k in title_norm for k in ("scope of work", "project objective", "preamble", "schedule for scope", "background & objective", "broad scope")):
            return StandardSectionType.SCOPE_OF_WORK, 0.95

        # 5. Dates & Submission Schedule
        if any(k in title_norm for k in ("date and time schedule", "time schedule", "time of completion", "delivery & deployment", "key dates", "schedule of tender")):
            return StandardSectionType.BID_SUBMISSION_AND_SCHEDULE, 0.95

        # 6. Service Infrastructure, SLA & Warranty
        if any(k in title_norm for k in ("servicing and maintenance", "service level", "sla", "service infrastructure", "maintenance infrastructure")):
            return StandardSectionType.SERVICE_LEVEL_AGREEMENTS_AND_WARRANTY, 0.96

        # 7. Commercial & Financial
        if any(k in title_norm for k in ("commercial bid", "schedule for commercial", "price bid", "financial capability", "payment terms", "tender fee", "earnest money", "techno commercial evaluation", "commercial evaluation")):
            return StandardSectionType.COMMERCIAL_AND_FINANCIAL_TERMS, 0.95

        # 8. Forms, Declarations & Annexures
        if any(k in title_norm for k in ("schedule for forms", "forms", "bid form", "declaration", "checklist", "annexure", "format of", "proforma", "authorization form", "manufacturer's authorization")):
            return StandardSectionType.FORMS_TEMPLATES_AND_DECLARATIONS, 0.94

        # 8b. Bid Data Sheet / GCC / SCC / Evaluation
        if any(k in title_norm for k in ("bid data sheet", "bds")):
            return StandardSectionType.BID_DATA_SHEET, 0.96
        if any(k in title_norm for k in ("special conditions of contract", "scc")):
            return StandardSectionType.SPECIAL_CONDITIONS_OF_CONTRACT, 0.96
        if any(k in title_norm for k in ("general conditions of contract", "gcc")):
            return StandardSectionType.GENERAL_CONDITIONS_OF_CONTRACT, 0.96
        if any(k in title_norm for k in ("evaluation", "award criteria", "selection method", "qcbs")):
            return StandardSectionType.EVALUATION_AND_AWARD_CRITERIA, 0.94

        # 9. Contractual & Legal Conditions
        if any(k in title_norm for k in ("important conditions", "instruction to bidder", "instructions to bidder", "contract agreement", "penalty for delay")):
            return StandardSectionType.CONTRACTUAL_AND_LEGAL_TERMS, 0.92
        if any(k in title_norm for k in ("guidance for e-tendering", "online bid submission", "portal instruction")):
            return StandardSectionType.PORTAL_AND_SUBMISSION_INSTRUCTIONS, 0.94

        # 10. Basic Information / Notice
        if any(k in title_norm for k in ("notice inviting", "nit", "invitation for bid", "general notice")):
            return StandardSectionType.BASIC_INFORMATION_AND_NOTICE, 0.90

        # Unclassified / novel section
        return StandardSectionType.CUSTOM_UNCLASSIFIED, 0.70

    def classify_procurement_type(
        self,
        page_texts: List[Tuple[int, str]],
        sections: List[DocumentSection],
        toc_pages: Set[int],
    ) -> Dict[str, Any]:
        """Evidence-based procurement structure classification without tender-specific rules."""
        body_text = "\n".join(t for p, t in page_texts if p not in toc_pages)
        head_text = "\n".join(t for p, t in page_texts[:3])
        low_head = head_text.lower()
        low_body = body_text.lower()

        scores: Dict[str, float] = {
            "empanelment": 0.0,
            "rate_contract": 0.0,
            "hardware_equipment": 0.0,
            "it_software": 0.0,
            "services": 0.0,
            "works_construction": 0.0,
            "consultancy": 0.0,
            "amc_maintenance": 0.0,
            "turnkey_project": 0.0,
            "goods_supply": 0.0,
        }
        signals: List[str] = []

        def _count(pattern: str, text: str) -> int:
            return len(re.findall(pattern, text, re.I))

        if re.search(r"\bempanelment\b|\bempanelled\b", low_head):
            scores["empanelment"] += 5.0
            signals.append("Empanelment explicitly stated in opening pages")
        scores["empanelment"] += min(4.0, _count(r"\bempanelment\b", low_body) * 0.4)

        if re.search(r"\brate contract\b|\bannual rate\b", low_head):
            scores["rate_contract"] += 4.5
            signals.append("Rate contract stated in opening pages")
        scores["rate_contract"] += min(3.0, _count(r"\brate contract\b", low_body) * 0.4)

        if re.search(r"\b(?:desktop|server|workstation|laptop|cctv|camera|nvr|switch|hardware|equipment|instrument|machinery)\b", low_head):
            scores["hardware_equipment"] += 3.5
            signals.append("Hardware/equipment procurement indicators in opening pages")
        scores["hardware_equipment"] += min(3.5, _count(r"\b(?:oem|manufacturer authorization|processor|ram|ssd|megapixel|warranty|installation and commissioning)\b", low_body) * 0.35)

        if re.search(r"\b(?:software|platform|cloud|application|saas|ai-native|digital|portal|it system)\b", low_head):
            scores["it_software"] += 3.0
        scores["it_software"] += min(3.0, _count(r"\b(?:api|integration|cloud|cyber|uptime|sla|software license|source code)\b", low_body) * 0.3)

        if re.search(r"\b(?:manpower|housekeeping|security services|outsourcing|operation and maintenance|service provider|managed service)\b", low_head):
            scores["services"] += 3.5
        scores["services"] += min(3.0, _count(r"\b(?:manpower|shift|deployment of staff|service level|monthly billing)\b", low_body) * 0.3)

        if re.search(r"\b(?:civil work|construction|renovation|road|building|structural|excavation|cpwd|pwd)\b", low_head):
            scores["works_construction"] += 4.0
        scores["works_construction"] += min(3.0, _count(r"\b(?:measurement book|defect liability|running account bill|site handover|boq earthwork)\b", low_body) * 0.4)

        if re.search(r"\b(?:consultancy|advisory|consultant|dpr|feasibility study|qcbs)\b", low_head):
            scores["consultancy"] += 4.0
        if re.search(r"\b(?:amc|camc|comprehensive annual maintenance)\b", low_head):
            scores["amc_maintenance"] += 4.0
        if re.search(r"\b(?:turnkey|sitc|supply,\s*installation,\s*testing\s*(?:and|&)\s*commissioning)\b", low_body):
            scores["turnkey_project"] += 2.5
        if re.search(r"\b(?:supply of|name of goods|purchase of|procurement of goods)\b", low_head):
            scores["goods_supply"] += 3.0

        # Detect whether document actually contains a conventional item/quantity BOQ or Schedule of Requirements
        has_boq_sec = any(s.standard_section_name == StandardSectionType.BILL_OF_QUANTITIES_BOQ for s in sections)
        has_boq_table_cues = bool(
            re.search(r"\b(?:sl\.?\s*no|s\.?\s*no|item\s*no)\b.{0,160}\b(?:qty|qt\s*y|quantity|unit\s*rate|units?|nos\.?)\b", low_body, re.I | re.S)
        )
        has_sched_req_qty = bool(
            re.search(r"\bschedule\s+of\s+requirements\b", low_body, re.I)
            and re.search(r"\bquantity\s*[:\-]?\s*\d+\b", low_body, re.I)
        )
        qty_unit_rows = len(
            re.findall(r"(?:^|\n)\s*\d+(?:\.\d+)?\s+(?:nos?\.?|units?|mtrs?|pcs|sets?|lumpsum)\b", low_body, re.I)
        )
        has_conventional_boq = (has_boq_sec or has_boq_table_cues or has_sched_req_qty or qty_unit_rows >= 3) and not (
            scores["empanelment"] >= 6.0 and not has_boq_sec
        )

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_type, top_score = ranked[0]
        second_type, second_score = ranked[1]

        if top_score < 2.0:
            chosen = "other"
            conf = 0.45
        elif top_score >= 4.0 and second_score >= 3.5 and abs(top_score - second_score) <= 1.2 and top_type not in ("empanelment", "rate_contract"):
            chosen = "hybrid_mixed"
            conf = 0.78
            signals.append(f"Mixed signals: {top_type} + {second_type}")
        else:
            chosen = top_type
            conf = min(0.96, round(0.55 + (top_score / 12.0), 2))

        return {
            "procurement_type": chosen,
            "confidence": conf,
            "signals": signals[:6],
            "is_empanelment": scores["empanelment"] >= 4.5,
            "is_rate_contract": scores["rate_contract"] >= 4.0,
            "has_conventional_boq": has_conventional_boq,
        }

    def _build_clause_reference_map(
        self,
        page_texts: List[Tuple[int, str]],
        sections: List[DocumentSection],
        toc_pages: Set[int],
    ) -> Dict[str, Dict[str, Any]]:
        """Extracts substantive GCC/SCC/ITB clause bodies (never TOC pointers) keyed by scope+number."""
        clause_map: Dict[str, Dict[str, Any]] = {}

        for p_num, text in page_texts:
            if p_num in toc_pages:
                continue

            sec = None
            for s in sections:
                if s.start_page <= p_num <= s.end_page:
                    sec = s
                    break
            sec_title = (sec.original_section_name if sec else "")
            sec_low = (sec_title + "\n" + text[:300]).lower()

            scope = "clause"
            if "special conditions of contract" in sec_low or re.search(r"\bscc\b", sec_low):
                scope = "scc"
            elif "general conditions of contract" in sec_low or re.search(r"\bgcc\b", sec_low):
                scope = "gcc"
            elif "instruction to bidder" in sec_low or "instructions to bidder" in sec_low or re.search(r"\bitb\b", sec_low):
                scope = "itb"

            lines = [l.rstrip() for l in text.splitlines()]
            n = len(lines)
            i = 0
            while i < n:
                line = lines[i].strip()
                # Match single-line ("24.0 Contract Performance Security") OR two-line ("24.0\nContract...")
                m = re.match(r"^(\d{1,3}(?:\.\d{1,2})?)\.?\s+([A-Za-z][^\n]{2,100})$", line)
                c_num: Optional[str] = None
                c_title: Optional[str] = None
                body_start_idx = i + 1
                if m:
                    c_num = m.group(1)
                    c_title = m.group(2).strip()
                elif re.fullmatch(r"\d{1,3}\.\d{1,2}", line) and i + 1 < n:
                    nxt_title = lines[i + 1].strip()
                    if re.match(r"^[A-Za-z][^\n]{2,100}$", nxt_title):
                        c_num = line
                        c_title = nxt_title
                        body_start_idx = i + 2

                if c_num and c_title:
                    # Reject TOC/index pointer lines like "Contract Performance Security - Clause 24 of GCC" or trailing page nums
                    if re.search(r"(?:\.{3,}\s*\d{1,3}$|-\s*clause\s+\d+\s+of\s+(?:gcc|scc)|page\s+\d+\s+of\s+\d+)", line + " " + c_title, re.I):
                        i += 1
                        continue

                    # Collect body lines until next top-level numbered clause or page end
                    body_lines = [f"{c_num} {c_title}"]
                    j = body_start_idx
                    while j < n and len("\n".join(body_lines)) < 1400:
                        nxt = lines[j].strip()
                        if not nxt:
                            j += 1
                            continue
                        if re.fullmatch(r"\d{1,3}\.0", nxt) or re.match(r"^\d{1,3}\.0\s+[A-Z]", nxt) or re.match(r"^\d{1,3}\.\s+[A-Z][a-zA-Z\s]{3,60}$", nxt):
                            break
                        body_lines.append(nxt)
                        j += 1

                    body_text = "\n".join(body_lines).strip()
                    # Only record if it has genuine clause body text (not just a 1-line heading)
                    if len(body_text) >= len(c_num) + len(c_title) + 35:
                        entry = {
                            "clause_number": c_num,
                            "scope": scope.upper(),
                            "title": c_title,
                            "page_number": p_num,
                            "section_name": sec_title,
                            "body": body_text[:1500],
                        }
                        norm_num = re.sub(r"\.0+$", "", c_num)
                        for key in (f"{scope}:{c_num}", f"{scope}:{norm_num}", f"clause:{norm_num}"):
                            if key not in clause_map or len(body_text) > len(clause_map[key]["body"]):
                                clause_map[key] = entry
                    i = j
                    continue
                i += 1

        return clause_map


# Global singleton
structure_engine = TenderStructureEngine()
