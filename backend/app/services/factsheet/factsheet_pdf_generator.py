"""Factsheet PDF Generator.

Renders the 12-section Tender Factsheet HTML/CSS template into a multi-page
A4 PDF using PyMuPDF (fitz.Story), with consistent headers, footers, and page numbers.
"""

import os
import time
import uuid
from typing import Any, Dict
import jinja2
import pymupdf
from loguru import logger

FACTSHEET_OUTPUT_DIR = os.path.abspath("D:/MYGPT/data/factsheets")
TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
FACTSHEET_TTL_SECONDS = 86400  # 24 hours


class FactsheetPdfGenerator:
    """Generates Bank of Baroda-styled Tender Factsheet PDFs."""

    def __init__(self) -> None:
        os.makedirs(FACTSHEET_OUTPUT_DIR, exist_ok=True)
        self.env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(TEMPLATES_DIR),
            autoescape=jinja2.select_autoescape(["html", "xml"]),
        )

    def purge_expired_pdfs(self) -> int:
        """Removes expired generated factsheet PDFs to prevent disk buildup."""
        now = time.time()
        removed = 0
        if not os.path.isdir(FACTSHEET_OUTPUT_DIR):
            return 0
        for fname in os.listdir(FACTSHEET_OUTPUT_DIR):
            if not fname.endswith(".pdf"):
                continue
            fpath = os.path.join(FACTSHEET_OUTPUT_DIR, fname)
            try:
                if os.path.isfile(fpath) and (now - os.path.getmtime(fpath)) > FACTSHEET_TTL_SECONDS:
                    os.remove(fpath)
                    removed += 1
            except OSError:
                pass
        return removed

    def render_html(self, factsheet_data: Dict[str, Any]) -> str:
        """Renders the Jinja2 HTML string for preview or PDF conversion."""
        css_path = os.path.join(TEMPLATES_DIR, "tender_factsheet.css")
        css_content = ""
        if os.path.isfile(css_path):
            with open(css_path, "r", encoding="utf-8") as cf:
                css_content = cf.read()

        template = self.env.get_template("tender_factsheet.html")
        return template.render(
            meta=factsheet_data.get("meta", {}),
            sections=factsheet_data.get("sections", {}),
            validation=factsheet_data.get("validation", {}),
            css_content=css_content,
        )

    def generate_pdf(self, factsheet_data: Dict[str, Any]) -> Dict[str, Any]:
        """Generates a multi-page A4 PDF and returns pdf_id, file_path, and size."""
        self.purge_expired_pdfs()

        html_str = self.render_html(factsheet_data)
        pdf_id = f"fs_{uuid.uuid4().hex[:16]}"
        raw_path = os.path.join(FACTSHEET_OUTPUT_DIR, f"{pdf_id}_raw.pdf")
        final_path = os.path.join(FACTSHEET_OUTPUT_DIR, f"{pdf_id}.pdf")

        story = pymupdf.Story(html=html_str)
        writer = pymupdf.DocumentWriter(raw_path)
        mediabox = pymupdf.paper_rect("a4")
        # Reserve top 46pt for header and bottom 40pt for footer
        where = mediabox + (36, 46, -36, -40)

        more = 1
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev, None)
            writer.end_page()
        writer.close()

        # Stamp consistent corporate header & footer with Page X of Y
        meta = factsheet_data.get("meta", {})
        tid = str(meta.get("tender_id") or "Tender")[:60]

        doc = pymupdf.open(raw_path)
        total_pages = len(doc)
        for idx, page in enumerate(doc):
            rect = page.rect
            # Header line & text
            page.insert_text(
                (36, 26),
                f"TENDER FACTSHEET  |  Ref: {tid}",
                fontsize=8,
                fontname="helv",
                color=(0.35, 0.42, 0.50),
            )
            page.draw_line((36, 32), (rect.width - 36, 32), color=(0.0, 0.47, 0.71), width=0.7)

            # Footer line & page number
            page.draw_line((36, rect.height - 32), (rect.width - 36, rect.height - 32), color=(0.80, 0.84, 0.88), width=0.5)
            page.insert_text(
                (36, rect.height - 20),
                "Generated automatically from Tender Document via MYGPT",
                fontsize=7.5,
                fontname="helv",
                color=(0.45, 0.50, 0.56),
            )
            page.insert_text(
                (rect.width - 90, rect.height - 20),
                f"Page {idx + 1} of {total_pages}",
                fontsize=7.5,
                fontname="helv",
                color=(0.35, 0.42, 0.50),
            )

        doc.save(final_path, garbage=4, deflate=True)
        doc.close()

        try:
            if os.path.exists(raw_path):
                os.remove(raw_path)
        except OSError:
            pass

        size_bytes = os.path.getsize(final_path) if os.path.exists(final_path) else 0
        logger.info(f"[FACTSHEET_PDF] Generated {pdf_id}.pdf ({total_pages} pages, {size_bytes} bytes)")

        return {
            "pdf_id": pdf_id,
            "file_path": final_path,
            "page_count": total_pages,
            "size_bytes": size_bytes,
        }

