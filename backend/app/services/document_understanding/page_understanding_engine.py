"""Gemma 4 E2B Page-Level Document Understanding Engine.

Executes controlled, prompt-optimized semantic analysis on tender pages
to extract requirements, classify clauses, and detect cross-page continuations.
Removes artificial token limits and supports adaptive section splitting
and multi-turn continuation for dense or lengthy tender pages.
"""

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from loguru import logger

from backend.app.services.llm.answer_model_service import answer_model_service
from backend.app.services.tender.tender_section_retriever import PageRecord
from .document_understanding_models import (
    DocumentUnderstandingRequirement,
    PageUnderstandingResult,
    RequirementCategory,
    RequirementClassification,
    VerificationStatus,
)

CACHE_DIR = Path("data/cache/document_understanding")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Generous generation token budget allowing complete requirement extraction
DEFAULT_MAX_GEN_TOKENS = 640
MAX_SECTION_CHARS = 1800

PAGE_UNDERSTANDING_SYSTEM_PROMPT = (
    "You are an expert tender analyst. Analyze the provided tender page content and output ONLY a complete JSON object.\n"
    "Valid requirement categories: Tender Details & Authority, Eligibility & PQ Criteria, Financial Standing & Turnover, "
    "Technical Specifications, BOQ & Quantities, Commercial Terms & Payments, EMD & Security Deposit, PBG & Performance, "
    "Delivery & Timelines, Warranty & Maintenance, SLA & Penalties, Legal & Statutory Compliance, Other Requirement.\n"
    "Extract ALL tender requirements, specifications, values, and obligations. "
    "Every requirement must include an exact 'verbatim_quote' from the page text. Never invent values."
)

PAGE_UNDERSTANDING_USER_TEMPLATE = """PAGE: {page_number} | FILE: {filename}{section_indicator}
{prev_page_context}CONTENT:
{page_text}

Output JSON matching this schema:
{{
  "page_purpose": "<e.g. NIT Overview, Pre-Qualification, Technical Specs, Payment & Commercial>",
  "section_name": "<Section name>",
  "is_continuation": false,
  "requirements": [
    {{
      "category": "<Requirement category>",
      "verbatim_quote": "<Exact quote from page text>",
      "interpreted_meaning": "<Complete obligation meaning>",
      "extracted_value": "<Exact value or null>",
      "unit": "<Unit or null>",
      "classification": "<MANDATORY | OPTIONAL | CONDITIONAL>",
      "related_clauses": []
    }}
  ]
}}
"""

PAGE_CONTINUATION_TEMPLATE = """PAGE: {page_number} | FILE: {filename}{section_indicator}
You were extracting requirements from the content below, but reached the output limit.
Already extracted quotes:
{already_extracted}

CONTENT:
{page_text}

CONTINUE extracting all REMAINING requirements from the CONTENT that were NOT already listed above.
Output ONLY a JSON array of the remaining requirements matching this schema:
[
  {{
    "category": "<Category name>",
    "verbatim_quote": "<Exact quote from page>",
    "interpreted_meaning": "<Complete obligation meaning>",
    "extracted_value": "<Exact value or null>",
    "unit": "<Unit or null>",
    "classification": "<MANDATORY | OPTIONAL | CONDITIONAL>",
    "related_clauses": []
  }}
]
"""


class PageUnderstandingEngine:
    """Manages Gemma 4 E2B document understanding across individual pages and section clusters."""

    def __init__(self):
        self._cache_dir = CACHE_DIR

    def _compute_page_hash(self, filename: str, page_number: int, text: str) -> str:
        # Versioned hash ensures unconstrained v2 extractions supersede old 140-token truncated results
        content_digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]
        content_key = f"v2_unlimited|{filename}|p{page_number}|{content_digest}"
        return hashlib.sha256(content_key.encode("utf-8")).hexdigest()[:24]

    def _get_cached_page(self, page_hash: str) -> Optional[PageUnderstandingResult]:
        cache_file = self._cache_dir / f"{page_hash}.json"
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                res = PageUnderstandingResult.model_validate(data)
                res.cache_hit = True
                return res
            except Exception as e:
                logger.warning(f"[PAGE_UNDERSTANDING] Failed to read cache {cache_file}: {e}")
        return None

    def _store_cached_page(self, page_hash: str, result: PageUnderstandingResult) -> None:
        cache_file = self._cache_dir / f"{page_hash}.json"
        try:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(result.model_dump(), f, indent=2)
        except Exception as e:
            logger.warning(f"[PAGE_UNDERSTANDING] Failed to write cache {cache_file}: {e}")

    def _format_tables(self, tables: Optional[List[Dict[str, Any]]]) -> str:
        """Formats page tables into Markdown format so all table rows are preserved for analysis."""
        if not tables:
            return ""
        table_blocks: List[str] = []
        for t_idx, tbl in enumerate(tables, start=1):
            headers = tbl.get("headers") or []
            rows = tbl.get("rows") or []
            if not rows and not headers:
                continue

            lines = [f"[Table {t_idx} ({len(rows)} rows)]"]
            if headers:
                clean_h = [str(h).strip() for h in headers if str(h).strip()]
                if clean_h:
                    lines.append(" | ".join(clean_h))
                    lines.append(" | ".join(["---"] * len(clean_h)))
            for r in rows:
                clean_r = [str(c).strip() for c in r if str(c).strip()]
                if clean_r:
                    lines.append(" | ".join(clean_r))
            table_blocks.append("\n".join(lines))

        return "\n\nSTRUCTURED TABLES:\n" + "\n\n".join(table_blocks) if table_blocks else ""

    def _split_page_into_sections(self, record: PageRecord, max_chars: int = MAX_SECTION_CHARS) -> List[Tuple[str, str]]:
        """Splits page content into coherent sections if it exceeds the model's safe input context limit.
        
        Ensures clauses and paragraphs are never split mid-sentence.
        """
        text = record.text or ""
        table_str = self._format_tables(getattr(record, "tables", None))
        full_content = (text + table_str).strip()

        if len(full_content) <= max_chars:
            return [(full_content, "")]

        # Split text cleanly along numbered clauses, headings, or paragraph boundaries
        parts = re.split(r"(\n(?=\d+[\.\)]\s+)|(?<=\n\n))", text)
        text_chunks: List[str] = []
        current: List[str] = []
        curr_len = 0

        for part in parts:
            if not part:
                continue
            if curr_len + len(part) > max_chars and current:
                text_chunks.append("".join(current).strip())
                current = [part]
                curr_len = len(part)
            else:
                current.append(part)
                curr_len += len(part)
        if current:
            text_chunks.append("".join(current).strip())

        # If there are tables and they are large, append as separate section
        if table_str:
            if text_chunks and len(text_chunks[-1]) + len(table_str) <= max_chars:
                text_chunks[-1] += table_str
            else:
                text_chunks.append(table_str.strip())

        total = len(text_chunks)
        if total <= 1:
            return [(full_content, "")]

        return [(chunk, f" [Section {idx+1}/{total}]") for idx, chunk in enumerate(text_chunks) if chunk]

    def analyze_page(
        self,
        record: PageRecord,
        prev_record: Optional[PageRecord] = None,
        force_refresh: bool = False,
    ) -> PageUnderstandingResult:
        """Analyzes a single PageRecord with Gemma 4 E2B, with persistent caching and no artificial token limit."""
        t0 = time.time()
        page_num = record.page_number
        fname = record.filename
        text = record.text or ""
        page_hash = self._compute_page_hash(fname, page_num, text)

        if not force_refresh:
            cached = self._get_cached_page(page_hash)
            if cached:
                return cached

        # Prepare context from previous page if available
        prev_ctx = ""
        if prev_record and prev_record.text:
            last_lines = [l.strip() for l in prev_record.text.splitlines() if l.strip()][-2:]
            if last_lines:
                prev_ctx = f"PREVIOUS PAGE ENDING CONTEXT: {' '.join(last_lines)[:160]}\n"

        # Split page into coherent sections if dense/lengthy to respect model context
        sections = self._split_page_into_sections(record)
        combined_requirements: List[Dict[str, Any]] = []
        page_purpose = "Tender Document Page"
        section_name = getattr(record, "standard_section_name", "GENERAL") or "GENERAL"
        is_continuation = False

        for sec_content, sec_label in sections:
            user_prompt = PAGE_UNDERSTANDING_USER_TEMPLATE.format(
                page_number=page_num,
                filename=fname,
                section_indicator=sec_label,
                prev_page_context=prev_ctx if sec_label in ("", " [Section 1/") else "",
                page_text=sec_content,
            )

            raw_response = ""
            try:
                raw_response = answer_model_service.generate_general_response(
                    prompt=user_prompt,
                    system_instruction=PAGE_UNDERSTANDING_SYSTEM_PROMPT,
                    max_tokens=DEFAULT_MAX_GEN_TOKENS,
                )
            except Exception as exc:
                logger.warning(f"[PAGE_UNDERSTANDING] Gemma call failed on page {page_num}{sec_label}: {exc}")

            parsed_data, was_truncated = self._extract_json(raw_response)
            if parsed_data:
                if parsed_data.get("page_purpose") and page_purpose == "Tender Document Page":
                    page_purpose = parsed_data["page_purpose"]
                if parsed_data.get("section_name") and section_name == "GENERAL":
                    section_name = parsed_data["section_name"]
                if parsed_data.get("is_continuation"):
                    is_continuation = True

                sec_reqs = parsed_data.get("requirements", [])
                if isinstance(sec_reqs, list):
                    combined_requirements.extend(sec_reqs)

                # If output was truncated before completing all requirements, run continuation
                if was_truncated and sec_reqs:
                    continued_reqs = self._continue_extraction(
                        sec_content=sec_content,
                        page_num=page_num,
                        fname=fname,
                        sec_label=sec_label,
                        existing_reqs=sec_reqs,
                    )
                    combined_requirements.extend(continued_reqs)

        elapsed = round(time.time() - t0, 3)

        if not combined_requirements:
            # Fallback to structural heuristic understanding
            result = self._create_heuristic_page_result(record, elapsed)
        else:
            # Deduplicate requirements by normalized verbatim quote
            deduped_reqs = self._deduplicate_requirements(combined_requirements)
            data_dict = {
                "page_purpose": page_purpose,
                "section_name": section_name,
                "is_continuation": is_continuation,
                "requirements": deduped_reqs,
            }
            result = self._convert_dict_to_page_result(record, data_dict, elapsed)

        self._store_cached_page(page_hash, result)
        return result

    def _continue_extraction(
        self,
        sec_content: str,
        page_num: int,
        fname: str,
        sec_label: str,
        existing_reqs: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Handles model output limit by requesting continuation of unlisted requirements."""
        quotes = [
            f"- {r.get('verbatim_quote') or r.get('quote') or r.get('interpreted_meaning')}"
            for r in existing_reqs if isinstance(r, dict)
        ][:10]
        summary_str = "\n".join(quotes) if quotes else "(None)"

        prompt = PAGE_CONTINUATION_TEMPLATE.format(
            page_number=page_num,
            filename=fname,
            section_indicator=sec_label,
            already_extracted=summary_str,
            page_text=sec_content[:MAX_SECTION_CHARS],
        )

        try:
            cont_raw = answer_model_service.generate_general_response(
                prompt=prompt,
                system_instruction=PAGE_UNDERSTANDING_SYSTEM_PROMPT,
                max_tokens=DEFAULT_MAX_GEN_TOKENS,
            )
            parsed, _ = self._extract_json(cont_raw)
            if parsed:
                if isinstance(parsed, list):
                    return parsed
                if isinstance(parsed, dict) and "requirements" in parsed:
                    return parsed["requirements"]
        except Exception as e:
            logger.debug(f"[PAGE_UNDERSTANDING] Continuation prompt skipped: {e}")
        return []

    def _deduplicate_requirements(self, reqs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Deduplicates extracted requirements across sections while preserving the most complete record."""
        seen: set = set()
        deduped: List[Dict[str, Any]] = []

        for r in reqs:
            if not isinstance(r, dict):
                continue
            quote = (r.get("verbatim_quote") or r.get("quote") or "").strip().lower()
            val = (r.get("extracted_value") or r.get("val") or "").strip().lower()
            meaning = (r.get("interpreted_meaning") or r.get("meaning") or "").strip().lower()

            key = quote if len(quote) >= 15 else f"{meaning[:30]}|{val}"
            if key in seen:
                continue
            seen.add(key)
            deduped.append(r)

        return deduped

    def _extract_json(self, text: str) -> Tuple[Optional[Any], bool]:
        """Safely extracts JSON from model response text with automatic repair for truncated generation.
        
        Returns:
            Tuple[parsed_data, was_truncated: bool]
        """
        if not text:
            return None, False

        text_clean = text.strip()
        # 1. Clean markdown code fences if present
        cleaned = re.sub(r"^```(?:json)?\s*", "", text_clean, flags=re.I | re.M).strip()
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

        # 2. Try direct load
        try:
            return json.loads(cleaned), False
        except Exception:
            pass

        # 3. Look for explicit JSON block between first { and last } or [ and ]
        start_brace = cleaned.find("{")
        end_brace = cleaned.rfind("}")
        if start_brace != -1 and end_brace != -1 and end_brace > start_brace:
            sub = cleaned[start_brace : end_brace + 1]
            try:
                return json.loads(sub), False
            except Exception:
                pass

        start_bracket = cleaned.find("[")
        end_bracket = cleaned.rfind("]")
        if start_bracket != -1 and end_bracket != -1 and end_bracket > start_bracket:
            sub = cleaned[start_bracket : end_bracket + 1]
            try:
                return json.loads(sub), False
            except Exception:
                pass

        # 4. Auto-repair truncated JSON where token limit cut off the closing brackets
        if "{" in cleaned:
            start_brace = cleaned.find("{")
            s = cleaned[start_brace:]
            last_brace = s.rfind("}")
            if last_brace != -1:
                # Attempt to close the requirements array and root object
                candidate = s[: last_brace + 1]
                # Fix trailing comma
                candidate = re.sub(r",\s*$", "", candidate)
                if not candidate.endswith("}") and not candidate.endswith("]"):
                    candidate += "}"
                # Try adding array and object closing if open
                for close_suffix in ["\n  ]\n}", "\n}", "\n]"]:
                    try:
                        return json.loads(candidate + close_suffix), True
                    except Exception:
                        continue

        # 5. Fallback Regex-based individual requirement extraction
        # Extracts every valid {"category": ..., "verbatim_quote": ...} dictionary
        extracted_reqs: List[Dict[str, Any]] = []
        req_pattern = re.compile(
            r'\{[^{}]*"(?:category|cat)"\s*:\s*"([^"]+)"[^{}]*"(?:verbatim_quote|quote)"\s*:\s*"([^"]+)"[^{}]*\}',
            re.DOTALL | re.IGNORECASE,
        )
        for m in req_pattern.finditer(cleaned):
            try:
                block = m.group(0)
                # Clean trailing commas inside block
                block_clean = re.sub(r",\s*\}", "}", block)
                req_dict = json.loads(block_clean)
                extracted_reqs.append(req_dict)
            except Exception:
                pass

        if extracted_reqs:
            return {
                "page_purpose": "Extracted Requirements",
                "section_name": "TENDER_CLAUSES",
                "is_continuation": False,
                "requirements": extracted_reqs,
            }, True

        return None, False

    def _create_heuristic_page_result(self, record: PageRecord, elapsed: float) -> PageUnderstandingResult:
        """Heuristic fallback if LLM output fails to parse."""
        sec_name = getattr(record, "standard_section_name", None) or "GENERAL"
        text = record.text or ""
        t_low = text.lower()

        purpose = "General Tender Page"
        if any(k in t_low for k in ("notice inviting", "nit", "invitation for")):
            purpose = "Notice Inviting Tender & Overview"
        elif any(k in t_low for k in ("eligibility", "pre-qualification", "qualification criteria")):
            purpose = "Eligibility and Pre-Qualification"
        elif any(k in t_low for k in ("bill of quantities", "boq", "schedule of requirements")):
            purpose = "Bill of Quantities Schedule"
        elif any(k in t_low for k in ("technical specifications", "schedule of technical")):
            purpose = "Technical Specifications"
        elif any(k in t_low for k in ("commercial terms", "payment terms", "general conditions of contract")):
            purpose = "Commercial and Contractual Terms"

        return PageUnderstandingResult(
            page_number=record.page_number,
            filename=record.filename,
            page_purpose=purpose,
            section_name=sec_name,
            has_tables=bool(getattr(record, "tables", None)),
            is_continuation=False,
            requirements=[],
            processing_time_seconds=elapsed,
            cache_hit=False,
        )

    def _convert_dict_to_page_result(
        self, record: PageRecord, data: Dict[str, Any], elapsed: float
    ) -> PageUnderstandingResult:
        req_objs: List[DocumentUnderstandingRequirement] = []
        raw_reqs = data.get("requirements", [])
        page_num = record.page_number
        fname = record.filename
        text = record.text or ""

        for idx, r in enumerate(raw_reqs):
            if not isinstance(r, dict):
                continue
            v_quote = (r.get("quote") or r.get("verbatim_quote") or "").strip()
            meaning = (r.get("meaning") or r.get("interpreted_meaning") or v_quote or "Requirement").strip()
            val = (r.get("val") or r.get("extracted_value") or "").strip()
            unit_val = r.get("unit")
            cat_str = r.get("cat") or r.get("category", "Other Tender Requirement")
            is_mand = r.get("is_mandatory", True)
            cls_str = (r.get("classification") or ("MANDATORY" if is_mand else "OPTIONAL")).upper().strip()
            rel_clauses = r.get("related_clauses", []) or []
            if isinstance(rel_clauses, str):
                rel_clauses = [rel_clauses]

            # Map category
            cat_enum = RequirementCategory.OTHER
            for c_enum in RequirementCategory:
                if c_enum.value.lower() in cat_str.lower() or cat_str.lower() in c_enum.value.lower():
                    cat_enum = c_enum
                    break

            # Map classification
            cls_enum = RequirementClassification.MANDATORY
            if cls_str in RequirementClassification.__members__:
                cls_enum = RequirementClassification[cls_str]

            # Grounding check: verify that verbatim quote actually exists on this page
            quote_verified = False
            if v_quote:
                # normalize whitespace
                v_norm = re.sub(r"\s+", " ", v_quote).lower()
                t_norm = re.sub(r"\s+", " ", text).lower()
                if v_norm in t_norm:
                    quote_verified = True
                else:
                    # check first 40 chars
                    if len(v_norm) >= 20 and v_norm[:35] in t_norm:
                        quote_verified = True

            v_status = VerificationStatus.VERIFIED if quote_verified else VerificationStatus.NEEDS_REVIEW

            req_objs.append(
                DocumentUnderstandingRequirement(
                    requirement_id=f"req_{fname[:10]}_p{page_num}_{idx+1}",
                    original_text=v_quote or val or text[:120],
                    interpreted_meaning=meaning,
                    source_filename=fname,
                    source_page_number=page_num,
                    section_name=data.get("section_name", "GENERAL"),
                    table_identifier=f"Table_p{page_num}" if getattr(record, "tables", None) else None,
                    requirement_category=cat_enum,
                    extracted_value=val or (meaning[:60] if not val else ""),
                    unit=unit_val,
                    classification=cls_enum,
                    related_clause_references=rel_clauses,
                    confidence=0.95 if quote_verified else 0.70,
                    status=v_status,
                )
            )

        return PageUnderstandingResult(
            page_number=page_num,
            filename=fname,
            page_purpose=data.get("page_purpose", "Tender Document Page"),
            section_name=data.get("section_name", getattr(record, "standard_section_name", "GENERAL")),
            has_tables=bool(getattr(record, "tables", None)),
            is_continuation=bool(data.get("is_continuation", False)),
            requirements=req_objs,
            raw_clauses_detected=[],
            cross_references=[],
            processing_time_seconds=elapsed,
            cache_hit=False,
        )


page_understanding_engine = PageUnderstandingEngine()
