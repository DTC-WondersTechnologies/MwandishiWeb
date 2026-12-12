"""Unit tests for the universal ``.mwenc`` container and file inspection.

Run from the repository root:

    backend/.venv/bin/python -m unittest discover -s backend/tests
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import container  # noqa: E402
import filetypes  # noqa: E402


class ContainerRoundTripTests(unittest.TestCase):
    def test_round_trip_text(self):
        raw = b"Hello Mwandishi! " * 500
        blob = container.encrypt_bytes(raw, "notes.txt", "correct horse")
        self.assertTrue(blob.startswith(container.MAGIC))
        out, name, mime = container.decrypt_bytes(blob, "correct horse")
        self.assertEqual(out, raw)
        self.assertEqual(name, "notes.txt")
        self.assertEqual(mime, "text/plain")

    def test_round_trip_across_chunk_boundary(self):
        raw = bytes(range(256)) * ((container.CHUNK_SIZE // 256) + 2)
        blob = container.encrypt_bytes(raw, "blob.bin", "pw")
        out, _name, _mime = container.decrypt_bytes(blob, "pw")
        self.assertEqual(out, raw)

    def test_wrong_password(self):
        blob = container.encrypt_bytes(b"secret", "secret.txt", "right")
        with self.assertRaises(container.ContainerError):
            container.decrypt_bytes(blob, "wrong")

    def test_requires_password(self):
        with self.assertRaises(container.ContainerError):
            container.encrypt_bytes(b"data", "a.txt", "")

    def test_rejects_empty_file(self):
        with self.assertRaises(container.ContainerError):
            container.encrypt_bytes(b"", "empty.txt", "pw")

    def test_tampered_ciphertext_fails(self):
        blob = bytearray(container.encrypt_bytes(b"payload", "a.txt", "pw"))
        blob[-1] ^= 0x01
        with self.assertRaises(container.ContainerError):
            container.decrypt_bytes(bytes(blob), "pw")

    def test_inspect_does_not_need_password(self):
        blob = container.encrypt_bytes(b"abc", "report.docx", "pw")
        info = container.inspect_container(blob)
        self.assertTrue(info["encrypted"])
        self.assertTrue(info["needsPassword"])
        self.assertEqual(info["method"], "AES-256-GCM")
        self.assertEqual(info["originalName"], "report.docx")
        self.assertEqual(info["originalSize"], 3)


class FileTypeInspectionTests(unittest.TestCase):
    def test_plain_file_offers_container_only(self):
        info = filetypes.inspect_bytes(b"hello", "notes.txt")
        self.assertEqual(info["kind"], "text")
        self.assertFalse(info["encrypted"])
        self.assertEqual(info["modes"], ["container-aes256-gcm"])

    def test_pdf_offers_native_and_container(self):
        import pymupdf as fitz

        doc = fitz.open()
        doc.new_page()
        pdf = doc.tobytes()
        doc.close()

        info = filetypes.inspect_bytes(pdf, "doc.pdf")
        self.assertEqual(info["kind"], "pdf")
        self.assertFalse(info["encrypted"])
        self.assertIn("pdf-aes256", info["modes"])
        self.assertIn("container-aes256-gcm", info["modes"])

    def test_container_is_recognised(self):
        blob = container.encrypt_bytes(b"data", "photo.jpg", "pw")
        info = filetypes.inspect_bytes(blob, "photo.jpg.mwenc")
        self.assertEqual(info["kind"], "mwenc")
        self.assertTrue(info["canDecrypt"])
        self.assertEqual(info["decryptMode"], "container-password")
        self.assertEqual(info["originalName"], "photo.jpg")
        self.assertEqual(info["modes"], [])

    def test_jpeg_magic_detected(self):
        raw = b"\xff\xd8\xff\xe0" + b"\x00" * 32
        info = filetypes.inspect_bytes(raw, "photo.bin")
        self.assertEqual(info["kind"], "image")
        self.assertEqual(info["mime"], "image/jpeg")


if __name__ == "__main__":
    unittest.main()
