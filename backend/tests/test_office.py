"""Unit tests for native Office encryption (msoffcrypto).

Run from the repository root:

    backend/.venv/bin/python -m unittest discover -s backend/tests
"""
from __future__ import annotations

import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx  # noqa: E402
import officecrypto  # noqa: E402


def _plain_docx() -> bytes:
    document = docx.Document()
    document.add_paragraph("Mwandishi office test")
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


class OfficeCryptoTests(unittest.TestCase):
    def test_round_trip(self):
        raw = _plain_docx()
        encrypted = officecrypto.encrypt_office(raw, "officepw")
        self.assertTrue(officecrypto.is_office_encrypted(encrypted))
        self.assertEqual(officecrypto.decrypt_office(encrypted, "officepw"), raw)

    def test_inspect_reports_agile(self):
        encrypted = officecrypto.encrypt_office(_plain_docx(), "pw")
        info = officecrypto.inspect_office(encrypted)
        self.assertTrue(info["encrypted"])
        self.assertTrue(info["needsPassword"])
        self.assertIn("Agile", info["method"])
        self.assertEqual(info["keyBits"], 256)

    def test_wrong_password(self):
        encrypted = officecrypto.encrypt_office(_plain_docx(), "right")
        with self.assertRaises(officecrypto.OfficeCryptoError):
            officecrypto.decrypt_office(encrypted, "wrong")

    def test_requires_password(self):
        with self.assertRaises(officecrypto.OfficeCryptoError):
            officecrypto.encrypt_office(_plain_docx(), "")

    def test_plain_file_is_not_encrypted(self):
        raw = _plain_docx()
        self.assertFalse(officecrypto.is_office_encrypted(raw))
        self.assertFalse(officecrypto.inspect_office(raw)["encrypted"])


if __name__ == "__main__":
    unittest.main()
