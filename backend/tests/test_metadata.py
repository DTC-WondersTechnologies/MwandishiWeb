"""Unit tests for the metadata reader/editor.

Run from the repository root:

    backend/.venv/bin/python -m unittest discover -s backend/tests
"""
from __future__ import annotations

import gzip
import io
import os
import struct
import sys
import tarfile
import unittest
import warnings
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx  # noqa: E402
import metadata  # noqa: E402
import pymupdf as fitz  # noqa: E402
from PIL import Image, ExifTags  # noqa: E402


def _pdf(title: str = "Old", author: str = "Alice") -> bytes:
    doc = fitz.open()
    doc.new_page()
    doc.set_metadata({"title": title, "author": author})
    raw = doc.tobytes()
    doc.close()
    return raw


def _jpeg(artist: str = "Bob") -> bytes:
    img = Image.new("RGB", (20, 20))
    exif = img.getexif()
    exif[ExifTags.Base.Artist] = artist
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _docx(title: str = "Old title", author: str = "Carol") -> bytes:
    document = docx.Document()
    document.core_properties.title = title
    document.core_properties.author = author
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


class PdfMetadataTests(unittest.TestCase):
    def test_reads_fields(self):
        report = metadata.read_metadata(_pdf(), "doc.pdf")
        self.assertEqual(report["kind"], "pdf")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["title"], "Old")
        self.assertEqual(values["author"], "Alice")
        self.assertTrue(report["canEdit"])
        self.assertIn("identity", report["sensitive"])

    def test_edits_fields(self):
        out, name, mime = metadata.write_metadata(_pdf(), "doc.pdf", {"title": "New", "author": ""})
        self.assertEqual(mime, "application/pdf")
        self.assertEqual(name, "doc-metadata.pdf")
        values = {f["key"]: f["value"] for f in metadata.read_metadata(out, name)["fields"]}
        self.assertEqual(values["title"], "New")
        self.assertEqual(values["author"], "")

    def test_strips_all(self):
        out, _n, _m = metadata.write_metadata(_pdf(), "doc.pdf", {}, strip=True)
        values = {f["key"]: f["value"] for f in metadata.read_metadata(out, "x.pdf")["fields"]}
        self.assertEqual(values["title"], "")
        self.assertEqual(values["author"], "")


class ImageMetadataTests(unittest.TestCase):
    def test_reads_exif(self):
        report = metadata.read_metadata(_jpeg(), "pic.jpg")
        self.assertEqual(report["kind"], "image")
        self.assertIn("artist", report["editable"])
        self.assertTrue(any(f["key"] == "Artist" for f in report["fields"]))

    def test_edits_artist(self):
        out, _name, mime = metadata.write_metadata(_jpeg(), "pic.jpg", {"artist": "New Artist"})
        self.assertEqual(mime, "image/jpeg")
        exif = Image.open(io.BytesIO(out)).getexif()
        self.assertEqual(exif.get(ExifTags.Base.Artist), "New Artist")

    def test_strips_exif(self):
        out, _n, _m = metadata.write_metadata(_jpeg(), "pic.jpg", {}, strip=True)
        exif = Image.open(io.BytesIO(out)).getexif()
        self.assertNotIn(ExifTags.Base.Artist, exif)


def _exif_jpeg() -> bytes:
    from PIL.TiffImagePlugin import IFDRational

    img = Image.new("RGB", (64, 48), (10, 20, 30))
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "TestMake"
    exif[ExifTags.Base.Model] = "TestModel"
    exif[ExifTags.Base.DateTime] = "2026:12:13 19:57:04"
    sub = exif.get_ifd(ExifTags.IFD.Exif)
    sub[ExifTags.Base.DateTimeOriginal] = "2026:12:13 19:57:04"
    sub[ExifTags.Base.ExposureTime] = IFDRational(1, 120)
    sub[ExifTags.Base.FNumber] = IFDRational(18, 10)
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[1] = "N"
    gps[2] = (IFDRational(6, 1), IFDRational(48, 1), IFDRational(0, 1))
    gps[3] = "E"
    gps[4] = (IFDRational(39, 1), IFDRational(0, 1), IFDRational(0, 1))
    gps[6] = IFDRational(50, 1)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


class ImageExifTests(unittest.TestCase):
    def test_nested_exif_and_gps_are_decoded(self):
        report = metadata.read_metadata(_exif_jpeg(), "photo.jpg")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["Make"], "TestMake")
        self.assertEqual(values["Model"], "TestModel")
        self.assertEqual(values["DateTimeOriginal"], "2026:12:13 19:57:04")
        self.assertEqual(values["ExposureTime"], "1/120 s")
        self.assertEqual(values["FNumber"], "f/1.8")
        self.assertAlmostEqual(float(values["gpsLatitude"]), 6.8, places=4)
        self.assertAlmostEqual(float(values["gpsLongitude"]), 39.0, places=4)
        self.assertEqual(values["gpsAltitude"], "50.0 m")
        self.assertIn("gps", report["sensitive"])
        self.assertIn("dates", report["sensitive"])
        self.assertIn("device", report["sensitive"])

    def test_stripped_image_says_so(self):
        img = Image.new("RGB", (20, 20))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        report = metadata.read_metadata(buf.getvalue(), "clean.jpg")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["exif"], "none found")
        self.assertTrue(report.get("notes"))


class OfficeMetadataTests(unittest.TestCase):
    def test_reads_core_properties(self):
        report = metadata.read_metadata(_docx(), "a.docx")
        self.assertEqual(report["kind"], "ooxml")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["title"], "Old title")
        self.assertEqual(values["creator"], "Carol")

    def test_edits_core_properties(self):
        out, _n, _m = metadata.write_metadata(_docx(), "a.docx", {"title": "New title", "creator": "Dave"})
        values = {f["key"]: f["value"] for f in metadata.read_metadata(out, "a.docx")["fields"]}
        self.assertEqual(values["title"], "New title")
        self.assertEqual(values["creator"], "Dave")

    def test_strips_core_properties(self):
        out, _n, _m = metadata.write_metadata(_docx(), "a.docx", {}, strip=True)
        values = {f["key"]: f["value"] for f in metadata.read_metadata(out, "a.docx")["fields"]}
        self.assertNotIn("New title", values.values())
        self.assertEqual(values.get("title"), None)


def _box(typ: bytes, payload: bytes) -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + typ + payload


def _mp4() -> bytes:
    ftyp = _box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2")
    mvhd = _box(b"mvhd", b"\x00" * 4 + (0).to_bytes(4, "big") + (0).to_bytes(4, "big")
                + (1000).to_bytes(4, "big") + (5000).to_bytes(4, "big"))
    title = _box(b"\xa9nam", _box(b"data", b"\x00\x00\x00\x01\x00\x00\x00\x00" + b"My video"))
    meta = _box(b"meta", b"\x00\x00\x00\x00" + _box(b"ilst", title))
    return ftyp + _box(b"moov", mvhd + _box(b"udta", meta))


class VideoMetadataTests(unittest.TestCase):
    def test_reads_mp4(self):
        report = metadata.read_metadata(_mp4(), "clip.mp4")
        self.assertEqual(report["kind"], "video")
        self.assertEqual(report["mime"], "video/mp4")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["duration"], "5.0 s")
        self.assertEqual(values["\xa9nam"], "My video")

    def test_video_is_read_only(self):
        report = metadata.read_metadata(_mp4(), "clip.mp4")
        self.assertFalse(report["canEdit"])
        self.assertFalse(report["canStrip"])


class FileFactTests(unittest.TestCase):
    def test_every_report_starts_with_file_facts(self):
        report = metadata.read_metadata(_pdf(), "doc.pdf", 1764500000000)
        pairs = [(f["group"], f["key"]) for f in report["fields"]]
        self.assertEqual(pairs[:2], [("File", "name"), ("File", "size")])
        self.assertIn(("File", "fileModified"), pairs)

    def test_size_shows_mb_and_gb(self):
        report = metadata.read_metadata(b"x" * 3237270, "clip.bin")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["size"], "3.1 MB (0.003 GB)")

    def test_unknown_type_reports_detected_kind(self):
        report = metadata.read_metadata(b"not a known format at all", "notes.bin")
        self.assertEqual(report["kind"], "file")
        self.assertIn("application/octet-stream", report["mime"])

    def test_wav_is_classified_as_audio(self):
        report = metadata.read_metadata(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 24, "clip.wav")
        self.assertEqual(report["kind"], "audio")
        self.assertEqual(report["mime"], "audio/wav")


class HiddenContentTests(unittest.TestCase):
    def test_pdf_trailing_data_flagged(self):
        report = metadata.read_metadata(_pdf() + b"SECRET", "doc.pdf")
        keys = {f["key"] for f in report["fields"]}
        self.assertIn("trailingData", keys)
        self.assertIn("hidden", report["sensitive"])


def _csv() -> bytes:
    return ("\ufeffemail,phone,amount\r\n"
            "a@example.com,0712000000,10\r\n"
            "b@example.com,0713000000,20\r\n").encode("utf-8")


class TextMetadataTests(unittest.TestCase):
    def test_csv_structure_is_reported(self):
        report = metadata.read_metadata(_csv(), "sales.csv")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["mime"], "text/csv")
        self.assertEqual(values["columns"], 3)
        self.assertEqual(values["rows"], 2)
        self.assertEqual(values["delimiter"], "Comma")
        self.assertEqual(values["encoding"], "UTF-8 with BOM")
        self.assertEqual(values["lineEndings"], "CRLF")
        self.assertEqual(values["header"], "email, phone, amount")

    def test_csv_personal_columns_are_noted(self):
        report = metadata.read_metadata(_csv(), "sales.csv")
        self.assertTrue(any("personal data" in note for note in report.get("notes", [])))

    def test_plain_text_counts_lines(self):
        report = metadata.read_metadata(b"first\nsecond\n", "notes.txt")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["lines"], 2)
        self.assertEqual(values["characters"], 13)
        self.assertEqual(values["lineEndings"], "LF")

    def test_tab_separated_file(self):
        report = metadata.read_metadata(b"a\tb\n1\t2\n", "data.tsv")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["delimiter"], "Tab")
        self.assertEqual(values["columns"], 2)


def _dirty_csv() -> bytes:
    return ("id,email,amount,date\r\n"
            "1,a@example.com,10,2026-01-05\r\n"
            "2,=cmd|calc,20,2026-03-05\r\n"
            "3,+1,30,2026-02-05,extra\r\n").encode("utf-8")


class CsvDetailTests(unittest.TestCase):
    def test_schema_types_and_date_range(self):
        report = metadata.read_metadata(_dirty_csv(), "sales.csv")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertIn("date", values["columnTypes"])
        self.assertIn("integer", values["columnTypes"])
        self.assertEqual(values["dateRange"], "date: 2026-01-05 to 2026-03-05")

    def test_integrity_warnings(self):
        report = metadata.read_metadata(_dirty_csv(), "sales.csv")
        joined = " ".join(report["warnings"])
        self.assertIn("different number of fields", joined)
        self.assertIn("formula character", joined)

    def test_structural_fields(self):
        report = metadata.read_metadata(_dirty_csv(), "sales.csv")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["totalCells"], 17)
        self.assertEqual(values["finalNewline"], "Yes")
        self.assertEqual(len(values["sha256"]), 64)
        self.assertEqual(values["quoteCharacter"], '"')
        self.assertEqual(values["escapeCharacter"], "None")

    def test_personal_and_duplicate_columns_noted(self):
        report = metadata.read_metadata(_dirty_csv(), "sales.csv")
        notes = " ".join(report.get("notes", []))
        self.assertIn("personal data", notes)
        duplicate = metadata.read_metadata(b"a,a,b\n1,2,3\n", "dup.csv")
        self.assertIn("Duplicate column names", " ".join(duplicate.get("notes", [])))

    def test_encoding_damage_warned(self):
        report = metadata.read_metadata("bad,row\n1,ok\ufffd\n".encode("utf-8"), "bad.csv")
        self.assertIn("replacement character", " ".join(report["warnings"]))


def _zip(extra: bytes = b"") -> bytes:
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("docs/readme.txt", "hello " * 100)
            archive.writestr("img/photo.jpg", b"\xff\xd8\xff" * 50)
            archive.writestr("../evil.sh", "echo hi")
            archive.writestr("dup.txt", "a")
            archive.writestr("dup.txt", "b")
            archive.comment = b"test archive"
    return buf.getvalue() + extra


class ArchiveMetadataTests(unittest.TestCase):
    def test_zip_structure(self):
        report = metadata.read_metadata(_zip(), "bundle.zip")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["kind"], "archive")
        self.assertEqual(report["mime"], "application/zip")
        self.assertEqual(values["entries"], 5)
        self.assertTrue(values["compression"].startswith("Deflate"))
        self.assertIn("txt x3", values["fileTypes"])
        self.assertEqual(values["archiveComment"], "test archive")
        self.assertEqual(values["encryptedEntries"], "None")
        self.assertTrue(values["firstEntries"].startswith("docs/readme.txt"))

    def test_zip_warns_about_unsafe_paths_and_hidden_data(self):
        report = metadata.read_metadata(_zip(b"SECRET"), "bundle.zip")
        joined = " ".join(report["warnings"])
        self.assertIn("unsafe paths", joined)
        self.assertIn("end of the file", joined)
        self.assertIn("hidden", report["sensitive"])
        self.assertIn("Duplicate entry names", " ".join(report.get("notes", [])))

    def test_jar_is_recognised(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
        report = metadata.read_metadata(buf.getvalue(), "app.jar")
        self.assertEqual(report["mime"], "application/java-archive")
        self.assertIn("JAR", {f["value"] for f in report["fields"] if f["key"] == "format"}.pop())

    def test_gzip_stream(self):
        payload = gzip.compress(b"hello world\n" * 10)
        report = metadata.read_metadata(payload, "notes.txt.gz")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["kind"], "archive")
        self.assertEqual(report["mime"], "application/gzip")
        self.assertEqual(values["uncompressedSize"], "120 bytes")
        self.assertTrue(values["ratio"].endswith(":1"))

    def test_tar_archive(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as archive:
            data = b"payload" * 10
            info = tarfile.TarInfo("data/file.txt")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        report = metadata.read_metadata(buf.getvalue(), "bundle.tar")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["mime"], "application/x-tar")
        self.assertEqual(values["entries"], 1)
        self.assertEqual(values["firstEntries"], "data/file.txt")


def _elf() -> bytes:
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2  # 64-bit
    header[5] = 1  # little-endian
    header[6] = 1
    struct.pack_into("<HHIQQQIHHHHHH", header, 16,
                     2, 62, 1, 0x401000, 0, 0, 0, 64, 56, 0, 64, 0, 0)
    return bytes(header)


def _pe() -> bytes:
    data = bytearray(0x400)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x40)
    data[0x40:0x44] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", data, 0x44,
                     0x8664, 1, 0x5F5E1000, 0, 0, 0xF0, 0x22)
    optional = 0x58
    struct.pack_into("<H", data, optional, 0x20B)
    data[optional + 2] = 14
    struct.pack_into("<I", data, optional + 16, 0x1000)
    struct.pack_into("<Q", data, optional + 24, 0x140000000)
    struct.pack_into("<H", data, optional + 68, 3)
    struct.pack_into("<I", data, optional + 108, 16)
    section = optional + 0xF0
    data[section:section + 8] = b".text\x00\x00\x00"
    struct.pack_into("<IIII", data, section + 8, 0x100, 0x1000, 0x200, 0x200)
    return bytes(data) + b"OVERLAY"


def _macho() -> bytes:
    return struct.pack("<IIIIIIII", 0xFEEDFACF, 0x01000007, 3, 2, 0, 0, 0, 0)


class ExecutableMetadataTests(unittest.TestCase):
    def test_elf_binary(self):
        report = metadata.read_metadata(_elf(), "prog")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["kind"], "executable")
        self.assertEqual(report["mime"], "application/x-executable")
        self.assertIn("ELF 64-bit", values["format"])
        self.assertEqual(values["architecture"], "x86-64")
        self.assertEqual(values["entryPoint"], "0x401000")
        self.assertEqual(values["bitness"], "64-bit")

    def test_pe_binary(self):
        report = metadata.read_metadata(_pe(), "setup.exe")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["kind"], "executable")
        self.assertIn("PE32+", values["format"])
        self.assertEqual(values["architecture"], "x86-64")
        self.assertEqual(values["subsystem"], "Console")
        self.assertEqual(values["sections"], 1)
        self.assertEqual(values["sectionNames"], ".text")
        self.assertEqual(values["dotnet"], "No")
        self.assertEqual(values["signature"], "None")
        self.assertIn("end of the file", " ".join(report["warnings"]))

    def test_macho_binary(self):
        report = metadata.read_metadata(_macho(), "tool")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["mime"], "application/x-mach-binary")
        self.assertEqual(values["architecture"], "x86-64")
        self.assertIn("Mach-O", values["format"])

    def test_dos_executable_without_pe(self):
        report = metadata.read_metadata(b"MZ" + b"\x00" * 100, "old.exe")
        self.assertEqual(report["kind"], "executable")
        self.assertTrue(any("DOS-style" in note for note in report.get("notes", [])))

    def test_shell_script_interpreter(self):
        report = metadata.read_metadata(b"#!/bin/sh\necho hi\n", "run.sh")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["interpreter"], "/bin/sh")
        self.assertIn("Shell script", values["format"])


class CodeMetadataTests(unittest.TestCase):
    def test_python_structure(self):
        source = chr(10).join([
            "#!/usr/bin/env python3",
            "# SPDX-License-Identifier: MIT",
            "import os",
            "from flask import Flask",
            "",
            "def main():",
            "    return 1",
            "",
            "class App:",
            "    pass",
        ])
        report = metadata.read_metadata(source.encode("utf-8"), "tool.py")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(report["kind"], "document")
        self.assertEqual(report["mime"], "text/x-python")
        self.assertEqual(values["format"], "Python source")
        self.assertEqual(values["commentLines"], 2)
        self.assertEqual(values["blankLines"], 2)
        self.assertEqual(values["indentation"], "4 space(s)")
        self.assertIn("os", values["imports"])
        self.assertIn("flask", values["imports"])
        self.assertIn("1 function", values["definitions"])
        self.assertIn("1 class", values["definitions"])
        self.assertEqual(values["license"], "SPDX MIT")
        self.assertEqual(values["interpreter"], "/usr/bin/env")

    def test_mixed_indentation_is_warned(self):
        source = "def f():" + chr(10) + chr(9) + "pass" + chr(10) + "    pass"
        report = metadata.read_metadata(source.encode("utf-8"), "mix.py")
        self.assertIn("tabs and spaces", " ".join(report["warnings"]))

    def test_hardcoded_credentials_are_not_revealed(self):
        secret = "sk_live_abcdef1234567890"
        source = "API_KEY = '" + secret + "'" + chr(10) + "password = 'hunter2hunter2'"
        report = metadata.read_metadata(source.encode("utf-8"), "leak.py")
        joined = " ".join(report["warnings"])
        self.assertIn("hardcoded credentials", joined)
        for field in report["fields"]:
            self.assertNotIn(secret, str(field["value"]))

    def test_private_key_is_warned(self):
        source = "key = " + "-----BEGIN RSA PRIVATE KEY-----"
        report = metadata.read_metadata(source.encode("utf-8"), "key.py")
        self.assertIn("private key", " ".join(report["warnings"]))

    def test_minified_script_is_noted(self):
        payload = "function a(b){return b+1}" * 400
        report = metadata.read_metadata(payload.encode("utf-8"), "app.min.js")
        self.assertIn("minified", " ".join(report.get("notes", [])).lower())

    def test_json_structure(self):
        report = metadata.read_metadata(b'{"a": 1, "b": [1, 2]}', "data.json")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["jsonState"], "Valid object with 2 top-level key(s)")
        broken = metadata.read_metadata(b'{"a": 1,}', "broken.json")
        values = {f["key"]: f["value"] for f in broken["fields"]}
        self.assertIn("Not valid", values["jsonState"])

    def test_xml_structure(self):
        report = metadata.read_metadata(b"<rss><channel/><item/></rss>", "feed.xml")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertIn("root <rss>", values["xmlState"])

    def test_source_mime_types(self):
        cases = {
            "main.go": "text/x-go",
            "lib.rs": "text/x-rust",
            "app.ts": "text/typescript",
            "index.jsx": "text/jsx",
            "Main.java": "text/x-java",
        }
        for name, expected in cases.items():
            report = metadata.read_metadata((name + " body").encode("utf-8"), name)
            self.assertEqual(report["mime"], expected, name)

    def test_go_import_block(self):
        source = "package main" + chr(10) + "import (" + chr(10) + chr(9) + '"fmt"' + chr(10) + chr(9) + '"os"' + chr(10) + ")"
        report = metadata.read_metadata(source.encode("utf-8"), "main.go")
        values = {f["key"]: f["value"] for f in report["fields"]}
        self.assertEqual(values["imports"], "fmt, os")


class EditorFieldsTests(unittest.TestCase):
    def test_pdf_always_exposes_editable_fields(self):
        report = metadata.read_metadata(_pdf(), "doc.pdf")
        keys = [f["key"] for f in report["editableFields"]]
        self.assertEqual(keys, ["title", "author", "subject", "keywords", "creator", "producer"])
        self.assertTrue(all(f["editable"] for f in report["editableFields"]))
        self.assertEqual(report["editableFields"][0]["value"], "Old")

    def test_image_without_exif_can_still_be_edited(self):
        image = Image.new("RGB", (10, 10), "blue")
        buf = io.BytesIO()
        image.save(buf, format="JPEG")
        report = metadata.read_metadata(buf.getvalue(), "blank.jpg")
        editable = {f["key"]: f for f in report["editableFields"]}
        self.assertEqual(set(editable), {"description", "artist", "copyright", "software"})
        self.assertEqual(editable["artist"]["value"], "")
        out, _n, _m = metadata.write_metadata(buf.getvalue(), "blank.jpg", {"artist": "Someone"})
        again = metadata.read_metadata(out, "blank.jpg")
        values = {f["key"]: f["value"] for f in again["editableFields"]}
        self.assertEqual(values["artist"], "Someone")

    def test_ooxml_exposes_missing_properties(self):
        report = metadata.read_metadata(_docx(), "a.docx")
        editable = {f["key"]: f["value"] for f in report["editableFields"]}
        self.assertEqual(editable["subject"], "")
        self.assertEqual(editable["title"], "Old title")
        out, name, _m = metadata.write_metadata(_docx(), "a.docx", {"subject": "S"})
        values = {f["key"]: f["value"] for f in metadata.read_metadata(out, name)["editableFields"]}
        self.assertEqual(values["subject"], "S")

    def test_repeated_writes_do_not_stack_suffix(self):
        out, name, _m = metadata.write_metadata(_pdf(), "doc.pdf", {"title": "One"})
        self.assertEqual(name, "doc-metadata.pdf")
        _again, name2, _m = metadata.write_metadata(out, name, {"title": "Two"})
        self.assertEqual(name2, "doc-metadata.pdf")


class ValidationTests(unittest.TestCase):
    def test_rejects_empty(self):
        with self.assertRaises(metadata.MetadataError):
            metadata.read_metadata(b"", "empty")

    def test_rejects_noop_write(self):
        with self.assertRaises(metadata.MetadataError):
            metadata.write_metadata(_pdf(), "doc.pdf", {}, strip=False)


if __name__ == "__main__":
    unittest.main()
