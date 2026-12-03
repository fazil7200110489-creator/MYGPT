"""MYGPT Tender Factsheet Service Package.

Generates a 12-section Bank of Baroda-style Tender Factsheet and PDF
from existing 11-Dimension Tender Intelligence and 25-Field extraction results.
"""

from backend.app.services.factsheet.factsheet_service import factsheet_service

__all__ = ["factsheet_service"]

