"""Experimental Full-Page Qwen2-VL-2B Tender Page Processor.

Processes every page of a tender PDF sequentially (concurrency=1, batch_size=1),
extracting PyMuPDF native text, PyMuPDF structured tables, OCR (when triggered),
and Qwen2-VL-2B structured visual understanding JSON with per-page disk caching.
"""

import hashlib
import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional
import fitz
import psutil
from loguru import logger

from backend.app.services.llm.vision_model import vision_model
from backend.app.services.ocr_service import ocr_service

QWEN_PAGE_CACHE_DIR = os.path.join("data", "cache", "qwen_pages")
QWEN_MODEL_VERSION = "Qwen2-VL-2B-Instruct-Q4_K_M"
PROMPT_VERSION = "vlm_tender_page_v1"
PIPELINE_VERSION = "exp_vlm_v1"

PAGE_SYSTEM_PROMPT = (
    "You are an offline tender document visual parser. "
    "Extract ONLY facts directly visible in the page image. "
    "Never invent numbers, dates, times, or organization names. "
    "Return ONLY valid compact JSON."
)

PAGE_USER_PROMPT = (
    "Extract all visible tender information from this page image as ONE compact JSON object with keys: "
    "page_heading, document_section, visible_text, table_headings, tables (list of {headers, rows}), "
    "financial_values (list of {label, value, currency}), dates_and_times (list of {event, date, time}), "
    "eligibility_requirements (list), technical_specifications (list), boq_content (list), "
    "diagram_components (list), diagram_relationships (list), visual_layout_observations, "
    "unreadable_content, ambiguous_content, confidence (0.0-1.0), review_status ('VERIFIED'|'NEEDS_REVIEW'). "
    "Use [] or '' if absent. Do not wrap in markdown."
)


def _parse_json_lenient(raw: str) -> Dict[str, Any]:
    if not raw:
        return {}
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else {}
            except Exception:
                return {}
    return {}


class QwenFullPageProcessor:
    """Sequential, CPU-safe full-page Qwen2-VL-2B document processor."""

    def __init__(self, max_dim: int = 560, max_tokens: int = 450) -> None:
        self.max_dim = max_dim
        self.max_tokens = max_tokens
        os.makedirs(QWEN_PAGE_CACHE_DIR, exist_ok=True)

    def _cache_path(self, pdf_hash: str, page_number: int) -> str:
        key_blob = f"{pdf_hash}:{page_number}:{QWEN_MODEL_VERSION}:{PROMPT_VERSION}:{self.max_dim}:{PIPELINE_VERSION}"
        sig = hashlib.sha256(key_blob.encode("utf-8")).hexdigest()[:24]
        return os.path.join(QWEN_PAGE_CACHE_DIR, f"p{page_number}_{sig}.json")

    def _load_cached_page(self, pdf_hash: str, page_number: int) -> Optional[Dict[str, Any]]:
        path = self._cache_path(pdf_hash, page_number)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return None
        return None

    def _save_cached_page(self, pdf_hash: str, page_number: int, payload: Dict[str, Any]) -> None:
        path = self._cache_path(pdf_hash, page_number)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"[EXP_VLM] Failed saving page cache {path}: {e}")

    def process_pdf(
        self,
        pdf_path: str,
        max_pages: Optional[int] = None,
        force_refresh: bool = False,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """Processes every page of a PDF sequentially and returns structured per-page evidence + telemetry."""
        if not os.path.isfile(pdf_path):
            raise FileNotFoundError(f"PDF not found: {pdf_path}")

        proc = psutil.Process(os.getpid())
        t_start = time.time()
        with open(pdf_path, "rb") as f:
            pdf_hash = hashlib.sha256(f.read()).hexdigest()

        doc = fitz.open(pdf_path)
        total_pages = len(doc)
        limit_pages = min(total_pages, max_pages) if max_pages else total_pages

        results: List[Dict[str, Any]] = []
        cache_hits = 0
        qwen_calls = 0
        failed_pages = 0
        qwen_latencies: List[float] = []
        peak_rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
        load_time_s = 0.0

        try:
            for idx in range(limit_pages):
                if cancel_check and cancel_check():
                    logger.warning(f"[EXP_VLM] Cancelled at page {idx + 1}/{limit_pages}")
                    break

                page_num = idx + 1
                page = doc[idx]
                native_text = (page.get_text("text") or "").strip()

                # Extract PyMuPDF structured tables
                native_tables: List[Dict[str, Any]] = []
                try:
                    tf = page.find_tables()
                    for t_idx, tbl in enumerate(tf.tables if tf else [], 1):
                        ext = tbl.extract() or []
                        if ext:
                            native_tables.append({
                                "table_id": f"p{page_num}_t{t_idx}",
                                "headers": [str(c or "").strip() for c in ext[0]],
                                "rows": [[str(c or "").strip() for c in r] for r in ext[1:]],
                            })
                except Exception:
                    pass

                # Optional OCR on low-text image pages
                ocr_text = ""
                compact_len = len(re.sub(r"\s+", "", native_text))
                if compact_len < 30 and len(page.get_images()) > 0:
                    try:
                        ocr_list = ocr_service.extract_pages_from_scanned_pdf(pdf_path, page_numbers=[page_num])
                        if ocr_list:
                            ocr_text = (ocr_list[0].get("text") or "").strip()
                    except Exception:
                        pass

                cached = None if force_refresh else self._load_cached_page(pdf_hash, page_num)
                if cached:
                    cache_hits += 1
                    qwen_data = cached.get("qwen_output", {})
                    qwen_lat = 0.0
                    qwen_ok = bool(cached.get("qwen_ok", True))
                else:
                    # Render page at controlled resolution
                    rect = page.rect
                    scale = min(float(self.max_dim) / max(rect.width, rect.height), 1.0)
                    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
                    img_bytes = pix.tobytes("png")

                    if vision_model._llm is None:
                        t_ld = time.time()
                        vision_model._ensure_loaded()
                        load_time_s = round(time.time() - t_ld, 2)

                    q_res = vision_model.analyze_page_json(
                        img_bytes,
                        prompt=PAGE_USER_PROMPT,
                        system_prompt=PAGE_SYSTEM_PROMPT,
                        max_tokens=self.max_tokens,
                    )
                    qwen_calls += 1
                    qwen_lat = q_res["latency_seconds"]
                    qwen_latencies.append(qwen_lat)
                    parsed_q = _parse_json_lenient(q_res.get("text", ""))
                    qwen_ok = bool(q_res.get("ok") and parsed_q)
                    if not qwen_ok:
                        failed_pages += 1

                    qwen_data = {
                        "pdf_hash": pdf_hash,
                        "page_number": page_num,
                        "page_heading": parsed_q.get("page_heading", ""),
                        "document_section": parsed_q.get("document_section", ""),
                        "visible_text": parsed_q.get("visible_text", q_res.get("text", "")[:1000] if not parsed_q else ""),
                        "table_headings": parsed_q.get("table_headings", []),
                        "tables": parsed_q.get("tables", []),
                        "financial_values": parsed_q.get("financial_values", []),
                        "dates_and_times": parsed_q.get("dates_and_times", []),
                        "eligibility_requirements": parsed_q.get("eligibility_requirements", []),
                        "technical_specifications": parsed_q.get("technical_specifications", []),
                        "boq_content": parsed_q.get("boq_content", []),
                        "diagram_components": parsed_q.get("diagram_components", []),
                        "diagram_relationships": parsed_q.get("diagram_relationships", []),
                        "visual_layout_observations": parsed_q.get("visual_layout_observations", ""),
                        "unreadable_content": parsed_q.get("unreadable_content", ""),
                        "ambiguous_content": parsed_q.get("ambiguous_content", ""),
                        "confidence": parsed_q.get("confidence", 0.5 if qwen_ok else 0.0),
                        "review_status": parsed_q.get("review_status", "VERIFIED" if qwen_ok else "NEEDS_REVIEW"),
                    }
                    self._save_cached_page(pdf_hash, page_num, {
                        "qwen_ok": qwen_ok,
                        "qwen_output": qwen_data,
                        "raw_text": q_res.get("text", ""),
                        "error": q_res.get("error"),
                        "render_width": pix.width,
                        "render_height": pix.height,
                    })

                cur_rss = round(proc.memory_info().rss / (1024 * 1024), 1)
                if cur_rss > peak_rss_mb:
                    peak_rss_mb = cur_rss

                if progress_cb:
                    progress_cb(page_num, limit_pages, f"Processed page {page_num}/{limit_pages}")

                results.append({
                    "pdf_hash": pdf_hash,
                    "page_number": page_num,
                    "native_text": native_text,
                    "native_tables": native_tables,
                    "ocr_text": ocr_text,
                    "qwen_output": qwen_data,
                    "qwen_ok": qwen_ok,
                    "qwen_latency_seconds": qwen_lat,
                })
        finally:
            doc.close()

        return {
            "pdf_path": pdf_path,
            "filename": os.path.basename(pdf_path),
            "pdf_hash": pdf_hash,
            "total_pages": total_pages,
            "processed_pages": len(results),
            "pages": results,
            "telemetry": {
                "total_elapsed_seconds": round(time.time() - t_start, 2),
                "model_load_seconds": load_time_s,
                "qwen_calls": qwen_calls,
                "cache_hits": cache_hits,
                "cache_hit_rate": round(cache_hits / max(1, len(results)), 3),
                "failed_pages": failed_pages,
                "avg_qwen_seconds_per_page": round(sum(qwen_latencies) / max(1, len(qwen_latencies)), 2),
                "peak_rss_mb": peak_rss_mb,
                "max_dim": self.max_dim,
            },
        }

