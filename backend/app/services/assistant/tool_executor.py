"""
Secure Tool Executor for MYGPT Personal AI Assistant.

Validates tool calls against tool_registry schemas and executes them
strictly via authorized I-Bid PHP REST APIs and existing Python intelligence services.
Never connects to MySQL directly and never generates raw SQL.
"""

from typing import Dict, Any, List, Optional
from datetime import datetime
import pytz
from loguru import logger

from backend.app.services.assistant.tool_registry import validate_tool_call
from backend.app.services.assistant.ibid_api_client import ibid_api_client
from backend.app.services.assistant.tender_intelligence_service import tender_intelligence_service
from backend.app.services.assistant.deadline_intelligence_service import deadline_intelligence_service

IST = pytz.timezone("Asia/Kolkata")


class ToolExecutionResult:
    def __init__(
        self,
        success: bool,
        tool_name: str,
        records: Any,
        record_count: int,
        source: str,
        errors: Optional[List[str]] = None
    ):
        self.success = success
        self.tool_name = tool_name
        self.records = records
        self.record_count = record_count
        self.source = source
        self.retrieved_at = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
        self.errors = errors or []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "tool_name": self.tool_name,
            "records": self.records,
            "record_count": self.record_count,
            "source": self.source,
            "retrieved_at": self.retrieved_at,
            "errors": self.errors
        }


class ToolExecutor:
    """
    Controlled dispatcher executing approved tools securely.
    """

    def execute(self, tool_name: str, parameters: Optional[Dict[str, Any]] = None) -> ToolExecutionResult:
        parameters = parameters or {}
        is_valid, err_msg, sanitized_params = validate_tool_call(tool_name, parameters)
        if not is_valid:
            logger.warning(f"[TOOL_EXECUTOR] Validation failed for tool '{tool_name}': {err_msg}")
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                records=[],
                record_count=0,
                source="Validator",
                errors=[err_msg]
            )

        logger.info(f"[TOOL_EXECUTOR] Executing authorized tool '{tool_name}' with params: {sanitized_params}")

        try:
            handler = getattr(self, f"_exec_{tool_name}", None)
            if not handler:
                return ToolExecutionResult(
                    success=False,
                    tool_name=tool_name,
                    records=[],
                    record_count=0,
                    source="Dispatcher",
                    errors=[f"No handler implemented for tool: '{tool_name}'"]
                )
            return handler(sanitized_params)
        except Exception as e:
            logger.exception(f"[TOOL_EXECUTOR] Unhandled error in '{tool_name}': {e}")
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                records=[],
                record_count=0,
                source="ExecutionError",
                errors=[str(e)]
            )

    # ─────────────────────────────────────────────────────────────
    # TOOL HANDLERS
    # ─────────────────────────────────────────────────────────────

    def _exec_get_latest_bid(self, params: Dict[str, Any]) -> ToolExecutionResult:
        latest = ibid_api_client.get_latest_bid()
        if latest:
            return ToolExecutionResult(
                success=True,
                tool_name="get_latest_bid",
                records=[latest],
                record_count=1,
                source="/api/v1/tenders?order_by=updated&limit=1"
            )
        return ToolExecutionResult(
            success=True,
            tool_name="get_latest_bid",
            records=[],
            record_count=0,
            source="/api/v1/tenders"
        )

    def _exec_get_awarded_bids(self, params: Dict[str, Any]) -> ToolExecutionResult:
        limit = params.get("limit", 10)
        res = ibid_api_client.get_tenders(status="Awarded", limit=limit)
        items = res if isinstance(res, list) else (res.get("data", []) if isinstance(res, dict) else [])
        if not items:
            all_t = ibid_api_client.get_tenders()
            all_items = all_t if isinstance(all_t, list) else (all_t.get("data", []) if isinstance(all_t, dict) else [])
            items = [t for t in all_items if "award" in str(t.get("status_name", "")).lower() or t.get("status_id") == 1]
        if limit and len(items) > limit:
            items = items[:limit]
        return ToolExecutionResult(
            success=True,
            tool_name="get_awarded_bids",
            records=items,
            record_count=len(items),
            source="/api/v1/tenders?status=Awarded"
        )

    def _exec_search_tenders(self, params: Dict[str, Any]) -> ToolExecutionResult:
        keyword = params.get("keyword")
        status = params.get("status")
        bid_type = params.get("bid_type")
        limit = params.get("limit", 10)
        filter_today = params.get("filter_today", False)

        # If keyword is specifically "oem" or "service", treat as bid_type
        if keyword and keyword.lower() in ("oem", "service") and not bid_type:
            bid_type = "OEM" if keyword.lower() == "oem" else "Service"
            keyword = None

        all_tenders = ibid_api_client.get_tenders()
        items = all_tenders if isinstance(all_tenders, list) else (all_tenders.get("data", []) if isinstance(all_tenders, dict) else [])
        all_total = len(items)

        today_str = datetime.now(IST).strftime("%Y-%m-%d")
        if filter_today or (keyword and "today" in keyword.lower()):
            items = [t for t in items if str(t.get("created_at", "")).startswith(today_str)]
        elif keyword:
            kw = keyword.lower()
            items = [
                t for t in items
                if kw in str(t.get("title", "")).lower()
                or kw in str(t.get("tender_id", "")).lower()
                or kw in str(t.get("bid_type", "")).lower()
                or kw in str(t.get("category", "")).lower()
                or kw in str(t.get("department", "")).lower()
            ]

        if bid_type:
            bt = bid_type.lower()
            items = [t for t in items if bt == str(t.get("bid_type", "")).lower()]

        if status:
            st = status.lower()
            items = [
                t for t in items
                if st in str(t.get("status_name", "")).lower()
                or (st == "active" and str(t.get("status_name", "")).lower() not in ("inactive", "cancelled"))
            ]

        total_matching = len(items)
        if limit and len(items) > limit:
            items = items[:limit]

        return ToolExecutionResult(
            success=True,
            tool_name="search_tenders",
            records={
                "tenders": items,
                "total_count": total_matching,
                "all_total": all_total,
                "filter_bid_type": bid_type,
                "filter_status": status,
                "filter_keyword": keyword
            },
            record_count=total_matching,
            source="/api/v1/tenders"
        )

    def _exec_get_tender_details(self, params: Dict[str, Any]) -> ToolExecutionResult:
        bid_id = params.get("bid_id")
        tender_id = params.get("tender_id")
        if bid_id:
            bid = ibid_api_client.get_tender_by_id(int(bid_id))
            if bid:
                return ToolExecutionResult(
                    success=True,
                    tool_name="get_tender_details",
                    records=[bid],
                    record_count=1,
                    source=f"/api/v1/tenders/{bid_id}"
                )
        if tender_id:
            res = ibid_api_client.get_tenders(keyword=tender_id, limit=5)
            items = res.get("data", []) if isinstance(res, dict) else (res or [])
            for item in items:
                if str(item.get("TenderId", "")).strip().lower() == str(tender_id).strip().lower():
                    return ToolExecutionResult(
                        success=True,
                        tool_name="get_tender_details",
                        records=[item],
                        record_count=1,
                        source=f"/api/v1/tenders?keyword={tender_id}"
                    )
            if items:
                return ToolExecutionResult(
                    success=True,
                    tool_name="get_tender_details",
                    records=[items[0]],
                    record_count=1,
                    source=f"/api/v1/tenders?keyword={tender_id}"
                )
        return ToolExecutionResult(
            success=False,
            tool_name="get_tender_details",
            records=[],
            record_count=0,
            source="/api/v1/tenders",
            errors=["Tender not found with given bid_id or tender_id"]
        )

    def _exec_get_tender_boq(self, params: Dict[str, Any]) -> ToolExecutionResult:
        bid_id = params.get("bid_id")
        tender_id = params.get("tender_id") or (str(bid_id) if bid_id else "1")
        boq_data = ibid_api_client.get_tender_boq(tender_id)
        items = boq_data.get("items", []) if isinstance(boq_data, dict) else (boq_data or [])
        return ToolExecutionResult(
            success=True,
            tool_name="get_tender_boq",
            records=items,
            record_count=len(items),
            source=f"/api/v1/tenders/{tender_id}/boq"
        )

    def _exec_get_extended_tenders(self, params: Dict[str, Any]) -> ToolExecutionResult:
        amended = deadline_intelligence_service.get_amended_deadlines()
        return ToolExecutionResult(
            success=True,
            tool_name="get_extended_tenders",
            records=amended,
            record_count=len(amended),
            source="deadline_intelligence_service.get_amended_deadlines"
        )

    def _exec_get_oems(self, params: Dict[str, Any]) -> ToolExecutionResult:
        limit = params.get("limit", 50)
        overview = ibid_api_client.get_oems_overview()
        items = overview.get("oems") or overview.get("data") or ibid_api_client.get_oems() or []
        if limit and len(items) > limit:
            items = items[:limit]
        return ToolExecutionResult(
            success=True,
            tool_name="get_oems",
            records=items,
            record_count=len(items),
            source="/api/v1/oems/overview"
        )

    def _exec_get_oem_products(self, params: Dict[str, Any]) -> ToolExecutionResult:
        overview = ibid_api_client.get_oems_overview()
        items = overview.get("oems") or overview.get("data") or ibid_api_client.get_oems() or []
        return ToolExecutionResult(
            success=True,
            tool_name="get_oem_products",
            records=items,
            record_count=len(items),
            source="/api/v1/oems/overview"
        )

    def _exec_get_oem_project_history(self, params: Dict[str, Any]) -> ToolExecutionResult:
        oem_id = params.get("oem_id")
        oem_name = params.get("oem_name")
        product_name = params.get("product_name")

        if not oem_id:
            ov = ibid_api_client.get_oems_overview()
            all_oems = ov.get("oems") or ov.get("data") or ibid_api_client.get_oems() or []
            if oem_name:
                for o in all_oems:
                    if oem_name.lower() in str(o.get("name") or o.get("oem_name", "")).lower():
                        oem_id = o.get("oid") or o.get("oem_id")
                        break
            if not oem_id and all_oems:
                oem_id = all_oems[0].get("oid") or all_oems[0].get("oem_id", 1)
            elif not oem_id:
                oem_id = 1

        items = ibid_api_client.get_oem_project_history(int(oem_id))

        if product_name:
            filtered = []
            for prj in items:
                mats = [
                    m for m in prj.get("materials_supplied", [])
                    if product_name.lower() in str(m.get("product", "")).lower() or product_name.lower() in str(m.get("material", "")).lower()
                ]
                if mats:
                    prj_copy = dict(prj)
                    prj_copy["materials_supplied"] = mats
                    filtered.append(prj_copy)
            items = filtered

        return ToolExecutionResult(
            success=True,
            tool_name="get_oem_project_history",
            records=items,
            record_count=len(items),
            source=f"/api/v1/oems/{oem_id}/project-history"
        )

    def _exec_get_oem_historical_prices(self, params: Dict[str, Any]) -> ToolExecutionResult:
        product_name = params.get("product_name")
        oem_id = params.get("oem_id")
        oem_name = params.get("oem_name")

        items = ibid_api_client.get_price_history(product_name=product_name, oem_id=oem_id)

        if oem_name:
            items = [it for it in items if oem_name.lower() in str(it.get("oem_name", "")).lower()]

        return ToolExecutionResult(
            success=True,
            tool_name="get_oem_historical_prices",
            records=items,
            record_count=len(items),
            source="/api/v1/oems/price-history"
        )

    def _exec_analyse_tender(self, params: Dict[str, Any]) -> ToolExecutionResult:
        tender_id = params.get("tender_id") or "2026_WTL_800921_1"
        analysis = tender_intelligence_service.analyze_tender(tender_id=str(tender_id))
        return ToolExecutionResult(
            success=True,
            tool_name="analyse_tender",
            records=analysis,
            record_count=1 if analysis else 0,
            source="tender_intelligence_service.analyze_tender"
        )

    def _exec_match_tender_with_oems(self, params: Dict[str, Any]) -> ToolExecutionResult:
        tender_id = params.get("tender_id") or "2026_WTL_800921_1"
        analysis = tender_intelligence_service.analyze_tender(tender_id=str(tender_id))
        matched = analysis.get("matched_matrix", []) if analysis else []
        summary = analysis.get("summary", {}) if analysis else {}
        return ToolExecutionResult(
            success=True,
            tool_name="match_tender_with_oems",
            records={
                "matched_matrix": matched,
                "summary": summary,
                "unmatched_requirements": analysis.get("unmatched_requirements", [])
            },
            record_count=len(matched),
            source="tender_intelligence_service.analyze_tender (matching)"
        )

    def _exec_get_deadlines_today(self, params: Dict[str, Any]) -> ToolExecutionResult:
        deadlines = deadline_intelligence_service.get_deadlines_today()
        return ToolExecutionResult(
            success=True,
            tool_name="get_deadlines_today",
            records=deadlines,
            record_count=len(deadlines),
            source="deadline_intelligence_service.get_deadlines_today"
        )

    def _exec_get_upcoming_deadlines(self, params: Dict[str, Any]) -> ToolExecutionResult:
        days = params.get("days_ahead", 7)
        upcoming = deadline_intelligence_service.get_upcoming_deadlines(days=days)
        return ToolExecutionResult(
            success=True,
            tool_name="get_upcoming_deadlines",
            records=upcoming,
            record_count=len(upcoming),
            source=f"deadline_intelligence_service.get_upcoming_deadlines(days_ahead={days})"
        )

    def _exec_get_expired_deadlines(self, params: Dict[str, Any]) -> ToolExecutionResult:
        expired = deadline_intelligence_service.get_expired_deadlines()
        return ToolExecutionResult(
            success=True,
            tool_name="get_expired_deadlines",
            records=expired,
            record_count=len(expired),
            source="deadline_intelligence_service.get_expired_deadlines"
        )

    def _exec_clarification_needed(self, params: Dict[str, Any]) -> ToolExecutionResult:
        q = params.get("question", "Could you please specify which tender, OEM, or deadline information you would like to explore?")
        return ToolExecutionResult(
            success=True,
            tool_name="clarification_needed",
            records={"clarification_prompt": q},
            record_count=0,
            source="AssistantClarification"
        )


tool_executor = ToolExecutor()
