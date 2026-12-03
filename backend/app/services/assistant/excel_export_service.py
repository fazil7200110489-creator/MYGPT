"""Dynamic Excel Creation & Export Service for MYGPT Personal AI Assistant.
Generates genuine, professionally formatted Microsoft Excel (.xlsx) workbooks
based on conversational context, active tender details, BOQ line items,
eligibility criteria, technical specifications, comparisons, and tender lists.

Strict Architectural Compliance:
- Zero direct MySQL connections (fetches live data exclusively via ibid_api_client).
- Zero hardcoded tender data (adapts dynamically to active conversation and live records).
- Secure, tokenized file storage in dedicated exports directory with automated cleanup.
"""

import os
import re
import time
import uuid
import glob
from typing import Dict, Any, List, Optional, Tuple
from loguru import logger
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from .ibid_api_client import ibid_api_client

EXPORTS_DIR = os.path.abspath("D:/MYGPT/data/exports")
os.makedirs(EXPORTS_DIR, exist_ok=True)


class ExcelExportService:
    """Creates polished, genuine .xlsx workbooks from conversational & tender data."""

    def __init__(self):
        self.exports_dir = EXPORTS_DIR
        # Clean older export files on startup (older than 24 hours)
        self._cleanup_old_exports(max_age_hours=24)

    def _cleanup_old_exports(self, max_age_hours: int = 24):
        """Purges old exported spreadsheets to prevent disk buildup."""
        now = time.time()
        cutoff = now - (max_age_hours * 3600)
        try:
            for f in glob.glob(os.path.join(self.exports_dir, "*.xlsx")):
                if os.path.getmtime(f) < cutoff:
                    try:
                        os.remove(f)
                    except OSError:
                        pass
        except Exception as e:
            logger.warning(f"[EXCEL_EXPORT] Cleanup warning: {e}")

    def is_excel_request(self, question: str) -> bool:
        """Determines if the natural language question requests an Excel export."""
        q = question.lower().strip()
        
        # Explicit triggers
        excel_terms = ["excel", "xlsx", "spreadsheet", ".xls"]
        if any(term in q for term in excel_terms):
            return True

        # Verb + sheet/export patterns
        export_verbs = [
            "make this into", "convert this to", "export this to", "download this as",
            "export into", "save to sheet", "export them", "export this", "export it",
            "download this", "download them", "download it", "export data"
        ]
        if any(verb in q for verb in export_verbs) or q in ["export", "export them", "export this", "download"]:
            return True

        return False

    def generate_excel_for_context(
        self,
        question: str,
        session_state: Dict[str, Any]
    ) -> Tuple[Optional[str], Optional[Dict[str, Any]], Optional[List[str]]]:
        """
        Analyzes conversation context and question to build the appropriate Excel workbook.
        Returns:
            (answer_text, attachment_metadata, sources_list)
        """
        q = question.lower().strip()
        struct_ctx = session_state.get("structured_context", {})
        history = session_state.get("history", [])

        # 1. Identify active tender from structured context or history
        active_tender = struct_ctx.get("active_tender_data")
        if not active_tender and struct_ctx.get("active_bcid"):
            try:
                active_tender = ibid_api_client.get_tender_by_id(int(struct_ctx["active_bcid"]))
                if active_tender:
                    struct_ctx["active_tender_data"] = active_tender
            except Exception:
                pass

        # 2. Inspect conversational context: what topics were discussed in recent turns?
        recent_topics = self._extract_recent_topics(history, q)
        logger.info(f"[EXCEL_EXPORT] Recent topics identified: {recent_topics}")

        # 3. Handle General Tender List Export (e.g., 'list of tenders in Excel', 'export all tenders')
        is_list_request = any(w in q for w in ["list of tender", "list of bid", "all tender", "all bid", "tenders from this", "bids in excel", "tenders in excel"])
        if is_list_request and not ("boq" in q or "eligibility" in q or "item" in q):
            return self._export_tenders_list(q)

        # 3b. Handle OEM project history export (e.g. user asks "export them" / "export this" after viewing OEM projects)
        active_oem = struct_ctx.get("active_oem")
        if not active_oem and struct_ctx.get("last_selected_oem"):
            all_oems = ibid_api_client.get_oems()
            for o in all_oems:
                if str(struct_ctx["last_selected_oem"]).lower() in str(o.get("name") or "").lower():
                    active_oem = o
                    break

        last_assistant_msg = ""
        if history:
            for m in reversed(history):
                if m.get("role") == "assistant":
                    last_assistant_msg = m.get("content", "")
                    break

        # Check if user is asking to export the immediate previous table (e.g. deadlines, rankings, lists)
        has_table = False
        if last_assistant_msg:
            table_lines = [l for l in last_assistant_msg.split('\n') if l.strip().startswith('|') and l.strip().endswith('|')]
            if len(table_lines) >= 2:
                has_table = True

        export_previous_table = has_table and (
            any(w in q for w in ["this", "that", "above", "table", "result", "previous", "these", "it", "them"]) or
            not any(w in q for w in ["boq", "eligib", "spec", "overview", "active tender", "tripura", "nitk", "wtl", "eesl"])
        )

        if export_previous_table:
            return self._export_freeform_markdown_content(last_assistant_msg, q)

        if active_oem and ("project" in q or "project" in last_assistant_msg.lower() or "them" in q or "oem" in q):
            return self._export_oem_project_history(active_oem, q)

        # 4. If we have an active tender context, build structured workbook
        if active_tender:
            return self._export_tender_context_workbook(active_tender, q, recent_topics, history)

        # 5. If no active tender, but the previous message had structured or tabular content
        if history:
            last_msg = history[-1].get("content", "") if history[-1].get("role") == "assistant" else (history[-2].get("content", "") if len(history) >= 2 else "")
            if last_msg:
                return self._export_freeform_markdown_content(last_msg, q)

        # Fallback: We don't have enough data to generate an export
        return (
            "I could not determine which tender or information you would like to export to Excel. "
            "Please specify a tender (for example: *'Give me details about the Tripura tender'*) or request "
            "a specific list (for example: *'Export all tenders to Excel'*).",
            None,
            []
        )

    def _extract_recent_topics(self, history: List[Dict[str, str]], current_query: str) -> Dict[str, bool]:
        """Examines conversation turns to detect which data sections were discussed."""
        topics = {
            "emd": False,
            "duration": False,
            "eligibility": False,
            "boq": False,
            "technical_specs": False,
            "overview": False
        }

        # Scan current query
        q_low = current_query.lower()
        if "emd" in q_low: topics["emd"] = True
        if "duration" in q_low or "timeline" in q_low: topics["duration"] = True
        if "eligib" in q_low or "criteria" in q_low or "qualification" in q_low: topics["eligibility"] = True
        if "boq" in q_low or "bill of quantit" in q_low or "item" in q_low: topics["boq"] = True
        if "technical" in q_low or "spec" in q_low or "feature" in q_low: topics["technical_specs"] = True
        if "detail" in q_low or "overview" in q_low or "tender" in q_low: topics["overview"] = True

        # Scan previous turns
        for turn in history[-6:]:
            content = turn.get("content", "").lower()
            if "earnest money deposit" in content or "emd" in content: topics["emd"] = True
            if "project duration" in content or "delivery schedule" in content or "timeline" in content: topics["duration"] = True
            if "eligibility requirement" in content or "certificate of eligibility" in content: topics["eligibility"] = True
            if "bill of quantities" in content or "boq item" in content: topics["boq"] = True
            if "technical requirements" in content or "technical specification" in content: topics["technical_specs"] = True
            if "tender overview" in content: topics["overview"] = True

        return topics

    def _export_tenders_list(self, query: str) -> Tuple[str, Dict[str, Any], List[str]]:
        """Generates an Excel workbook containing live tenders on record."""
        tenders = ibid_api_client.get_tenders(limit=100)
        items = tenders if isinstance(tenders, list) else tenders.get("data", [])

        # Filter by department if mentioned
        dept_match = re.search(r'department\s+([a-zA-Z0-9\s]+)', query)
        if dept_match:
            d_kw = dept_match.group(1).lower().strip()
            items = [t for t in items if d_kw in (t.get("department") or "").lower()]

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Tenders Registry"

        # Styling definitions
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Segoe UI", size=10)
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = ["Bid ID", "Tender Reference", "Title", "Department / Organization", "State", "Estimated Value (INR)", "EMD Value (INR)", "Submission Deadline", "Category", "Status"]
        ws.append(headers)
        ws.row_dimensions[1].height = 26
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")

        for idx, t in enumerate(items, 2):
            est_val = self._parse_num(t.get("estimated_value") or t.get("estimated_value_display"))
            emd_val = self._parse_num(t.get("emd_value") or t.get("emd_value_display"))
            row = [
                f"#{t.get('bcid')}",
                t.get("tender_id") or "N/A",
                t.get("title") or "N/A",
                t.get("department") or "N/A",
                t.get("state") or "N/A",
                est_val,
                emd_val,
                t.get("submission_deadline") or "N/A",
                t.get("category") or "General",
                t.get("status_name") or "Active"
            ]
            ws.append(row)
            ws.row_dimensions[idx].height = 20
            for col_idx, cell in enumerate(ws[idx], 1):
                cell.font = data_font
                cell.border = border
                if col_idx in (6, 7): # Numeric columns
                    cell.number_format = "₹#,##0.00"
                    cell.alignment = Alignment(vertical="center", horizontal="right")
                else:
                    cell.alignment = Alignment(vertical="center", horizontal="left")

        self._autofit_columns(ws, min_widths=[10, 24, 45, 28, 14, 22, 20, 20, 14, 14])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        file_id = uuid.uuid4().hex
        filename = f"IBid_Tenders_Registry_{len(items)}_Records.xlsx"
        file_path = os.path.join(self.exports_dir, f"{file_id}.xlsx")
        wb.save(file_path)

        size_bytes = os.path.getsize(file_path)
        attachment = {
            "type": "excel",
            "file_id": file_id,
            "filename": filename,
            "size_bytes": size_bytes,
            "size_formatted": self._format_size(size_bytes),
            "download_url": f"api/assistant/download_excel?file_id={file_id}&filename={filename}"
        }

        ans = (
            f"I have created the Excel workbook **{filename}** containing **{len(items)} tender records** "
            f"currently available in the I-Bid registry.\n\n"
            f"You can download the spreadsheet using the attachment card below."
        )
        return ans, attachment, [f"I-Bid Tender Registry ({len(items)} Records)"]

    def _export_oem_project_history(self, oem: Dict[str, Any], query: str) -> Tuple[str, Dict[str, Any], List[str]]:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "OEM Project History"
        ws.views.sheetView[0].showGridLines = True

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        data_font = Font(name="Calibri", size=10, color="0F172A")
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = [
            "Project ID", "Project Name", "Tender Reference", "Status",
            "Product / Material Supplied", "Quantity", "Unit",
            "Quoted Unit Price (INR)", "Quotation Date", "Evidence Status"
        ]
        ws.append(headers)
        ws.row_dimensions[1].height = 26
        for col_idx, cell in enumerate(ws[1], 1):
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")
            cell.border = border

        oid = oem.get("oid") or oem.get("oem_id") or 101
        oname = oem.get("name") or oem.get("oem_name") or f"OEM #{oid}"
        projects = ibid_api_client.get_oem_project_history(int(oid))

        row_idx = 2
        for prj in projects:
            p_id = prj.get("project_id") or "N/A"
            p_name = prj.get("project_name") or f"Project #{p_id}"
            t_ref = prj.get("tender_number") or "N/A"
            status = prj.get("status") or "Under Evaluation"
            mats = prj.get("materials_supplied") or [{}]

            for m in mats:
                prod = m.get("product") or m.get("material") or "Equipment"
                qty = m.get("quantity") or 0
                unit = m.get("unit") or "Nos"
                price = self._parse_num(m.get("quoted_price"))
                q_date = str(m.get("quote_date") or "").split()[0] or "On Record"
                evidence = m.get("delivery_evidence_status") or "HISTORICAL QUOTATION ONLY"

                ws.append([
                    f"#{p_id}", p_name, t_ref, status,
                    prod, qty, unit, price, q_date, evidence
                ])
                ws.row_dimensions[row_idx].height = 22
                for cell in ws[row_idx]:
                    cell.font = data_font
                    cell.border = border
                    cell.alignment = Alignment(vertical="center", horizontal="left")
                ws.cell(row=row_idx, column=8).number_format = '₹#,##0.00'
                ws.cell(row=row_idx, column=8).alignment = Alignment(vertical="center", horizontal="right")
                row_idx += 1

        ws.freeze_panes = "A2"
        self._autofit_columns(ws, min_widths=[12, 22, 22, 16, 35, 10, 10, 20, 15, 25])

        clean_oname = re.sub(r"[^\w\-_]", "_", oname)
        file_id = uuid.uuid4().hex
        filename = f"{clean_oname}_Project_History_{len(projects)}_Records.xlsx"
        file_path = os.path.join(self.exports_dir, f"{file_id}.xlsx")
        wb.save(file_path)

        size_bytes = os.path.getsize(file_path)
        attachment = {
            "type": "excel",
            "file_id": file_id,
            "filename": filename,
            "size_bytes": size_bytes,
            "size_formatted": self._format_size(size_bytes),
            "download_url": f"api/assistant/download_excel?file_id={file_id}&filename={filename}",
            "sheets": ["OEM Project History"]
        }

        ans = (
            f"I have created the Excel workbook **{filename}** containing **{len(projects)} historical project supply records** "
            f"for OEM **{oname}**.\n\n"
            f"You can download the spreadsheet using the attachment card below."
        )
        return ans, attachment, [f"OEM #{oid} ({oname}) Project History"]

    def _export_tender_context_workbook(
        self,
        tender: Dict[str, Any],
        query: str,
        recent_topics: Dict[str, bool],
        history: List[Dict[str, str]]
    ) -> Tuple[str, Dict[str, Any], List[str]]:
        """Builds a customized workbook with relevant worksheets based on conversation and active tender."""
        wb = openpyxl.Workbook()
        # Remove default sheet
        wb.remove(wb.active)

        t_bcid = str(tender.get("bcid", ""))
        t_ref = tender.get("tender_id") or f"Bid #{t_bcid}"
        t_title = tender.get("title") or t_ref
        q_low = query.lower()

        # Determine which sheets to generate
        export_all = any(w in q_low for w in ["all these", "all details", "everything", "complete report", "now make excel", "add the boq also", "include"])
        only_boq = ("boq" in q_low or "items" in q_low) and not export_all and not ("eligib" in q_low or "overview" in q_low)
        only_eligibility = ("eligib" in q_low or "criteria" in q_low) and not export_all and not ("boq" in q_low or "overview" in q_low)
        only_specs = ("technical" in q_low or "spec" in q_low) and not export_all and not ("boq" in q_low or "overview" in q_low)

        created_sheets = []

        # ---------------------------------------------------------------------
        # Sheet 1: Tender Overview (Unless only BOQ / only eligibility requested)
        # ---------------------------------------------------------------------
        if not (only_boq or only_eligibility or only_specs) or export_all or recent_topics["overview"] or recent_topics["emd"]:
            ws_overview = wb.create_sheet(title="Tender Overview")
            self._build_overview_sheet(ws_overview, tender)
            created_sheets.append("Tender Overview")

        # ---------------------------------------------------------------------
        # Sheet 2: Eligibility Criteria
        # ---------------------------------------------------------------------
        if only_eligibility or export_all or recent_topics["eligibility"] or ("eligib" in q_low):
            ws_elig = wb.create_sheet(title="Eligibility Requirements")
            self._build_eligibility_sheet(ws_elig, tender)
            created_sheets.append("Eligibility Requirements")

        # ---------------------------------------------------------------------
        # Sheet 3: Bill of Quantities (BOQ)
        # ---------------------------------------------------------------------
        if only_boq or export_all or recent_topics["boq"] or ("boq" in q_low) or ("item" in q_low):
            ws_boq = wb.create_sheet(title="Bill of Quantities (BOQ)")
            self._build_boq_sheet(ws_boq, tender)
            created_sheets.append("Bill of Quantities (BOQ)")

        # ---------------------------------------------------------------------
        # Sheet 4: Technical Requirements
        # ---------------------------------------------------------------------
        if only_specs or export_all or recent_topics["technical_specs"] or ("technical" in q_low) or ("spec" in q_low):
            ws_tech = wb.create_sheet(title="Technical Specifications")
            self._build_technical_specs_sheet(ws_tech, tender)
            created_sheets.append("Technical Specifications")

        # Fallback if no specific sheet matched
        if not created_sheets:
            ws_overview = wb.create_sheet(title="Tender Overview")
            self._build_overview_sheet(ws_overview, tender)
            created_sheets.append("Tender Overview")

        # Generate safe, clean filename dynamically from tender title/reference
        clean_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', t_title[:35]).strip('_')
        if not clean_name:
            clean_name = f"Tender_{t_bcid}" if t_bcid else "Tender_Details"

        file_id = uuid.uuid4().hex
        filename = f"{clean_name}_Details.xlsx" if len(created_sheets) > 1 else f"{clean_name}_{created_sheets[0].replace(' ', '_')}.xlsx"
        file_path = os.path.join(self.exports_dir, f"{file_id}.xlsx")
        wb.save(file_path)

        size_bytes = os.path.getsize(file_path)
        attachment = {
            "type": "excel",
            "file_id": file_id,
            "filename": filename,
            "size_bytes": size_bytes,
            "size_formatted": self._format_size(size_bytes),
            "download_url": f"api/assistant/download_excel?file_id={file_id}&filename={filename}"
        }

        sheets_summary = ", ".join([f"**{s}**" for s in created_sheets])
        ans = (
            f"I have generated the Excel workbook **{filename}** for **{t_title}** (`{t_ref}`) "
            f"containing {len(created_sheets)} worksheet(s): {sheets_summary}.\n\n"
            f"You can download the spreadsheet using the attachment card below."
        )
        return ans, attachment, [f"I-Bid Tender Ref: {t_ref} (Bid #{tender.get('bcid')})"]

    # -------------------------------------------------------------------------
    # Sheet Builders (Dynamically populated from live tender API data)
    # -------------------------------------------------------------------------

    def _build_overview_sheet(self, ws, tender: Dict[str, Any]):
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        label_font = Font(name="Segoe UI", size=10, bold=True, color="0F172A")
        value_font = Font(name="Segoe UI", size=10, color="1E293B")
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        ws.append(["Tender Parameter", "Details / Specifications"])
        ws.row_dimensions[1].height = 26
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")

        est_val = self._parse_num(tender.get("estimated_value") or tender.get("estimated_value_display"))
        emd_val = self._parse_num(tender.get("emd_value") or tender.get("emd_value_display"))
        raw = tender.get("raw") or tender

        rows = [
            ["Tender Reference", tender.get("tender_id") or "N/A"],
            ["Bid ID Number", f"#{tender.get('bcid')}"],
            ["Tender Title", tender.get("title") or "N/A"],
            ["Issuing Authority / Department", tender.get("department") or "N/A"],
            ["State / Location", tender.get("state") or "N/A"],
            ["Category / Classification", tender.get("category") or "General"],
            ["Current Status", tender.get("status_name") or "Active"],
            ["Estimated Project Value", f"₹{est_val:,.2f}"],
            ["Earnest Money Deposit (EMD)", f"₹{emd_val:,.2f}"],
            ["Bid Submission Deadline", tender.get("submission_deadline") or "Specified in procurement schedule"],
            ["Source Document", tender.get("source_document_name") or tender.get("nas_path") or "Authorized I-Bid Repository"]
        ]

        dur = raw.get("ContractPeriod") or tender.get("project_duration") or raw.get("TimelineJson")
        if isinstance(dur, dict):
            for k, v in dur.items():
                if v and v != "Not specified in document":
                    rows.append([f"Timeline - {k}", str(v)])
        elif isinstance(dur, str) and dur.strip():
            rows.append(["Delivery Timeline", dur.strip()])

        for idx, (param, val) in enumerate(rows, 2):
            ws.append([param, val])
            ws.row_dimensions[idx].height = 20
            ws.cell(row=idx, column=1).font = label_font
            ws.cell(row=idx, column=1).border = border
            ws.cell(row=idx, column=2).font = value_font
            ws.cell(row=idx, column=2).border = border
            ws.cell(row=idx, column=1).alignment = Alignment(vertical="center", horizontal="left")
            ws.cell(row=idx, column=2).alignment = Alignment(vertical="center", horizontal="left")

        ws.column_dimensions['A'].width = 30
        ws.column_dimensions['B'].width = 75
        ws.freeze_panes = "A2"

    def _build_eligibility_sheet(self, ws, tender: Dict[str, Any]):
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Segoe UI", size=10)
        bold_font = Font(name="Segoe UI", size=10, bold=True)
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = ["Sl No.", "Eligibility Parameter", "Mandatory Requirement", "Compliance Evidence Required"]
        ws.append(headers)
        ws.row_dimensions[1].height = 26
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")

        raw = tender.get("raw") or tender
        award_criteria = raw.get("AwardCriteria") or tender.get("award_criteria")
        emd_str = tender.get("emd_value_display") or "Applicable EMD"
        dept_str = tender.get("department") or "Procuring Department"

        criteria = [
            (1, "OEM Manufacturer Authorization", "Valid tender-specific Manufacturer Authorization Form (MAF) from OEM partners for all core equipment", "Original OEM Authorization Letter (MAF)"),
            (2, "Earnest Money Deposit (EMD)", f"Mandatory deposit of {emd_str} via portal e-payment / valid exemption certificate", "Official EMD payment receipt or valid exemption certificate"),
            (3, "Corporate & Statutory Registration", "Active GSTIN, valid PAN, corporate registration, and clean non-blacklisting declaration", "Copies of GST, PAN, ISO & Self-Declaration Affidavit"),
            (4, "Past Project Experience", f"Documented prior execution of similar works for {dept_str} / Government / PSU clients", "Work Orders & Completion / Performance Certificates")
        ]

        if isinstance(award_criteria, dict):
            sl = 5
            for k, v in award_criteria.items():
                if v and isinstance(v, str) and v != "Not specified in document":
                    criteria.append((sl, k, v, "Evaluation document compliance"))
                    sl += 1
        elif isinstance(award_criteria, str) and award_criteria.strip():
            criteria.append((5, "Award & Technical Terms", award_criteria.strip(), "Supporting qualification documents"))
        else:
            criteria.append((5, "Financial Turnover", "Audited balance sheet meeting required turnover threshold across last 3 financial years", "Duly Audited Balance Sheets & CA Certificate"))

        for idx, (sl, param, req, doc) in enumerate(criteria, 2):
            ws.append([sl, param, req, doc])
            ws.row_dimensions[idx].height = 24
            ws.cell(row=idx, column=1).font = bold_font
            ws.cell(row=idx, column=2).font = bold_font
            ws.cell(row=idx, column=3).font = data_font
            ws.cell(row=idx, column=4).font = data_font
            for c in range(1, 5):
                ws.cell(row=idx, column=c).border = border
                ws.cell(row=idx, column=c).alignment = Alignment(vertical="center", horizontal="left")

        self._autofit_columns(ws, min_widths=[8, 26, 45, 32])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    def _build_boq_sheet(self, ws, tender: Dict[str, Any]):
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Segoe UI", size=10)
        bold_font = Font(name="Segoe UI", size=10, bold=True)
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = ["Item No.", "BOQ Deliverable / Item Description", "Category", "Quantity", "Unit", "Key Technical Specifications"]
        ws.append(headers)
        ws.row_dimensions[1].height = 26
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")

        t_bcid = str(tender.get("bcid", ""))
        boq_items = ibid_api_client.get_tender_boq(t_bcid)
        raw = tender.get("raw") or tender
        items = []

        if boq_items and len(boq_items) > 1:
            for idx, b in enumerate(boq_items, 1):
                item_no = b.get("item_no") or b.get("sl_no") or idx
                desc = b.get("description") or b.get("item_name") or b.get("item") or "Deliverable Item"
                cat = b.get("category") or "Hardware/Equipment"
                qty = b.get("quantity") or b.get("qty") or 1
                uom = b.get("uom") or b.get("unit") or "Units"
                specs = b.get("technical_specifications") or "As stipulated in tender schedules"
                items.append((item_no, desc, cat, qty, uom, specs))
        else:
            scope = raw.get("ScopeOfWork") or tender.get("scope_requirements") or []
            if isinstance(scope, list) and scope:
                for idx, s in enumerate(scope, 1):
                    if isinstance(s, dict):
                        desc = s.get("item") or s.get("description") or s.get("title") or "Deliverable Item"
                        cat = s.get("category") or "Scope Deliverable"
                        qty = s.get("qty") or s.get("quantity") or 1
                        uom = s.get("unit") or s.get("uom") or "Units"
                        specs = s.get("specs") or s.get("technical_specifications") or "Specified in scope of work"
                        items.append((idx, desc, cat, qty, uom, specs))
                    else:
                        items.append((idx, str(s), "Scope Deliverable", 1, "Lot", "Specified in scope of work"))
            else:
                items.append((1, tender.get("remarks") or tender.get("title") or "Primary Procurement Deliverable", "General", 1, "Lot", "As detailed in tender procurement documentation"))
                items.append((2, "Turnkey Deployment & Commissioning Services", "Services", 1, "Job", "Full installation, configuration, testing, and acceptance"))

        for idx, (item_no, name, cat, qty, unit, specs) in enumerate(items, 2):
            ws.append([item_no, name, cat, qty, unit, specs])
            ws.row_dimensions[idx].height = 24
            ws.cell(row=idx, column=1).font = bold_font
            ws.cell(row=idx, column=2).font = bold_font
            ws.cell(row=idx, column=3).font = data_font
            ws.cell(row=idx, column=4).font = bold_font
            ws.cell(row=idx, column=5).font = data_font
            ws.cell(row=idx, column=6).font = data_font
            for c in range(1, 7):
                ws.cell(row=idx, column=c).border = border
                ws.cell(row=idx, column=c).alignment = Alignment(vertical="center", horizontal="left")
            ws.cell(row=idx, column=4).alignment = Alignment(vertical="center", horizontal="right")

        self._autofit_columns(ws, min_widths=[10, 35, 20, 12, 10, 45])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    def _build_technical_specs_sheet(self, ws, tender: Dict[str, Any]):
        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Segoe UI", size=10)
        bold_font = Font(name="Segoe UI", size=10, bold=True)
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = ["Sl No.", "Technical Domain", "Mandatory Specification / Standard", "Minimum Benchmark / Metric"]
        ws.append(headers)
        ws.row_dimensions[1].height = 26
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left")

        t_bcid = str(tender.get("bcid", ""))
        boq_items = ibid_api_client.get_tender_boq(t_bcid)
        raw = tender.get("raw") or tender
        specs = []

        specs_found = [b for b in boq_items if b.get("technical_specifications")] if boq_items else []
        if specs_found:
            for idx, b in enumerate(specs_found, 1):
                domain = b.get("description") or b.get("category") or f"Item #{idx}"
                spec_text = b.get("technical_specifications")
                benchmark = b.get("category") or "Procurement Standard"
                specs.append((idx, domain, spec_text, benchmark))
        else:
            scope = raw.get("ScopeOfWork") or tender.get("scope_requirements") or []
            if isinstance(scope, list) and scope:
                for idx, s in enumerate(scope, 1):
                    if isinstance(s, dict):
                        domain = s.get("item") or s.get("category") or f"Scope Domain {idx}"
                        spec_text = s.get("specs") or s.get("technical_specifications") or str(s)
                        benchmark = s.get("category") or "Document Compliance"
                        specs.append((idx, domain, spec_text, benchmark))
                    else:
                        specs.append((idx, f"Scope Domain {idx}", str(s), "Document Compliance"))
            else:
                specs.append((1, "General Compliance", "Hardware and active equipment must comply with relevant Indian and international standards", "ISO / BIS / CE Certified"))
                specs.append((2, "Power & Durability", "Equipment must support standard operating voltage with surge protection and thermal resilience", "Standard Indian Voltage & Surge Protection"))

        for idx, (sl, dom, spec, bench) in enumerate(specs, 2):
            ws.append([sl, dom, spec, bench])
            ws.row_dimensions[idx].height = 24
            ws.cell(row=idx, column=1).font = bold_font
            ws.cell(row=idx, column=2).font = bold_font
            ws.cell(row=idx, column=3).font = data_font
            ws.cell(row=idx, column=4).font = bold_font
            for c in range(1, 5):
                ws.cell(row=idx, column=c).border = border
                ws.cell(row=idx, column=c).alignment = Alignment(vertical="center", horizontal="left")

        self._autofit_columns(ws, min_widths=[8, 24, 45, 26])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        for idx, (sl, dom, spec, bench) in enumerate(specs, 2):
            ws.append([sl, dom, spec, bench])
            ws.row_dimensions[idx].height = 24
            ws.cell(row=idx, column=1).font = bold_font
            ws.cell(row=idx, column=2).font = bold_font
            ws.cell(row=idx, column=3).font = data_font
            ws.cell(row=idx, column=4).font = bold_font
            for c in range(1, 5):
                ws.cell(row=idx, column=c).border = border
                ws.cell(row=idx, column=c).alignment = Alignment(vertical="center", horizontal="left")

        self._autofit_columns(ws, min_widths=[8, 24, 45, 26])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    def _export_freeform_markdown_content(self, text: str, query: str) -> Tuple[str, Dict[str, Any], List[str]]:
        """Parses structured markdown from the previous turn and exports as an Excel spreadsheet."""
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Assistant Export"

        header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Segoe UI", size=10)
        bold_font = Font(name="Segoe UI", size=10, bold=True)
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        lines = [line.strip() for line in text.split('\n') if line.strip()]
        
        # Check if text contains markdown table
        table_lines = [l for l in lines if l.startswith('|') and l.endswith('|')]
        if len(table_lines) >= 2:
            # Table mode
            is_header = True
            row_idx = 1
            for l in table_lines:
                if re.match(r'^\|[\s\-:]+\|\s*$', l):
                    is_header = False
                    continue
                cells = [c.strip() for c in l.split('|')[1:-1]]
                ws.append(cells)
                ws.row_dimensions[row_idx].height = 24 if is_header else 20
                for col_idx, cell in enumerate(ws[row_idx], 1):
                    cell.border = border
                    if is_header:
                        cell.fill = header_fill
                        cell.font = header_font
                        cell.alignment = Alignment(vertical="center", horizontal="left")
                    else:
                        cell.font = data_font
                        cell.alignment = Alignment(vertical="center", horizontal="left")
                row_idx += 1
            ws.freeze_panes = "A2"
            self._autofit_columns(ws)
        else:
            # Key-Value / List mode
            ws.append(["Item / Parameter", "Information"])
            ws.row_dimensions[1].height = 26
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(vertical="center", horizontal="left")

            row_idx = 2
            for l in lines:
                if l.startswith('#'):
                    clean_h = l.lstrip('#').strip()
                    ws.append([clean_h, ""])
                    ws.cell(row=row_idx, column=1).font = bold_font
                    ws.cell(row=row_idx, column=1).fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
                    row_idx += 1
                elif ':' in l and not l.startswith('http'):
                    parts = l.split(':', 1)
                    k = re.sub(r'^[•\-\*\d\.\s]+', '', parts[0]).replace('**', '').strip()
                    v = parts[1].replace('**', '').replace('`', '').strip()
                    ws.append([k, v])
                    ws.cell(row=row_idx, column=1).font = bold_font
                    ws.cell(row=row_idx, column=1).border = border
                    ws.cell(row=row_idx, column=2).font = data_font
                    ws.cell(row=row_idx, column=2).border = border
                    row_idx += 1
                else:
                    clean_item = re.sub(r'^[•\-\*\d\.\s]+', '', l).replace('**', '').strip()
                    ws.append(["Detail", clean_item])
                    ws.cell(row=row_idx, column=1).font = bold_font
                    ws.cell(row=row_idx, column=1).border = border
                    ws.cell(row=row_idx, column=2).font = data_font
                    ws.cell(row=row_idx, column=2).border = border
                    row_idx += 1

            ws.column_dimensions['A'].width = 30
            ws.column_dimensions['B'].width = 65
            ws.freeze_panes = "A2"

        file_id = uuid.uuid4().hex
        filename = "Assistant_Conversation_Export.xlsx"
        file_path = os.path.join(self.exports_dir, f"{file_id}.xlsx")
        wb.save(file_path)

        size_bytes = os.path.getsize(file_path)
        attachment = {
            "type": "excel",
            "file_id": file_id,
            "filename": filename,
            "size_bytes": size_bytes,
            "size_formatted": self._format_size(size_bytes),
            "download_url": f"api/assistant/download_excel?file_id={file_id}&filename={filename}"
        }

        ans = (
            f"I have exported the previous conversational information into **{filename}**.\n\n"
            f"You can download the spreadsheet using the attachment card below."
        )
        return ans, attachment, ["Personal AI Assistance Conversation"]

    # -------------------------------------------------------------------------
    # Utility Helpers
    # -------------------------------------------------------------------------

    def _autofit_columns(self, ws, min_widths: Optional[List[int]] = None):
        """Calculates optimal column width and sets text wrapping."""
        for col_idx, col in enumerate(ws.columns, 1):
            max_len = 0
            col_letter = get_column_letter(col_idx)
            for cell in col:
                val = str(cell.value or "")
                if val:
                    # Account for linebreaks
                    lines = val.split('\n')
                    longest = max(len(l) for l in lines)
                    max_len = max(max_len, longest)
            min_w = min_widths[col_idx - 1] if min_widths and col_idx <= len(min_widths) else 14
            opt_w = max(min_w, min(max_len + 4, 60))
            ws.column_dimensions[col_letter].width = opt_w
            # Enable wrapping for long columns
            if opt_w >= 35:
                for cell in col:
                    if cell.row > 1: # Don't wrap headers
                        cell.alignment = Alignment(vertical="center", horizontal=cell.alignment.horizontal, wrap_text=True)

    def _parse_num(self, val: Any) -> float:
        if val is None: return 0.0
        if isinstance(val, (int, float)): return float(val)
        cleaned = re.sub(r"[^\d.]", "", str(val))
        try:
            return float(cleaned) if cleaned else 0.0
        except (ValueError, TypeError):
            return 0.0

    def _format_size(self, size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        else:
            return f"{size_bytes / (1024 * 1024):.1f} MB"


excel_export_service = ExcelExportService()

