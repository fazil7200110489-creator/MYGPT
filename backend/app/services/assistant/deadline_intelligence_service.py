"""Core Requirement 3: Automatic Tender Deadline Intelligence Service.

Retrieves tender milestone deadlines from I-Bid API client, normalizes to Asia/Kolkata
timezone (IST), tracks extensions/amendments, and classifies into:
- Closing today
- Closing tomorrow
- Upcoming (7, 14, 30 days)
- Expired
"""

import datetime
from typing import Dict, Any, List, Optional
from loguru import logger
from .ibid_api_client import ibid_api_client


class DeadlineIntelligenceService:
    """Interprets and organizes tender deadlines into actionable intelligence."""

    def __init__(self):
        # IST offset: UTC+05:30
        self.ist_tz = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

    def _get_current_ist_datetime(self) -> datetime.datetime:
        """Returns the current date and time in Asia/Kolkata timezone (IST)."""
        return datetime.datetime.now(self.ist_tz)

    def get_deadline_overview(self, days_ahead: int = 30) -> Dict[str, Any]:
        """Provides categorized deadline intelligence report from live I-Bid REST API."""
        raw_deadlines = ibid_api_client.get_deadlines(days=days_ahead)

        now_ist = self._get_current_ist_datetime()
        today_date = now_ist.date()
        tomorrow_date = today_date + datetime.timedelta(days=1)

        today_list = []
        tomorrow_list = []
        upcoming_list = []
        expired_list = []
        amended_list = []

        total_tracked = len(raw_deadlines)

        for d in raw_deadlines:
            dt_str = d.get("deadline_datetime")
            cat = str(d.get("category", "")).upper()
            is_amended = bool(d.get("is_amended"))

            # Calculate / verify category against current IST time if datetime string is present
            item_dt = None
            if dt_str:
                try:
                    # Parse YYYY-MM-DD HH:MM:SS
                    parsed = datetime.datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        item_dt = parsed.replace(tzinfo=self.ist_tz)
                    else:
                        item_dt = parsed.astimezone(self.ist_tz)
                except Exception:
                    pass

            if item_dt:
                item_date = item_dt.date()
                if item_dt < now_ist:
                    cat = "EXPIRED"
                elif item_date == today_date:
                    cat = "CLOSING_TODAY"
                elif item_date == tomorrow_date:
                    cat = "CLOSING_TOMORROW"
                else:
                    cat = "UPCOMING"
            elif not cat:
                cat = "UPCOMING"

            item = {
                "bcid": d.get("bcid"),
                "tender_id": d.get("tender_id"),
                "tender_title": d.get("tender_title"),
                "milestone_type": d.get("milestone_type") or "Submission Deadline",
                "deadline_datetime": d.get("deadline_datetime"),
                "formatted_date": d.get("deadline_date") or (item_dt.strftime("%d %b %Y") if item_dt else "-"),
                "formatted_time": d.get("deadline_time") or (item_dt.strftime("%I:%M %p") if item_dt else "-"),
                "timezone": "Asia/Kolkata (IST)",
                "status_badge": self._get_badge_for_category(cat),
                "is_amended": is_amended,
                "amendment_notes": d.get("amendment_notes") or ("Deadline extended / corrigendum published" if is_amended else None),
                "notes": d.get("notes")
            }

            if is_amended:
                amended_list.append(item)

            if cat == "CLOSING_TODAY":
                today_list.append(item)
            elif cat == "CLOSING_TOMORROW":
                tomorrow_list.append(item)
            elif cat == "EXPIRED":
                expired_list.append(item)
            else:
                upcoming_list.append(item)

        # Sort upcoming by datetime ascending
        upcoming_list.sort(key=lambda x: x.get("deadline_datetime") or "")

        return {
            "success": True,
            "timezone": "Asia/Kolkata (IST)",
            "summary": {
                "total_milestones": total_tracked,
                "closing_today_count": len(today_list),
                "closing_tomorrow_count": len(tomorrow_list),
                "upcoming_count": len(upcoming_list),
                "expired_count": len(expired_list),
                "amended_count": len(amended_list)
            },
            "closing_today": today_list,
            "closing_tomorrow": tomorrow_list,
            "upcoming": upcoming_list,
            "expired": expired_list,
            "amended": amended_list
        }

    def get_deadlines_today(self) -> List[Dict[str, Any]]:
        """Convenience method returning tenders closing today."""
        return self.get_deadline_overview(days_ahead=1).get("closing_today", [])

    def get_deadlines_tomorrow(self) -> List[Dict[str, Any]]:
        """Convenience method returning tenders closing tomorrow."""
        return self.get_deadline_overview(days_ahead=2).get("closing_tomorrow", [])

    def get_upcoming_deadlines(self, days: int = 30, days_ahead: Optional[int] = None) -> List[Dict[str, Any]]:
        """Convenience method returning upcoming active tender deadlines."""
        effective_days = days_ahead if days_ahead is not None else days
        return self.get_deadline_overview(days_ahead=effective_days).get("upcoming", [])

    def get_expired_deadlines(self) -> List[Dict[str, Any]]:
        """Convenience method returning expired deadlines."""
        return self.get_deadline_overview(days_ahead=30).get("expired", [])

    def get_amended_deadlines(self) -> List[Dict[str, Any]]:
        """Convenience method returning tenders with deadline extensions/corrigenda."""
        return self.get_deadline_overview(days_ahead=60).get("amended", [])

    def _get_badge_for_category(self, cat: str) -> str:
        if cat == "CLOSING_TODAY":
            return "bg-danger text-white"
        elif cat == "CLOSING_TOMORROW":
            return "bg-warning text-dark"
        elif cat == "UPCOMING":
            return "bg-primary text-white"
        elif cat == "EXPIRED":
            return "bg-secondary text-white"
        return "bg-info text-white"


# Singleton instance
deadline_intelligence_service = DeadlineIntelligenceService()
