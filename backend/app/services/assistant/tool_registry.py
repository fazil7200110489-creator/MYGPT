"""
Tool Registry for MYGPT Personal AI Assistant.

Defines approved tool specifications, parameter schemas, validation rules,
and system prompt generation for local Gemma 4 E2B GGUF structured tool calling.
"""

from typing import Dict, Any, List, Optional
import json

APPROVED_TOOLS: Dict[str, Dict[str, Any]] = {
    "get_latest_bid": {
        "description": "Retrieve the single tender or bid record that was most recently created or modified in I-Bid.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    "get_awarded_bids": {
        "description": "Retrieve tenders that have reached the Awarded status or have won bids in I-Bid.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum number of awarded bids to return", "default": 10}
            },
            "required": []
        }
    },
    "search_tenders": {
        "description": "Search active or historical tender listings by keyword, status, department, bid type (OEM or Service), date created, or tenders created today.",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "Text to search in tender title or description"},
                "status": {"type": "string", "description": "Tender status e.g. Active, Awarded, Cancelled"},
                "bid_type": {"type": "string", "description": "Bid type filter: OEM or Service"},
                "filter_today": {"type": "boolean", "description": "Set true to retrieve bids or tenders created today"},
                "limit": {"type": "integer", "description": "Maximum records to return", "default": 10}
            },
            "required": []
        }
    },
    "get_tender_details": {
        "description": "Retrieve complete details, status, timestamps, and history of a specific tender by bid ID or tender ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "bid_id": {"type": "integer", "description": "Unique integer Bcid of the bid"},
                "tender_id": {"type": "string", "description": "Official tender reference identifier string"}
            },
            "required": []
        }
    },
    "get_tender_boq": {
        "description": "Retrieve the extracted Bill of Quantities (BOQ) line items, specifications, and equipment list for a tender.",
        "parameters": {
            "type": "object",
            "properties": {
                "bid_id": {"type": "integer", "description": "Unique integer Bcid of the bid"},
                "tender_id": {"type": "string", "description": "Official tender reference identifier string"}
            },
            "required": []
        }
    },
    "get_extended_tenders": {
        "description": "Retrieve tenders whose submission or opening deadlines have been extended via corrigenda or amendments.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    "get_oems": {
        "description": "Retrieve all registered Original Equipment Manufacturers (OEMs), contact profiles, and registered products from I-Bid.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum number of OEMs to return", "default": 50}
            },
            "required": []
        }
    },
    "get_oem_products": {
        "description": "Retrieve catalog products, specifications, and categories associated with registered OEMs.",
        "parameters": {
            "type": "object",
            "properties": {
                "oem_id": {"type": "integer", "description": "Unique integer OEM identifier"},
                "oem_name": {"type": "string", "description": "Name of OEM company"},
                "category": {"type": "string", "description": "Product category filter e.g. CCTV, Server, Software"}
            },
            "required": []
        }
    },
    "get_oem_project_history": {
        "description": "Retrieve historical project supply records, client projects, and verified delivered materials for OEMs.",
        "parameters": {
            "type": "object",
            "properties": {
                "oem_id": {"type": "integer", "description": "Unique integer OEM identifier"},
                "oem_name": {"type": "string", "description": "Name of OEM company"},
                "product_name": {"type": "string", "description": "Specific equipment/product name"}
            },
            "required": []
        }
    },
    "get_oem_historical_prices": {
        "description": "Retrieve past quoted unit rates, project price entries, and historical price benchmarks from I-Bid quotation records.",
        "parameters": {
            "type": "object",
            "properties": {
                "product_name": {"type": "string", "description": "Product or material name e.g. server, camera, switch"},
                "oem_id": {"type": "integer", "description": "Unique integer OEM identifier"},
                "oem_name": {"type": "string", "description": "Name of OEM company"}
            },
            "required": []
        }
    },
    "analyse_tender": {
        "description": "Execute comprehensive AI Tender Analysis, extracting BOQ requirements, equipment specs, and estimating project benchmark.",
        "parameters": {
            "type": "object",
            "properties": {
                "tender_id": {"type": "string", "description": "Official tender reference number"},
                "bid_id": {"type": "integer", "description": "Unique integer Bcid of the bid"}
            },
            "required": []
        }
    },
    "match_tender_with_oems": {
        "description": "Cross-reference tender equipment/BOQ requirements against registered OEM catalogs and historical quotation records.",
        "parameters": {
            "type": "object",
            "properties": {
                "tender_id": {"type": "string", "description": "Official tender reference number"},
                "bid_id": {"type": "integer", "description": "Unique integer Bcid of the bid"}
            },
            "required": []
        }
    },
    "get_deadlines_today": {
        "description": "Retrieve tenders that have critical milestone deadlines (submission, opening, queries) due today.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    "get_upcoming_deadlines": {
        "description": "Retrieve upcoming tender milestone deadlines for the next N days.",
        "parameters": {
            "type": "object",
            "properties": {
                "days_ahead": {"type": "integer", "description": "Number of days ahead to look", "default": 7}
            },
            "required": []
        }
    },
    "get_expired_deadlines": {
        "description": "Retrieve tenders whose submission or milestone deadlines have expired.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    "clarification_needed": {
        "description": "Use when the user question is purely conversational, completely ambiguous, or requires clarification before fetching data.",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Clarifying question or conversational prompt to display"}
            },
            "required": []
        }
    }
}


def build_tool_selection_prompt(user_query: str, conversation_context: Optional[Dict[str, Any]] = None) -> str:
    """
    Constructs the precise, deterministic system prompt instructing Gemma
    to return a single JSON object selecting the appropriate tool.
    """
    tools_summary = []
    for name, spec in APPROVED_TOOLS.items():
        params = list(spec["parameters"]["properties"].keys())
        params_str = ", ".join(params) if params else "none"
        tools_summary.append(f"- {name}({params_str}): {spec['description']}")
    
    tools_block = "\n".join(tools_summary)
    
    context_str = ""
    if conversation_context:
        ctx_parts = []
        if conversation_context.get("displayed_oems"):
            ctx_parts.append(f"Previously displayed OEMs: {conversation_context['displayed_oems']}")
        if conversation_context.get("last_selected_oem"):
            ctx_parts.append(f"Currently active/first OEM: {conversation_context['last_selected_oem']}")
        if conversation_context.get("active_tender_id"):
            ctx_parts.append(f"Active tender ID: {conversation_context['active_tender_id']}")
        if conversation_context.get("displayed_tenders"):
            ctx_parts.append(f"Previously referenced tenders: {conversation_context['displayed_tenders']}")
        if ctx_parts:
            context_str = "\nConversation Context:\n" + "\n".join(ctx_parts) + "\n"

    prompt = f"""You are the I-Bid Personal AI Assistant tool selector.
Analyze the administrator's question and select the single best backend tool to answer it.
Output ONLY a valid JSON object in this exact format, with NO Markdown formatting, NO backticks, and NO prose:
{{"tool": "<tool_name>", "parameters": {{<key>: <value>}}}}

Approved Tools:
{tools_block}
{context_str}
Administrator Question: "{user_query}"

JSON Output:"""
    return prompt.strip()


def validate_tool_call(tool_name: str, parameters: Dict[str, Any]) -> tuple[bool, str, Dict[str, Any]]:
    """
    Strictly validates the tool name and parameter schema against the approved registry.
    Returns (is_valid, error_message, sanitized_parameters).
    """
    if not tool_name or tool_name not in APPROVED_TOOLS:
        return False, f"Unauthorized or unknown tool: '{tool_name}'", {}

    schema = APPROVED_TOOLS[tool_name]["parameters"]
    allowed_props = schema.get("properties", {})
    sanitized: Dict[str, Any] = {}

    for param_name, param_val in parameters.items():
        if param_name not in allowed_props:
            continue
        expected_type = allowed_props[param_name].get("type")
        if expected_type == "integer":
            try:
                sanitized[param_name] = int(param_val)
            except (ValueError, TypeError):
                return False, f"Parameter '{param_name}' must be an integer", {}
        elif expected_type == "string":
            sanitized[param_name] = str(param_val).strip()
        else:
            sanitized[param_name] = param_val

    # Apply defaults if missing
    for prop_name, prop_def in allowed_props.items():
        if prop_name not in sanitized and "default" in prop_def:
            sanitized[prop_name] = prop_def["default"]

    return True, "", sanitized

