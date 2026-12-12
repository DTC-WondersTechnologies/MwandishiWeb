"""Fast unit tests for the OCR text/limit helpers (no model inference).

Run from the repository root:

    backend/.venv/bin/python -m unittest discover -s backend/tests
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ocr  # noqa: E402


class NormalizeTextTests(unittest.TestCase):
    def test_collapses_blank_runs(self):
        self.assertEqual(ocr._normalize_text("a\n\n\n\nb"), "a\n\nb")

    def test_trims_and_normalizes_spaces(self):
        self.assertEqual(ocr._normalize_text("  Hello   world \r\n"), "Hello world")


class GroupLinesTests(unittest.TestCase):
    def test_groups_rows_top_to_bottom(self):
        lines = [
            {"text": "Hello", "x": 10, "y": 10, "h": 20, "confidence": 0.9},
            {"text": "World", "x": 100, "y": 12, "h": 20, "confidence": 0.9},
            {"text": "Second", "x": 10, "y": 60, "h": 20, "confidence": 0.9},
        ]
        self.assertEqual(ocr._group_lines_to_text(lines, 200), "Hello World\nSecond")

    def test_cjk_joined_without_spaces(self):
        lines = [
            {"text": "你好", "x": 10, "y": 10, "h": 20, "confidence": 0.9},
            {"text": "世界", "x": 60, "y": 11, "h": 20, "confidence": 0.9},
        ]
        self.assertEqual(ocr._group_lines_to_text(lines, 200), "你好世界")


class ValidationTests(unittest.TestCase):
    def test_mode_validation(self):
        self.assertEqual(ocr._validate_mode("RAW"), "raw")
        with self.assertRaises(ocr.OcrError):
            ocr._validate_mode("bogus")

    def test_lang_alias(self):
        self.assertEqual(ocr._normalize_lang("eng+swa"), ocr.DEFAULT_LANG)
        self.assertEqual(ocr._normalize_lang(None), ocr.DEFAULT_LANG)
        with self.assertRaises(ocr.OcrError):
            ocr._normalize_lang("klingon")

    def test_int_param(self):
        self.assertEqual(ocr._int_param("", "x", 7), 7)
        self.assertEqual(ocr._int_param("3", "x", 7), 3)
        with self.assertRaises(ocr.OcrError):
            ocr._int_param("abc", "x", 7)

    def test_pdf_magic_byte_check(self):
        with self.assertRaises(ocr.OcrError):
            ocr._open_pdf(b"not a pdf")
        with self.assertRaises(ocr.OcrError):
            ocr._open_pdf(b"")


if __name__ == "__main__":
    unittest.main()
