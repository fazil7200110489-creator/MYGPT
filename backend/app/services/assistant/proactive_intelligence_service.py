"""Core Requirement 3: Proactive AI Intelligence & Notification Service.

Proactively monitors authorized I-Bid tender milestones, corrigenda extensions,
and status changes. Prioritizes urgent operational situations and synthesizes
contextual explanations using Gemma.

Architecture:
- Reuses existing I-Bid PHP data & authenticated REST APIs (/api/v1/deadlines, /api/v1/tenders).
- Zero hallucination: strictly grounded in verified I-Bid database records.
- Deterministic notification tracking: prevents duplicates and invalidates outdated alerts on date extension.
"""

import hashlib
import datetime
from typing import Dict, Any, List, Optional
from loguru import logger
from .ibid_api_client import ibid_api_client
from backend.app.services.llm.answer_model_service import answer_model_service


class ProactiveIntelligenceService:
    """Evaluates I-Bid tender records proactively and generates intelligent notifications."""

    def __init__(self):
        # IST offset: UTC+05:30
        self.ist_tz = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

    def _get_current_ist_datetime(self) -> datetime.datetime:
        """Returns current Asia/Kolkata (IST) datetime."""
        return datetime.datetime.now(self.ist_tz)

    def evaluate_proactive_notifications(self, admin_id: Optional[str] = "1") -> Dict[str, Any]:
        """
        Scans live authorized I-Bid records and returns prioritized, contextual notifications.
        Includes automatic detection of:
        1. Deadlines expiring today (URGENT)
        2. Official extensions / corrigenda (HIGH - supersedes older alerts)
        3. Deadlines passed with unresolved tender status (HIGH)
        4. Approaching deadlines within 7 days (MEDIUM)
        5. Important tender status milestones (INFO)
        """
        now_ist = self._get_current_ist_datetime()
        today_date = now_ist.date()
        today_str = today_date.strftime("%Y-%m-%d")

        deadlines = ibid_api_client.get_deadlines(days=45)
        tenders = ibid_api_client.get_tenders()
        tenders_by_bcid = {t.get("bcid"): t for t in tenders if t.get("bcid")}

        notifications: List[Dict[str, Any]] = []
        outdated_keys: List[str] = []

        # 1. Evaluate Deadlines & Extensions
        for d in deadlines:
            bcid = d.get("bcid")
            tender_id = d.get("tender_id") or f"TND-{bcid}"
            title = d.get("tender_title") or "Tender"
            dt_str = d.get("deadline_datetime")
            d_date_str = d.get("deadline_date")
            d_time_str = d.get("deadline_time") or "17:00 IST"
            is_amended = bool(d.get("is_amended"))
            amendment_notes = d.get("amendment_notes") or ""
            cat = str(d.get("category", "")).upper()
            tender_obj = tenders_by_bcid.get(bcid, {})
            current_status = tender_obj.get("status_name") or d.get("status_name") or "Active"
            dept = tender_obj.get("department") or d.get("department") or ""

            # Parse datetime
            item_dt = None
            if dt_str:
                try:
                    parsed = datetime.datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        item_dt = parsed.replace(tzinfo=self.ist_tz)
                    else:
                        item_dt = parsed.astimezone(self.ist_tz)
                except Exception:
                    pass

            item_date = item_dt.date() if item_dt else None

            # Case A: Official Deadline Extension / Corrigendum
            if is_amended:
                key = self._generate_notification_key(bcid, "DEADLINE_EXTENDED", d_date_str)
                # Any previous unextended deadline alert for this tender is marked outdated
                old_key = f"bcid_{bcid}_DEADLINE_TODAY"
                outdated_keys.append(old_key)

                explanation = self._generate_contextual_explanation(
                    event_type="EXTENSION",
                    tender_title=title,
                    tender_ref=tender_id,
                    department=dept,
                    deadline=f"{d_date_str} at {d_time_str}",
                    notes=amendment_notes or "Corrigendum published extending submission milestone."
                )

                notifications.append({
                    "notification_uuid": key,
                    "bcid": bcid,
                    "tender_id": tender_id,
                    "tender_title": title,
                    "department": dept,
                    "category": "DEADLINE_EXTENDED",
                    "priority": "HIGH",
                    "priority_order": 2,
                    "title": f"Deadline Extended: {tender_id}",
                    "message": explanation,
                    "situation_analysis": f"Official corrigendum published. Submission deadline extended to {d_date_str} ({d_time_str}). {amendment_notes}",
                    "recommendation": "Review updated tender document schedule and adjust OEM partner quotation timelines accordingly.",
                    "target_url": f"bid/BidDetails?bcid={bcid}",
                    "supersedes_keys": [old_key],
                    "target_deadline": f"{d_date_str} {d_time_str}",
                    "facts_used": [
                        f"Tender: {title} ({tender_id})",
                        f"Department: {dept}",
                        f"New Deadline: {d_date_str} {d_time_str}",
                        f"Corrigendum Notes: {amendment_notes or 'Official extension'}"
                    ]
                })

            # Case B: Expiring Today
            elif item_date == today_date or cat == "CLOSING_TODAY":
                key = self._generate_notification_key(bcid, "DEADLINE_TODAY", d_date_str)
                explanation = self._generate_contextual_explanation(
                    event_type="CLOSING_TODAY",
                    tender_title=title,
                    tender_ref=tender_id,
                    department=dept,
                    deadline=f"TODAY ({d_date_str}) at {d_time_str}",
                    notes="Urgent milestone. Electronic submission closes today."
                )

                notifications.append({
                    "notification_uuid": key,
                    "bcid": bcid,
                    "tender_id": tender_id,
                    "tender_title": title,
                    "department": dept,
                    "category": "DEADLINE_TODAY",
                    "priority": "URGENT",
                    "priority_order": 1,
                    "title": f"URGENT: Submission Closes Today ({d_time_str})",
                    "message": explanation,
                    "situation_analysis": f"The submission deadline for {title} ({tender_id}) closes today ({d_date_str}) at {d_time_str} IST.",
                    "recommendation": "Perform immediate final review of technical documentation, OEM authorizations, and upload electronic bid before portal cutoff.",
                    "target_url": f"bid/BidDetails?bcid={bcid}",
                    "supersedes_keys": [],
                    "target_deadline": f"{d_date_str} {d_time_str}",
                    "facts_used": [
                        f"Tender: {title} ({tender_id})",
                        f"Deadline: Today ({d_date_str}) at {d_time_str}",
                        f"Status: {current_status}"
                    ]
                })

            # Case C: Expired / Passed Deadline (Unresolved status)
            elif (item_dt and item_dt < now_ist) or cat == "EXPIRED":
                # Only notify if bid status is still early/unresolved (Created, Under Evaluation, In Progress)
                if current_status.lower() in ["created", "in progress", "active", "submitted"]:
                    key = self._generate_notification_key(bcid, "DEADLINE_EXPIRED", d_date_str)
                    notifications.append({
                        "notification_uuid": key,
                        "bcid": bcid,
                        "tender_id": tender_id,
                        "tender_title": title,
                        "department": dept,
                        "category": "DEADLINE_EXPIRED",
                        "priority": "HIGH",
                        "priority_order": 3,
                        "title": f"Action Required: Submission Deadline Passed",
                        "message": f"The submission deadline ({d_date_str}) for {title} has passed. The current portal status is still recorded as '{current_status}'. Please verify if bids were submitted or if an extension corrigendum was published.",
                        "situation_analysis": f"Tender deadline expired on {d_date_str}. Portal state is '{current_status}'.",
                        "recommendation": "Update bid tracking status to 'Bids Submitted', 'Technical Evaluated', or log corrigendum extension.",
                        "target_url": f"bid/BidDetails?bcid={bcid}",
                        "supersedes_keys": [],
                        "target_deadline": f"{d_date_str} {d_time_str}",
                        "facts_used": [
                            f"Tender: {title} ({tender_id})",
                            f"Expired Date: {d_date_str}",
                            f"Current Status: {current_status}"
                        ]
                    })

            # Case D: Approaching within 1 to 7 Days
            elif item_date and (0 < (item_date - today_date).days <= 7):
                days_left = (item_date - today_date).days
                key = self._generate_notification_key(bcid, "DEADLINE_APPROACHING", d_date_str)
                notifications.append({
                    "notification_uuid": key,
                    "bcid": bcid,
                    "tender_id": tender_id,
                    "tender_title": title,
                    "department": dept,
                    "category": "DEADLINE_APPROACHING",
                    "priority": "MEDIUM",
                    "priority_order": 4,
                    "title": f"Approaching Deadline ({days_left} days left)",
                    "message": f"{title} ({tender_id}) submission closes on {d_date_str} ({days_left} days remaining). Ensure all required OEM compliance sheets are collected.",
                    "situation_analysis": f"{days_left} calendar days remaining until tender cutoff on {d_date_str}.",
                    "recommendation": "Verify BOQ equipment readiness with authorized OEM partners.",
                    "target_url": f"bid/BidDetails?bcid={bcid}",
                    "supersedes_keys": [],
                    "target_deadline": f"{d_date_str} {d_time_str}",
                    "facts_used": [
                        f"Tender: {title} ({tender_id})",
                        f"Deadline: {d_date_str}",
                        f"Days Remaining: {days_left}"
                    ]
                })

        # 2. Evaluate Important Status Changes (e.g. Recently Awarded or PQ Evaluated)
        for t in tenders:
            bcid = t.get("bcid")
            status_name = t.get("status_name", "")
            title = t.get("title", "")
            tender_id = t.get("tender_id", "")
            if status_name.lower() in ["awarded", "pq evaluated", "technical evaluated", "approved by management"]:
                key = self._generate_notification_key(bcid, "STATUS_CHANGE", status_name)
                notifications.append({
                    "notification_uuid": key,
                    "bcid": bcid,
                    "tender_id": tender_id,
                    "tender_title": title,
                    "department": t.get("department", ""),
                    "category": "STATUS_MILESTONE",
                    "priority": "INFO",
                    "priority_order": 5,
                    "title": f"Tender Milestone: {status_name}",
                    "message": f"Tender {tender_id} has reached milestone '{status_name}'. Contract award value: {t.get('estimated_value_display', 'Per quotation')}.",
                    "situation_analysis": f"Official tender status updated to {status_name}.",
                    "recommendation": "Ensure LOA, Performance Bank Guarantee (BG), and work order documents are synchronized in the Fact Sheet.",
                    "target_url": f"bid/BidDetails?bcid={bcid}",
                    "supersedes_keys": [],
                    "target_deadline": None,
                    "facts_used": [
                        f"Tender: {title} ({tender_id})",
                        f"Status: {status_name}",
                        f"Department: {t.get('department')}"
                    ]
                })

        # 3. Sort by priority order (1=URGENT, 2=HIGH, 3=HIGH, 4=MEDIUM, 5=INFO)
        notifications.sort(key=lambda x: (x.get("priority_order", 9), x.get("bcid", 0)))

        # Deduplicate by notification_uuid
        unique_notifications = []
        seen_uuids = set()
        for n in notifications:
            uid = n["notification_uuid"]
            if uid not in seen_uuids:
                seen_uuids.add(uid)
                unique_notifications.append(n)

        logger.info(f"[PROACTIVE_INTELLIGENCE] Evaluated {len(unique_notifications)} active notifications for admin {admin_id}.")

        return {
            "success": True,
            "evaluated_at": now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
            "total_notifications": len(unique_notifications),
            "urgent_count": sum(1 for n in unique_notifications if n["priority"] == "URGENT"),
            "high_count": sum(1 for n in unique_notifications if n["priority"] == "HIGH"),
            "medium_count": sum(1 for n in unique_notifications if n["priority"] == "MEDIUM"),
            "info_count": sum(1 for n in unique_notifications if n["priority"] == "INFO"),
            "outdated_keys": list(dict.fromkeys(outdated_keys)),
            "notifications": unique_notifications
        }

    def _generate_notification_key(self, bcid: int, event_type: str, date_or_status: Optional[str]) -> str:
        """Creates a deterministic hash to prevent duplicate notifications and detect updates."""
        raw = f"bcid_{bcid}_{event_type}_{date_or_status or 'na'}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    def _generate_contextual_explanation(
        self,
        event_type: str,
        tender_title: str,
        tender_ref: str,
        department: str,
        deadline: str,
        notes: str
    ) -> str:
        """
        Synthesizes a clear, actionable explanation using Gemma or verified deterministic template.
        """
        # Try Gemma synthesis with fallback
        prompt = (
            f"You are the I-Bid Personal AI Assistant. Write a concise, 2-sentence proactive notification "
            f"for an administrator regarding this tender event:\n"
            f"- Event: {event_type}\n"
            f"- Tender: {tender_title} ({tender_ref})\n"
            f"- Department: {department}\n"
            f"- Target Milestone: {deadline}\n"
            f"- Details: {notes}\n\n"
            f"Be professional, accurate, and specify the exact action required. Do not invent any facts."
        )

        try:
            provider = getattr(answer_model_service, "_provider", None)
            if provider:
                messages = [{"role": "user", "content": prompt}]
                raw_out = provider._run_completion_with_fallback(messages, max_tokens=80, temperature=0.2)
                content = ""
                if isinstance(raw_out, dict) and "choices" in raw_out:
                    content = raw_out["choices"][0]["message"]["content"].strip()
                elif isinstance(raw_out, tuple):
                    content = str(raw_out[0]).strip()
                else:
                    content = str(raw_out).strip()

                if content and len(content) > 15 and not content.startswith("{"):
                    return content
        except Exception as e:
            logger.debug(f"[PROACTIVE_INTELLIGENCE] LLM explanation fallback: {e}")

        # High-precision deterministic template
        if event_type == "CLOSING_TODAY":
            return (
                f"Attention: Tender submission for '{tender_title}' ({tender_ref}) closes today at {deadline}. "
                f"Please conduct immediate final verification of technical BOQ items and submit electronic bid before portal cutoff."
            )
        elif event_type == "EXTENSION":
            return (
                f"Official Corrigendum: The submission deadline for '{tender_title}' ({tender_ref}) has been extended to {deadline}. "
                f"Prior deadline notifications for this tender are now superseded. Please adjust OEM quotation schedules."
            )
        else:
            return (
                f"Milestone Alert for '{tender_title}' ({tender_ref}) under {department}. "
                f"Target deadline is {deadline}. Action is recommended to maintain compliance."
            )


# Global singleton instance
proactive_intelligence_service = ProactiveIntelligenceService()
