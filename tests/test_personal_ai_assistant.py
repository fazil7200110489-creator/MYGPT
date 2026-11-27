"""Comprehensive Unit and Integration Tests for MYGPT Personal AI Assistant for I-Bid Administrators.
Validates live I-Bid REST API connectivity, Core Requirements 1, 2, and 3, and zero regression.
"""

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.assistant.ibid_api_client import ibid_api_client
from backend.app.services.assistant.qa_service import assistant_qa_service
from backend.app.services.assistant.tender_intelligence_service import tender_intelligence_service
from backend.app.services.assistant.deadline_intelligence_service import deadline_intelligence_service


client = TestClient(app)


# ==============================================================================
# 1. SYSTEM HEALTH & INTEGRATION STATUS
# ==============================================================================

def test_assistant_status():
    """Verify assistant health endpoint."""
    response = client.get("/api/assistant/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert data["timezone"] == "Asia/Kolkata (IST)"
    assert "Zero Direct DB Connections" in data["database_access"]


def test_assistant_integrated_info():
    """Test that /assistant returns confirmation of portal integration."""
    resp = client.get("/assistant")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "integrated"
    assert "I-Bid Administrator Portal" in data["message"]


# ==============================================================================
# 2. SERVICE 1: ADMINISTRATOR Q&A WITH NATURAL LANGUAGE UNDERSTANDING
# ==============================================================================

def test_core_req_1_active_tenders_qa():
    """Core Req 1: Administrator question on active tenders using live I-Bid API."""
    res = assistant_qa_service.ask("How many active tenders are available?", session_id="test_qa_active")
    assert res["intent"] in ["TENDER_LIST", "COUNT_TENDERS"]
    assert "active tenders" in res["answer"].lower()
    assert len(res["sources"]) > 0


def test_core_req_1_deadlines_today_qa():
    """Core Req 1: Question specifically asking for tenders closing today."""
    res = assistant_qa_service.ask("Which tender closes today?", session_id="test_qa_today")
    assert res["intent"] in ["DEADLINES_TODAY", "DEADLINES"]
    assert "today" in res["answer"].lower() or "deadline" in res["answer"].lower()


def test_core_req_1_deadlines_tomorrow_qa():
    """Core Req 1: Question specifically asking for tenders closing tomorrow."""
    res = assistant_qa_service.ask("Are there any tenders closing tomorrow?", session_id="test_qa_tomorrow")
    assert res["intent"] in ["DEADLINES_TOMORROW", "DEADLINES"]
    assert "tomorrow" in res["answer"].lower() or "deadline" in res["answer"].lower()


def test_core_req_1_tenders_under_evaluation_qa():
    """Core Req 1: Question asking for tenders under technical or financial evaluation."""
    res = assistant_qa_service.ask("Show me tenders under evaluation", session_id="test_qa_eval")
    assert res["intent"] in ["TENDERS_UNDER_EVALUATION", "TENDER_LIST"]
    assert "evaluation" in res["answer"].lower() or "tender" in res["answer"].lower()


def test_core_req_1_extended_tenders_qa():
    """Core Req 1: Question asking for tenders with deadline extensions/corrigenda."""
    res = assistant_qa_service.ask("Which tenders have been extended or have corrigenda?", session_id="test_qa_ext")
    assert res["intent"] in ["EXTENDED_TENDERS", "DEADLINES"]
    assert "extend" in res["answer"].lower() or "deadline" in res["answer"].lower() or "corrigend" in res["answer"].lower()


def test_core_req_1_registered_oems_qa():
    """Core Req 1: Administrator question on registered OEMs from live oemtable."""
    res = assistant_qa_service.ask("Who are the registered OEMs?", session_id="test_qa_oems")
    assert res["intent"] == "OEM_LIST"
    assert len(res["sources"]) >= 1


def test_core_req_1_oem_project_history_qa():
    """Core Req 1: Administrator question on OEM previous projects from live priceentries."""
    res = assistant_qa_service.ask("Show me the project history of prasnnakumari", session_id="test_qa_history")
    assert res["intent"] in ["OEM_PROJECT_HISTORY", "OEM_DETAILS"]
    assert "prasnnakumari" in res["answer"].lower()
    assert len(res["sources"]) >= 1


def test_core_req_1_project_materials_oem_qa():
    """Core Req 1: Which OEM supplied materials for a specific project."""
    res = assistant_qa_service.ask("Which OEM supplied materials for the ANCS project?", session_id="test_qa_ancs")
    assert res["intent"] in ["OEM_SUPPLIED_PROJECT", "PROJECT_MATERIALS", "OEM_PROJECT_HISTORY", "OEM_SUPPLIED_PREVIOUSLY"]
    assert "ancs" in res["answer"].lower()


def test_core_req_1_quoted_prices_qa():
    """Core Req 1: Administrator question on historical price quotes from live priceentries."""
    res = assistant_qa_service.ask("What is the previous server price?", session_id="test_qa_price")
    assert res["intent"] in ["HISTORICAL_PRICE", "PRICE_HISTORY", "TENDER_ESTIMATE_BENCHMARK"]
    assert "server" in res["answer"].lower()
    assert "₹" in res["answer"]
    assert "Historical quotation" in res["answer"] or "Historical quote" in res["answer"]


def test_core_req_1_boq_items_qa():
    """Core Req 1: Administrator question asking for BOQ items of active tender."""
    res = assistant_qa_service.ask("Give me the BOQ items of the current active tender", session_id="test_qa_boq")
    assert res["intent"] in ["TENDER_BOQ", "BOQ_ITEMS", "TENDER_BOQ_ITEMS", "TENDER_DETAILS"]
    assert "boq" in res["answer"].lower() or "items" in res["answer"].lower()


def test_core_req_1_session_isolation():
    """Core Req 1: Verify multi-turn session isolation between two separate sessions."""
    res_a = assistant_qa_service.ask("Show project history for prasnnakumari", session_id="session_user_A")
    res_b = assistant_qa_service.ask("Show all registered OEMs", session_id="session_user_B")
    assert res_a["session_id"] == "session_user_A"
    assert res_b["session_id"] == "session_user_B"


# ==============================================================================
# 2B. MANDATORY REAL-WORLD REGRESSION TESTS (THE 6 CRITICAL USER FAILURES)
# ==============================================================================

def test_regression_failure_1_oem_registered_products_catalogue():
    """Failure 1: 'Show me all registered OEMs and the products they have registered.'"""
    res = assistant_qa_service.ask(
        "Show me all registered OEMs and the products they have registered.",
        session_id="reg_test_f1"
    )
    assert res["intent"] == "OEM_PRODUCT_CATALOGUE"
    ans = res["answer"]
    assert "Registered Products in Catalogue" in ans
    assert "server" in ans
    assert "camerea 1" in ans
    assert "Catalog onboarding" in ans


def test_regression_failure_2_cctv_surveillance_supplied_oems():
    """Failure 2: 'Which OEMs have previously supplied CCTV or surveillance equipment?'"""
    res = assistant_qa_service.ask(
        "Which OEMs have previously supplied CCTV or surveillance equipment?",
        session_id="reg_test_f2"
    )
    assert res["intent"] == "OEM_SUPPLIED_PRODUCTS"
    ans = res["answer"]
    assert "CCTV & Surveillance Equipment" in ans
    assert "camerea 1" in ans
    # Must distinguish catalog products from quoted products and statutory delivery vouchers
    assert "Registered Catalogue Products" in ans
    assert "Past Quotations in Awarded Projects" in ans
    assert "AWARDED PROJECT REFERENCE" in ans
    assert "no physical delivery challan" in ans.lower() or "delivery voucher" in ans.lower()


def test_regression_failure_3_server_quoted_price_and_project():
    """Failure 3: 'What was the previous quoted price for the server, and which project was it associated with?'"""
    res = assistant_qa_service.ask(
        "What was the previous quoted price for the server, and which project was it associated with?",
        session_id="reg_test_f3"
    )
    assert res["intent"] == "HISTORICAL_PRICE"
    ans = res["answer"]
    assert "server" in ans.lower()
    assert "4,000" in ans
    assert "Sets" in ans
    assert "ancs" in ans.lower()
    assert "PriceEntry PrId" in ans
    assert "AWARDED PROJECT REFERENCE" in ans


def test_regression_failure_4_oem_catalogue_tender_satisfaction():
    """Failure 4: 'Which products from our OEM catalogue can satisfy the requirements of this tender?'"""
    res = assistant_qa_service.ask(
        "Which products from our OEM catalogue can satisfy the requirements of this tender?",
        session_id="reg_test_f4"
    )
    assert res["intent"] == "TENDER_ANALYSIS"
    ans = res["answer"]
    # Must NOT be a generic OEM directory!
    assert "AI Tender Analysis & OEM Catalogue Matching" in ans
    assert "Matching Products from Registered OEM Catalogue" in ans
    assert "camerea 1" in ans
    assert "server" in ans
    assert "Partial Match" in ans or "Potential Match" in ans
    assert "Requirements with No Matching OEM Catalogue Products" in ans


def test_regression_failure_5_compound_deadlines_today_and_extended():
    """Failure 5: 'Which tenders are closing today, and which ones have been extended?'"""
    res = assistant_qa_service.ask(
        "Which tenders are closing today, and which ones have been extended?",
        session_id="reg_test_f5"
    )
    assert res["intent"] == "COMPOUND_QUERY"
    ans = res["answer"]
    # Both parts must be answered in one response!
    assert "Closing Today" in ans
    assert "extended" in ans.lower() or "corrigend" in ans.lower() or "extension" in ans.lower()


def test_regression_failure_6_ordinal_follow_up_first_oem_projects():
    """Failure 6: 'Tell me about the first OEM's previous projects. What products did they supply?'"""
    sess = "reg_test_f6"
    # Seed session context with OEM catalogue listing
    r1 = assistant_qa_service.ask("Show me all registered OEMs and the products they have registered.", session_id=sess)
    assert r1["intent"] == "OEM_PRODUCT_CATALOGUE"

    # Follow-up with ordinal query
    r2 = assistant_qa_service.ask("Tell me about the first OEM's previous projects. What products did they supply?", session_id=sess)
    assert r2["intent"] == "OEM_PROJECT_HISTORY"
    ans = r2["answer"]
    # Must resolve "first OEM" dynamically to OEM 1 (prasnnakumari)
    assert "prasnnakumari" in ans
    assert "ancs" in ans.lower()
    assert "camerea 1" in ans or "server" in ans
    assert "₹" in ans
    assert "Please specify which OEM" not in ans


def test_edge_case_clarification_on_ambiguous_query():
    """Edge Case: Ambiguous / unknown query should ask a meaningful clarification, never return OEM list."""
    res = assistant_qa_service.ask("Tell me about the random unknown parameter xyz123", session_id="edge_clarif")
    assert res["intent"] == "CLARIFICATION_NEEDED"
    assert "need a quick clarification" in res["answer"].lower()
    assert "Registered OEM Directory" not in res["answer"]


# ==============================================================================
# 3. SERVICE 2: TENDER INTELLIGENCE & OEM MATCHING
# ==============================================================================

def test_core_req_2_tender_analysis_dynamic():
    """Core Req 2: Multi-stage intelligence connecting Requirement -> OEM -> Product -> Project -> Quoted Price."""
    report = tender_intelligence_service.analyze_tender("1")
    assert report["success"] is True
    assert "tender" in report
    assert "summary" in report
    assert "matched_matrix" in report
    assert "unmatched_requirements" in report
    assert "service_requirements" in report
    assert "benchmark_analysis" in report
    assert "audit_trail" in report

    # Verify no database schema strings or hardcoded paths in audit trail
    audit_sources = " ".join(report["audit_trail"]["ibid_data_sources"])
    assert "inet_ibids_db" not in audit_sources

    # Verify equipment vs service separation
    assert report["summary"]["equipment_requirements_count"] > 0
    assert report["summary"]["service_requirements_count"] > 0

    # Verify benchmark evaluation
    benchmark = report["benchmark_analysis"]
    assert "benchmark_status" in benchmark
    assert benchmark["benchmark_status"] in ["INSUFFICIENT_HISTORICAL_DATA", "CALCULATED_FROM_HISTORICAL_DATA"]


def test_core_req_2_dynamic_service_classification():
    """Test that service detection operates dynamically without hardcoded item numbers."""
    service_item = {
        "item_no": 99,
        "description": "Comprehensive Site Survey, Installation and Commissioning of Equipment across Zone A",
        "category": "Services",
        "quantity": 5,
        "uom": "District"
    }
    hardware_item = {
        "item_no": 100,
        "description": "4 Megapixel Outdoor IP Network Bullet Camera with IR",
        "category": "Surveillance Camera",
        "quantity": 10,
        "uom": "PCS"
    }
    assert tender_intelligence_service._is_service_requirement(service_item) is True
    assert tender_intelligence_service._is_service_requirement(hardware_item) is False


def test_core_req_2_semantic_technical_matching():
    """Test technical matching classifications across compatible and incompatible products."""
    # Camera vs Camera domain -> Partial or Exact Match
    eval_cam = tender_intelligence_service._evaluate_technical_match(
        item_no=1,
        req_desc="4 Megapixel IR PoE Motorized Zoom Bullet Network Camera",
        req_cat="SURVEILLANCE CAMERA",
        req_unit="PCS",
        prod_id=5,
        prod_name="camerea 1",
        prod_cat="camera 360",
        prod_unit="Kg"
    )
    assert eval_cam["classification"] in ["Partial Match", "Potential Match"]
    assert "incompatible_specs" in eval_cam
    assert any("Unit Mismatch" in s for s in eval_cam["incompatible_specs"])

    # Camera vs Structural Pole -> Strict No Match
    eval_pole = tender_intelligence_service._evaluate_technical_match(
        item_no=2,
        req_desc="Bullet Camera 6 Meter Height GI/MS Pole with Base Plate",
        req_cat="SURVEILLANCE CAMERA",
        req_unit="PCS",
        prod_id=5,
        prod_name="camerea 1",
        prod_cat="camera 360",
        prod_unit="Kg"
    )
    assert eval_pole["classification"] == "No Match"

    # Camera vs Wearable Body Worn Camera -> Strict No Match
    eval_bwc = tender_intelligence_service._evaluate_technical_match(
        item_no=3,
        req_desc="Body Worn Camera with 1080p Recording and GPS",
        req_cat="TACTICAL OPTICS",
        req_unit="PCS",
        prod_id=5,
        prod_name="camerea 1",
        prod_cat="camera 360",
        prod_unit="Kg"
    )
    assert eval_bwc["classification"] == "No Match"


# ==============================================================================
# 4. SERVICE 3: DEADLINE INTELLIGENCE
# ==============================================================================

def test_core_req_3_deadline_overview():
    """Core Req 3: Automatic Tender Deadline Intelligence with IST normalization."""
    deadlines = deadline_intelligence_service.get_deadline_overview(days_ahead=30)
    assert deadlines["success"] is True
    assert deadlines["timezone"] == "Asia/Kolkata (IST)"
    assert "summary" in deadlines
    assert "closing_today" in deadlines
    assert "closing_tomorrow" in deadlines
    assert "upcoming" in deadlines
    assert "expired" in deadlines
    assert "amended" in deadlines


def test_core_req_3_deadline_helpers():
    """Core Req 3: Test individual convenience helper methods."""
    today = deadline_intelligence_service.get_deadlines_today()
    assert isinstance(today, list)

    tomorrow = deadline_intelligence_service.get_deadlines_tomorrow()
    assert isinstance(tomorrow, list)

    upcoming = deadline_intelligence_service.get_upcoming_deadlines(days=30)
    assert isinstance(upcoming, list)

    expired = deadline_intelligence_service.get_expired_deadlines()
    assert isinstance(expired, list)

    amended = deadline_intelligence_service.get_amended_deadlines()
    assert isinstance(amended, list)


# ==============================================================================
# 5. FASTAPI REST API ENDPOINTS
# ==============================================================================

def test_assistant_api_endpoints():
    """Test FastAPI HTTP router endpoints."""
    # Chat endpoint
    chat_resp = client.post("/api/assistant/chat", json={"question": "How many active tenders are available?"})
    assert chat_resp.status_code == 200
    assert "active tenders" in chat_resp.json()["answer"].lower()

    # Analyze-tender endpoint
    analysis_resp = client.post("/api/assistant/analyze-tender", json={"tender_id": "1"})
    assert analysis_resp.status_code == 200
    assert analysis_resp.json()["success"] is True

    # Deadlines endpoint
    deadlines_resp = client.get("/api/assistant/deadlines")
    assert deadlines_resp.status_code == 200
    assert deadlines_resp.json()["timezone"] == "Asia/Kolkata (IST)"

    # Tenders endpoint
    tenders_resp = client.get("/api/assistant/tenders")
    assert tenders_resp.status_code == 200
    assert tenders_resp.json()["count"] >= 1

    # OEMs endpoint
    oems_resp = client.get("/api/assistant/oems")
    assert oems_resp.status_code == 200
    assert oems_resp.json()["count"] >= 1


# ==============================================================================
# 6. ZERO REGRESSION ON EXISTING MYGPT ENDPOINTS
# ==============================================================================

def test_regression_existing_endpoints():
    """Verify existing MYGPT endpoints continue to function without alteration."""
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["status"] == "online"

    openapi = app.openapi()
    paths = openapi.get("paths", {})

    # Existing tender extraction endpoints
    assert "/api/v1/tender/extract" in paths
    assert "/api/v1/tender/status/{job_id}" in paths
    assert "/api/v1/tender/result/{job_id}" in paths

    # Existing company chat and consultant endpoints
    assert "/api/company/chat" in paths
    assert "/api/company/tender/extract" in paths
    assert "/api/company/tender/consultant" in paths

    # Assistant endpoints
    assert "/api/assistant/status" in paths
    assert "/api/assistant/chat" in paths
    assert "/api/assistant/analyze-tender" in paths
