"""Thread-safe persistent SQLite memory for MYGPT Adaptive Learning.

Stores approved corrections, detected errors, cross-tender patterns, and audit logs.
Located in 'data/learning/learning_memory.db' which is explicitly isolated from
'data/uploads/' so it is never touched by document LRU quota cleanup.
"""

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional
from loguru import logger

LEARNING_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "data", "learning")
)
DB_PATH = os.path.join(LEARNING_DATA_DIR, "learning_memory.db")


class LearningMemory:
    """Manages persistent adaptive learning records and audit logs."""

    _instance: Optional["LearningMemory"] = None
    _lock = threading.RLock()

    def __new__(cls) -> "LearningMemory":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super(LearningMemory, cls).__new__(cls)
                    cls._instance._init_db()
        return cls._instance

    def _connect(self) -> sqlite3.Connection:
        os.makedirs(LEARNING_DATA_DIR, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Initializes tables for document fingerprints, corrections, errors, and patterns."""
        with self._lock:
            conn = self._connect()
            try:
                # 1. Document Fingerprints
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS document_fingerprints (
                        doc_hash TEXT PRIMARY KEY,
                        filename TEXT NOT NULL,
                        total_pages INTEGER DEFAULT 0,
                        created_at REAL NOT NULL,
                        last_analyzed_at REAL NOT NULL
                    )
                    """
                )

                # 2. Verified & Approved Corrections
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS verified_corrections (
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
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_corrections_hash ON verified_corrections(doc_hash)"
                )

                # 3. Detected Pipeline Errors
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS detected_errors (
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
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_errors_hash ON detected_errors(doc_hash)"
                )

                # 4. Reusable Cross-Tender Learning Patterns (e.g. terminology mappings)
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS learning_patterns (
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
                    )
                    """
                )

                # 5. Audit Trail Logs
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS learning_audit_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        doc_hash TEXT,
                        action TEXT NOT NULL,
                        entity_type TEXT NOT NULL,
                        entity_key TEXT NOT NULL,
                        details_json TEXT,
                        timestamp REAL NOT NULL
                    )
                    """
                )
                conn.commit()
                logger.info(f"[LEARNING_MEMORY] Initialized persistent SQLite store at {DB_PATH}")
            finally:
                conn.close()

    def register_document(self, doc_hash: str, filename: str, total_pages: int) -> None:
        """Saves or updates document fingerprint timestamp."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO document_fingerprints (doc_hash, filename, total_pages, created_at, last_analyzed_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(doc_hash) DO UPDATE SET
                        filename = excluded.filename,
                        total_pages = excluded.total_pages,
                        last_analyzed_at = excluded.last_analyzed_at
                    """,
                    (doc_hash, filename, total_pages, now, now),
                )
                conn.commit()
            finally:
                conn.close()

    def get_verified_corrections(self, doc_hash: str) -> Dict[str, Dict[str, Any]]:
        """Returns previously verified corrections for same-document learning."""
        corrections: Dict[str, Dict[str, Any]] = {}
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM verified_corrections WHERE doc_hash = ?",
                    (doc_hash,),
                ).fetchall()
                for r in rows:
                    corrections[r["field_name"]] = dict(r)
            finally:
                conn.close()
        return corrections

    def save_correction(
        self,
        doc_hash: str,
        field_name: str,
        original_value: str,
        corrected_value: str,
        status: str,
        reason: str,
        root_cause: str,
        source_page: Optional[int],
        source_evidence: Optional[str],
        confidence: float = 1.0,
        approved_by: str = "system_auto_verify",
    ) -> None:
        """Upserts a verified correction into memory."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO verified_corrections (
                        doc_hash, field_name, original_value, corrected_value,
                        status, reason, root_cause, source_page, source_evidence,
                        confidence, approved_by, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(doc_hash, field_name) DO UPDATE SET
                        corrected_value = excluded.corrected_value,
                        status = excluded.status,
                        reason = excluded.reason,
                        root_cause = excluded.root_cause,
                        source_page = excluded.source_page,
                        source_evidence = excluded.source_evidence,
                        confidence = excluded.confidence,
                        created_at = excluded.created_at
                    """,
                    (
                        doc_hash,
                        field_name,
                        original_value,
                        corrected_value,
                        status,
                        reason,
                        root_cause,
                        source_page,
                        source_evidence,
                        confidence,
                        approved_by,
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def log_detected_error(
        self,
        doc_hash: str,
        stage: str,
        field_or_dimension: str,
        error_type: str,
        root_cause: str,
        raw_value: Optional[str],
        expected_value: Optional[str],
        source_page: Optional[int],
        source_evidence: Optional[str],
        confidence: float,
        status: str,
    ) -> None:
        """Persists a detected error into the database."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO detected_errors (
                        doc_hash, stage, field_or_dimension, error_type, root_cause,
                        raw_value, expected_value, source_page, source_evidence,
                        confidence, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_hash,
                        stage,
                        field_or_dimension,
                        error_type,
                        root_cause,
                        raw_value,
                        expected_value,
                        source_page,
                        source_evidence,
                        confidence,
                        status,
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def record_learning_pattern(
        self,
        pattern_type: str,
        source_term: str,
        target_term: str,
        domain: str = "tender",
    ) -> None:
        """Learns or reinforces a cross-tender pattern (e.g. terminology expansion)."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO learning_patterns (
                        pattern_type, source_term, target_term, domain,
                        occurrences, confidence, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 1, 0.85, 'APPROVED', ?, ?)
                    ON CONFLICT(pattern_type, source_term, target_term) DO UPDATE SET
                        occurrences = occurrences + 1,
                        confidence = MIN(1.0, confidence + 0.05),
                        updated_at = excluded.updated_at
                    """,
                    (pattern_type, source_term.lower(), target_term.lower(), domain, now, now),
                )
                conn.commit()
            finally:
                conn.close()

    def get_active_patterns(self, pattern_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Returns all approved learning patterns."""
        with self._lock:
            conn = self._connect()
            try:
                if pattern_type:
                    rows = conn.execute(
                        "SELECT * FROM learning_patterns WHERE status = 'APPROVED' AND pattern_type = ? ORDER BY occurrences DESC",
                        (pattern_type,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM learning_patterns WHERE status = 'APPROVED' ORDER BY occurrences DESC"
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def log_audit(
        self,
        doc_hash: str,
        action: str,
        entity_type: str,
        entity_key: str,
        details: Dict[str, Any],
    ) -> None:
        """Appends an immutable entry to the learning audit log."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO learning_audit_logs (doc_hash, action, entity_type, entity_key, details_json, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (doc_hash, action, entity_type, entity_key, json.dumps(details, ensure_ascii=False), now),
                )
                conn.commit()
            finally:
                conn.close()


learning_memory = LearningMemory()

