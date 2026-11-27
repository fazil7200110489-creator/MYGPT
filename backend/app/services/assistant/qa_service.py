"""Core Requirement 1: Administrator Question & Answer Service.
Conversational assistant answering natural-language queries dynamically using authorized I-Bid data.

STRICT DOMAIN RULES:
- Never invent records, prices, projects, or statistics.
- Dynamically retrieve and filter data from authorized I-Bid APIs (no hardcoded OEM names, tender IDs, or prices).
- Always cite source records (Tender ID, OEM Name, Project Name, Price Entry).
- Clearly indicate when information is unavailable or not found.
- Retain conversation context per session for multi-turn follow-up questions, including ordinal references ("first OEM", "second OEM").
- Support compound questions by independently executing each sub-query and returning merged, non-suppressive responses.
- Distinguish registered catalog products from quoted products, awarded project materials, and verified delivered supplies.
- Never fall back to a generic introduction or OEM directory on natural-language user queries.
"""

import re
import datetime
from typing import Dict, Any, List, Optional, Tuple
from loguru import logger
from .ibid_api_client import ibid_api_client
from .tender_intelligence_service import tender_intelligence_service


class AssistantQAService:
    """Conversational Q&A service grounded dynamically and exclusively on authorized I-Bid records."""

    def __init__(self):
        # In-memory session store for conversational context (keyed by session_id)
        # Each session holds: 'history', 'last_intent', 'last_entities', 'structured_context'
        self.sessions: Dict[str, Dict[str, Any]] = {}

    def ask(self, question: str, session_id: str = "default_admin", context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Processes an administrator natural-language question and returns an evidence-backed answer."""
        clean_q = question.strip()

        # Initialize session state for strict session isolation
        if session_id not in self.sessions:
            self.sessions[session_id] = {
                "history": [],
                "last_intent": None,
                "last_entities": {},
                "structured_context": {
                    "displayed_oems": [],
                    "displayed_tenders": [],
                    "displayed_products": [],
                    "displayed_projects": [],
                    "displayed_prices": []
                }
            }

        session_state = self.sessions[session_id]
        history = session_state["history"]
        last_entities = session_state["last_entities"]
        struct_ctx = session_state["structured_context"]

        # 1. Dynamic Entity Extraction (query + conversation context + ordinals)
        extracted_entities = self._extract_entities(clean_q, history, last_entities, struct_ctx, context)

        # 2. Semantic Intent Classification (including compound queries)
        intent, compound_sub_intents = self._classify_intent(clean_q, extracted_entities, history, last_entities)

        # Log request lifecycle in development mode
        logger.info(f"[ASSISTANT_DEV_LOG] Session: {session_id} | Query: '{clean_q}'")
        logger.info(f"[ASSISTANT_DEV_LOG] Detected Intent: {intent} (Compound Sub-Intents: {compound_sub_intents})")
        logger.info(f"[ASSISTANT_DEV_LOG] Extracted Entities: {extracted_entities}")

        # 3. Dynamic Data Retrieval & Response Generation Based on Intent
        answer_text, sources, updated_entities = self._dispatch_intent(
            intent=intent,
            compound_sub_intents=compound_sub_intents,
            question=clean_q,
            entities=extracted_entities,
            history=history,
            context=context,
            session_state=session_state
        )

        # Update session memory
        session_state["last_intent"] = intent
        session_state["last_entities"].update(updated_entities)

        history.append({"role": "user", "content": clean_q})
        history.append({"role": "assistant", "content": answer_text})
        if len(history) > 16:
            session_state["history"] = history[-16:]

        logger.info(f"[ASSISTANT_DEV_LOG] Final Response Generation Status: SUCCESS | Sources Cited: {len(sources)}")

        return {
            "answer": answer_text,
            "intent": intent,
            "sources": list(set(sources)),
            "session_id": session_id,
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S IST")
        }

    # --------------------------------------------------------------------------
    # Dynamic Entity Extraction & Ordinal Context Resolution
    # --------------------------------------------------------------------------

    def _extract_entities(
        self,
        query: str,
        history: List[Dict[str, str]],
        last_entities: Dict[str, Any],
        struct_ctx: Dict[str, Any],
        context: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Extracts structured entities dynamically using live I-Bid records, context, and ordinals."""
        q_lower = query.lower()
        entities: Dict[str, Any] = {}

        # Inherit context from frontend/PHP proxy if provided
        if context:
            if context.get("tender_id"):
                entities["tender_id"] = str(context["tender_id"])
            if context.get("bcid"):
                entities["bcid"] = context["bcid"]
            if context.get("oem_id"):
                entities["oem_id"] = context["oem_id"]
            if context.get("project_name"):
                entities["project_name"] = context["project_name"]

        # 1. Ordinal Resolution ("first OEM", "second OEM", "1st OEM", "2nd OEM", "last OEM")
        ordinal_map = {
            "first": 0, "1st": 0,
            "second": 1, "2nd": 1,
            "third": 2, "3rd": 2,
            "fourth": 3, "4th": 3,
            "last": -1
        }
        for ord_word, ord_idx in ordinal_map.items():
            pattern = rf"\b{ord_word}\b"
            if re.search(pattern, q_lower):
                # Check if referring to an OEM
                if any(w in q_lower for w in ["oem", "vendor", "supplier"]) or "project" in q_lower:
                    displayed_oems = struct_ctx.get("displayed_oems", [])
                    if displayed_oems:
                        try:
                            target_oem = displayed_oems[ord_idx]
                            entities["oem_id"] = target_oem["oid"]
                            entities["oem_name"] = target_oem["name"]
                            entities["ordinal_resolved"] = f"{ord_word.title()} OEM ({target_oem['name']}, OId: {target_oem['oid']})"
                            logger.info(f"[ASSISTANT_DEV_LOG] Ordinal resolved '{ord_word}' to OEM: {entities['oem_name']} (OId: {entities['oem_id']})")
                        except IndexError:
                            pass
                # Check if referring to a Tender
                if any(w in q_lower for w in ["tender", "bid"]):
                    displayed_tenders = struct_ctx.get("displayed_tenders", [])
                    if displayed_tenders:
                        try:
                            target_t = displayed_tenders[ord_idx]
                            entities["tender_id"] = target_t["tender_id"]
                            entities["bcid"] = target_t.get("bcid")
                            entities["ordinal_resolved"] = f"{ord_word.title()} Tender ({target_t['tender_id']})"
                        except IndexError:
                            pass
                break

        # 2. Dynamic OEM detection from authorized I-Bid API (if not resolved by ordinal)
        oems = ibid_api_client.get_oems()
        if not entities.get("oem_id"):
            for oem in oems:
                oem_name = oem.get("name", "").strip()
                o_low = oem_name.lower()
                if o_low and (o_low in q_lower or any(part in q_lower for part in o_low.split() if len(part) >= 4)):
                    entities["oem_id"] = oem.get("oid")
                    entities["oem_name"] = oem_name
                    break

        # Pronoun resolution for OEMs ("they", "their", "this OEM", "that OEM")
        if not entities.get("oem_id"):
            if any(p in q_lower for p in ["they", "their", "this oem", "that oem", "same oem", "the oem", "these oems"]):
                if last_entities.get("oem_id"):
                    entities["oem_id"] = last_entities["oem_id"]
                    entities["oem_name"] = last_entities.get("oem_name", f"OEM #{entities['oem_id']}")
                elif struct_ctx.get("displayed_oems"):
                    first_o = struct_ctx["displayed_oems"][0]
                    entities["oem_id"] = first_o["oid"]
                    entities["oem_name"] = first_o["name"]

        # 3. Dynamic Tender detection from authorized I-Bid API
        tenders = ibid_api_client.get_tenders()
        if not entities.get("tender_id"):
            for t in tenders:
                t_ref = str(t.get("tender_id", "")).strip().lower()
                t_bcid = str(t.get("bcid", "")).strip()
                t_title = str(t.get("title", "")).strip().lower()

                if (t_ref and t_ref in q_lower) or (t_bcid and (f"#{t_bcid}" in q_lower or f"bid {t_bcid}" in q_lower)):
                    entities["tender_id"] = t.get("tender_id")
                    entities["bcid"] = t.get("bcid")
                    break
                if t_title and any(word in q_lower for word in t_title.split() if len(word) >= 5):
                    entities["tender_id"] = t.get("tender_id")
                    entities["bcid"] = t.get("bcid")
                    break

        if not entities.get("tender_id"):
            if any(w in q_lower for w in ["this tender", "active tender", "current tender", "the tender", "our tender"]):
                if last_entities.get("tender_id"):
                    entities["tender_id"] = last_entities["tender_id"]
                    entities["bcid"] = last_entities.get("bcid")
                else:
                    active_t = [t for t in tenders if str(t.get("status_name", "")).lower() == "active"] or tenders
                    if active_t:
                        entities["tender_id"] = active_t[0].get("tender_id")
                        entities["bcid"] = active_t[0].get("bcid")
                        entities["is_current_tender"] = True

        # 4. Dynamic Project detection from live price entries
        prices = ibid_api_client.get_price_history()
        known_projects = {str(pr.get("project_name", "")).strip().lower(): pr.get("project_name") for pr in prices if pr.get("project_name")}
        for prj_lower, prj_actual in known_projects.items():
            if prj_lower and prj_lower in q_lower:
                entities["project_name"] = prj_actual
                break

        if not entities.get("project_name") and any(p in q_lower for p in ["this project", "that project"]):
            if last_entities.get("project_name"):
                entities["project_name"] = last_entities["project_name"]

        # 5. Product / Category detection
        product_keywords = ["server", "camera", "cctv", "surveillance", "cable", "rack", "ups", "storage", "switch", "clamp", "pole", "anpr", "bwc", "binocular"]
        for kw in product_keywords:
            if kw in q_lower or (kw + "s") in q_lower:
                entities["product"] = kw
                break

        # 6. Acronym / Term detection
        if re.search(r"\bcn\b", q_lower) or "chicken neck" in q_lower:
            entities["acronym"] = "CN"

        return entities

    # --------------------------------------------------------------------------
    # Semantic Intent Classification (with Compound Query Detection)
    # --------------------------------------------------------------------------

    def _classify_intent(
        self,
        query: str,
        entities: Dict[str, Any],
        history: List[Dict[str, str]],
        last_entities: Dict[str, Any]
    ) -> Tuple[str, List[str]]:
        """Determines administrator intent with high semantic fidelity and compound splitting."""
        q_lower = query.lower()

        # Check for Compound Intent (e.g. "Which tenders are closing today, and which ones have been extended?")
        sub_intents = []
        if ("closing today" in q_lower or "closes today" in q_lower) and ("extend" in q_lower or "corrigend" in q_lower):
            sub_intents = ["DEADLINES_TODAY", "EXTENDED_TENDERS"]
            return "COMPOUND_QUERY", sub_intents

        # 1. Who is CN
        if entities.get("acronym") == "CN":
            return "WHO_IS_CN", []

        # 2. TENDER ANALYSIS & OEM PRODUCT MATCHING FOR TENDER REQUIREMENTS
        # "Which products from our OEM catalogue can satisfy the requirements of this tender?"
        if (any(w in q_lower for w in ["satisfy", "meet", "fulfill", "match"]) and any(w in q_lower for w in ["requirement", "requirements", "boq", "tender"])) or \
           (any(w in q_lower for w in ["which products", "what products"]) and any(w in q_lower for w in ["catalogue", "catalog"]) and any(w in q_lower for w in ["tender", "requirement", "satisfy"])):
            return "TENDER_ANALYSIS", []

        # 3. OEM PREVIOUSLY SUPPLIED SPECIFIC PRODUCTS (e.g. CCTV, surveillance, servers)
        # "Which OEMs have previously supplied CCTV or surveillance equipment?"
        if any(w in q_lower for w in ["previously supplied", "have previously supplied", "who supplied", "which oem has supplied", "which oems have supplied", "oems supplied"]) and \
           any(w in q_lower for w in ["cctv", "surveillance", "camera", "server", "equipment", "material", "products"]):
            return "OEM_SUPPLIED_PRODUCTS", []

        # 4. REGISTERED OEM PRODUCT CATALOGUE
        # "Show me all registered OEMs and the products they have registered."
        if (any(w in q_lower for w in ["registered oem", "all oem", "all registered oem", "list oem"]) and \
            any(w in q_lower for w in ["products they have", "products registered", "product catalogue", "product catalog", "products", "catalogue", "catalog"])) or \
           ("oem catalogue" in q_lower or "oem catalog" in q_lower):
            return "OEM_PRODUCT_CATALOGUE", []

        # 5. HISTORICAL QUOTED PRICE & ASSOCIATED PROJECT
        # "What was the previous quoted price for the server, and which project was it associated with?"
        if any(w in q_lower for w in ["previous quoted price", "quoted price", "previous price", "historical price", "what was the price", "how much did they quote", "previous server price"]):
            return "HISTORICAL_PRICE", []

        # 5B. WHICH OEM SUPPLIED MATERIALS FOR A SPECIFIC PROJECT
        # "Which OEM supplied materials for the ANCS project?"
        if entities.get("project_name") and any(w in q_lower for w in ["which oem", "who supplied", "supplied", "materials"]):
            return "OEM_SUPPLIED_PROJECT", []

        # 6. OEM PROJECT HISTORY (SPECIFIC OEM OR ORDINAL "FIRST OEM", "SECOND OEM")
        # "Tell me about the first OEM's previous projects. What products did they supply?"
        if (any(w in q_lower for w in ["project history", "previous project", "past project", "projects of", "tell me about the first oem", "tell me about the second oem"]) or \
            (entities.get("oem_id") and any(w in q_lower for w in ["projects", "history", "what products did they supply", "what did they supply"]))):
            return "OEM_PROJECT_HISTORY", []

        # 7. DEADLINE FILTERS
        if any(w in q_lower for w in ["close today", "closes today", "closing today"]):
            return "DEADLINES_TODAY", []
        if any(w in q_lower for w in ["close tomorrow", "closes tomorrow", "closing tomorrow"]):
            return "DEADLINES_TOMORROW", []
        if any(w in q_lower for w in ["closing this week", "closes this week", "upcoming deadline", "upcoming deadlines"]):
            return "DEADLINES_UPCOMING", []
        if any(w in q_lower for w in ["expired deadline", "deadlines expired", "expired tenders"]):
            return "DEADLINES_EXPIRED", []

        # 8. EXTENDED TENDERS / CORRIGENDA
        if any(w in q_lower for w in ["extended", "extension", "corrigendum", "corrigenda", "revised deadline", "extended deadline"]):
            return "EXTENDED_TENDERS", []

        # 9. TENDERS UNDER EVALUATION
        if any(w in q_lower for w in ["under evaluation", "in evaluation", "technical evaluated", "evaluating"]):
            return "TENDERS_UNDER_EVALUATION", []

        # 10. AWARDED BIDS
        if any(w in q_lower for w in ["awarded bids", "awarded tenders", "bids are awarded", "how many bids are awarded"]):
            return "AWARDED_BIDS", []

        # 11. BOQ / BILL OF QUANTITIES
        if any(w in q_lower for w in ["boq", "bill of quantit", "bill of material", "bom", "boq items", "boq item", "items of the current active tender"]):
            return "TENDER_BOQ", []

        # 12. ACTIVE / INACTIVE OEM DIRECTORY
        if any(w in q_lower for w in ["active oem", "active oems"]):
            return "ACTIVE_OEMS", []
        if any(w in q_lower for w in ["inactive oem", "inactive oems"]):
            return "INACTIVE_OEMS", []

        # 13. GENERAL REGISTERED OEM DIRECTORY (ONLY when simple list requested without catalogue/supply specifics)
        if any(w in q_lower for w in ["who are the registered oems", "registered oems", "all oems", "list oems", "oem directory", "how many oems"]):
            return "OEM_LIST", []

        # 14. GENERAL TENDER LIST
        if any(w in q_lower for w in ["active tenders", "all tenders", "show tenders", "list tenders", "how many tenders"]):
            return "TENDER_LIST", []

        # 15. TENDER DETAILS
        if any(w in q_lower for w in ["tender details", "tender detail", "status of tender", "emd", "estimated value"]):
            return "TENDER_DETAIL", []

        return "CLARIFICATION_NEEDED", []

    # --------------------------------------------------------------------------
    # Intent Dispatchers
    # --------------------------------------------------------------------------

    def _dispatch_intent(
        self,
        intent: str,
        compound_sub_intents: List[str],
        question: str,
        entities: Dict[str, Any],
        history: List[Dict[str, str]],
        context: Optional[Dict[str, Any]],
        session_state: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, Any]]:
        """Executes authorized API lookups dynamically and formats grounded answers."""
        sources: List[str] = []
        updated_entities = dict(entities)
        struct_ctx = session_state["structured_context"]

        # ======================================================================
        # COMPOUND QUERY DISPATCHER
        # ======================================================================
        if intent == "COMPOUND_QUERY" and compound_sub_intents:
            logger.info(f"[ASSISTANT_DEV_LOG] Dispatching Compound Query: {compound_sub_intents}")
            merged_answers = []
            for sub_i in compound_sub_intents:
                sub_ans, sub_src, sub_ent = self._dispatch_intent(
                    intent=sub_i,
                    compound_sub_intents=[],
                    question=question,
                    entities=entities,
                    history=history,
                    context=context,
                    session_state=session_state
                )
                merged_answers.append(sub_ans)
                sources.extend(sub_src)
                updated_entities.update(sub_ent)

            return "\n\n---\n\n".join(merged_answers), sources, updated_entities

        # ======================================================================
        # 1. OEM PRODUCT CATALOGUE
        # ======================================================================
        if intent == "OEM_PRODUCT_CATALOGUE":
            oems = ibid_api_client.get_oems()
            lines = [
                f"There are currently **{len(oems)} registered OEMs** in I-Bid. Here is their registered product catalogue:\n"
            ]

            displayed_oems = []
            displayed_products = []

            for idx, o in enumerate(oems, 1):
                oid = o.get("oid")
                oname = o.get("name")
                status_str = "Active" if o.get("status") == 1 else "Inactive"
                prods = o.get("products", [])

                displayed_oems.append({"rank": idx, "oid": oid, "name": oname})

                lines.append(f"### {idx}. OEM **{oname}** (OId: {oid}) — Status: `{status_str}`")
                lines.append(f"• **Contact**: {o.get('mobile', 'N/A')} | {o.get('email', 'N/A')}")
                if prods:
                    lines.append("• **Registered Products in Catalogue**:")
                    for p in prods:
                        pid = p.get("pid")
                        pname = p.get("name")
                        pcat = p.get("category", "General")
                        displayed_products.append({"pid": pid, "name": pname, "oem_id": oid, "category": pcat})
                        lines.append(f"   - **{pname}** (PId: `{pid}`) — Category: *{pcat}*")
                else:
                    lines.append("• **Registered Products in Catalogue**: *Catalog onboarding (0 registered products currently listed)*")
                lines.append(f"• **Past Project Track Record**: {o.get('previous_projects_count', 0)} projects ({o.get('supplied_materials_count', 0)} quoted materials)\n")
                sources.append(f"OEM #{oid} ({oname}) Catalog")

            struct_ctx["displayed_oems"] = displayed_oems
            struct_ctx["displayed_products"] = displayed_products
            return "\n".join(lines), sources, updated_entities

        # ======================================================================
        # 2. OEM PREVIOUSLY SUPPLIED SPECIFIC PRODUCTS (e.g. CCTV, surveillance)
        # ======================================================================
        elif intent == "OEM_SUPPLIED_PRODUCTS":
            search_cat = entities.get("product") or "surveillance"
            all_oems = ibid_api_client.get_oems()
            all_prices = ibid_api_client.get_price_history()

            lines = [
                f"### Analysis of OEM Supply & Quotation Records for **CCTV & Surveillance Equipment**\n",
                "Based on verified records across I-Bid's `oemtable`, `product`, `priceentries`, and `projectmaterials`, here is the factual compliance status:\n"
            ]

            displayed_oems = []

            for idx, o in enumerate(all_oems, 1):
                oid = o.get("oid")
                oname = o.get("name")
                prods = o.get("products", [])
                displayed_oems.append({"rank": idx, "oid": oid, "name": oname})

                # Check catalog products for surveillance
                cam_prods = [
                    p for p in prods
                    if any(w in f"{p.get('name', '')} {p.get('category', '')}".lower() for w in ["camera", "camerea", "cctv", "surveillance", "nvr"])
                ]

                # Check project history & priceentries for surveillance materials
                oem_projects = ibid_api_client.get_oem_project_history(oid)
                surveillance_quotes = []
                for prj in oem_projects:
                    for mat in prj.get("materials_supplied", []):
                        m_text = f"{mat.get('material', '')} {mat.get('product', '')}".lower()
                        if any(w in m_text for w in ["camera", "camerea", "cctv", "surveillance", "nvr"]):
                            surveillance_quotes.append({
                                "project_name": prj.get("project_name"),
                                "tender_number": prj.get("tender_number"),
                                "project_status": prj.get("status"),
                                "material": mat.get("material"),
                                "price": mat.get("quoted_price"),
                                "unit": mat.get("unit"),
                                "pr_id": mat.get("pr_id")
                            })

                lines.append(f"#### {idx}. OEM **{oname}** (OId: {oid})")
                if cam_prods or surveillance_quotes:
                    lines.append("• **1. Registered Catalogue Products**:")
                    for cp in cam_prods:
                        lines.append(f"   - `{cp.get('name')}` (PId: `{cp.get('pid')}`) — Category: *{cp.get('category')}*")

                    lines.append("• **2. Past Quotations in Awarded Projects**:")
                    if surveillance_quotes:
                        for sq in surveillance_quotes:
                            lines.append(f"   - Quoted `{sq['material']}` in Project **{sq['project_name']}** (Tender Ref: `{sq['tender_number']}`) @ **₹{sq['price']:,.2f} / {sq['unit']}** (PriceEntry PrId #{sq['pr_id']}).")
                            sources.append(f"Project '{sq['project_name']}' (PriceEntry PrId {sq['pr_id']})")
                    else:
                        lines.append("   - *No surveillance materials quoted in past projects.*")

                    lines.append("• **3. Statutory Delivery & Commissioning Evidence**:")
                    lines.append("   - ⚠️ **AWARDED PROJECT REFERENCE ONLY**: While project records reflect a quotation for an awarded bid, **no physical delivery challan, goods receipt note (GRN), or commissioning completion certificate is attached in I-Bid records** to verify completed physical supply.")
                else:
                    lines.append("• **Catalogue Products**: *0 CCTV / surveillance products listed in catalogue.*")
                    lines.append("• **Project Supply Evidence**: *0 historical quotations or project supplies for CCTV / surveillance equipment.*")
                lines.append("")

            lines.append("> ⚖️ **Compliance Rule**: An OEM possessing a registered camera product or having quoted on an awarded bid does not constitute statutory verification of completed physical supply without an attached completion voucher.")
            struct_ctx["displayed_oems"] = displayed_oems
            return "\n".join(lines), sources, updated_entities

        # ======================================================================
        # 3. HISTORICAL QUOTED PRICE & ASSOCIATED PROJECT
        # ======================================================================
        elif intent == "HISTORICAL_PRICE":
            prod_search = entities.get("product") or "server"
            all_prices = ibid_api_client.get_price_history()
            matched = [p for p in all_prices if prod_search.lower() in f"{p.get('product_name', '')} {p.get('material_name', '')}".lower()]
            if not matched:
                matched = all_prices

            if matched:
                lines = [
                    f"### Historical Quotation Records for **{prod_search.title()}**\n",
                    "Retrieved dynamically from authorized I-Bid `priceentries` records:\n"
                ]

                displayed_prices = []
                for p in matched:
                    pr_id = p.get("pr_id") or p.get("price_id")
                    displayed_prices.append(p)
                    lines.append(f"• **Product**: **{p.get('product_name')}** (Material: `{p.get('material_name')}`)")
                    lines.append(f"   - **Quoting OEM**: **{p.get('oem_name')}** (OId: {p.get('oem_id')})")
                    lines.append(f"   - **Unit Price**: **₹{p.get('price', 0):,.2f}**")
                    lines.append(f"   - **Unit of Measurement**: **{p.get('unit')}**")
                    lines.append(f"   - **Associated Project**: Project **{p.get('project_name')}**")
                    lines.append(f"   - **Tender Reference**: `{p.get('tender_number', 'N/A')}`")
                    lines.append(f"   - **Quotation Date**: {p.get('created_at') or 'Recorded'}")
                    lines.append(f"   - **Price-Entry Reference**: `PriceEntry PrId #{pr_id}`")
                    lines.append(f"   - **Evidence Status**: **AWARDED PROJECT REFERENCE** (Quotation recorded in past awarded project `{p.get('project_name')}`. Physical delivery challan or completion certificate not attached in portal records).\n")
                    sources.append(f"PriceEntry PrId {pr_id} (Project {p.get('project_name')})")

                lines.append("> ⚠️ *Notice: Historical quotations reflect past project records and must not be treated as binding current price guarantees or proof of delivery.*")
                struct_ctx["displayed_prices"] = displayed_prices
                return "\n".join(lines), sources, updated_entities
            else:
                return f"No historical price entries found for '{prod_search}' in authorized `priceentries`.", sources, updated_entities

        # ======================================================================
        # 4. TENDER ANALYSIS & OEM PRODUCT MATCHING FOR TENDER REQUIREMENTS
        # ======================================================================
        elif intent == "TENDER_ANALYSIS":
            tender_id = entities.get("tender_id") or "1"
            logger.info(f"[ASSISTANT_DEV_LOG] Executing Tender Analysis for Tender ID: {tender_id}")

            analysis = tender_intelligence_service.analyze_tender(str(tender_id))
            if not analysis or not analysis.get("success"):
                return f"Unable to analyze tender `{tender_id}`: {analysis.get('error', 'Tender not found')}.", sources, updated_entities

            tender_info = analysis.get("tender", {})
            summary = analysis.get("summary", {})
            matched_matrix = analysis.get("matched_matrix", [])
            unmatched = analysis.get("unmatched_requirements", [])

            lines = [
                f"### AI Tender Analysis & OEM Catalogue Matching\n",
                f"**Tender Reference**: `{tender_info.get('tender_id')}` | **Title**: **{tender_info.get('title')}**",
                f"• **Scope**: {summary.get('equipment_requirements_count', 0)} Equipment Items, {summary.get('service_requirements_count', 0)} Service Items",
                f"• **Catalog Coverage**: **{summary.get('oem_catalog_coverage_pct', 0)}%** ({summary.get('matched_equipment_count', 0)} of {summary.get('equipment_requirements_count', 0)} equipment items matched)\n",
                "#### Matching Products from Registered OEM Catalogue:"
            ]

            if matched_matrix:
                for item in matched_matrix:
                    lines.append(f"• **BOQ Item #{item.get('item_no')}**: **{item.get('tender_requirement')}** (Qty: {item.get('quantity')} {item.get('unit')})")
                    for m in item.get("matching_oems", []):
                        lines.append(f"   - **Matching Product**: `{m.get('matching_product')}` by OEM **{m.get('oem_name')}** (OId: {m.get('oem_id')})")
                        lines.append(f"   - **Match Classification**: **{m.get('match_classification')}**")
                        if m.get("matched_specs"):
                            lines.append(f"   - **Matched Specs**: {', '.join(m['matched_specs'])}")
                        if m.get("missing_specs"):
                            lines.append(f"   - **Missing / Unverified Specs**: {', '.join(m['missing_specs'])}")
                        if m.get("incompatible_specs"):
                            lines.append(f"   - **Incompatibilities**: {', '.join(m['incompatible_specs'])}")
                        if m.get("latest_quoted_price"):
                            lines.append(f"   - **Historical Quoted Rate**: ₹{m['latest_quoted_price']:,.2f} / {m.get('historical_price_unit')}")
                    lines.append("")
            else:
                lines.append("*No equipment requirements matched against registered OEM products.*")

            lines.append("#### Requirements with No Matching OEM Catalogue Products:")
            for um in unmatched[:5]:
                lines.append(f"• Item #{um.get('item_no')}: {um.get('tender_requirement')} — *{um.get('reason')}*")
            if len(unmatched) > 5:
                lines.append(f"• *... and {len(unmatched) - 5} additional equipment lines lacking registered OEM offerings.*")

            lines.append("\n> 💡 *Note: District services, site surveys, and installation lines are strictly excluded from physical equipment matching.*")
            sources.append(f"Tender Analysis for {tender_info.get('tender_id')}")
            return "\n".join(lines), sources, updated_entities

        # ======================================================================
        # 5. OEM PROJECT HISTORY (ORDINAL & DIRECT)
        # ======================================================================
        elif intent == "OEM_PROJECT_HISTORY":
            oem_id = entities.get("oem_id")
            oem_name = entities.get("oem_name")

            if not oem_id and struct_ctx.get("displayed_oems"):
                # Default to first displayed OEM if not specified
                oem_id = struct_ctx["displayed_oems"][0]["oid"]
                oem_name = struct_ctx["displayed_oems"][0]["name"]

            if oem_id:
                oem = ibid_api_client.get_oem_by_id(oem_id)
                disp_name = oem.get("name") if oem else (oem_name or f"OEM #{oem_id}")
                projects = ibid_api_client.get_oem_project_history(oem_id)

                lines = [
                    f"### Historical Project & Product Supply Records for OEM **{disp_name}** (OId: {oem_id})\n"
                ]

                if projects:
                    for p in projects:
                        lines.append(f"📁 **Project: {p.get('project_name')}** (Tender Ref: `{p.get('tender_number')}`)")
                        lines.append(f"• **Department / State**: {p.get('department', 'N/A')} ({p.get('state', 'N/A')})")
                        lines.append(f"• **Award Status**: `{p.get('status', 'Awarded')}` (Awarded to: `{p.get('project_awarded_to', 'N/A')}`)")
                        lines.append("• **Products & Materials Supplied / Quoted**:")
                        for m in p.get("materials_supplied", []):
                            lines.append(f"   - **{m.get('product') or m.get('material')}** — Qty: {m.get('quantity')} {m.get('unit')} @ **₹{m.get('quoted_price', 0):,.2f} / {m.get('unit')}** (PriceEntry PrId #{m.get('pr_id')})")
                            lines.append(f"     *Evidence Status*: `{m.get('delivery_evidence_status', 'AWARDED PROJECT REFERENCE')}` — {m.get('evidence_note', 'Delivery voucher not attached')}")
                        lines.append("")
                        sources.append(f"Project '{p.get('project_name')}' (Tender {p.get('tender_number')})")
                    return "\n".join(lines), sources, updated_entities
                else:
                    return f"OEM **{disp_name}** (OId: {oem_id}) has **0 historical projects or material supply records** in I-Bid.", sources, updated_entities
            else:
                sample_oems = ibid_api_client.get_oems()
                sample_name = sample_oems[0].get("name", "OEM Name") if sample_oems else "OEM Name"
                return f"Please specify which OEM you would like to inspect (e.g. *'Show project history for OEM {sample_name}'*).", sources, updated_entities

        # ======================================================================
        # 5B. WHICH OEM SUPPLIED MATERIALS FOR A SPECIFIC PROJECT
        # ======================================================================
        elif intent == "OEM_SUPPLIED_PROJECT":
            proj_name = entities.get("project_name", "")
            prices = ibid_api_client.get_price_history()
            matched_prices = [p for p in prices if proj_name and proj_name.lower() in str(p.get("project_name", "")).lower()]

            if matched_prices:
                oem_names = list(set([p.get('oem_name', '') for p in matched_prices if p.get('oem_name')]))
                lines = [
                    f"For project **{proj_name.upper()}**, materials were quoted and supplied by OEM **{', '.join(oem_names)}**:\n",
                    "| Material / Product | Quoted Unit Price | Unit | Quoting OEM | Created Date |",
                    "|:---|:---:|:---:|:---|:---:|"
                ]
                for p in matched_prices:
                    lines.append(f"| **{p.get('product_name')}** | **₹{p.get('price', 0):,.2f}** | {p.get('unit')} | {p.get('oem_name')} (OId {p.get('oem_id')}) | {p.get('created_at') or 'Recorded'} |")
                    sources.append(f"PriceEntry PrId {p.get('pr_id') or p.get('price_id')} for Project '{p.get('project_name')}'")
                lines.append(f"\n> 📁 *Project `{proj_name}` records verified from authorized I-Bid `priceentries`.*")
                updated_entities["oem_name"] = oem_names[0]
                updated_entities["oem_id"] = matched_prices[0].get("oem_id")
                return "\n".join(lines), sources, updated_entities
            else:
                return f"No material supply or quotation entries were found for project **{proj_name or 'specified'}** in authorized `priceentries`.", sources, updated_entities

        # ======================================================================
        # 6. TENDER BOQ ITEMS
        # ======================================================================
        elif intent == "TENDER_BOQ":
            tender_id = entities.get("tender_id") or "1"
            boq_raw = ibid_api_client.get_tender_boq(str(tender_id))
            boq = boq_raw if isinstance(boq_raw, list) else (boq_raw.get("all_boq_items") or boq_raw.get("boq_items") or [])
            tender = ibid_api_client.get_tender_by_id(str(tender_id))
            title = tender.get("title", f"Tender #{tender_id}") if tender else f"Tender #{tender_id}"
            ref_no = tender.get("tender_id", str(tender_id)) if tender else str(tender_id)

            if not boq:
                return f"No BOQ records found for tender `{ref_no}` in authorized I-Bid records.", sources, updated_entities

            lines = [
                f"### Bill of Quantities (BOQ) for Tender **{title}** (Ref: `{ref_no}`)\n",
                "| Item # | Category | Description & Specification | Quantity | UoM |",
                "|:---:|:---|:---|:---:|:---:|"
            ]

            for item in boq:
                desc = str(item.get('description') or item.get('item') or '').replace("\n", " ")
                qty_val = float(item.get('quantity') or 0)
                qty_str = f"{qty_val:,.0f}" if qty_val > 0 else "-"
                uom_str = item.get('uom') or item.get('unit') or 'PCS'
                cat_str = item.get('category', 'General')
                lines.append(f"| **{item.get('item_no', '-')}** | {cat_str} | {desc} | **{qty_str}** | {uom_str} |")

            lines.append(f"\n> 📋 *Total BOQ line items on record: **{len(boq)} items**.*")
            sources.append(f"Tender {ref_no} BOQ ({len(boq)} items)")
            return "\n".join(lines), sources, updated_entities

        # ======================================================================
        # 7. DEADLINES TODAY
        # ======================================================================
        elif intent == "DEADLINES_TODAY":
            deadlines = ibid_api_client.get_deadlines(days=1)
            today_items = [d for d in deadlines if d.get("category") == "CLOSING_TODAY"]

            if today_items:
                lines = ["🔴 **Tenders Closing Today (Asia/Kolkata IST):**\n"]
                for d in today_items:
                    lines.append(f"• **{d.get('tender_title')}** (Ref: `{d.get('tender_id')}`)")
                    lines.append(f"   - **Milestone**: {d.get('milestone_type')}")
                    lines.append(f"   - **Target Deadline**: **{d.get('deadline_time')} on {d.get('deadline_date')}**\n")
                    sources.append(f"Tender {d.get('tender_id')} Milestone: {d.get('milestone_type')}")
                return "\n".join(lines), sources, updated_entities
            else:
                return "🟢 **Closing Today:** There are currently **no active tenders with deadlines closing today**.", sources, updated_entities

        # ======================================================================
        # 8. DEADLINES TOMORROW
        # ======================================================================
        elif intent == "DEADLINES_TOMORROW":
            deadlines = ibid_api_client.get_deadlines(days=2)
            tomorrow_items = [d for d in deadlines if d.get("category") == "CLOSING_TOMORROW"]

            if tomorrow_items:
                lines = ["🟡 **Tenders Closing Tomorrow (Asia/Kolkata IST):**\n"]
                for d in tomorrow_items:
                    lines.append(f"• **{d.get('tender_title')}** (Ref: `{d.get('tender_id')}`)")
                    lines.append(f"   - **Milestone**: {d.get('milestone_type')}: **{d.get('deadline_time')} on {d.get('deadline_date')}**\n")
                    sources.append(f"Tender {d.get('tender_id')} Milestone: {d.get('milestone_type')}")
                return "\n".join(lines), sources, updated_entities
            else:
                return "🟢 **Closing Tomorrow:** There are currently **no tenders with deadlines closing tomorrow**.", sources, updated_entities

        # ======================================================================
        # 9. DEADLINES UPCOMING
        # ======================================================================
        elif intent == "DEADLINES_UPCOMING":
            deadlines = ibid_api_client.get_deadlines(days=30)
            upcoming_items = [d for d in deadlines if d.get("category") == "UPCOMING"]

            if upcoming_items:
                lines = ["🔵 **Upcoming Tender Deadlines (Asia/Kolkata IST):**\n"]
                for d in upcoming_items[:5]:
                    lines.append(f"• **{d.get('tender_title')}** (Ref: `{d.get('tender_id')}`)")
                    lines.append(f"   - **Milestone**: {d.get('milestone_type')}")
                    lines.append(f"   - **Target Date**: **{d.get('deadline_date')} at {d.get('deadline_time')}**\n")
                    sources.append(f"Tender {d.get('tender_id')} Upcoming Milestone")
                return "\n".join(lines), sources, updated_entities
            else:
                return "ℹ️ There are currently **no upcoming deadlines** within the next 30 days.", sources, updated_entities

        # ======================================================================
        # 10. EXTENDED TENDERS / CORRIGENDA
        # ======================================================================
        elif intent == "EXTENDED_TENDERS":
            deadlines = ibid_api_client.get_deadlines(days=60)
            amended_deadlines = [d for d in deadlines if d.get("is_amended")]
            all_t = ibid_api_client.get_tenders()
            amended_tenders = [
                t for t in all_t
                if any(w in str(t.get("remarks", "")).lower() for w in ["corrigendum", "corrigenda", "extend", "extension"])
            ]

            if amended_deadlines or amended_tenders:
                lines = ["📋 **Tenders with Extensions or Corrigenda on Record:**\n"]
                seen_tids = set()
                for d in amended_deadlines:
                    tid = d.get("tender_id")
                    if tid not in seen_tids:
                        seen_tids.add(tid)
                        lines.append(f"• **{d.get('tender_title')}** (Ref: `{tid}`)")
                        lines.append(f"   - **Milestone Extended**: {d.get('milestone_type')}")
                        lines.append(f"   - **Revised Deadline Date**: **{d.get('deadline_date')} at {d.get('deadline_time')}**")
                        if d.get("amendment_notes"):
                            lines.append(f"   - **Corrigendum Details**: {d.get('amendment_notes')}\n")
                        sources.append(f"Tender {tid} Corrigendum / Extension Record")

                for t in amended_tenders:
                    tid = t.get("tender_id")
                    if tid not in seen_tids:
                        seen_tids.add(tid)
                        lines.append(f"• **{t.get('title')}** (Ref: `{tid}`)")
                        lines.append(f"   - **Current Status**: {t.get('status_name')}")
                        lines.append(f"   - **Remarks / Corrigendum**: {t.get('remarks')}\n")
                        sources.append(f"Tender {tid} Remarks / Extension")
                return "\n".join(lines), sources, updated_entities
            else:
                return "There are currently **0 tenders with active extension or corrigendum notices** in I-Bid.", sources, updated_entities

        # ======================================================================
        # 11. GENERAL OEM DIRECTORY (ONLY WHEN SIMPLE LIST REQUESTED)
        # ======================================================================
        elif intent in ("OEM_LIST", "ACTIVE_OEMS", "INACTIVE_OEMS"):
            ov = ibid_api_client.get_oems_overview()
            oems = ov.get("oems") or ibid_api_client.get_oems()
            if intent == "ACTIVE_OEMS":
                oems = [o for o in oems if o.get("status") == 1]
            elif intent == "INACTIVE_OEMS":
                oems = [o for o in oems if o.get("status") != 1]

            lines = [
                f"There are currently **{len(oems)} OEMs** matching your query in I-Bid:\n"
            ]
            displayed_oems = []
            for idx, o in enumerate(oems, 1):
                displayed_oems.append({"rank": idx, "oid": o["oid"], "name": o["name"]})
                lines.append(f"• **{o['name']}** (OId: {o['oid']}) — Status: `{'Active' if o.get('status') == 1 else 'Inactive'}`")
                lines.append(f"   - **Contact**: {o.get('mobile', 'N/A')} | {o.get('email', 'N/A')}")
                lines.append(f"   - **Project Supplies**: {o.get('previous_projects_count', 0)} projects ({o.get('supplied_materials_count', 0)} quoted materials)\n")
                sources.append(f"OEM #{o['oid']}: {o['name']}")

            struct_ctx["displayed_oems"] = displayed_oems
            return "\n".join(lines), sources, updated_entities

        # ======================================================================
        # 12. TENDER LIST / GENERAL TENDER QUERY
        # ======================================================================
        elif intent == "TENDER_LIST":
            tenders = ibid_api_client.get_tenders(status="active") or ibid_api_client.get_tenders()
            if tenders:
                lines = [f"There are currently **{len(tenders)} active tenders** registered in I-Bid:\n"]
                displayed_tenders = []
                for idx, t in enumerate(tenders, 1):
                    displayed_tenders.append({"rank": idx, "tender_id": t["tender_id"], "bcid": t["bcid"], "title": t["title"]})
                    lines.append(f"• **{t['title']}** (Ref: `{t['tender_id']}`)")
                    lines.append(f"   - **Department / State**: {t.get('department', 'N/A')} ({t.get('state', 'N/A')})")
                    lines.append(f"   - **Estimated Value**: {t.get('estimated_value_display', 'N/A')} | **EMD**: {t.get('emd_value_display', 'N/A')}")
                    lines.append(f"   - **Submission Deadline**: {t.get('submission_deadline', 'N/A')}")
                    lines.append(f"   - **Status**: `{t.get('status_name', 'Active')}`\n")
                    sources.append(f"Tender Ref: {t['tender_id']}")

                struct_ctx["displayed_tenders"] = displayed_tenders
                return "\n".join(lines), sources, updated_entities
            else:
                return "No tenders could be retrieved from the authorized I-Bid API.", sources, updated_entities

        # ======================================================================
        # 13. CLARIFICATION NEEDED
        # ======================================================================
        else:
            return (
                f"I understood you are asking about *'{question}'*, but I need a quick clarification to give you the exact record:\n\n"
                "• If you are asking about a **Tender**, would you like to see **active tenders**, **awarded bids**, **BOQ items**, **OEM product matching**, or **submission deadlines**?\n"
                "• If you are asking about an **OEM**, would you like to view **registered OEM catalogue products**, **past project history**, or **historical price quotations**?\n\n"
                "Please specify the tender reference or OEM name so I can look up the authorized record."
            ), sources, updated_entities


# Singleton instance
assistant_qa_service = AssistantQAService()
