from __future__ import annotations

# Thin re-export facade — all implementations live in loctran.extract
from loctran.extract import (  # noqa: F401
    _extract_digital_words_pdfium,
    _get_pdfplumber,
    merge_words,
)
