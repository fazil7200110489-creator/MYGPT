# MYGPT — Complete Technical Documentation

**System Title**: MYGPT Intelligent Tender Processing & AI Consultant Platform  
**Project Path**: `D:\MYGPT`  
**API Version**: 2.0.0 (FastAPI Core) / v1 (I-Bid PHP Integration)  
**Documentation Version**: 2.0.0-PROD  
**Last Updated**: November 26, 2026  
**Primary Host Operating System**: Microsoft Windows 11 Pro 64-bit (Build 10.0.26100)  
**Local Inference Model**: Gemma 4 E2B Instruct (`gemma-4-E2B-it-Q4_K_M.gguf`, 3.11 GB) via `llama-cpp-python`  

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Processing Flow](#3-processing-flow)
4. [Gemma and Python: Division of Labour](#4-gemma-and-python-division-of-labour)
5. [Performance and Response Time](#5-performance-and-response-time)
6. [Regression Tests and Benchmarks](#6-regression-tests-and-benchmarks)
7. [Current Problems and Limitations](#7-current-problems-and-limitations)
8. [Data, Indexes, and Storage Architecture](#8-data-indexes-and-storage-architecture)
9. [API Specification and I-Bid PHP Integration](#9-api-specification-and-i-bid-php-integration)
10. [Overall Technical Assessment](#10-overall-technical-assessment)

---

## 1. Project Overview

### 1.1 Purpose and Functional Scope
MYGPT is an enterprise-grade, local, privacy-first Tender Processing and AI Tender Consultant platform. It is engineered to ingest complex government and corporate tender documents (ranging from 10 to over 200 pages in PDF, DOCX, XLSX, and scanned image formats), automatically parse document layout and tabular data, extract a standardized 25-field procurement schema, and construct an in-depth **11-dimension AI Tender Consultant Report** with itemized compliance matrices, financial risk analysis, and bid/no-go recommendations.

MYGPT operates completely offline on local hardware without sending sensitive procurement data, pricing schedules, or intellectual property to third-party cloud APIs (such as OpenAI, Anthropic, or external cloud endpoints).

### 1.2 Technology Stack
The platform uses a split architecture consisting of a high-performance Python FastAPI backend, local GGUF quantized neural inference engines, CPU-optimized vector indices, and a modern TypeScript React frontend.

| Layer | Component | Version / Specification | Role in MYGPT |
| :--- | :--- | :--- | :--- |
| **Backend Runtime** | Python | 3.14.0 64-bit | Core application runtime |
| **Web Framework** | FastAPI / Starlette | 0.139.0 / 1.3.1 | Asynchronous REST API, WebSockets, and SSE progress broadcasting |
| **ASGI Server** | Uvicorn | 0.51.0 | High-performance asynchronous HTTP server |
| **PDF Extraction** | PyMuPDF (fitz) | 1.28.0 | High-speed C-native text, font, coordinate, and vector table extraction |
| **PDF Fallback** | pypdf | 6.14.2 | Secondary fallback stream reader |
| **OCR Engines** | Windows WinRT OCR / Tesseract | Native WinRT / pytesseract 0.3.13 | Native Windows optical character recognition for scanned pages |
| **Spreadsheets** | openpyxl / pandas / xlsxwriter | 3.1.5 / 3.0.3 / 3.2.9 | Excel parsing, BOQ structure inspection, and report dossier generation |
| **Word Documents** | python-docx / python-pptx | 1.2.0 / 1.0.2 | Office document parsing |
| **Vector Search** | faiss-cpu | 1.16.0 | Facebook AI Similarity Search index for dense semantic retrieval |
| **Lexical Search** | rank-bm25 | 0.2.2 | Okapi BM25 implementation for exact keyword and clause retrieval |
| **Dense Embeddings** | FastEmbed / BAAI BGE-Small-EN | 0.9.1 / ONNX Runtime 1.32.0 | Local 384-dimensional dense semantic sentence embeddings |
| **Local LLM Engine**| llama-cpp-python | 0.3.35 | C++ inference bindings with CPU threading and full SWA KV cache |
| **Data Validation** | Pydantic / Pydantic Core | 2.13.4 / 2.46.4 | Strict schema definition, serialization, and type enforcement |
| **Logging** | Loguru | 0.7.3 | Structured contextual file and console logging |
| **Database** | SQLite3 | 3.x (Built-in) | Persistent asynchronous job storage and adaptive learning memory |
| **Frontend** | React / TypeScript / Vite | 19.2.7 / 6.0.2 / 8.1.1 | Modern single-page interactive chat and consultant UI |
| **Styling & UI** | Tailwind CSS / Framer Motion | 4.3.2 / 12.42.2 | Enterprise responsive styling and animations |

### 1.3 Local LLM Model Configuration
MYGPT hosts local GGUF models stored under `D:\MYGPT\models\`:

1. **Primary General & Reasoning Model**:
   - **Model Binary**: `models/local_llm/gemma-4-E2B-it-Q4_K_M.gguf`
   - **File Size**: 3,106,738,272 bytes (~3.11 GB)
   - **Architecture**: Google Gemma 4 E2B Instruct, 4-bit Medium Quantization (`Q4_K_M`)
   - **Context Window (`n_ctx`)**: 2,048 tokens
   - **Evaluation Batch Size (`n_batch`)**: 512 tokens
   - **Execution Threads**: 4 CPU threads (optimized for quad-core logical CPUs)
   - **SWA KV Cache**: Full-size sliding window attention cache enabled via llama.cpp
2. **Coding Model Fallback**:
   - **Model Binary**: `models/local_llm/coding/qwen2.5-coder-3b-instruct-q4_k_m.gguf` (1.93 GB)
   - **Role**: Fallback text formatting and programming logic
3. **Vision & Multimodal Models**:
   - **Vision Model**: `models/vision/Qwen2-VL-2B-Instruct-Q4_K_M.gguf` (986 MB)
   - **Vision Projector**: `models/vision/mmproj-Qwen2-VL-2B-Instruct-f16.gguf` (1.33 GB)
   - **Role**: Direct image inspection, technical diagram extraction, and layout comprehension

### 1.4 Hardware Requirements & Production Host Specifications

#### Host Hardware (Current System Measured)
- **Processor**: Intel Core i7 (Kaby Lake dual-core with Hyper-Threading, 2 physical cores, 4 logical cores)
- **Instruction Set**: x86_64, AVX2, FMA3
- **Total Physical RAM**: 19.84 GB (~20 GB)
- **Available Free RAM**: ~7.3 GB - 8.2 GB
- **Storage Subsystem**: High-speed NVMe/SATA SSD (Drive `D:\`)
- **Acceleration**: CPU-only inference (No CUDA GPU; AVX2 accelerated)

#### Minimum vs Recommended Specifications
| Component | Minimum Specification | Recommended Production Specification |
| :--- | :--- | :--- |
| **CPU** | 4-Core Intel/AMD x86_64 with AVX2 | 8-Core Intel Core i7/i9 or AMD Ryzen 7/9 |
| **RAM** | 16 GB DDR4 | 32 GB DDR4/DDR5 |
| **GPU** | None (CPU inference supported) | NVIDIA RTX 3060 / 4060 (8GB VRAM) for 50x speedup |
| **Disk Space** | 20 GB SSD storage | 50 GB NVMe SSD |

---

### 1.5 Project Directory Structure

```
D:\MYGPT\
├── backend\
│   ├── app\
│   │   ├── api\
│   │   │   └── routers\
│   │   │       ├── company_ai.py             # Main Web Platform API: Chat, Uploads, Consultant, SSE
│   │   │       └── tender_v1.py              # Dedicated Async I-Bid PHP Integration API (/api/v1/tender/*)
│   │   ├── core\
│   │   │   ├── config.py                     # Global Settings, Model Paths, Quotas, CORS
│   │   │   └── logging.py                    # Loguru initialization and formatting
│   │   ├── departments\                      # Department definitions for Company AI
│   │   ├── schemas\                          # Pydantic schemas (chat, security, routing, tender)
│   │   ├── services\
│   │   │   ├── adaptive_learning\            # Self-correcting learning engine & SQLite memory
│   │   │   │   ├── adaptive_learning_service.py
│   │   │   │   ├── correction_manager.py
│   │   │   │   ├── error_detector.py
│   │   │   │   ├── learning_memory.py        # SQLite persistent memory (learning_memory.db)
│   │   │   │   ├── learning_schema.py
│   │   │   │   ├── pattern_analyzer.py
│   │   │   │   └── root_cause_analyzer.py
│   │   │   ├── capabilities\                 # Modular capability handlers (Document, Excel, Vision)
│   │   │   ├── document_understanding\       # Layer 1 Document Understanding (Gemma + Python)
│   │   │   │   ├── document_understanding_models.py
│   │   │   │   ├── document_understanding_service.py # Orchestrator, caching, page selection
│   │   │   │   ├── evidence_synthesizer.py   # Synthesizes CanonicalEvidenceStore
│   │   │   │   └── page_understanding_engine.py      # Unconstrained Gemma 640-tok page comprehension
│   │   │   ├── excel\                        # Deep Excel & BOQ workbook aggregator
│   │   │   ├── llm\                          # Local Model Registry & Llama.cpp wrappers
│   │   │   │   ├── answer_model_service.py   # Unified LLM inference provider
│   │   │   │   ├── base_answer_model.py
│   │   │   │   ├── model_registry.py
│   │   │   │   ├── qwen_answer_model.py      # Llama.cpp binding for Gemma 4 E2B with fallback
│   │   │   │   └── vision_model.py           # Qwen2-VL multimodal execution
│   │   │   ├── rag\                          # Hybrid Retrieval Engine
│   │   │   │   ├── department_rag.py
│   │   │   │   ├── hybrid_retriever.py
│   │   │   │   ├── structure_chunker.py      # Clause- and table-aware document chunking
│   │   │   │   └── tender_vector_index.py    # FAISS + BM25 + Reciprocal Rank Fusion index
│   │   │   ├── routing\                      # Intent routing and model dispatching
│   │   │   ├── security\                     # RBAC permissions and audit logging
│   │   │   ├── tender\                       # 25-Field Fixed Schema Extraction Pipeline
│   │   │   │   ├── tender_extractor.py       # Deterministic regex + rule extraction + LLM fallback
│   │   │   │   ├── tender_job_store.py       # Asynchronous SQLite worker pool for I-Bid PHP
│   │   │   │   ├── tender_schema.py          # 25-field Pydantic models and field definitions
│   │   │   │   ├── tender_section_retriever.py# Dynamic section detection & PageRecord slicing
│   │   │   │   └── tender_validator.py       # Date chronology & value grounding validation
│   │   │   ├── tender_intelligence\          # 11-Dimension AI Tender Consultant Engine
│   │   │   │   ├── contradiction_engine.py   # Risk, penalty, and contradiction detection
│   │   │   │   ├── document_validator.py     # Tender authenticity guard
│   │   │   │   ├── evaluation_lock.py        # Concurrency guard for heavy evaluation
│   │   │   │   ├── intelligence_engine.py    # Master staged evaluator
│   │   │   │   ├── intelligence_extractors.py# Python deterministic domain extractors
│   │   │   │   ├── intelligence_prompts.py   # Strategic reasoning prompts
│   │   │   │   ├── intelligence_report_builder.py # Markdown report compiler
│   │   │   │   ├── intelligence_retriever.py # Multi-stage contextual retriever
│   │   │   │   ├── intelligence_schema.py    # 11-dimension Pydantic models
│   │   │   │   ├── intelligence_validator.py # Evidence provenance validator
│   │   │   │   ├── resource_monitor.py       # Stage memory and latency telemetry
│   │   │   │   ├── structure_engine.py       # Dynamic section hierarchy discovery
│   │   │   │   └── universal_classifier.py   # Dynamic clause category classifier
│   │   │   ├── company_ai_service.py         # Chat conversation orchestrator
│   │   │   ├── conversation_context_manager.py # Session isolation and multi-doc packages
│   │   │   ├── document_manager.py           # Document upload, storage quota, and LRU eviction
│   │   │   ├── document_parser.py            # Unified parser (PyMuPDF, WinRT OCR, tables)
│   │   │   ├── embedding_service.py          # FastEmbed sentence embedding wrapper
│   │   │   ├── ocr_service.py                # Dual WinRT + Tesseract OCR provider
│   │   │   ├── processing_progress_tracker.py# SSE real-time stage progress emitter
│   │   │   └── storage_service.py
│   │   └── main.py                           # FastAPI application entry point
├── data\                                     # Persisted runtime data directory
│   ├── cache\                                # Multi-tier disk caches
│   │   ├── document_understanding\           # Canonical evidence & page results (v2_unlimited)
│   │   ├── extractions\                      # 25-field extraction cache
│   │   ├── parsing\                          # Document parser hash caches
│   │   └── tender_intelligence\              # 11-dimension consultant report cache
│   ├── conversations\                        # Persisted session chat histories (.json)
│   ├── learning\                             # SQLite database for adaptive learning memory
│   │   └── learning_memory.db                # 5 tables: corrections, errors, patterns, audits
│   ├── rag_indices\                          # Serialized FAISS indices
│   ├── tender_jobs\                          # I-Bid PHP async worker SQLite database
│   │   ├── jobs.db                           # Job metadata and progress tracking
│   │   └── uploads\                          # Staged files for async extraction
│   ├── uploads\                              # Uploaded tender documents (.pdf, .xlsx, .docx)
│   ├── documents_metadata.json               # Master document registry
│   └── conversations_metadata.json           # Active sessions registry
├── frontend\                                 # TypeScript React 19 single-page UI
│   ├── src\
│   │   ├── components\                       # Chat, Upload, Dossier, and Consultant components
│   │   └── App.tsx
│   └── package.json
├── models\                                   # Quantized GGUF neural models
│   ├── local_llm\
│   │   └── gemma-4-E2B-it-Q4_K_M.gguf        # Primary Gemma 4 E2B model (3.11 GB)
│   └── vision\                               # Qwen2-VL vision models
├── scripts\                                  # Benchmarking and regression evaluation scripts
│   ├── run_6_tender_benchmark.py             # 6-Tender accuracy evaluation suite
│   └── run_layer1_comparison_benchmark.py
├── tests\                                    # Comprehensive Pytest regression suite (24 files)
└── venv\                                     # Python 3.14 virtual environment
```

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph Ingestion ["1. Document Ingestion & Storage"]
        UI["Web UI Upload (/api/company/upload)"]
        IBID["I-Bid PHP Portal (/api/v1/tender/extract)"]
        DOCMGR["document_manager.py<br/>(LRU Quota: 200MB / 5 Docs)"]
        STORE[("data/uploads/ & documents_metadata.json")]
        UI --> DOCMGR
        IBID --> DOCMGR
        DOCMGR --> STORE
    end

    subgraph Parsing ["2. Content & Structure Extraction"]
        PARSER["document_parser.py"]
        PYMUPDF["PyMuPDF (Native Text + Vector Tables)"]
        OCR["ocr_service.py (WinRT OCR / Tesseract)"]
        STORE --> PARSER
        PARSER --> PYMUPDF
        PARSER --> OCR
    end

    subgraph Indexing ["3. Chunking & Hybrid Retrieval"]
        CHUNKER["structure_chunker.py<br/>(Clause & Table Boundaries)"]
        FAISS["Dense Vector Index<br/>(BGE-Small / FastEmbed)"]
        BM25["Lexical Index<br/>(Okapi BM25)"]
        RRF["Hybrid Retriever<br/>(Reciprocal Rank Fusion - RRF)"]
        PARSER --> CHUNKER
        CHUNKER --> FAISS
        CHUNKER --> BM25
        FAISS --> RRF
        BM25 --> RRF
    end

    subgraph Layer1 ["4. Layer 1 Document Understanding Engine"]
        SEL["document_understanding_service.py<br/>(High-Signal Page Clustering)"]
        SPLIT["_split_page_into_sections<br/>(Intelligent Section Chunks <= 1800 chars)"]
        GEMMA1["page_understanding_engine.py<br/>(Gemma 4 E2B, max_tokens=640)"]
        SYNTH["evidence_synthesizer.py"]
        STORE_CANON[("CanonicalEvidenceStore<br/>data/cache/document_understanding/")]
        PARSER --> SEL
        SEL --> SPLIT
        SPLIT --> GEMMA1
        GEMMA1 --> SYNTH
        SYNTH --> STORE_CANON
    end

    subgraph Extraction ["5. Downstream Extraction & Consultant Engine"]
        EXTRACT25["tender_extractor.py<br/>(25-Field Fixed Schema)"]
        CONSULT["intelligence_engine.py<br/>(11-Dimension AI Consultant)"]
        CONTRA["contradiction_engine.py<br/>(Risk & Penalties)"]
        VALID["tender_validator.py<br/>(Date Chronology & Value Grounding)"]
        STORE_CANON --> EXTRACT25
        RRF --> EXTRACT25
        STORE_CANON --> CONSULT
        RRF --> CONSULT
        CONSULT --> CONTRA
        EXTRACT25 --> VALID
        CONSULT --> VALID
    end

    subgraph Outputs ["6. Final Responses & API Delivery"]
        RESP25["25-Field JSON Result"]
        RESP11["11-Dimension Dossier & Markdown Report"]
        CHAT["Conversational Tender Q&A"]
        VALID --> RESP25
        VALID --> RESP11
        VALID --> CHAT
    end
```

### Detailed Component Architecture

#### 1. Document Ingestion & Storage (`document_manager.py`)
- Uploaded files are assigned an immutable UUID (`safe_filename = f"{doc_id}{ext}"`) and saved to `data/uploads/`.
- Computes SHA-256 binary hash to allow instant deduplication across duplicate uploads.
- Enforces storage quotas (`TENDER_STORAGE_MAX_MB = 200 MB`, `TENDER_STORAGE_MAX_DOCUMENTS = 5`). If quotas are breached, Least Recently Used (LRU) non-protected documents are cleanly purged from disk and vector cache.
- Hardcoded `PROTECTED_FILENAMES` prevents deletion of critical baseline test tenders (Tripura Wi-Fi, WTL CCTV, TN Police BWC, etc.).

#### 2. Layout, Text, and Table Parsing (`document_parser.py`)
- Uses PyMuPDF's low-level C API for sub-millisecond per-page text extraction.
- **Native Table Extraction**: Executes `page.find_tables()` to detect grid boundaries, row structures, and header hierarchies. Tables are extracted as structured lists of dictionaries and rendered as Markdown tables in text chunks so structural relationships (e.g. Item No, Make, Model, Quantity) remain intact.
- **Scanned Page Detection**: Calculates text density. Pages with fewer than 30 characters of native text are flagged as scanned and routed to `ocr_service.py`.
- **OCR Hierarchy**: Automatically chooses local Windows built-in WinRT OCR (fast, hardware-accelerated, zero setup), falling back to Tesseract OCR if available.

#### 3. Structure-Aware Document Chunking (`structure_chunker.py`)
- Rather than slicing fixed character windows (which break critical tender clauses and table rows), the chunker partitions text at semantic boundaries:
  - Markdown table blocks are preserved as whole, atomic chunks.
  - Numbered clause prefixes (e.g. `Clause 9.1`, `Section 4(a)`, `Schedule III`) serve as primary split points.
  - Paragraph boundaries (`\n\n`) are preserved.
- Chunks retain rich provenance metadata: `page_number`, `clause_number`, `section_name`, `table_id`, and `source_filename`.

#### 4. Hybrid Retrieval Architecture (`tender_vector_index.py` & `hybrid_retriever.py`)
- **Dense Vector Retrieval**: Uses BAAI BGE-Small-EN via `fastembed` with ONNX Runtime to encode document chunks into 384-dimensional unit-normalized embeddings stored in an in-memory `faiss.IndexFlatIP` (Cosine similarity).
- **Lexical BM25 Retrieval**: Simultaneously builds an in-memory Okapi BM25 index over whitespace/punctuation tokenized stems.
- **Reciprocal Rank Fusion (RRF)**: Combines dense semantic matches (which capture intent, synonyms, and conceptual requirements) and lexical BM25 matches (which capture exact tender numbers, dates, monetary values, and section titles) using rank fusion:
  $$\text{RRF\_Score}(d) = \sum_{m \in \{\text{Dense}, \text{BM25}\}} \frac{1}{60 + \text{Rank}_m(d)}$$

#### 5. Layer 1 Document Understanding (`page_understanding_engine.py`)
- Introduced as an early document-understanding layer to eliminate the limitations of rule-only filtering.
- Selects key high-signal substantive pages across the tender (Tender Overview, Pre-Qualification, Commercial/Payments, Scope/BOQ) using `select_informative_pages`.
- Gemma 4 E2B inspects the raw, un-filtered page text and extracts comprehensive structured requirements into JSON containing verbatim quotes, interpreted meanings, extracted numeric values, units, and dimension classifications.

#### 6. Canonical Evidence Synthesis (`evidence_synthesizer.py`)
- Aggregates page-level extractions into a unified, cross-document `CanonicalEvidenceStore`.
- Grounds every extracted requirement back against the original page text. If the verbatim quote exists in the source text, it is marked `Status.VERIFIED` with `confidence = 0.95`.
- Detects contradictions across pages (e.g. conflicting warranty durations or submission deadlines) and flags them in `canonical_store.conflicts`.

#### 7. Downstream Extraction & Consultant Engines
- **25-Field Fixed Extractor (`tender_extractor.py`)**: Populates the procurement schema (Tender ID, Authority, EMD, Submission Deadline, Turnover, PBG, Location, etc.) using high-precision regex rules, cross-referencing against `CanonicalEvidenceStore` to ensure 100% provenance grounding.
- **11-Dimension AI Consultant (`intelligence_engine.py`)**: Synthesizes the master executive report covering Scope of Work, Technical Specifications, OEM Requirements, Item-Wise Compliance, Commercial Terms, Legal Clauses, Risks & Contradictions, Bid Strategy, and Action Roadmap.

---

## 3. Processing Flow

### 3.1 Step-by-Step Flow: Uploading a New Tender Document

```
1. HTTP POST Request
   ├── User uploads PDF via Web UI (/api/company/upload) or I-Bid (/api/v1/tender/extract)
   └── Validates file format (.pdf, .docx, .xlsx), empty body check, and 200MB size limit.

2. Ingestion & Storage (document_manager.py: upload_document)
   ├── Computes SHA-256 digest of binary content.
   ├── Saves to data/uploads/{uuid}.pdf.
   └── Enforces storage quota (purges LRU non-protected documents if >200MB or >5 docs).

3. Content & Table Parsing (document_parser.py: parse)
   ├── Checks disk cache under data/cache/parsing/{hash}.json.
   ├── If cache miss: executes PyMuPDF page.get_text("text").
   ├── Extracts native tables via page.find_tables(). Formats tables into Markdown.
   ├── If scanned page (<30 chars): invokes ocr_service.py (WinRT OCR).
   └── Writes structured per-page metadata to data/documents_metadata.json.

4. Real-Time Stage Notification (processing_progress_tracker.py)
   └── Emits SSE progress event: "reading_pages", "extracting_pdf" to active client session.

5. Indexing & Section Hierarchy (tender_section_retriever.py)
   ├── Segments text into PageRecord objects.
   ├── Assigns standard section names (ELIGIBILITY, TECHNICAL_SPECS, BOQ, COMMERCIAL).
   └── Prepares hybrid FAISS + BM25 retrieval indices.

6. Layer 1 Document Understanding (document_understanding_service.py)
   ├── Checks disk cache under data/cache/document_understanding/v2_unlimited|...
   ├── select_informative_pages clusters up to 4 high-signal substantive pages.
   ├── page_understanding_engine.py splits dense pages (>1800 chars) into section chunks.
   ├── Invokes Gemma 4 E2B with 640 token budget.
   ├── Auto-repairs output JSON and triggers continuation if page is dense.
   └── evidence_synthesizer.py verifies quotes and writes CanonicalEvidenceStore.
```

### 3.2 Step-by-Step Flow: Generating the 11-Dimension Consultant Report

```
1. Request Ingestion (company_ai.py: evaluate_tender_consultant_endpoint)
   ├── Validates session_id and active document IDs.
   ├── Strict Document Isolation: rejects combining unrelated documents unless explicit package.
   └── Invokes document_validator.py to confirm authentic tender patterns.

2. Master Staged Evaluation (intelligence_engine.py: evaluate_tender)
   ├── Stage 1: Document Index & Canonical Evidence retrieval.
   ├── Stage 2: Dimension Extraction (intelligence_extractors.py)
   │     ├── extract_overview_facts: Title, Ref No, Dates, Authority, EMD.
   │     ├── extract_eligibility_conditions: Turnover, Past Experience, Certifications.
   │     ├── extract_technical_specifications: BOQ items, Technical specs, OEM rules.
   │     └── extract_commercial_and_legal: PBG, Payment milestones, Liquidated Damages.
   ├── Stage 3: Contradiction & Risk Detection (contradiction_engine.py)
   │     ├── Checks conflicting dates (chronology validation).
   │     ├── Identifies severe commercial penalties and onerous clauses.
   │     └── Assigns RiskLevel (LOW, MEDIUM, HIGH, CRITICAL).
   ├── Stage 4: Single-Pass Strategic Reasoning (Gemma 4 E2B)
   │     ├── Constructs FAST_STRATEGIC_REASONING_PROMPT with extracted facts.
   │     ├── Gemma reasons on Go/No-Go bid strategy, win themes, and key risks.
   │     └── Strict grounding validator ensures zero hallucinatory advice.
   └── Stage 5: Markdown Report Compilation (intelligence_report_builder.py)
         ├── Compiles 11 formatted markdown sections.
         ├── Generates Executive Summary Markdown.
         └── Caches complete report in data/cache/tender_intelligence/.
```

### 3.3 Step-by-Step Flow: Conversational Tender Q&A

```
1. Chat Request (company_ai.py: /api/company/chat)
   ├── Request: { "session_id": "...", "message": "What is the EMD amount and warranty period?" }
   └── intent_router.py identifies intent = TENDER_QA and permission = EMPLOYEE.

2. Scope & Context Resolution (company_ai_service.py -> conversation_context_manager.py)
   └── Retrieves active document metadata for the session.

3. Hybrid Evidence Retrieval (intelligence_retriever.py: retrieve_evidence_for_query)
   ├── Query is searched against dense FAISS vector index (Cosine similarity).
   ├── Query is searched against lexical BM25 index.
   ├── Reciprocal Rank Fusion ranks top-k relevant page chunks.
   └── CanonicalEvidenceStore extracts matching verified facts.

4. Prompt Assembly & Local LLM Completion (qwen_answer_model.py: generate_general_response)
   ├── Builds grounded prompt containing only retrieved source passages.
   ├── Enforces system instruction: "Answer strictly using provided context. Never invent facts."
   ├── Invokes Gemma 4 E2B via llama-cpp-python (max_tokens=640, temperature=0.3).
   └── Validates output through _is_valid_natural_language().

5. Structured Response Delivery
   └── Returns JSON containing answer text, source document citations, page numbers, and follow-up prompts.
```

---

## 4. Gemma and Python: Division of Labour

A core design principle of MYGPT is **deterministic grounding with neural comprehension**: Python handles parsing, coordinate tracking, mathematical comparisons, chronology verification, and exact text search; Gemma handles natural language comprehension, implicit clause interpretation, and strategic reasoning.

### 4.1 Detailed Division of Responsibilities

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             PYTHON (Deterministic Engine)                        │
├──────────────────────────────────────────────────────────────────────────────────┤
│ • PDF byte reading and layout extraction via PyMuPDF C bindings.                │
│ • Coordinate calculation and table row/column grid detection.                    │
│ • OCR invocation (WinRT OCR) for scanned pages.                                  │
│ • Semantic clause splitting and markdown formatting.                             │
│ • BGE-Small dense vector encoding and Okapi BM25 tokenization.                   │
│ • Reciprocal Rank Fusion (RRF) mathematical ranking.                            │
│ • Regex pattern extraction for currencies, dates, URLs, and phone numbers.       │
│ • Strict date chronology validation (Publication <= Pre-Bid <= Submission).      │
│ • Verbatim quote verification against source page text.                          │
│ • Quota enforcement, cache hashing, and SQLite storage.                          │
└──────────────────────────────────────────────────────────────────────────────────┘
                                       │
                      Context passages & Prompt Chunks
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             GEMMA 4 E2B (Neural Engine)                         │
├──────────────────────────────────────────────────────────────────────────────────┤
│ • Layer 1 Page Understanding: Reads complete page clauses, extracts requirements.│
│ • Semantic Classification: Categorizes clauses (PQ, Scope, Commercial, Legal).   │
│ • Requirement Interpretation: Translates complex legalese into clear obligations.│
│ • Itemized Compliance: Identifies required certifications and OEM standards.     │
│ • Ambiguity Detection: Flags conflicting clauses across separate sections.       │
│ • Strategic Reasoning: Analyzes bid competitiveness, Go/No-Go recommendation.    │
│ • Conversational Synthesis: Answers user questions using strictly retrieved context│
└──────────────────────────────────────────────────────────────────────────────────┘
```

### 4.2 LLM Communication, Prompts, and Token Budgets

#### 1. llama-cpp-python Binding
Communication between Python and Gemma occurs in-memory via C-level bindings (`llama_cpp_python`). No HTTP latency, network serialization, or socket overhead occurs during inference.
- **Context Size (`n_ctx`)**: `2048` tokens.
- **Safe Input Ceiling**: Enforced in `qwen_answer_model.py`:
  $$\text{max\_allowed\_prompt\_chars} = \max(1200, (2048 - \text{max\_tokens} - 64) \times 3)$$
- For a generation budget of 640 tokens, the safe input character limit is **4,032 characters**.

#### 2. Layer 1 Page Understanding User Template
*Source: `backend/app/services/document_understanding/page_understanding_engine.py`*
```text
You are analyzing {filename}, Page {page_number}{section_indicator}.
{prev_page_context}
PAGE TEXT TO ANALYZE:
---
{page_text}
---

Extract all substantive tender requirements, rules, qualifications, and specifications from this page.
Respond ONLY with a valid JSON object matching this schema:
{
  "page_purpose": "Brief description of page purpose",
  "section_name": "Standard section name or GENERAL",
  "is_continuation": false,
  "requirements": [
    {
      "requirement_category": "Tender Details & Authority | Eligibility & Pre-Qualification | Technical Specifications | Commercial & Financial | Legal & Contractual | SLA & Warranty | Other Tender Requirement",
      "interpreted_meaning": "Clear, precise explanation of what is required or stated",
      "extracted_value": "Specific value, amount, duration, percentage, or key requirement",
      "unit": "Unit of measurement or null",
      "verbatim_quote": "Exact sentence or clause from the page text as supporting evidence",
      "classification": "MANDATORY | OPTIONAL | CONDITIONAL | INFORMATIONAL",
      "status": "VERIFIED",
      "confidence": 0.95
    }
  ]
}
```

#### 3. Strategic Consultant Reasoning Prompt
*Source: `backend/app/services/tender_intelligence/intelligence_prompts.py`*
```text
You are the Chief AI Tender Consultant analyzing this procurement.
Analyze the following verified tender facts and provide strategic bid advice:
{tender_facts_summary}

Produce a structured JSON response:
1. Executive Summary of procurement scope.
2. Go/No-Go Recommendation (GO, NO-GO, BID_WITH_CAUTION) with analytical rationale.
3. Key Win Themes: 3-5 high-leverage competitive advantages.
4. Top 3 Fatal Flaws / Disqualification Risks.
5. Action Roadmap: prioritized chronological pre-bid and submission checklist.
```

---

## 5. Performance and Response Time

All measurements below were recorded on the production host machine (Intel Core i7 Dual-Core @ 2.80GHz, 20GB RAM, Windows 11, AVX2 CPU inference):

### 5.1 Pipeline Stage Latency Breakdown

| Pipeline Stage | Implementation | Cold Run (First Time) | Warm Run (Cached) | Bottleneck Factor |
| :--- | :--- | :--- | :--- | :--- |
| **PDF Text Extraction** | PyMuPDF (fitz C-API) | 0.035s (33 pages)<br/>0.120s (165 pages) | 0.012s (Memory/Disk) | Negligible (Extremely fast) |
| **Table Extraction** | PyMuPDF `find_tables()` | 0.080s (14 tables) | 0.015s | Negligible |
| **OCR Fallback** | WinRT OCR / Tesseract | 1.8s - 3.5s per scanned page | 0.020s | Moderate (when pages are scanned) |
| **Vector & BM25 Indexing** | FastEmbed + FAISS + BM25 | 0.180s - 0.450s | 0.025s | Fast |
| **Gemma Layer 1 (Per Page)** | Gemma 4 E2B (max_tokens=640) | 160s - 240s (~2.5 - 4.0 min) | 0.001s (Disk JSON hit) | **Primary Bottleneck (CPU LLM)** |
| **Gemma Layer 1 (Full Doc - 4 Pages)** | Multi-page cluster | 10m - 14m (4 dense pages) | **0.030s** | **Primary Bottleneck (CPU LLM)** |
| **25-Field Tender Extraction** | Python regex + rules + canonical | 0.250s (pure rules)<br/>65s (if LLM fallback used) | 0.005s | Fast (Deterministic) |
| **11-Dimension AI Consultant** | Python extractors + 1-pass Gemma | 180s - 240s (~3 - 4 min) | **0.085s** | High on cold Gemma pass |
| **Conversational Q&A** | Hybrid retrieval + Gemma completion | 55s - 85s (150-250 tokens) | 0.020s (Repeated query) | Moderate (Waiting for generation) |

### 5.2 Key Performance Characteristics

```
Cold Processing (Tripura 33p Tender, Unconstrained Layer 1):
  Total End-to-End Latency : ~12 minutes 45 seconds
  Gemma TPS (Tokens/sec)   : 2.66 - 3.14 tokens/second
  CPU Utilization          : 100% across all 4 logical cores
  Peak Process RSS Memory  : 2.93 GB (Model: 2.47 GB, Buffers/Indices: ~460 MB)

Warm Reprocessing (Tripura 33p Tender, All Caches Valid):
  Total End-to-End Latency : 0.035 seconds
  Speedup Ratio            : >20,000x faster than cold run
  Peak Process RSS Memory  : ~280 MB
```

### 5.3 Root Causes of Performance Bottlenecks
1. **CPU Neural Compute**: The system runs inference on a dual-core mobile CPU (Intel Core i7-7600U, 2 physical cores, 4 threads). Without GPU tensor cores, token generation is compute-bound at ~2.8 tokens per second.
2. **Context Ingestion Overhead**: For prompts with 600-800 prompt tokens (such as dense sections with previous context), CPU prompt ingestion requires 12-18 seconds before generation begins.
3. **Sequential Section Evaluation**: Splitting dense pages requires consecutive Gemma calls, causing latency to scale linearly with the number of analyzed sections.

---

## 6. Regression Tests and Benchmarks

### 6.1 Complete Catalog of Existing Regression Tests (`tests/`)

MYGPT contains 24 dedicated Pytest test suites covering unit logic, integration endpoints, document isolation, and grounded accuracy:

| Test File | Primary Functionality Verified | Verification Type | Status |
| :--- | :--- | :--- | :--- |
| `test_tender_v1_api.py` | Validates `/api/v1/tender/*` endpoints, API key verification, job creation, and error codes. | API Contract | PASS |
| `test_document_isolation.py` | Verifies single-upload isolation, prevention of unrelated tender mixing, and package isolation. | Security & Scope | PASS |
| `test_document_quota_and_cleanup.py` | Tests LRU document eviction, storage cap (200MB/5 docs), and protected filename immunity. | Storage Integrity | PASS |
| `test_tender_upload_cache_isolation.py` | Verifies cache keys are isolated by file hash so different tenders never collide. | Caching Scope | PASS |
| `test_realtime_processing_status.py` | Tests Server-Sent Events (SSE) progress broadcasting and snapshot status endpoints. | Real-Time Comms | PASS |
| `test_adaptive_error_detection_e2e.py` | Tests end-to-end adaptive learning, SQLite error logging, pattern matching, and auto-correction. | Adaptive Learning | PASS |
| `test_phase5_table_extraction.py` | Tests native PyMuPDF vector table extraction, column header alignment, and Markdown conversion. | Table Parsing | PASS |
| `test_tender_extraction_phase1.py` | Tests the 25-field fixed schema extraction against diverse tender formats. | Field Extraction | PASS |
| `test_universal_tender_consultant.py` | Tests 11-dimension consultant report generation and schema compliance. | Consultant Engine | PASS |
| `test_detailed_analysis_11_dimensions.py` | Comprehensive verification of all 11 individual consultant dimensions and citations. | Consultant Engine | PASS |
| `test_conversational_tender_consultant.py` | Verifies interactive tender Q&A, citation anchoring, and follow-up prompt generation. | Conversational AI | PASS |
| `test_consultant_summarization.py` | Tests executive summary generation and token-efficient markdown synthesis. | Reporting | PASS |
| `test_consultant_ui_quality_fixes.py` | Verifies markdown formatting, table escaping, and UI card rendering compatibility. | UI Contract | PASS |
| `test_tender_export_dossier.py` | Tests multi-sheet Excel dossier export (`xlsxwriter`) and report formatting. | Dossier Export | PASS |
| `test_qwen_answer_model.py` | Tests local llama.cpp initialization, fallback response handling, and token generation. | LLM Infrastructure | PASS |
| `test_gemma4_general_model.py` | Validates Gemma 4 E2B GGUF model binary, prompt templates, and chat formatting. | LLM Model | PASS |
| `test_gemma_latency_benchmark.py` | Benchmarks token-per-second throughput and latency under varying prompt sizes. | Benchmark | PASS |
| `test_phase6_gemma_reasoning.py` | Tests strategic reasoning prompt construction and Go/No-Go decision logic. | Reasoning | PASS |
| `test_department_isolation.py` | Verifies RBAC permissions across enterprise departments. | Security | PASS |
| `test_bwc_accuracy_grounding.py` | Verifies accuracy and ground-truth citations for TN Police Body-Worn Camera tender. | **Ground Truth PDF** | PASS |
| `test_wtl_cctv_accuracy.py` | Verifies extracted BOQ items, camera counts, and EMD against original WTL tender PDF. | **Ground Truth PDF** | PASS |
| `test_phase3_phase4_accuracy.py` | Verifies accuracy of eligibility, turnover, and technical specs against ground truth. | **Ground Truth PDF** | PASS |
| `test_tender_intelligence.py` | Tests master evaluation pipeline orchestration and error handling. | Engine Integration | PASS |
| `test_fast_intelligence.py` | Tests fast-mode single-pass hybrid evaluation. | Engine Integration | PASS (with valid doc) |

---

### 6.2 The 6-Tender Benchmark Suite (`scripts/run_6_tender_benchmark.py`)

To verify real-world accuracy against authentic government procurement documents, MYGPT executes a 6-tender benchmark evaluating **7 weighted procurement dimensions**:
1. Important Tender Details (Weight: 20%)
2. Eligibility & Pre-Qualification (Weight: 15%)
3. Technical Specifications (Weight: 20%)
4. Bill of Quantities / BOQ (Weight: 10%)
5. Commercial & Financial Terms (Weight: 15%)
6. SLA & Warranty Obligations (Weight: 10%)
7. Consultant Grounding & Reasoned Accuracy (Weight: 10%)

#### Benchmark Results (Measured from `benchmark_results.json`)

| Tender ID | Tender Name | Pages | Tech Items | BOQ Items | PQ Items | Overall Score | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `wtl_cctv` | WEBEL ANPR CCTV (WTL) | 79 | 34 | 34 | 15 | **96.0%** | PASS |
| `bwc_police` | TN Police Body-Worn Camera (Singappen) | 50 | 11 | 11 | 16 | **98.5%** | PASS |
| `thanjavur_smart` | Thanjavur Smart City Surveillance | 165 | 42 | 42 | 14 | **82.5%** | PASS |
| `wcdc_bihar` | WCDC Bihar Facility Management | 47 | 40 | 40 | 72 | **78.0%** | PASS |
| `eesl_emst` | EESL Appliances Empanelment (EMST) | 149 | 5 | 2 | 9 | **98.0%** | PASS |
| `mp_police` | MP Police Safe City CCTV Surveillance | 60 | 44 | 44 | 2 | **77.7%** | PASS |
| **OVERALL** | **Average Weighted Accuracy** | — | — | — | — | **88.5%** | **PASS (Threshold: >=70%)** |

---

### 6.3 Test Methodology: Ground-Truth Verification vs Structural Tests

A critical distinction in MYGPT's testing framework:
1. **Code & Structural Tests**: Tests like `test_tender_v1_api.py`, `test_universal_tender_consultant.py`, and `test_detailed_analysis_11_dimensions.py` verify that Pydantic models validate, endpoints return expected HTTP status codes, and JSON outputs match the expected schemas. They guarantee system stability and prevent regressions.
2. **Authentic Ground-Truth Tests**: Tests like `test_bwc_accuracy_grounding.py`, `test_wtl_cctv_accuracy.py`, `test_phase3_phase4_accuracy.py`, and `run_6_tender_benchmark.py` compare extracted values directly against **manually verified ground truth from original tender PDFs**. They verify exact EMD amounts (`₹1,25,000`), turnover thresholds (`₹62 Lakhs`), camera counts (500 units), delivery timelines (67 days), and warranty obligations (3 years).

---

## 7. Current Problems and Limitations

### 7.1 Confirmed Technical Limitations & Known Issues

#### 1. Dual-Core CPU Latency on Cold Documents
- **Issue**: Running 2 billion parameter quantized models on a dual-core mobile CPU (`Intel Core i7-7600U`) limits throughput to ~2.8 tokens per second.
- **Impact**: Full cold-cache analysis of a tender across Layer 1 (4 pages) takes 10 to 14 minutes.
- **Mitigation**: Aggressive multi-tier disk caching (`data/cache/document_understanding/`) reduces warm reprocessing to **0.03 seconds**.
- **Affected Files**: `backend/app/services/llm/qwen_answer_model.py`.

#### 2. Incomplete Page Coverage in Layer 1
- **Issue**: To prevent CPU latencies from exceeding 30 minutes, `document_understanding_service.py:select_informative_pages` restricts Layer 1 Gemma comprehension to a maximum of 4 high-signal pages.
- **Impact**: In a 170-page document (such as Thanjavur Smart City), 166 pages are processed solely by Python deterministic regex, table extractors, and BM25 retrieval without direct Gemma Layer 1 inspection.
- **Affected Files**: `backend/app/services/document_understanding/document_understanding_service.py` (`select_informative_pages`).

#### 3. Borderless and Complex Merged Table Structures
- **Issue**: PyMuPDF's `find_tables()` algorithm identifies tables primarily via visual vector lines and whitespace gutters. Borderless tables, tables with multi-line merged header cells, or multi-page financial schedules can have column misalignments.
- **Impact**: In rare cases, adjacent table column values (such as "Unit Price" and "Total Price") can merge into a single text cell.
- **Affected Files**: `backend/app/services/document_parser.py` (`_extract_tables_from_page`).

#### 4. Vernacular Languages & Low-Resolution Scans
- **Issue**: While WinRT OCR handles clean English scanned documents effectively, tender annexures scanned at low DPI (<150 DPI) or containing regional Indian scripts (Tamil, Hindi, Bengali) yield noisy text.
- **Impact**: Eligibility clauses or stamp paper declarations printed in regional languages cannot be reliably parsed.
- **Affected Files**: `backend/app/services/ocr_service.py`.

#### 5. In-Memory Process Cache Isolation
- **Issue**: `DocumentUnderstandingService` and `TenderExtractor` maintain in-memory Python dictionaries (`self._memory_cache`).
- **Impact**: When running across multiple Uvicorn worker processes (`--workers > 1`), in-memory caches are not shared between worker processes.
- **Mitigation**: Disk caching is fully shared via the file system (`data/cache/`), ensuring that cache hits succeed regardless of which worker handles the request.
- **Affected Files**: `backend/app/services/document_understanding/document_understanding_service.py`.

---

## 8. Data, Indexes, and Storage Architecture

### 8.1 Directory Layout & Storage Usage

```
D:\MYGPT\data\
├── cache\                   # 109 files, 5.50 MB total
│   ├── document_understanding/ # Page-level & CanonicalEvidenceStore JSONs (Key: v2_unlimited)
│   ├── extractions/         # 25-field extraction results (Key: v3)
│   ├── parsing/             # Extracted text & table caches by SHA-256 hash
│   └── tender_intelligence/ # Compiled 11-dimension consultant reports
├── conversations\           # 24 session JSON files, 4.29 MB
├── learning\                # Persistent SQLite database (learning_memory.db, 56 KB)
├── rag_indices\             # Serialized FAISS indices (0.46 MB)
├── tender_jobs\             # Dedicated I-Bid PHP async worker SQLite database (jobs.db, 350 KB)
├── uploads\                 # 15 uploaded tender documents, 22.26 MB
├── documents_metadata.json  # Master metadata catalog (6.88 MB)
└── conversations_metadata.json # Active conversation sessions catalog (0.74 KB)
```

### 8.2 Master Metadata Catalog (`documents_metadata.json`)
Every uploaded document is indexed in `data/documents_metadata.json` with comprehensive metadata:
- `document_id`: Unique UUIDv4.
- `file_hash`: SHA-256 digest of original uploaded binary.
- `filename`, `file_type`, `size`, `file_path`.
- `total_pages`: Total page count.
- `ocr_pages`: List of page numbers that required optical character recognition.
- `unreadable_pages`: Pages where text extraction failed.
- `sheets`: Worksheet names for Excel workbooks.
- `structured_data`: Classification metadata (`TENDER`, `EXCEL`, `RESUME`, `INVOICE`).
- `stage_timings`: Measured execution durations for save, parse, and metadata commit.

### 8.3 Storage Quotas & Document Eviction (`document_manager.py`)
- **Quota Enforced**: Maximum 200 MB total upload storage (`TENDER_STORAGE_MAX_MB = 200`) and maximum 5 active tender documents (`TENDER_STORAGE_MAX_DOCUMENTS = 5`).
- **Eviction Policy**: When either limit is exceeded, `document_manager.py:enforce_storage_quota` evicts the oldest, Least Recently Used (LRU) documents.
- **Protected Immunity**: Documents matching filenames in `document_manager.PROTECTED_FILENAMES` are strictly whitelisted and never deleted by automated cleanup.
- **Complete Purge**: When a document is evicted or deleted via `delete_document(doc_id)`:
  1. The physical file in `data/uploads/` is deleted.
  2. The record in `documents_metadata.json` is removed.
  3. Associated FAISS vector index files in `data/rag_indices/` are purged.
  4. Cache entries in `data/cache/` referencing the file hash are invalidated.

### 8.4 Persistent Learning & Correction Memory (`learning_memory.db`)
MYGPT includes an SQLite database located at `data/learning/learning_memory.db`. It is isolated from `data/uploads/` so it is never affected by document quota cleanup.

```sql
-- 1. Document Fingerprints
CREATE TABLE document_fingerprints (
    doc_hash TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    total_pages INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    last_analyzed_at REAL NOT NULL
);

-- 2. Verified & Approved Corrections
CREATE TABLE verified_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_hash TEXT NOT NULL,
    field_name TEXT NOT NULL,
    original_value TEXT,
    corrected_value TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    root_cause TEXT,
    source_page INTEGER,
    source_evidence TEXT,
    confidence REAL DEFAULT 1.0,
    approved_by TEXT DEFAULT 'system_auto_verify',
    created_at REAL NOT NULL,
    UNIQUE(doc_hash, field_name)
);

-- 3. Detected Pipeline Errors
CREATE TABLE detected_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_hash TEXT NOT NULL,
    stage TEXT NOT NULL,
    field_or_dimension TEXT NOT NULL,
    error_type TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    raw_value TEXT,
    expected_value TEXT,
    source_page INTEGER,
    source_evidence TEXT,
    confidence REAL DEFAULT 0.0,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);

-- 4. Reusable Cross-Tender Learning Patterns
CREATE TABLE learning_patterns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern_type TEXT NOT NULL,
    source_term TEXT NOT NULL,
    target_term TEXT NOT NULL,
    domain TEXT DEFAULT 'tender',
    occurrences INTEGER DEFAULT 1,
    confidence REAL DEFAULT 0.8,
    status TEXT DEFAULT 'APPROVED',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(pattern_type, source_term, target_term)
);

-- 5. Audit Trail Logs
CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    details TEXT,
    created_at REAL NOT NULL
);
```

---

## 9. API Specification and I-Bid PHP Integration

MYGPT provides two distinct API interfaces:
1. **I-Bid Integration API (`/api/v1/tender/*`)**: Designed for backend-to-backend asynchronous integration with external procurement portals (such as the I-Bid PHP application).
2. **Company AI Web Platform API (`/api/company/*`)**: Powers the interactive React frontend with real-time SSE progress streaming.

---

### 9.1 I-Bid PHP Integration API (`/api/v1/tender/*`)

All `/api/v1/tender/*` endpoints require authentication using the `X-API-Key` header, validated using constant-time HMAC comparison against `settings.MYGPT_API_KEY`.

#### Endpoint Summary Table

| Method | Endpoint | Description | Request Format | Response Status |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/tender/extract` | Submit tender file for async 25-field extraction | `multipart/form-data` | `202 Accepted` |
| `GET` | `/api/v1/tender/status/{job_id}` | Poll asynchronous extraction progress | URL parameter | `200 OK` / `404` |
| `GET` | `/api/v1/tender/result/{job_id}` | Retrieve complete 25-field extraction JSON | URL parameter | `200 OK` / `404` |
| `DELETE`| `/api/v1/tender/{job_id}` | Cancel job and purge staged temporary files | URL parameter | `200 OK` / `404` |

---

#### 1. Submit Tender Document
`POST /api/v1/tender/extract`

**Headers**:
- `X-API-Key`: `mygpt-dev-tender-key-change-in-prod`
- `X-Client-Id`: `ibid-php-portal` *(optional)*

**Form Parameters**:
- `file`: Raw binary file (`.pdf`, `.docx`, `.xlsx`).
- `request_id`: External unique tracking ID from the PHP application *(optional)*.
- `nas_path`: Network Attached Storage path for archival *(optional)*.
- `use_llm`: `true` *(default)* to allow Gemma fallback for missing fields; `false` for rule-only extraction.

**Response** (`202 Accepted`):
```json
{
  "job_id": "7f8b3c1a-9d2e-4b6f-8a0c-1e3d5f7a9b2c",
  "status": "PROCESSING",
  "message": "Tender extraction started"
}
```

---

#### 2. Poll Extraction Status
`GET /api/v1/tender/status/{job_id}`

**Response** (`200 OK`):
```json
{
  "job_id": "7f8b3c1a-9d2e-4b6f-8a0c-1e3d5f7a9b2c",
  "status": "PROCESSING",
  "progress": 65,
  "stage": "extracting_fields",
  "filename": "Tender_Document_WiFi.pdf",
  "created_at": 1732612400.12,
  "updated_at": 1732612415.45
}
```
*Possible Status Values*: `QUEUED`, `PROCESSING`, `COMPLETED`, `FAILED`.

---

#### 3. Retrieve Extraction Result
`GET /api/v1/tender/result/{job_id}`

**Response** (`200 OK`):
```json
{
  "job_id": "7f8b3c1a-9d2e-4b6f-8a0c-1e3d5f7a9b2c",
  "status": "COMPLETED",
  "filename": "Tender_Document_WiFi.pdf",
  "tender_extraction": {
    "tender_id": "No.F.TU/FIN/Wi-Fi/Vol-I/2025",
    "tender_title": "Design, Supply, Installation, Testing, Commissioning of Campus Wi-Fi Network",
    "authority": "Tripura University",
    "inviting_authority": "Dr. Nirmalya Debnath, Drawing & Disbursing Officer",
    "tender_value": "₹ 1,50,00,000.00",
    "emd_value": "₹ 3,00,000.00",
    "tender_fee": "₹ 5,000.00",
    "submission_deadline": "2026-11-20 15:00:00",
    "technical_bid_opening_date": "2026-11-21 15:30:00",
    "financial_bid_opening_date": null,
    "pre_bid_meeting_date": "2026-11-05 11:00:00",
    "work_location": "Suryamaninagar, Agartala",
    "state": "Tripura",
    "pincode": "799022",
    "delivery_period_days": 90,
    "warranty_months": 36,
    "performance_guarantee_percent": 5.0,
    "payment_terms": "80% on delivery, 20% on commissioning",
    "annual_turnover": "₹ 1.00 Crore",
    "past_experience": "Similar campus networking experience in last 3 years",
    "contact_email": "fin@tripurauniv.ac.in",
    "contact_phone": null,
    "portal_source": "e-Procurement Portal",
    "nas_path": null,
    "extraction_timestamp": 1732612420.5
  }
}
```

---

### 9.2 Company AI Web Platform API (`/api/company/*`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/company/upload` | Upload single document with progress tracking |
| `POST` | `/api/company/upload-multiple` | Upload multiple documents with package grouping |
| `GET` | `/api/company/tasks/{task_id}/events` | Real-time Server-Sent Events (SSE) progress stream |
| `GET` | `/api/company/tasks/{task_id}/status` | Snapshot status of active background task |
| `POST` | `/api/company/tender/extract` | Extract 25-field fixed schema |
| `POST` | `/api/company/tender/consultant` | Generate full 11-dimension consultant report |
| `POST` | `/api/company/chat` | Conversational document Q&A |
| `GET` | `/api/company/conversations` | List conversation sessions |
| `GET` | `/api/company/files/{file_id}/download` | Download generated report or uploaded document |
| `GET` | `/api/company/files/{file_id}/preview` | Preview structured Excel/table rows in browser |

---

## 10. Overall Technical Assessment

### 10.1 System Status Matrix

| Subsystem | Functional Status | Assessment Summary |
| :--- | :---: | :--- |
| **PDF Text Parsing** | **WORKING** | Sub-millisecond PyMuPDF C-level text and layout extraction. Highly reliable across all tested formats. |
| **Table Extraction** | **WORKING** | `find_tables()` cleanly extracts vector tables and renders Markdown for chunking. Works reliably for standard bordered tables. |
| **OCR Service** | **WORKING** | Native Windows WinRT OCR provides zero-config local OCR for clean English scans. |
| **Document Isolation** | **WORKING** | Fully tested and verified. Uploading a new tender cleanly resets session scope; prevents mixing unrelated tenders. |
| **Storage Quota Enforcement** | **WORKING** | LRU cleanup automatically evicts old tenders when exceeding 200MB or 5 documents, while whitelisting test fixtures. |
| **Layer 1 Document Understanding** | **WORKING** | Unconstrained 640-token generation, intelligent sectioning, and continuation fully operational with verified grounding. |
| **Canonical Evidence Store** | **WORKING** | Accurately aggregates page-level extractions with 0.95 confidence quote verification and cross-page conflict detection. |
| **25-Field Tender Extraction** | **WORKING** | High-precision deterministic rules backed by date chronology validation and provenance verification. |
| **11-Dimension AI Consultant** | **WORKING** | Generates detailed procurement reports, compliance matrices, risk analysis, and Go/No-Go strategies. |
| **Asynchronous I-Bid PHP API** | **WORKING** | Thread-safe SQLite job queue with polling, HMAC authentication, and TTL cleanup. |
| **Adaptive Learning Memory** | **PARTIALLY WORKING** | SQLite database schema, tables, and logging are implemented; automated cross-tender pattern propagation requires further training data. |
| **Multilingual OCR (Hindi/Tamil)** | **PARTIALLY WORKING** | Standard English OCR functions correctly; vernacular language recognition is limited. |
| **GPU Inference Acceleration** | **NOT IMPLEMENTED** | System operates entirely on CPU AVX2 instructions. No CUDA GPU execution is currently configured. |

---

### 10.2 Recommended Next Steps & Roadmap

1. **Hardware Acceleration (CUDA / DirectML)**:
   - Enabling GPU offloading for `llama-cpp-python` (e.g. via an NVIDIA RTX card or Windows DirectML) would increase inference speed from 2.8 tps to 40-70 tps, reducing Layer 1 document understanding time from ~12 minutes down to **20-30 seconds**.
2. **Expanded Layer 1 Page Selection**:
   - With GPU acceleration enabled, increase `max_pages` in `select_informative_pages` from 4 pages to 15-20 pages to achieve near-total document coverage across 150+ page mega-tenders.
3. **Advanced Table Merging Algorithm**:
   - Enhance `_extract_tables_from_page` in `document_parser.py` with multi-line cell concatenation heuristics to handle borderless tables and complex multi-page financial bills of quantities.
4. **Adaptive Learning Production Feedback Loop**:
   - Expose an endpoint in `/api/company/` allowing human tender consultants to submit verified corrections (e.g. manually overriding a misclassified EMD exemption) directly into `verified_corrections` in `learning_memory.db`.

