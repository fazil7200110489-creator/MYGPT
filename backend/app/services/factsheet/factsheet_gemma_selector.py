"""Gemma Factsheet Analyst & Selector.

Uses the already-loaded local Gemma model (gemma-4-E2B-it-Q4_K_M.gguf via answer_model_service)
to intelligently select, synthesize across all 11 dimensions, and summarize key
decision-making facts in the concise Bank of Baroda reference style.

Optimizations for local CPU inference:
- Single focused JSON-selection call (max_tokens=360, prompt < 2600 chars) so inference
  completes quickly (~15-25s) within HTTP timeouts and never overflows n_ctx=2048.
- Exact dates, amounts, and tabular identifiers are preserved deterministically by Python
  from 25-field + Dim 1/7/8 evidence, while Gemma selects and summarizes Scope, Areas,
  Contract Period, Award Criteria, Warranty, Top Risk Points, and Opportunity Assessment.
- Caches selected JSON by (tender_id, report_id, doc_name) to avoid repeated LLM calls.
"""

import json
import re
from collections import OrderedDict
from typing import Any, Dict, Optional
from loguru import logger

from backend.app.services.factsheet.factsheet_data_retriever import _is_missing


def _compact_str(val: Any, max_len: int = 160) -> str:
    if _is_missing(val):
        return ""
    s = re.sub(r"\s+", " ", str(val).strip())
    return s[:max_len] + ("..." if len(s) > max_len else "")


def _parse_json_safe(raw_text: str) -> Optional[Dict[str, Any]]:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        snippet = cleaned[start : end + 1]
        try:
            obj = json.loads(snippet)
            if isinstance(obj, dict):
                return obj
        except Exception:
            fixed = re.sub(r",\s*([}\]])", r"\1", snippet)
            try:
                obj = json.loads(fixed)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    return None


class GemmaFactsheetSelector:
    """Selects and summarizes concise factsheet content using Gemma-4-E2B."""

    def __init__(self, cache_size: int = 25) -> None:
        self._cache: OrderedDict[str, Dict[str, Any]] = OrderedDict()
        self._cache_size = cache_size

    def _get_cached(self, cache_key: str) -> Optional[Dict[str, Any]]:
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]
        return None

    def _set_cached(self, cache_key: str, data: Dict[str, Any]) -> None:
        self._cache[cache_key] = data
        self._cache.move_to_end(cache_key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def _invoke_gemma_json(self, system_prompt: str, user_prompt: str, stage: str) -> Optional[Dict[str, Any]]:
        """Calls the existing loaded Gemma model via answer_model_service._provider._run_completion_with_fallback."""
        try:
            from backend.app.services.llm.answer_model_service import answer_model_service
        except Exception as e:
            logger.warning(f"[FACTSHEET_GEMMA] Could not import answer_model_service: {e}")
            return None

        provider = getattr(answer_model_service, "_provider", None)
        if provider is None or not hasattr(provider, "_run_completion_with_fallback"):
            logger.warning("[FACTSHEET_GEMMA] answer_model_service._provider unavailable.")
            return None

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        completion = provider._run_completion_with_fallback(
            messages=messages,
            max_tokens=240,
            temperature=0.1,
            top_p=0.9,
            stage=stage,
        )
        if completion is None:
            return None

        response, elapsed, used_model = completion
        raw_out = response.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = _parse_json_safe(raw_out)
        if parsed is not None:
            logger.info(f"[FACTSHEET_GEMMA] stage={stage} model={used_model} elapsed={elapsed:.2f}s json_ok=True")
            return parsed

        logger.warning(f"[FACTSHEET_GEMMA] stage={stage} returned non-JSON ({len(raw_out)} chars); using evidence fallback.")
        return None

    def _build_synthesis_digest(self, bundle: Dict[str, Any]) -> str:
        """Compact cross-dimension digest (<2000 chars) for Gemma selection & summarization."""
        dims = bundle.get("dimensions", {})
        f25 = bundle.get("fields_25", {})
        ov = dims.get("overview", {})
        el = dims.get("eligibility", {})
        ts = dims.get("technical_scope", {})
        oem = dims.get("oem_requirements", {})
        cm = dims.get("compliance_matrix", {})
        cl = dims.get("contractual_legal", {})
        rc = dims.get("risks_and_contradictions", {})
        bs = dims.get("bid_strategy", {})

        state_val = ""
        st_entry = f25.get("state")
        if isinstance(st_entry, dict) and not _is_missing(st_entry.get("value")):
            state_val = _compact_str(st_entry["value"], 60)

        digest = {
            "title": _compact_str(ov.get("tender_title"), 100),
            "location": _compact_str(ov.get("project_location") or state_val, 100),
            "contract": _compact_str(cl.get("contract_duration") or ov.get("contract_duration"), 90),
            "warranty": _compact_str(ov.get("warranty_maintenance_period") or ts.get("maintenance_and_amc_obligations"), 110),
            "scope": [
                _compact_str(i.get("description"), 95)
                for i in (ts.get("scope_items") or [])[:6]
                if isinstance(i, dict) and not _is_missing(i.get("description"))
            ] or ([_compact_str(ov.get("scope_of_work_summary"), 140)] if not _is_missing(ov.get("scope_of_work_summary")) else []),
            "elig": {
                "turnover": _compact_str(el.get("annual_turnover_requirement"), 80),
                "exp": _compact_str(el.get("similar_work_experience"), 90),
                "eval": _compact_str(el.get("summary_assessment") or cm.get("compliance_summary"), 90),
            },
            "maf": bool(oem.get("oem_authorization_required")),
            "risks": [
                {"t": _compact_str(r.get("risk_title"), 55), "l": r.get("risk_level"), "d": _compact_str(r.get("description"), 85), "pg": r.get("source_page")}
                for r in (rc.get("risks") or [])[:5]
                if isinstance(r, dict)
            ],
            "contradictions": [_compact_str(c, 80) for c in (rc.get("contradictions_found") or [])[:2]],
            "strategy": {
                "rec": bs.get("recommendation"),
                "why": _compact_str(bs.get("recommendation_rationale") or bs.get("overall_tender_assessment"), 120),
                "next": [_compact_str(s, 75) for s in (bs.get("recommended_next_steps") or [])[:3]],
            },
        }
        return json.dumps(digest, ensure_ascii=False)

    def select_factsheet_content(
        self,
        bundle: Dict[str, Any],
        force_regenerate: bool = False,
    ) -> Dict[str, Any]:
        """Runs single-call Gemma selection & summarization for narrative/analytical sections."""
        meta = bundle.get("meta", {})
        cache_key = f"{meta.get('tender_id', '')}::{meta.get('report_id', '')}::{meta.get('document_name', '')}"
        if not force_regenerate:
            cached = self._get_cached(cache_key)
            if cached is not None:
                logger.info(f"[FACTSHEET_GEMMA] Cache hit for {cache_key}")
                return cached

        sys_prompt = (
            "You are a tender factsheet analyst. Summarize the tender evidence into concise "
            "Bank of Baroda-style bullets. Use ONLY facts from the JSON. Never invent numbers or dates. "
            "Return ONLY valid compact JSON."
        )

        digest = self._build_synthesis_digest(bundle)
        user_prompt = (
            "Return JSON with exact keys:\n"
            '{"sec4":["5-8 short scope bullets <=10 words each"],'
            '"sec5":[{"region":"state/city","coverage":"concise coverage"}],'
            '"sec6":{"Initial Contract":"","Extendable":"","Maximum Period":""},'
            '"sec7":["2-4 concise award/eligibility bullets"],'
            '"sec10":["2-4 concise warranty/AMC bullets"],'
            '"sec11":[{"text":"concise critical risk bullet","lvl":"Critical|High","pg":null}],'
            '"sec12":{"headline":"1 concise recommendation sentence","attention":["2-4 action bullets"]}}\n\n'
            f"EVIDENCE:\n{digest}"
        )

        out = self._invoke_gemma_json(sys_prompt, user_prompt, "factsheet_select") or {}

        # Place into batch1/batch2 keys expected by FactsheetMapper
        result = {
            "gemma_used": bool(out),
            "batch1": {
                "sec5": out.get("sec5") if isinstance(out.get("sec5"), list) else [],
                "sec6": out.get("sec6") if isinstance(out.get("sec6"), dict) else {},
                "sec10": out.get("sec10") if isinstance(out.get("sec10"), list) else [],
            },
            "batch2": {
                "sec4": out.get("sec4") if isinstance(out.get("sec4"), list) else [],
                "sec7": out.get("sec7") if isinstance(out.get("sec7"), list) else [],
                "sec11": out.get("sec11") if isinstance(out.get("sec11"), list) else [],
                "sec12": out.get("sec12") if isinstance(out.get("sec12"), dict) else {},
            },
        }
        if out:
            self._set_cached(cache_key, result)
        return result


gemma_factsheet_selector = GemmaFactsheetSelector()
