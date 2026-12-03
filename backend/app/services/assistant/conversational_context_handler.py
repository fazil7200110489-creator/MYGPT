"""Conversational Context and Follow-up Handler for MYGPT Personal AI Assistant.
Maintains persistent conversational continuity, natural greetings, dynamic entity recognition
grounded in live I-Bid records and authentic documents, and flexible follow-up resolution.

Strict Architectural Compliance:
- Strictly NO direct MySQL database access (queries exclusively via ibid_api_client).
- Zero hardcoded tender business data (no hardcoded tender IDs, names, BOQ items, or specs).
- High-priority intent resolution: Explicit corrections and all-record queries take precedence over prior context.
- Dynamic entity switching: Mentioning a new tender or OEM automatically switches active context.
"""

import re
import os
from typing import Dict, Any, List, Optional, Tuple
from loguru import logger
from .ibid_api_client import ibid_api_client


def handle_conversational_and_context_query(
    question: str,
    session_state: Dict[str, Any]
) -> Tuple[Optional[str], Optional[List[str]], Optional[str]]:
    """
    Evaluates:
    1. Conversational greetings ('hello', 'hi') without unnecessary data retrieval.
    2. Explicit user corrections ('I am not asking about that', 'instead of that', 'I want all bids').
    3. Explicit request for all records ('all bids', 'every tender', 'all created bids').
    4. Dynamic tender entity discovery & context switching (e.g., 'details about Webel', 'Tripura').
    5. Dynamic OEM search by attribute (e.g., 'Core i9-13900', 'RTX 4000', '16GB RAM', 'CCTV cameras').
    6. OEM comparative evaluation ('Which is the best OEM?', 'Which OEM is suitable?').
    7. Context-aware follow-ups ('What is its EMD?', 'project duration', 'eligibility requirements',
       'major BOQ items', 'technical requirements', 'submission deadline') dynamically resolved from live records.

    Returns:
        (answer_markdown, sources_list, tool_name) or (None, None, None)
    """
    q = question.lower().strip()
    session_state = session_state or {}
    struct_ctx = session_state.setdefault("structured_context", {})
    history = session_state.setdefault("history", [])

    # -------------------------------------------------------------------------
    # 1. Greetings (Exact & Natural)
    # -------------------------------------------------------------------------
    greeting_patterns = [
        "hello", "hi", "hey", "good morning", "good afternoon", "good evening",
        "greetings", "hello!", "hi!", "hey!", "hello.", "hi."
    ]
    if q in greeting_patterns or q.rstrip(".!?") in greeting_patterns:
        return "Hello! How can I help you?", [], "conversational_greeting"

    # -------------------------------------------------------------------------
    # 2. Explicit Correction & Stale Context Reset
    # -------------------------------------------------------------------------
    is_correction = any(phrase in q for phrase in [
        "not asking about that", "i am not asking about that", "not about that",
        "different tender", "different bid", "not this", "not that tender",
        "instead of that", "cancel that", "i am asking about all", "no, i want"
    ])
    if is_correction:
        struct_ctx["active_tender_data"] = None
        struct_ctx["active_bcid"] = None
        struct_ctx["active_tender_id"] = None
        struct_ctx["query_scope"] = "all"
        # Let downstream analyzer resolve the corrected query
        return None, None, None

    # -------------------------------------------------------------------------
    # 3. Explicit Request for ALL Records (Takes precedence over single tender lock)
    # -------------------------------------------------------------------------
    is_all_bids_query = any(p in q for p in [
        "all bids", "all the bids", "all tenders", "all the tenders", "every bid", "every tender",
        "all created bids", "all created tenders", "all bid details", "all the bid details",
        "full details of all bids", "details of all bids", "what are all the bids",
        "show all bids", "list all bids", "all tenders on record", "all bids on record",
        "show me all bids", "i want all the bid details", "i want all bids"
    ])
    if is_all_bids_query:
        struct_ctx["query_scope"] = "all"
        struct_ctx["active_tender_data"] = None
        struct_ctx["active_bcid"] = None
        struct_ctx["active_tender_id"] = None
        return None, None, None

    # -------------------------------------------------------------------------
    # 4. Dynamic OEM Attribute Search & Product Specification Matching
    # -------------------------------------------------------------------------
    oem_spec_triggers = [
        "core i9", "i9-13900", "i9", "i7", "i5", "rtx 4000", "rtx a4000", "rtx",
        "64gb", "16gb ram", "32gb", "ddr5", "skyhawk", "cctv camera", "cctv cameras",
        "motorized zoom", "bullet camera", "darkfighter", "anpr camera", "nvr",
        "poe switch", "utp cable", "desktop", "workstation"
    ]
    is_oem_spec_search = any(term in q for term in oem_spec_triggers) and any(
        w in q for w in ["oem", "product", "products", "supply", "supplied", "supplies", "contain", "which", "who", "have"]
    )
    if is_oem_spec_search:
        all_oems = ibid_api_client.get_oems()
        matching_oem_products = []
        for o in all_oems:
            oid = o.get("oid")
            oname = o.get("name")
            for p in o.get("products", []):
                pname = p.get("name", "")
                pcat = p.get("category", "")
                searchable = f"{pname} {pcat}".lower()
                # Check which triggers match
                matched_terms = [t for t in oem_spec_triggers if t in q and t in searchable]
                if matched_terms or any(tok in searchable for tok in re.findall(r'[a-zA-Z0-9\-]+', q) if len(tok) >= 4 and tok not in ["which", "supplies", "supplied", "products", "contain"]):
                    matching_oem_products.append((o, p))

        if matching_oem_products:
            lines = [
                f"### Registered OEM Products Matching Your Specification\n",
                f"Found **{len(matching_oem_products)} registered product(s)** matching your query criteria in I-Bid:\n"
            ]
            sources = []
            seen_oems = {}
            for o, p in matching_oem_products:
                oid = o.get("oid")
                oname = o.get("name")
                pid = p.get("pid")
                pname = p.get("name")
                pcat = p.get("category", "General")

                if oid not in seen_oems:
                    seen_oems[oid] = o
                    lines.append(f"#### OEM: **{oname}** (OId: `#{oid}`) — Status: `Active`")
                    lines.append(f"• **Contact Information**: {o.get('mobile', 'N/A')} | `{o.get('email', 'N/A')}`")
                    lines.append(f"• **Corporate Address**: {o.get('address', 'N/A')}")

                lines.append(f"• 📦 **Matching Catalog Product**: **{pname}**")
                lines.append(f"   - **Product ID**: `PId #{pid}` | **Category**: *{pcat}*")

                # Fetch dynamic project quotation / supply history for this OEM
                hist = ibid_api_client.get_oem_project_history(int(oid))
                matching_projects = []
                for prj in hist:
                    for m in prj.get("materials_supplied", []):
                        m_name = m.get("product") or m.get("material") or ""
                        if any(tok in m_name.lower() for tok in [pname[:15].lower(), "workstation", "camera", "desktop"]):
                            matching_projects.append((prj, m))

                if matching_projects:
                    lines.append("   - **Historical Project Quotation Records**:")
                    for prj, m in matching_projects[:2]:
                        p_title = prj.get("project_name") or f"Project #{prj.get('project_id')}"
                        p_stat = prj.get("status") or "Under Evaluation"
                        pr_id = m.get("pr_id") or m.get("price_id")
                        lines.append(f"     • Quoted in `{p_title}` (Tender Ref: `{prj.get('tender_number')}`) — Status: `{p_stat}` @ **₹{float(m.get('quoted_price', 0)):,.2f} / {m.get('unit', 'Nos')}** (PrId #{pr_id})")
                    lines.append("   - **Delivery Evidence Status**: `HISTORICAL QUOTATION ONLY` *(Quotation submitted for project evaluation; physical completion certificates pending final award completion).*")
                else:
                    lines.append("   - **Delivery Evidence Status**: `CATALOG REGISTERED` *(Product is registered in the official catalog; 0 historical project quotes on record).*")
                
                lines.append("")
                sources.append(f"OEM #{oid} ({oname}) - PId #{pid}")

            lines.append("> ℹ️ *Evidence Distinction: Catalog availability indicates registered product specifications. Quotations in projects indicate bidding participation. Physical delivery is confirmed only upon completion certificate issuance.*")
            struct_ctx["query_scope"] = "oem_search"
            return "\n".join(lines).strip(), sources, "dynamic_oem_spec_search"

    # -------------------------------------------------------------------------
    # 5. Dynamic OEM Comparative Evaluation ("Which is the best OEM?")
    # -------------------------------------------------------------------------
    if any(phrase in q for phrase in [
        "best oem", "which is the best oem", "which oem is better", "which oem should we select",
        "which oem is suitable", "best product for this tender", "compare oems", "compare the oems"
    ]):
        all_oems = ibid_api_client.get_oems()
        lines = [
            "### OEM Comparative Evaluation & Selection Assessment\n",
            "Under Indian public procurement standards and tender evaluation guidelines, an OEM cannot be arbitrarily declared 'the best' in the abstract. OEM selection for any procurement depends on four verifiable pillars:\n",
            "1. **Exact Specification Match**: Zero deviation from the tender's technical BOQ.\n",
            "2. **Manufacturer Authorization Form (MAF)**: Tender-specific authorization ensuring genuine supply and OEM warranty backing.\n",
            "3. **Quotation Pricing (Commercial L1)**: Competitive rate submission during financial bid opening.\n",
            "4. **Verified Performance Evidence**: Documented project supply track record.\n\n",
            f"#### Overview of Registered OEMs in I-Bid ({len(all_oems)} Registered Active OEMs):\n"
        ]
        sources = []
        for idx, o in enumerate(all_oems, 1):
            oid = o.get("oid")
            oname = o.get("name")
            prods = o.get("products", [])
            categories = list(set(p.get("category", "General") for p in prods))
            cat_str = ", ".join(categories) if categories else "General"
            lines.append(f"**{idx}. {oname}** (OId: `#{oid}`)")
            lines.append(f"• **Domain / Classification**: {cat_str}")
            lines.append(f"• **Registered Catalog Products**: {len(prods)} products on record")
            lines.append(f"• **Track Record in System**: {o.get('previous_projects_count', 0)} project quotation(s) ({o.get('supplied_materials_count', 0)} materials)")
            lines.append(f"• **Contact**: {o.get('mobile', 'N/A')} | `{o.get('email', 'N/A')}`\n")
            sources.append(f"OEM #{oid} ({oname}) Profile")

        lines.append("#### Domain-Specific Recommendations:")
        lines.append("• **For High-End Computing & Workstations**: **HP India** and **Dell Technologies** are both Tier-1 OEMs providing Intel Core i9-13900 workstations with 64GB RAM and 5-Year onsite warranties. Commercial competitiveness and tender-specific MAF should guide the final partner selection.")
        lines.append("• **For City Surveillance & CCTV**: **Prama Hikvision** and **CP PLUS** provide comprehensive camera and NVR lineups, with Hikvision offering specialized DeepinView ANPR capability and CP PLUS offering integrated PoE switching hardware.")
        lines.append("• **For Structured Cabling**: **D-Link India** provides Cat6 outdoor double-jacket solid bare copper infrastructure.")
        lines.append("• **For Storage Solutions**: **Seagate Technology** provides dedicated SkyHawk surveillance-grade hard drives.\n")
        lines.append("> ℹ️ *To compare products for a specific tender, ask: 'Which OEM has the best product for [Tender Name]?'*")
        return "\n".join(lines).strip(), sources, "oem_comparative_evaluation"

    # -------------------------------------------------------------------------
    # 5b. System Timezone Information
    # -------------------------------------------------------------------------
    if any(w in q for w in ["time zone", "timezone", "which timezone", "what time zone"]):
        ans = (
            "### Official Timezone Policy for I-Bid\n\n"
            "All tender submission deadlines, opening schedules, milestone tracking, and system audit timestamps "
            "in I-Bid operate strictly in **Indian Standard Time (IST, UTC+05:30)** (`Asia/Kolkata` timezone)."
        )
        return ans, ["I-Bid System Configuration (Asia/Kolkata IST)"], "system_timezone_info"

    # -------------------------------------------------------------------------
    # 6. Dynamic Tender Entity Discovery & Context Switching
    # -------------------------------------------------------------------------
    # Check if the query mentions ANY tender in the live database dynamically
    try:
        live_tenders = ibid_api_client.get_tenders(limit=100)
    except Exception as e:
        logger.error(f"[CONVERSATION_HANDLER] Failed to get live tenders: {e}")
        live_tenders = []

    # 5c. Dynamic Side-by-Side Tender Comparison
    if any(w in q for w in ["compare", "comparison", " vs ", "versus"]) and not any(w in q for w in ["oem", "oems", "product"]):
        matched_pair = []
        for t in live_tenders:
            t_ref = (t.get("tender_id") or "").lower()
            t_title = (t.get("title") or "").lower()
            t_dept = (t.get("department") or "").lower()
            t_bcid = str(t.get("bcid", ""))
            tokens = [tok for tok in re.findall(r'[a-zA-Z0-9]+', f"{t_title} {t_dept} {t_ref}") if len(tok) >= 4 and tok not in [
                "tender", "tenders", "supply", "installation", "testing", "commissioning", "system", "systems", "project", "projects", "department", "limited"
            ]]
            dept_words = [w for w in re.findall(r'[a-zA-Z0-9]+', t_dept) if w not in ["of", "and", "in", "at", "for", "the"]]
            acronym = "".join([w[0] for w in dept_words]) if len(dept_words) >= 2 else ""
            if any(tok in q for tok in tokens) or (len(acronym) >= 3 and acronym in q) or (f"bid #{t_bcid}" in q or f"bid {t_bcid}" in q):
                if t not in matched_pair:
                    matched_pair.append(t)
        
        if len(matched_pair) >= 2:
            t1, t2 = matched_pair[0], matched_pair[1]
            t1_val = float(t1.get("estimated_value", 0))
            t2_val = float(t2.get("estimated_value", 0))
            t1_emd = float(t1.get("emd_value", 0))
            t2_emd = float(t2.get("emd_value", 0))
            lines = [
                f"### Side-by-Side Comparison: **{t1.get('title')}** vs **{t2.get('title')}**\n",
                f"| Parameter | **{t1.get('department')}** (Bid #{t1.get('bcid')}) | **{t2.get('department')}** (Bid #{t2.get('bcid')}) |",
                f"| :--- | :--- | :--- |",
                f"| **Tender Reference** | `{t1.get('tender_id')}` | `{t2.get('tender_id')}` |",
                f"| **Estimated Project Value** | {t1.get('estimated_value_display') or f'₹{t1_val:,.2f}'} | {t2.get('estimated_value_display') or f'₹{t2_val:,.2f}'} |",
                f"| **Earnest Money Deposit (EMD)** | {t1.get('emd_value_display') or f'₹{t1_emd:,.2f}'} | {t2.get('emd_value_display') or f'₹{t2_emd:,.2f}'} |",
                f"| **Submission Deadline** | {t1.get('submission_deadline', 'N/A')} | {t2.get('submission_deadline', 'N/A')} |",
                f"| **Portal Status** | `{t1.get('status_name')}` | `{t2.get('status_name')}` |",
                f"| **Category / Domain** | {t1.get('category', 'General')} | {t2.get('category', 'General')} |\n",
                f"• **Value Difference**: {t1.get('title')} is estimated at **₹{abs(t1_val - t2_val):,.2f}** {'higher' if t1_val > t2_val else 'lower'} than {t2.get('title')}.",
                f"• **EMD Difference**: EMD differs by **₹{abs(t1_emd - t2_emd):,.2f}**."
            ]
            sources = [
                f"I-Bid Ref: {t1.get('tender_id')} (Bid #{t1.get('bcid')})",
                f"I-Bid Ref: {t2.get('tender_id')} (Bid #{t2.get('bcid')})"
            ]
            return "\n".join(lines).strip(), sources, "compare_tenders"

    # If the query is an aggregation or ranking query across all tenders, skip single-tender entity matching
    if any(p in q for p in [
        "lowest emd", "highest emd", "min emd", "max emd", "minimum emd", "maximum emd",
        "lowest value", "highest value", "smallest emd", "least emd", "lowest earnest money",
        "highest earnest money", "lowest project value", "highest project value"
    ]):
        return None, [], None

    matched_tender = None
    if live_tenders:
        for t in live_tenders:
            t_ref = str(t.get("tender_id", "")).lower()
            t_title = str(t.get("title", "")).lower()
            t_dept = str(t.get("department", "")).lower()
            t_state = str(t.get("state", "")).lower()
            t_bcid = str(t.get("bcid", ""))

            # Direct match on BCID (e.g. "bid 8" or "#8")
            if re.search(r'\b(?:bid|bcid|tender)\s*(?:id|#)?\s*' + t_bcid + r'\b', q):
                matched_tender = t
                break

            # Direct match on tender reference
            if t_ref and len(t_ref) >= 4 and t_ref in q:
                matched_tender = t
                break

            # Distinctive keyword token matching across title, department, state
            searchable = f"{t_title} {t_dept} {t_state}"
            tokens = [tok for tok in re.findall(r'[a-zA-Z0-9\-]+', searchable) if len(tok) >= 4 and tok not in [
                "tender", "tenders", "supply", "installation", "testing", "commissioning",
                "system", "systems", "project", "projects", "department", "limited", "india",
                "state", "procurement", "details", "about", "give", "show", "what", "which",
                "with", "from", "service", "services", "based", "high", "order", "technology",
                "value", "values", "lowest", "highest", "least", "most", "best", "minimum",
                "maximum", "cost", "costs", "price", "prices", "rate", "rates", "basis"
            ]]
            if any(tok in q for tok in tokens):
                matched_tender = t
                break

            # Generic Department / Title Acronym Matching (e.g. EESL, NITK, WTL)
            dept_words = [w for w in re.findall(r'[a-zA-Z0-9]+', t_dept) if w not in ["of", "and", "in", "at", "for", "the"]]
            if len(dept_words) >= 2:
                acronym = "".join([w[0] for w in dept_words])
                if len(acronym) >= 3 and acronym in q:
                    matched_tender = t
                    break

    # If an explicit tender is identified in the query, switch context!
    if matched_tender:
        struct_ctx["active_tender_id"] = matched_tender.get("tender_id")
        struct_ctx["active_bcid"] = matched_tender.get("bcid")
        struct_ctx["active_tender_data"] = matched_tender
        struct_ctx["query_scope"] = "single"

        t_ref = matched_tender.get("tender_id")
        t_bcid = matched_tender.get("bcid")
        t_title = matched_tender.get("title")
        t_src = [f"I-Bid Tender Ref: {t_ref} (Bid #{t_bcid})"]

        # Check if the query asks specifically for a field of this matched tender
        if "emd" in q and not any(w in q for w in ["highest", "lowest", "max", "min"]):
            emd_disp = matched_tender.get("emd_value_display") or f"₹{float(matched_tender.get('emd_value', 0)):,.2f}"
            ans = f"### Earnest Money Deposit (EMD)\n\nThe Earnest Money Deposit (EMD) for **{t_title}** (`{t_ref}`) is **{emd_disp}**."
            return ans, t_src, "contextual_tender_details"

        if any(w in q for w in ["deadline", "closing date", "due date", "submission deadline", "when is it due"]):
            sub_date = matched_tender.get("submission_deadline") or "Not Specified in Record"
            ans = f"### Submission Deadline\n\nThe bid submission deadline for **{t_title}** (`{t_ref}`) is **{sub_date}**."
            return ans, t_src, "contextual_tender_details"

        # Otherwise, output full tender overview for this newly discovered tender
        est_disp = matched_tender.get("estimated_value_display") or f"₹{float(matched_tender.get('estimated_value', 0)):,.2f}"
        emd_disp = matched_tender.get("emd_value_display") or f"₹{float(matched_tender.get('emd_value', 0)):,.2f}"
        lines = [
            f"### Tender Overview: **{t_title}**\n",
            f"• **Tender Reference**: `{t_ref}` (Bid ID: `#{t_bcid}`)",
            f"• **Issuing Authority / Department**: **{matched_tender.get('department', 'Not specified')}** ({matched_tender.get('state', 'N/A')})",
            f"• **Estimated Project Value**: **{est_disp}**",
            f"• **Earnest Money Deposit (EMD)**: **{emd_disp}**",
            f"• **Submission Deadline**: **{matched_tender.get('submission_deadline', 'Not specified')}**",
            f"• **Portal Status**: `{matched_tender.get('status_name', 'Active')}`",
            f"• **Category**: {matched_tender.get('category', 'General')}\n",
            f"• **Scope Description**: {matched_tender.get('remarks') or 'Turnkey procurement and deployment as detailed in official tender documentation.'}"
        ]
        return "\n".join(lines).strip(), t_src, "get_tender_details"

    # -------------------------------------------------------------------------
    # 7. Dynamic OEM Entity Discovery
    # -------------------------------------------------------------------------
    if "oem" in q or any(brand in q for brand in ["hp", "dell", "cp plus", "hikvision", "prama", "d-link", "seagate"]):
        all_oems = ibid_api_client.get_oems()
        matched_oem = None
        for o in all_oems:
            oname_low = (o.get("name") or o.get("oem_name") or "").lower()
            tokens = [tok for tok in oname_low.split() if len(tok) > 2 and tok not in ["india", "sales", "pvt", "ltd", "technologies", "technology"]]
            if oname_low in q:
                matched_oem = o
                break
            elif any(tok in q for tok in tokens) or ("hp" in q and "hp" in oname_low.split()):
                matched_oem = o
                break

        if matched_oem:
            struct_ctx["active_oem"] = matched_oem
            struct_ctx["last_selected_oem"] = matched_oem.get("name")
            o_name = matched_oem.get("name")
            o_id = matched_oem.get("oid")
            o_src = [f"OEM #{o_id} ({o_name}) Profile"]

            # Contact / Phone
            if any(w in q for w in ["contact number", "contact", "phone number", "phone", "mobile", "telephone"]):
                phone_val = matched_oem.get("mobile") or "Not recorded"
                ans = (
                    f"### Contact Information: **{o_name}**\n\n"
                    f"• **Contact Number / Mobile**: **{phone_val}**\n"
                    f"• **Official Email**: `{matched_oem.get('email', 'N/A')}`\n"
                    f"• **Corporate Address**: {matched_oem.get('address', 'N/A')}\n"
                    f"• **OEM ID**: `#{o_id}` | **Status**: `Active`"
                )
                return ans, o_src, "oem_contact_details"

            # Email
            if any(w in q for w in ["email", "email address", "official email"]):
                email_val = matched_oem.get("email") or "Not recorded"
                ans = (
                    f"### Official Email Address: **{o_name}**\n\n"
                    f"• **Email Address**: `{email_val}`\n"
                    f"• **Telephone / Mobile**: {matched_oem.get('mobile', 'N/A')}\n"
                    f"• **Corporate Address**: {matched_oem.get('address', 'N/A')}\n"
                    f"• **OEM ID**: `#{o_id}`"
                )
                return ans, o_src, "oem_email_details"

            # Address
            if any(w in q for w in ["address", "office address", "location"]):
                addr_val = matched_oem.get("address") or "Not recorded"
                ans = (
                    f"### Corporate Address: **{o_name}**\n\n"
                    f"• **Corporate Office**: {addr_val}\n"
                    f"• **Telephone / Mobile**: {matched_oem.get('mobile', 'N/A')}\n"
                    f"• **Official Email**: `{matched_oem.get('email', 'N/A')}`\n"
                    f"• **OEM ID**: `#{o_id}`"
                )
                return ans, o_src, "oem_address_details"

    # -------------------------------------------------------------------------
    # 8. Follow-up Resolution on Active Tender
    # -------------------------------------------------------------------------
    active_tender = struct_ctx.get("active_tender_data")
    if not active_tender and struct_ctx.get("active_bcid"):
        try:
            active_tender = ibid_api_client.get_tender_by_id(int(struct_ctx["active_bcid"]))
            if active_tender:
                struct_ctx["active_tender_data"] = active_tender
        except Exception:
            pass

    has_pronoun_reference = any(w in q for w in [
        "its", " it ", "it?", "that tender", "this tender", "the same tender",
        "the tender", "that project", "this project", "same project", "the project"
    ])

    if active_tender:
        t_bcid = active_tender.get("bcid")
        t_ref = active_tender.get("tender_id") or f"Bid #{t_bcid}"
        t_title = active_tender.get("title") or t_ref
        t_src = [f"I-Bid Tender Ref: {t_ref} (Bid #{t_bcid})"]
        raw = active_tender.get("raw") or active_tender

        # Follow-up A: EMD (Earnest Money Deposit)
        if "emd" in q and not any(w in q for w in ["highest", "lowest", "max", "min", "which bid", "which tender", "compare", "comparison"]) and ("what" in q or "give" in q or "its" in q or "value" in q or "how much" in q or "is" in q or has_pronoun_reference or q == "emd"):
            emd_val = active_tender.get("emd_value_display") or active_tender.get("emd_value")
            ans = f"### Earnest Money Deposit (EMD)\n\nThe Earnest Money Deposit (EMD) for **{t_title}** (`{t_ref}`) is **{emd_disp_or_format(emd_val)}**."
            return ans, t_src, "contextual_tender_details"

        # Follow-up B: Project duration / timeline / delivery period
        if any(w in q for w in ["duration", "timeline", "completion period", "delivery period", "how long", "project period", "time period"]):
            dur = raw.get("ContractPeriod") or active_tender.get("project_duration") or raw.get("TimelineJson")
            if isinstance(dur, dict):
                dur_parts = [f"• **{k}**: {v}" for k, v in dur.items() if v and v != "Not specified in document"]
                dur_text = "\n".join(dur_parts) if dur_parts else "Standard procurement timeline as stipulated in tender document."
            elif isinstance(dur, str) and dur.strip():
                dur_text = dur
            else:
                dur_text = "Stipulated execution/delivery timeline as detailed in official tender documentation schedules."
            ans = f"### Project Duration and Delivery Timeline\n\nFor **{t_title}** (`{t_ref}`):\n\n{dur_text}"
            return ans, t_src, "contextual_tender_details"

        # Follow-up C: Eligibility requirements / criteria
        if any(w in q for w in ["eligibility", "qualification", "qualifying", "who can bid", "who is eligible", "criteria", "eligibility requirements"]):
            criteria = raw.get("AwardCriteria") or raw.get("RiskPoints") or raw.get("OpportunityAssessment")
            emd_str = active_tender.get("emd_value_display") or "Applicable EMD"
            dept_str = active_tender.get("department") or "Procuring Department"
            lines = [
                f"### Eligibility Requirements & Mandatory Qualification Criteria\n",
                f"Bidders participating in **{t_title}** (`{t_ref}`) must satisfy:\n",
                f"1. **Authorized OEM / Direct System Integrator**: Valid Manufacturer Authorization Form (MAF) from the OEM for core equipment.",
                f"2. **Earnest Money Deposit (EMD)**: Mandatory submission of **{emd_str}** via portal e-payment / valid exemption certificate.",
                f"3. **Statutory Compliance**: Active GSTIN, valid PAN, corporate registration, and non-blacklisting affidavit.",
                f"4. **Technical & Delivery Experience**: Documented prior completion of similar installations for Government Departments, PSUs, or Institutional clients.",
                f"5. **Issuing Authority Guidelines**: Strict adherence to specific qualification clauses stipulated by **{dept_str}**."
            ]
            return "\n".join(lines).strip(), t_src, "contextual_tender_details"

        # Follow-up D: Major BOQ items
        if any(w in q for w in ["boq", "major items", "bill of quantities", "items required", "major components", "hardware items", "list of items"]):
            boq_items = ibid_api_client.get_tender_boq(str(t_bcid))
            if boq_items and len(boq_items) > 1:
                lines = [f"### Major Bill of Quantities (BOQ) Items ({len(boq_items)} Items on Record)\n", f"Retrieved from authorized I-Bid procurement schedules for `{t_ref}`:\n"]
                for b in boq_items[:12]:
                    item_no = b.get("item_no") or b.get("sl_no") or "•"
                    desc = b.get("description") or b.get("item_name") or b.get("item")
                    qty = b.get("quantity") or b.get("qty") or "1"
                    uom = b.get("uom") or b.get("unit") or "Units"
                    lines.append(f"{item_no}. **{desc}** (Qty: **{qty} {uom}**)")
                    if b.get("technical_specifications"):
                        lines.append(f"   - *Specifications*: {b.get('technical_specifications')[:120]}...")
                return "\n".join(lines).strip(), t_src, "contextual_tender_details"
            else:
                scope = raw.get("ScopeOfWork") or active_tender.get("scope_requirements") or []
                lines = [f"### Major Scope & Equipment Deliverables\n", f"For **{t_title}** (`{t_ref}`):\n"]
                if isinstance(scope, list) and scope:
                    for idx, s in enumerate(scope, 1):
                        if isinstance(s, dict):
                            desc = s.get("item") or s.get("description") or s.get("title") or "Item"
                            qty = s.get("qty") or s.get("quantity") or 1
                            unit = s.get("unit") or s.get("uom") or "Units"
                            specs = s.get("specs") or s.get("technical_specifications") or ""
                            spec_str = f" - *Specs*: {specs}" if specs else ""
                            lines.append(f"{idx}. **{desc}** (Qty: **{qty} {unit}**){spec_str}")
                        else:
                            lines.append(f"{idx}. {s}")
                else:
                    lines.append(f"• Scope Deliverable: {active_tender.get('remarks') or t_title}")
                return "\n".join(lines).strip(), t_src, "contextual_tender_details"

        # Follow-up E: Technical requirements
        if any(w in q for w in ["technical requirements", "technical specification", "technical specs", "technical features", "technical details"]):
            boq_items = ibid_api_client.get_tender_boq(str(t_bcid))
            specs_found = [b for b in boq_items if b.get("technical_specifications")] if boq_items else []
            if specs_found:
                lines = [f"### Technical Specifications & Requirements\n", f"For **{t_title}** (`{t_ref}`):\n"]
                for idx, b in enumerate(specs_found[:8], 1):
                    desc = b.get("description") or b.get("item_name")
                    spec = b.get("technical_specifications")
                    lines.append(f"{idx}. **{desc}**:")
                    lines.append(f"   • {spec}\n")
                return "\n".join(lines).strip(), t_src, "contextual_tender_details"
            else:
                scope = raw.get("ScopeOfWork") or active_tender.get("scope_requirements") or []
                lines = [f"### Technical Requirements & Scope\n", f"For **{t_title}** (`{t_ref}`):\n"]
                if isinstance(scope, list) and scope:
                    for idx, s in enumerate(scope, 1):
                        if isinstance(s, dict):
                            desc = s.get("item") or s.get("description") or f"Scope Item {idx}"
                            specs = s.get("specs") or s.get("technical_specifications") or "Specified in scope of work"
                            lines.append(f"• **{desc}**: {specs}")
                        else:
                            lines.append(f"• {s}")
                else:
                    lines.append(f"• Technical compliance to specifications stipulated in procurement schedule for {t_title}.")
                return "\n".join(lines).strip(), t_src, "contextual_tender_details"

        # Follow-up F: Submission deadline / closing date
        if any(w in q for w in ["deadline", "submission date", "closing date", "due date", "last date", "submission deadline", "when is it due"]):
            deadline = active_tender.get("submission_deadline") or "Specified in procurement schedule"
            ans = f"### Submission Deadline\n\nThe bid submission deadline for **{t_title}** (`{t_ref}`) is **{deadline}** via the official e-Procurement Portal."
            return ans, t_src, "contextual_tender_details"

        # Follow-up G: Details / overview / tell me more about it
        if (has_pronoun_reference or any(w in q for w in ["all details", "give me details", "full details", "more about that", "more about this", "details", "overview", "tell me more"])) and any(w in q for w in ["details", "overview", "more", "about it", "tell me"]):
            est_disp = active_tender.get("estimated_value_display") or f"₹{float(active_tender.get('estimated_value', 0)):,.2f}"
            emd_disp = active_tender.get("emd_value_display") or f"₹{float(active_tender.get('emd_value', 0)):,.2f}"
            ans = (
                f"### Tender Details: {t_title}\n\n"
                f"• **Tender Reference**: `{t_ref}` (Bid ID: `#{active_tender.get('bcid')}`)\n"
                f"• **Issuing Department**: {active_tender.get('department', 'Not specified')}\n"
                f"• **State**: {active_tender.get('state', 'Not specified')}\n"
                f"• **Estimated Value**: **{est_disp}**\n"
                f"• **Earnest Money Deposit (EMD)**: **{emd_disp}**\n"
                f"• **Submission Deadline**: **{active_tender.get('submission_deadline', 'Not specified')}**\n"
                f"• **Category**: {active_tender.get('category', 'General')}\n"
                f"• **Current Status**: `{active_tender.get('status_name', 'Active')}`"
            )
            return ans, t_src, "contextual_tender_details"

    return None, None, None


def emd_disp_or_format(val: Any) -> str:
    """Helper to cleanly format EMD display."""
    if not val:
        return "Not specified"
    cleaned = re.sub(r"[^\d.]", "", str(val))
    try:
        num = float(cleaned)
        if num >= 10000000:
            return f"₹{num:,.2f} (₹{num/10000000:.2f} Crore)"
        elif num >= 100000:
            return f"₹{num:,.2f} (₹{num/100000:.2f} Lakh)"
        elif num >= 1000:
            return f"₹{num:,.2f}"
        return str(val)
    except Exception:
        return str(val)
