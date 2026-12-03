"""Bank of Baroda Reference Factsheet Template Schema.

Defines ONLY the structural blueprint (section numbers, headings, field names,
presentation types, and concise style rules) derived from BANK OF BARODA- FACTSHEET.pdf.
Contains ZERO tender-specific values, dates, amounts, or sample data.
"""

from typing import Any, Dict, List

REFERENCE_SECTIONS: List[Dict[str, Any]] = [
    {
        "key": "section_1_tender_overview",
        "number": "1",
        "title": "Tender Overview",
        "format": "table",
        "columns": ["Particular", "Details"],
        "fields": [
            "Department",
            "Zone",
            "Tender Title",
            "Tender Type",
            "Tender Reference No.",
            "Tender Date",
            "Project Value",
            "Contract Type",
            "Warranty + AMC",
            "Bid System",
        ],
    },
    {
        "key": "section_2_important_dates",
        "number": "2",
        "title": "Important Dates",
        "format": "table",
        "columns": ["Activity", "Date"],
        "fields": [
            "Tender Published",
            "Tender Download",
            "Pre-Bid Query Submission",
            "Pre-Bid Meeting",
            "Bid Submission",
            "Technical Bid Opening",
            "Financial Bid Opening",
        ],
    },
    {
        "key": "section_3_tender_value",
        "number": "3",
        "title": "Tender Value",
        "format": "table",
        "columns": ["Particular", "Amount"],
        "fields": [
            "Estimated Value",
            "EMD",
            "Performance Bank Guarantee",
            "Bid Validity",
        ],
    },
    {
        "key": "section_4_scope_of_work",
        "number": "4",
        "title": "Scope of Work",
        "format": "bullets",
        "intro": "Selected bidder shall provide:",
        "max_items": 12,
    },
    {
        "key": "section_5_areas_covered",
        "number": "5",
        "title": "Areas Covered",
        "format": "region_table",
        "intro": "The contract covers the following locations/regions:",
        "columns": ["Region", "Coverage"],
    },
    {
        "key": "section_6_contract_period",
        "number": "6",
        "title": "Contract Period",
        "format": "contract_bullets",
        "fields": [
            "Initial Contract",
            "Extendable",
            "Maximum Period",
        ],
    },
    {
        "key": "section_7_award_criteria",
        "number": "7",
        "title": "Award Criteria",
        "format": "bullets",
        "intro": "The Tendering Authority shall determine:",
        "max_items": 6,
    },
    {
        "key": "section_8_performance_guarantee",
        "number": "08",
        "title": "Performance Guarantee",
        "format": "table",
        "columns": ["Requirement", "Details"],
        "fields": [
            "Amount",
            "Validity",
            "Submission",
        ],
    },
    {
        "key": "section_9_bid_validity",
        "number": "09",
        "title": "Bid Validity",
        "format": "single_value",
    },
    {
        "key": "section_10_warranty",
        "number": "10",
        "title": "Warranty",
        "format": "bullets",
        "intro": "Supplier shall provide:",
        "max_items": 8,
    },
    {
        "key": "section_11_risk_points",
        "number": "11",
        "title": "Risk Points",
        "format": "bullets",
        "max_items": 8,
    },
    {
        "key": "section_12_opportunity_assessment",
        "number": "12",
        "title": "Opportunity Assessment",
        "format": "assessment",
        "max_attention_items": 5,
    },
]

