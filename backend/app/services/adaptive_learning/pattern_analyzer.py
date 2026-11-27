"""Pattern Analyzer for cross-tender reusable technical knowledge learning.

Discovers terminology mappings, query expansion candidates, and table patterns
from verified extraction failures across different tenders without modifying
production source code files.
"""

from typing import Any, Dict, List, Set
from loguru import logger
from .learning_memory import learning_memory

# Default verified terminology patterns
DEFAULT_TERMINOLOGY_PATTERNS = [
    ("EMD", "Earnest Money Deposit"),
    ("EMD", "Bid Security"),
    ("Bid Security", "Earnest Money"),
    ("PBG", "Performance Bank Guarantee"),
    ("PBG", "Performance Security"),
    ("LD", "Liquidated Damages"),
    ("LD", "Delay Penalty"),
    ("BOQ", "Bill of Quantities"),
    ("BOQ", "Schedule of Quantities"),
    ("ATC", "Additional Terms and Conditions"),
    ("SLA", "Service Level Agreement"),
]


class PatternAnalyzer:
    """Discovers and provides reusable cross-tender terminology and retrieval expansions."""

    def __init__(self) -> None:
        self._init_defaults()

    def _init_defaults(self) -> None:
        """Seeds default verified terminology patterns if not already registered."""
        for src, tgt in DEFAULT_TERMINOLOGY_PATTERNS:
            try:
                learning_memory.record_learning_pattern(
                    pattern_type="terminology_expansion",
                    source_term=src,
                    target_term=tgt,
                    domain="tender",
                )
            except Exception:
                pass

    def get_query_expansions(self, term: str) -> List[str]:
        """Returns verified expansion synonyms for a given search query or keyword."""
        term_lower = term.lower()
        patterns = learning_memory.get_active_patterns(pattern_type="terminology_expansion")
        expansions: Set[str] = set()

        for p in patterns:
            src = p["source_term"]
            tgt = p["target_term"]
            if src in term_lower:
                expansions.add(tgt)
            elif tgt in term_lower:
                expansions.add(src)

        return list(expansions)


pattern_analyzer = PatternAnalyzer()

