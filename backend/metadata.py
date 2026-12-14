"""Metadata reader and editor for Mwandishi Studio.

One engine serves both Metadata tools:

- **Deep Viewer** (``read_metadata``): extracts every readable field from a
  file and flags privacy-sensitive ones.
- **The Editor** (``write_metadata``): updates or removes metadata and returns
  a rewritten file.

Supported formats:

| Format | Read | Edit | Strip |
|---|---|---|---|
| PDF | /Info dict + XMP presence | title, author, subject, keywords, creator, producer | yes |
| Images (JPEG/PNG/TIFF/WEBP) | EXIF + technical info | description, artist, copyright, software | yes |
| OOXML (DOCX/XLSX/PPTX) | core/app properties | title, creator, subject, keywords, description, lastModifiedBy | yes |
| MP4 / MOV | boxes (ftyp, mvhd, tkhd, hdlr, stsd, ilst) | no | no |
| MKV / WebM | EBML Info and Tags | no | no |
| Anything else | identity, size and MIME only | no | no |

Passwords are never involved and metadata values are never logged.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import re
import struct
import tarfile
import xml.etree.ElementTree as ElementTree
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.etree import ElementTree as ET

import pymupdf as fitz
from PIL import ExifTags, Image

MAX_BYTES = 25 * 1024 * 1024

PDF_EDITABLE = ("title", "author", "subject", "keywords", "creator", "producer")

_IMAGE_EDITABLE = {
    "description": ExifTags.Base.ImageDescription,
    "artist": ExifTags.Base.Artist,
    "copyright": ExifTags.Base.Copyright,
    "software": ExifTags.Base.Software,
}

_OOXML_NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}

_OOXML_EDITABLE = {
    "title": ("dc", "title"),
    "creator": ("dc", "creator"),
    "subject": ("dc", "subject"),
    "keywords": ("cp", "keywords"),
    "description": ("dc", "description"),
    "lastModifiedBy": ("cp", "lastModifiedBy"),
}

# key -> (label, group) for the editor, independent of what the file contains
_PDF_EDITABLE_INFO = (
    ("title", "Title", "Document"),
    ("author", "Author", "Author & Identity"),
    ("subject", "Subject", "Document"),
    ("keywords", "Keywords", "Document"),
    ("creator", "Creator", "Author & Identity"),
    ("producer", "Producer / software", "Creation & History"),
)
_IMAGE_EDITABLE_INFO = {
    "description": ("Description", "Document"),
    "artist": ("Artist", "Author & Identity"),
    "copyright": ("Copyright", "Author & Identity"),
    "software": ("Software", "Technical"),
}
_OOXML_EDITABLE_INFO = {
    "title": ("Title", "Document"),
    "creator": ("Author", "Author & Identity"),
    "subject": ("Subject", "Document"),
    "keywords": ("Keywords", "Document"),
    "description": ("Description", "Document"),
    "lastModifiedBy": ("Last modified by", "Author & Identity"),
}

_IMAGE_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "TIFF": "image/tiff",
    "WEBP": "image/webp",
}


class MetadataError(ValueError):
    """Raised for unsupported files, invalid edits or unreadable metadata."""


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #

def _check(raw: bytes) -> None:
    if not raw:
        raise MetadataError("Empty file.")
    if len(raw) > MAX_BYTES:
        raise MetadataError("File is too large (max 25 MB).")


def _human(value: Any) -> Any:
    """Make a metadata value JSON-safe and short enough to display."""
    if isinstance(value, bytes):
        if len(value) <= 64:
            try:
                text = value.decode("utf-8").strip("\x00")
                if text.isprintable():
                    return text
            except UnicodeDecodeError:
                pass
        return f"<{len(value)} bytes>"
    if isinstance(value, (tuple, list)):
        return ", ".join(str(v) for v in value[:8])
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    text = str(value)
    return text if len(text) <= 300 else text[:297] + "…"


_SENSITIVE = {
    "gps": ("gps", "location", "latitude", "longitude", "altitude", "xyz"),
    "identity": ("author", "artist", "creator", "copyright", "owner", "email", "rights", "lastmodifiedby", "contact"),
    "device_serial": ("serialnumber", "bodyserialnumber", "lensserialnumber", "internalserialnumber", "serial"),
    "device": ("make", "model", "lensmodel", "software", "hostcomputer"),
    "dates": ("datetimeoriginal", "datetime", "createdate", "modifydate", "creationdate", "moddate", "dateutc", "creation_time"),
    "hidden": ("trailingdata",),
    "network": ("embeddedurl", "url", "uri", "webstatement"),
}

# Which display group a sensitive field belongs to.
_GROUP_BY_SENSITIVE = {
    "gps": "Location",
    "identity": "Author & Identity",
    "dates": "Creation & History",
    "device": "Device",
    "device_serial": "Device",
    "hidden": "Hidden Content",
    "network": "Structural",
}


def _sensitive(key: str) -> Optional[str]:
    low = key.lower()
    for category, words in _SENSITIVE.items():
        if any(word in low for word in words):
            return category
    return None


def _field(group: str, key: str, label: str, value: Any, editable: bool = False) -> Dict[str, Any]:
    return {
        "group": group,
        "key": key,
        "label": label,
        "value": _human(value),
        "editable": editable,
        "sensitive": _sensitive(key),
    }


def _finish(kind: str, mime: str, size: int, fields: List[Dict[str, Any]],
            editable: List[str], can_edit: bool, can_strip: bool,
            extra: Optional[Dict[str, Any]] = None,
            extra_warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    sensitive: Dict[str, List[str]] = {}
    for f in fields:
        if f["sensitive"]:
            sensitive.setdefault(f["sensitive"], []).append(f["key"])

    warnings: List[str] = []
    if "gps" in sensitive:
        warnings.append("Location data found. This can reveal where the file was made.")
    if "identity" in sensitive:
        warnings.append("Author or rights information found. It can be linked to a person or organisation.")
    if "device" in sensitive or "device_serial" in sensitive:
        warnings.append("Device details found. They can link files to the same device.")
    if "dates" in sensitive:
        warnings.append("Timestamps found. They can reveal when the file was created or edited.")
    if "hidden" in sensitive:
        warnings.append("Unexpected data was found after the end of the file. It may hide content.")
    if "network" in sensitive:
        warnings.append("Embedded URLs found. They may reveal internal hosts or online identities.")
    if extra_warnings:
        warnings.extend(extra_warnings)

    return {
        "kind": kind,
        "mime": mime,
        "size": size,
        "fields": fields,
        "sensitive": sensitive,
        "warnings": warnings,
        "editable": editable,
        "canEdit": can_edit,
        "canStrip": can_strip,
        **(extra or {}),
    }


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #

def _read_pdf(raw: bytes, name: str) -> Dict[str, Any]:
    doc = fitz.open(stream=raw, filetype="pdf")
    try:
        info = doc.metadata or {}
        fields: List[Dict[str, Any]] = [
            _field("Document", key, key.capitalize(), info.get(key, ""), editable=True)
            for key in ("title", "subject", "keywords")
        ]
        for key in ("author", "creator"):
            fields.append(_field("Author & Identity", key, key.capitalize(), info.get(key, ""), editable=True))
        fields.append(_field("Creation & History", "producer", "Producer / software", info.get("producer", ""), editable=True))
        for key in ("creationDate", "modDate", "trapped"):
            if info.get(key):
                fields.append(_field("Creation & History", key, key.capitalize(), info[key]))

        fields.append(_field("Technical", "pageCount", "Pages", doc.page_count))
        version = (info.get("format") or "").replace("PDF ", "") or None

        try:
            if doc.get_xml_metadata():
                fields.append(_field("Structural", "xmp", "XMP metadata", "present"))
        except Exception:  # noqa: BLE001
            pass
        try:
            _kind, value = doc.xref_get_key(-1, "ID")
            if value and value != "null":
                fields.append(_field("Structural", "documentId", "Document ID", value[:120]))
        except Exception:  # noqa: BLE001
            pass
        try:
            embedded = doc.embfile_count()
            if embedded:
                fields.append(_field("Structural", "embeddedFiles", "Embedded files", embedded))
        except Exception:  # noqa: BLE001
            pass

        appended = _trailing_bytes(raw, "pdf")
        if appended:
            fields.append(_field("Hidden Content", "trailingData", "Data after end of file", f"{appended} bytes"))
        for url in _urls_from(fields):
            fields.append(_field("Structural", "embeddedUrl", "Embedded URL", url))

        editable_fields = [
            _field(group, key, label, info.get(key, ""), editable=True)
            for key, label, group in _PDF_EDITABLE_INFO
        ]
        extra: Dict[str, Any] = {"editableFields": editable_fields}
        if version:
            extra["pdfVersion"] = version
        return _finish(
            "pdf", "application/pdf", len(raw), fields,
            editable=list(PDF_EDITABLE), can_edit=True, can_strip=True,
            extra=extra,
        )
    finally:
        doc.close()


def _write_pdf(raw: bytes, updates: Dict[str, str], strip: bool) -> bytes:
    doc = fitz.open(stream=raw, filetype="pdf")
    try:
        if strip:
            doc.set_metadata({})
            try:
                doc.del_xml_metadata()
            except Exception:  # noqa: BLE001
                pass
        else:
            current = dict(doc.metadata or {})
            for key, value in updates.items():
                if key in PDF_EDITABLE:
                    current[key] = str(value)
            doc.set_metadata({k: current.get(k, "") for k in (
                "title", "author", "subject", "keywords", "creator", "producer",
                "creationDate", "modDate", "trapped",
            )})
        return doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #

_ORIENTATION = {
    1: "Normal",
    2: "Mirrored horizontally",
    3: "Rotated 180 degrees",
    4: "Mirrored vertically",
    5: "Mirrored, then rotated 90 degrees clockwise",
    6: "Rotated 90 degrees clockwise",
    7: "Mirrored, then rotated 90 degrees anticlockwise",
    8: "Rotated 90 degrees anticlockwise",
}

_IMAGE_LABELS = {
    "Make": "Camera make",
    "Model": "Camera model",
    "LensMake": "Lens make",
    "LensModel": "Lens",
    "SerialNumber": "Camera serial number",
    "BodySerialNumber": "Camera serial number",
    "LensSerialNumber": "Lens serial number",
    "DateTime": "Date modified (EXIF)",
    "DateTimeOriginal": "Date taken",
    "DateTimeDigitized": "Date digitised",
    "OffsetTime": "Time zone",
    "OffsetTimeOriginal": "Time zone (taken)",
    "ExposureTime": "Exposure time",
    "FNumber": "Aperture",
    "ISOSpeedRatings": "ISO",
    "PhotographicSensitivity": "ISO",
    "FocalLength": "Focal length",
    "FocalLengthIn35mmFilm": "Focal length (35 mm)",
    "ExifImageWidth": "EXIF width",
    "ExifImageHeight": "EXIF height",
    "Orientation": "Orientation",
    "Flash": "Flash",
    "WhiteBalance": "White balance",
    "ExposureProgram": "Exposure program",
    "MeteringMode": "Metering mode",
    "ExposureMode": "Exposure mode",
    "SceneCaptureType": "Scene type",
    "Software": "Software",
    "Artist": "Artist",
    "Copyright": "Copyright",
    "ImageDescription": "Description",
    "UserComment": "User comment",
    "XResolution": "Horizontal resolution",
    "YResolution": "Vertical resolution",
    "ResolutionUnit": "Resolution unit",
    "GPSLatitudeRef": "Latitude reference",
    "GPSLongitudeRef": "Longitude reference",
    "GPSAltitudeRef": "Altitude reference",
    "GPSDateStamp": "GPS date",
    "GPSTimeStamp": "GPS time",
    "GPSSpeed": "GPS speed",
    "GPSImgDirection": "GPS direction",
    "GPSProcessingMethod": "GPS method",
}


def _exif_text(label: str, value: Any) -> Any:
    """Render an EXIF tag the way a person reads it."""
    try:
        if label == "ExposureTime":
            seconds = float(value)
            if 0 < seconds < 1:
                return f"1/{round(1 / seconds)} s"
            return f"{seconds:g} s"
        if label == "FNumber":
            return f"f/{float(value):g}"
        if label == "FocalLength":
            return f"{float(value):g} mm"
        if label in ("ISOSpeedRatings", "PhotographicSensitivity"):
            return f"ISO {int(value)}"
        if label == "Orientation":
            return _ORIENTATION.get(int(value), str(value))
        if label == "Flash":
            return "Fired" if int(value) & 1 else "Did not fire"
        if label in ("ExifVersion", "FlashpixVersion") and isinstance(value, bytes):
            return value.decode("ascii", "replace")
        if label == "UserComment" and isinstance(value, bytes):
            text = value
            for prefix in (b"ASCII\x00\x00\x00", b"UNICODE\x00", b"\x00" * 8):
                if text.startswith(prefix):
                    text = text[len(prefix):]
                    break
            decoded = text.decode("utf-8", "replace").strip("\x00").strip()
            if decoded:
                return decoded
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    return _human(value)


def _gps_decimal(value: Any, ref: Any) -> Optional[str]:
    """Turn (degrees, minutes, seconds) plus a hemisphere into decimal degrees."""
    try:
        if isinstance(value, (int, float)):
            decimal = float(value)
        else:
            degrees, minutes, seconds = (float(part) for part in value)
            decimal = degrees + minutes / 60.0 + seconds / 3600.0
    except (TypeError, ValueError):
        return None
    ref = str(ref or "").strip().upper().rstrip("\x00")
    if ref in ("S", "W"):
        decimal = -decimal
    return f"{decimal:.6f}"


def _gps_entries(gps: Dict[int, Any]) -> List[Tuple[str, str, str, Any]]:
    entries: List[Tuple[str, str, str, Any]] = []
    latitude = _gps_decimal(gps.get(2), gps.get(1))
    longitude = _gps_decimal(gps.get(4), gps.get(3))
    if latitude is not None:
        entries.append(("Location", "gpsLatitude", "Latitude", latitude))
    if longitude is not None:
        entries.append(("Location", "gpsLongitude", "Longitude", longitude))
    altitude = gps.get(6)
    if altitude is not None:
        reference = gps.get(5)
        if isinstance(reference, bytes):
            reference = reference[0] if reference else 0
        try:
            metres = float(altitude)
            if int(reference or 0) == 1:
                metres = -metres
            entries.append(("Location", "gpsAltitude", "Altitude", f"{metres:.1f} m"))
        except (TypeError, ValueError):
            pass
    stamp = []
    date = gps.get(29)
    clock = gps.get(7)
    if date:
        try:
            year, month, day = (int(float(part)) for part in date)
            stamp.append(f"{year:04d}-{month:02d}-{day:02d}")
        except (TypeError, ValueError):
            pass
    if clock:
        try:
            hour, minute, second = (float(part) for part in clock)
            stamp.append(f"{int(hour):02d}:{int(minute):02d}:{int(second):02d} UTC")
        except (TypeError, ValueError):
            pass
    if stamp:
        entries.append(("Location", "gpsTimestamp", "GPS time", " ".join(stamp)))

    handled = {1, 2, 3, 4, 5, 6, 7, 29}
    for tag_id, value in gps.items():
        if tag_id in handled:
            continue
        label = ExifTags.GPSTAGS.get(tag_id, f"Tag {tag_id}")
        if label == "GPSVersionID":
            continue
        entries.append(("Location", label, _IMAGE_LABELS.get(label, label), _exif_text(label, value)))
    return entries


def _read_image(raw: bytes, name: str) -> Dict[str, Any]:
    img = Image.open(io.BytesIO(raw))
    info = img.info or {}
    fields: List[Dict[str, Any]] = [
        _field("Technical", "format", "Format", img.format or "unknown"),
        _field("Technical", "width", "Width", img.width),
        _field("Technical", "height", "Height", img.height),
        _field("Technical", "mode", "Colour mode", img.mode),
    ]
    dpi = info.get("dpi")
    if dpi:
        try:
            fields.append(_field("Technical", "dpi", "Resolution",
                                 f"{round(float(dpi[0]))}\u00d7{round(float(dpi[1]))} DPI"))
        except (TypeError, ValueError, IndexError):
            pass
    if info.get("progressive"):
        fields.append(_field("Technical", "encoding", "Encoding", "Progressive"))
    icc = info.get("icc_profile")
    if icc:
        fields.append(_field("Technical", "colourProfile", "Colour profile",
                             f"Embedded ({len(icc)} bytes)"))
    frames = getattr(img, "n_frames", 1)
    if frames > 1:
        fields.append(_field("Technical", "frames", "Frames", frames))
    if info.get("xmp"):
        fields.append(_field("Structural", "xmp", "XMP metadata", "present"))
    if info.get("photoshop"):
        fields.append(_field("Structural", "iptc", "IPTC / Photoshop data",
                             f"{len(info['photoshop'])} bytes"))

    notes: List[str] = []
    seen = set()

    def add(group: str, key: str, label: str, value: Any) -> None:
        if key in seen:
            return
        seen.add(key)
        fields.append(_field(group, key, label, value))

    try:
        exif = img.getexif()
    except Exception:  # noqa: BLE001
        exif = Image.Exif()
    try:
        exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    except Exception:  # noqa: BLE001
        exif_ifd = {}
    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:  # noqa: BLE001
        gps = {}

    for tag_id, value in exif.items():
        label = ExifTags.TAGS.get(tag_id, f"Tag {tag_id}")
        if label in ("ExifOffset", "GPSInfo", "InteropOffset") or isinstance(value, dict):
            continue
        group = _GROUP_BY_SENSITIVE.get(_sensitive(label) or "", "Camera")
        add(group, label, _IMAGE_LABELS.get(label, label), _exif_text(label, value))

    for tag_id, value in exif_ifd.items():
        label = ExifTags.TAGS.get(tag_id, f"Tag {tag_id}")
        if label == "MakerNote":
            continue
        group = _GROUP_BY_SENSITIVE.get(_sensitive(label) or "", "Camera")
        add(group, label, _IMAGE_LABELS.get(label, label), _exif_text(label, value))

    for group, key, label, value in _gps_entries(gps):
        add(group, key, label, value)

    has_exif = bool(len(exif) or exif_ifd or gps)
    if not has_exif and img.format in ("JPEG", "TIFF", "WEBP"):
        fields.append(_field("Technical", "exif", "EXIF", "none found"))
        notes.append(
            "No EXIF metadata found. Messaging apps (such as WhatsApp) and many "
            "editors remove EXIF - camera, date and location - before sharing."
        )
    elif not gps and img.format in ("JPEG", "TIFF", "WEBP"):
        notes.append("Camera details found, but no GPS location is embedded in this image.")

    appended = _trailing_bytes(raw, "image")
    if appended:
        fields.append(_field("Hidden Content", "trailingData", "Data after end of image", f"{appended} bytes"))
    for url in _urls_from(fields):
        fields.append(_field("Structural", "embeddedUrl", "Embedded URL", url))

    editable = [k for k in _IMAGE_EDITABLE if img.format in _IMAGE_MIME]
    editable_fields = []
    if img.format in _IMAGE_MIME:
        for key, (label, group) in _IMAGE_EDITABLE_INFO.items():
            tag = _IMAGE_EDITABLE[key]
            try:
                value = exif.get(tag, "")
            except Exception:  # noqa: BLE001
                value = ""
            editable_fields.append(_field(group, key, label, value, editable=True))
    extra: Dict[str, Any] = {"editableFields": editable_fields}
    if notes:
        extra["notes"] = notes
    return _finish(
        "image", _IMAGE_MIME.get(img.format or "", "application/octet-stream"),
        len(raw), fields, editable=editable,
        can_edit=bool(editable), can_strip=img.format in _IMAGE_MIME,
        extra=extra,
    )


def _write_image(raw: bytes, updates: Dict[str, str], strip: bool) -> Tuple[bytes, str]:
    img = Image.open(io.BytesIO(raw))
    fmt = img.format or ""
    if fmt not in _IMAGE_MIME:
        raise MetadataError("Editing metadata is supported for JPEG, PNG, TIFF and WEBP.")
    if fmt not in ("JPEG", "PNG", "TIFF", "WEBP"):
        raise MetadataError("Editing metadata is supported for JPEG, PNG, TIFF and WEBP.")

    exif = Image.Exif()
    if not strip:
        exif = img.getexif()
        for key, tag in _IMAGE_EDITABLE.items():
            if key in updates:
                value = str(updates[key])
                if value:
                    exif[tag] = value
                elif tag in exif:
                    del exif[tag]

    out = io.BytesIO()
    save_kwargs: Dict[str, Any] = {}
    if fmt in ("JPEG", "WEBP"):
        save_kwargs["quality"] = 95
    if exif:
        save_kwargs["exif"] = exif.tobytes()
    img.save(out, format=fmt, **save_kwargs)
    return out.getvalue(), _IMAGE_MIME[fmt]


# --------------------------------------------------------------------------- #
# OOXML Office
# --------------------------------------------------------------------------- #

def _core_xml(raw: bytes) -> Tuple[zipfile.ZipFile, Optional[str]]:
    archive = zipfile.ZipFile(io.BytesIO(raw))
    names = archive.namelist()
    core = next((n for n in names if n.lower() == "docprops/core.xml"), None)
    return archive, core


def _read_ooxml(raw: bytes, name: str) -> Dict[str, Any]:
    archive, core = _core_xml(raw)
    try:
        fields: List[Dict[str, Any]] = []
        values: Dict[str, str] = {}
        if core:
            root = ET.fromstring(archive.read(core))
            for key, (prefix, tag) in _OOXML_EDITABLE.items():
                node = root.find(f"{prefix}:{tag}", _OOXML_NS)
                value = (node.text or "") if node is not None else ""
                values[key] = value
                if value.strip():
                    label, group = _OOXML_EDITABLE_INFO[key]
                    fields.append(_field(group, key, label, value, editable=True))
            for prefix, tag in (("dcterms", "created"), ("dcterms", "modified")):
                node = root.find(f"{prefix}:{tag}", _OOXML_NS)
                if node is not None and (node.text or "").strip():
                    fields.append(_field("Creation & History", tag, tag.capitalize(), node.text))
        app = next((n for n in archive.namelist() if n.lower() == "docprops/app.xml"), None)
        if app:
            root = ET.fromstring(archive.read(app))
            for tag in ("Application", "Company"):
                node = root.find(f"{{*}}{tag}")
                if node is not None and (node.text or "").strip():
                    fields.append(_field("Application", tag.lower(), tag, node.text))
        if not fields:
            fields.append(_field("Document", "note", "Properties", "No document properties found."))
        editable_fields = [
            _field(group, key, label, values.get(key, ""), editable=True)
            for key, (label, group) in _OOXML_EDITABLE_INFO.items()
        ] if core else []
        return _finish(
            "ooxml", "application/vnd.openxmlformats-officedocument", len(raw), fields,
            editable=list(_OOXML_EDITABLE), can_edit=bool(core), can_strip=bool(core),
            extra={"editableFields": editable_fields},
        )
    finally:
        archive.close()


def _write_ooxml(raw: bytes, updates: Dict[str, str], strip: bool) -> bytes:
    archive, core = _core_xml(raw)
    if not core:
        archive.close()
        raise MetadataError("This Office file has no editable properties.")

    root = ET.fromstring(archive.read(core))
    for key, (prefix, tag) in _OOXML_EDITABLE.items():
        node = root.find(f"{prefix}:{tag}", _OOXML_NS)
        if strip:
            if node is not None:
                node.text = ""
        elif key in updates:
            if node is None:
                node = ET.SubElement(root, f"{{{_OOXML_NS[prefix]}}}{tag}")
            node.text = str(updates[key])
    new_core = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as writer:
        for item in archive.infolist():
            data = new_core if item.filename == core else archive.read(item.filename)
            writer.writestr(item, data)
    archive.close()
    return out.getvalue()


# --------------------------------------------------------------------------- #
# Shared detection helpers
# --------------------------------------------------------------------------- #

_URL_RE = re.compile(r"https?://[^\s\"'<>\\]+")


def _urls_from(fields: List[Dict[str, Any]]) -> List[str]:
    urls = set()
    for field in fields:
        for match in _URL_RE.findall(str(field.get("value", ""))):
            urls.add(match[:200])
    return sorted(urls)[:20]


def _trailing_bytes(raw: bytes, kind: str) -> int:
    """Count non-padding bytes after the logical end of common formats."""
    end = None
    if kind == "pdf":
        idx = raw.rfind(b"%%EOF")
        if idx >= 0:
            end = idx + 5
    elif raw.startswith(b"\xff\xd8\xff"):
        idx = raw.rfind(b"\xff\xd9")
        if idx >= 0:
            end = idx + 2
    elif raw.startswith(b"\x89PNG"):
        idx = raw.rfind(b"IEND")
        if idx >= 0:
            end = idx + 8
    if end is None or end >= len(raw):
        return 0
    return len(raw[end:].rstrip(b"\x00 \r\n\t"))


def _mime(raw: bytes, name: str) -> str:
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    if raw.startswith(b"\x89PNG"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return "audio/wav"
    if raw[4:8] == b"ftyp":
        return "video/quicktime" if raw[8:12] == b"qt  " else "video/mp4"
    if raw.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm" if b"webm" in raw[:64].lower() else "video/x-matroska"
    if raw.startswith(b"PK\x03\x04"):
        return "application/zip"
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        return "application/ole"
    if raw.startswith(b"ID3") or raw[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "audio/mpeg"
    if raw.startswith(b"OggS"):
        return "audio/ogg"
    if raw.startswith(b"7z\xbc\xaf"):
        return "application/x-7z-compressed"
    if raw.startswith(b"Rar!\x1a\x07"):
        return "application/vnd.rar"
    if raw[:2] == b"\x1f\x8b":
        return "application/gzip"
    if len(raw) > 262 and raw[257:262] == b"ustar":
        return "application/x-tar"
    if raw.startswith(b"\x7fELF"):
        return "application/x-executable"
    if raw[:2] == b"MZ" and len(raw) > 0x40:
        offset = int.from_bytes(raw[0x3C:0x40], "little")
        if raw[offset:offset + 4] == b"PE\x00\x00":
            return "application/vnd.microsoft.portable-executable"
    if raw[:4] in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                   b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe"):
        return "application/x-mach-binary"
    return mimetypes.guess_type(name or "")[0] or "application/octet-stream"


# --------------------------------------------------------------------------- #
# Video: MP4 / MOV and Matroska (WebM/MKV)
# --------------------------------------------------------------------------- #

_MP4_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta", b"edts", b"dinf", b"mvex", b"moof", b"traf"}
_MP4_MAC_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
_MKV_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)

_MP4_LABELS = {
    "\xa9nam": ("Title", "Document"),
    "\xa9ART": ("Artist", "Author & Identity"),
    "\xa9too": ("Encoder", "Creation & History"),
    "\xa9day": ("Creation date", "Creation & History"),
    "\xa9xyz": ("GPS location", "Location"),
    "\xa9mak": ("Make", "Device"),
    "\xa9mod": ("Model", "Device"),
    "desc": ("Description", "Document"),
    "ldes": ("Description", "Document"),
}


def _iter_boxes(data: bytes, start: int = 0, end: Optional[int] = None) -> Iterator[Tuple[bytes, int, int]]:
    end = len(data) if end is None else end
    pos = start
    while pos + 8 <= end:
        size = int.from_bytes(data[pos:pos + 4], "big")
        typ = data[pos + 4:pos + 8]
        header = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = int.from_bytes(data[pos + 8:pos + 16], "big")
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            break
        yield typ, pos + header, pos + size
        pos += size


def _mac_time(seconds: int) -> Optional[str]:
    if not seconds:
        return None
    try:
        moment = _MP4_MAC_EPOCH + timedelta(seconds=int(seconds))
    except (OverflowError, ValueError):
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC")


def _read_mp4(raw: bytes, name: str) -> Dict[str, Any]:
    brand = None
    pos = 0
    for typ, _s, e in _iter_boxes(raw):
        pos = e
        if typ == b"ftyp":
            brand = raw[_s:_s + 4].decode("latin-1", "replace").strip()

    moov = next(((s, e) for typ, s, e in _iter_boxes(raw) if typ == b"moov"), None)
    state: Dict[str, Any] = {
        "duration": None, "timescale": None, "created": None, "modified": None,
        "tracks": [], "codecs": [], "keys": [], "items": [],
    }

    def parse_keys(start: int, end: int) -> None:
        if end - start < 8:
            return
        count = int.from_bytes(raw[start + 4:start + 8], "big")
        p = start + 8
        for _ in range(min(count, 500)):
            if p + 8 > end:
                break
            size = int.from_bytes(raw[p:p + 4], "big")
            if size < 8 or p + size > end:
                break
            state["keys"].append(raw[p + 8:p + size].decode("utf-8", "replace"))
            p += size

    def parse_ilst(start: int, end: int) -> None:
        for typ, s, e in _iter_boxes(raw, start, end):
            key = typ.decode("latin-1", "replace")
            if key.isdigit():
                idx = int(key)
                key = state["keys"][idx - 1] if 0 < idx <= len(state["keys"]) else f"Item {idx}"
            for dtyp, ds, de in _iter_boxes(raw, s, e):
                if dtyp != b"data":
                    continue
                data_type = int.from_bytes(raw[ds:ds + 4], "big") & 0xFFFFFF
                payload = raw[ds + 8:de]
                if data_type in (1, 2):
                    value: Any = payload.decode("utf-8", "replace")
                elif data_type == 0:
                    value = int.from_bytes(payload, "big")
                else:
                    value = f"<{len(payload)} bytes>"
                state["items"].append((key, value))

    def walk(start: int, end: int) -> None:
        for typ, s, e in _iter_boxes(raw, start, end):
            if typ in _MP4_CONTAINERS:
                walk(s, e)
            elif typ == b"meta":
                walk(s + 4, e)
            elif typ == b"ilst":
                parse_ilst(s, e)
            elif typ == b"keys":
                parse_keys(s, e)
            elif typ == b"mvhd":
                if raw[s] == 1:
                    state["created"] = _mac_time(int.from_bytes(raw[s + 4:s + 12], "big"))
                    state["modified"] = _mac_time(int.from_bytes(raw[s + 12:s + 20], "big"))
                    state["timescale"] = int.from_bytes(raw[s + 20:s + 24], "big")
                    duration = int.from_bytes(raw[s + 24:s + 32], "big")
                else:
                    state["created"] = _mac_time(int.from_bytes(raw[s + 4:s + 8], "big"))
                    state["modified"] = _mac_time(int.from_bytes(raw[s + 8:s + 12], "big"))
                    state["timescale"] = int.from_bytes(raw[s + 12:s + 16], "big")
                    duration = int.from_bytes(raw[s + 16:s + 20], "big")
                if state["timescale"]:
                    state["duration"] = round(duration / state["timescale"], 2)
            elif typ == b"hdlr":
                handler = raw[s + 8:s + 12].decode("latin-1", "replace")
                label = {"vide": "Video", "soun": "Audio", "text": "Text", "subt": "Subtitles"}.get(handler)
                if label:
                    state["tracks"].append(label)
            elif typ == b"stsd":
                if int.from_bytes(raw[s + 4:s + 8], "big"):
                    codec = raw[s + 12:s + 16].decode("latin-1", "replace").strip()
                    if codec:
                        state["codecs"].append(codec)
            elif typ == b"tkhd" and e - s >= 8:
                width = int.from_bytes(raw[e - 8:e - 4], "big") / 65536
                height = int.from_bytes(raw[e - 4:e], "big") / 65536
                if width and height:
                    state["tracks"].append(f"{round(width)}\u00d7{round(height)}")

    if moov:
        walk(*moov)

    fields: List[Dict[str, Any]] = []
    if brand:
        fields.append(_field("Technical", "brand", "Container brand", brand))
    if state["duration"] is not None:
        fields.append(_field("Technical", "duration", "Duration", f"{state['duration']} s"))
    if state["tracks"]:
        fields.append(_field("Technical", "tracks", "Tracks", ", ".join(state["tracks"])))
    if state["codecs"]:
        fields.append(_field("Technical", "codec", "Codec", ", ".join(state["codecs"])))
    if state["created"]:
        fields.append(_field("Creation & History", "created", "Created", state["created"]))
    if state["modified"]:
        fields.append(_field("Creation & History", "modified", "Last modified", state["modified"]))

    seen = set()
    for key, value in state["items"]:
        if key in seen:
            continue
        seen.add(key)
        label, group = _MP4_LABELS.get(key, (key, "Document"))
        low = key.lower()
        if "location" in low or "gps" in low:
            label, group = "GPS location", "Location"
        elif "make" in low or "model" in low or "software" in low:
            group = "Device"
        elif "creationdate" in low:
            group = "Creation & History"
        fields.append(_field(group, key, label, value))

    appended = (len(raw) - pos) if pos < len(raw) else 0
    if appended:
        fields.append(_field("Hidden Content", "trailingData", "Data after end of file", f"{appended} bytes"))
    for url in _urls_from(fields):
        fields.append(_field("Structural", "embeddedUrl", "Embedded URL", url))

    mime = "video/quicktime" if brand == "qt" else "video/mp4"
    return _finish("video", mime, len(raw), fields, editable=[], can_edit=False, can_strip=False)


def _ebml_vint(data: bytes, pos: int, keep_marker: bool) -> Tuple[int, int]:
    if pos >= len(data):
        raise IndexError
    first = data[pos]
    length = 1
    mask = 0x80
    while length <= 8 and not (first & mask):
        mask >>= 1
        length += 1
    if length > 8:
        raise IndexError
    value = first if keep_marker else first & (mask - 1)
    for i in range(1, length):
        if pos + i >= len(data):
            raise IndexError
        value = (value << 8) | data[pos + i]
    return value, length


def _ebml_elements(data: bytes, start: int, end: int) -> Iterator[Tuple[int, int, int]]:
    pos = start
    while pos < end:
        try:
            elem_id, id_len = _ebml_vint(data, pos, keep_marker=True)
            size, size_len = _ebml_vint(data, pos + id_len, keep_marker=False)
        except IndexError:
            break
        body = pos + id_len + size_len
        unknown = size == (1 << (7 * size_len)) - 1
        elem_end = end if unknown else min(body + size, end)
        if elem_end <= pos:
            break
        yield elem_id, body, elem_end
        pos = elem_end


def _read_matroska(raw: bytes, name: str) -> Dict[str, Any]:
    duration = None
    scale = 1_000_000
    muxing = writing = None
    date = None
    tags: List[Tuple[str, str]] = []

    for elem_id, s, e in _ebml_elements(raw, 0, len(raw)):
        if elem_id != 0x18538067:  # Segment
            continue
        for sub_id, ss, se in _ebml_elements(raw, s, e):
            if sub_id == 0x1549A966:  # Info
                for iid, is_, ie in _ebml_elements(raw, ss, se):
                    if iid == 0x2AD7B1:
                        scale = int.from_bytes(raw[is_:ie], "big") or scale
                    elif iid == 0x4489:
                        size = ie - is_
                        if size == 4:
                            duration = __import__("struct").unpack(">f", raw[is_:ie])[0]
                        elif size == 8:
                            duration = __import__("struct").unpack(">d", raw[is_:ie])[0]
                    elif iid == 0x4D80:
                        muxing = raw[is_:ie].decode("utf-8", "replace")
                    elif iid == 0x5741:
                        writing = raw[is_:ie].decode("utf-8", "replace")
                    elif iid == 0x4461:
                        ns = int.from_bytes(raw[is_:ie], "big", signed=True)
                        try:
                            date = (_MKV_EPOCH + timedelta(microseconds=ns / 1000)).strftime("%Y-%m-%d %H:%M:%S UTC")
                        except (OverflowError, ValueError):
                            pass
            elif sub_id == 0x1254C367:  # Tags
                for tid, ts, te in _ebml_elements(raw, ss, se):
                    if tid != 0x7373:  # Tag
                        continue
                    tag_name = tag_value = None
                    for gid, gs, ge in _ebml_elements(raw, ts, te):
                        if gid != 0x67C8:  # SimpleTag
                            continue
                        for sid2, s2, e2 in _ebml_elements(raw, gs, ge):
                            if sid2 == 0x45A3:
                                tag_name = raw[s2:e2].decode("utf-8", "replace")
                            elif sid2 == 0x4487:
                                tag_value = raw[s2:e2].decode("utf-8", "replace")
                        if tag_name and tag_value:
                            tags.append((tag_name, tag_value))

    fields: List[Dict[str, Any]] = []
    if duration is not None and scale:
        fields.append(_field("Technical", "duration", "Duration", f"{round(duration * scale / 1e9, 2)} s"))
    if muxing:
        fields.append(_field("Creation & History", "muxingApp", "Muxer", muxing))
    if writing:
        fields.append(_field("Creation & History", "writingApp", "Encoder", writing))
    if date:
        fields.append(_field("Creation & History", "dateUtc", "Created", date))
    for tag_name, tag_value in tags:
        group = _GROUP_BY_SENSITIVE.get(_sensitive(tag_name) or "", "Document")
        fields.append(_field(group, tag_name, tag_name, tag_value))

    mime = "video/webm" if b"webm" in raw[:64].lower() else "video/x-matroska"
    return _finish("video", mime, len(raw), fields, editable=[], can_edit=False, can_strip=False)


# --------------------------------------------------------------------------- #
# Executables: ELF, PE and Mach-O
# --------------------------------------------------------------------------- #

_ELF_MACHINES = {
    3: "x86", 8: "MIPS", 20: "PowerPC", 21: "PowerPC64", 22: "S/390",
    40: "ARM", 62: "x86-64", 183: "AArch64", 243: "RISC-V",
}
_ELF_TYPES = {1: "Relocatable object", 2: "Executable", 3: "Shared object", 4: "Core dump"}
_ELF_OSABI = {
    0: "System V", 1: "HP-UX", 2: "NetBSD", 3: "Linux", 6: "Solaris",
    9: "FreeBSD", 12: "OpenBSD",
}
_PE_MACHINES = {
    0x14C: "x86", 0x8664: "x86-64", 0x1C0: "ARM", 0x1C4: "ARMv7",
    0xAA64: "ARM64", 0x200: "IA-64",
}
_PE_SUBSYSTEMS = {
    1: "Native", 2: "Windows GUI", 3: "Console", 5: "OS/2 console",
    7: "POSIX console", 9: "Windows CE", 10: "EFI application",
    11: "Windows driver", 12: "Runtime driver", 16: "Boot application",
}
_MACHO_CPUS = {
    7: "x86", 0x01000007: "x86-64", 12: "ARM", 0x0100000C: "ARM64",
    18: "PowerPC", 0x01000012: "PowerPC64",
}
_MACHO_TYPES = {
    1: "Relocatable object", 2: "Executable", 3: "Fixed VM library",
    4: "Core dump", 6: "Dynamic library", 8: "Bundle",
}


def _read_struct(fmt: str, data: bytes, offset: int):
    size = struct.calcsize(fmt)
    if offset < 0 or offset + size > len(data):
        return None
    return struct.unpack_from(fmt, data, offset)


def _c_string(data: bytes, offset: int, limit: int = 256) -> Optional[str]:
    if offset < 0 or offset >= len(data):
        return None
    end = data.find(b"\x00", offset, min(offset + limit, len(data)))
    if end < 0:
        end = min(offset + limit, len(data))
    return data[offset:end].decode("utf-8", "replace")


def _read_elf(raw: bytes, name: str) -> Dict[str, Any]:
    if len(raw) < 52 or raw[4] not in (1, 2) or raw[5] not in (1, 2):
        raise MetadataError("Could not read this ELF file.")
    is64 = raw[4] == 2
    endian = "<" if raw[5] == 1 else ">"
    bits = 64 if is64 else 32

    if is64:
        values = _read_struct(endian + "HHIQQQIHHHHHH", raw, 16)
    else:
        values = _read_struct(endian + "HHIIIIIHHHHHH", raw, 16)
    if not values:
        raise MetadataError("Could not read this ELF file.")
    (etype, machine, _version, entry, phoff, shoff, _flags,
     _ehsize, phentsize, phnum, shentsize, shnum, shstrndx) = values

    programs = []
    if phoff and phnum and phentsize >= (56 if is64 else 32):
        for index in range(min(phnum, 512)):
            offset = phoff + index * phentsize
            if is64:
                fields = _read_struct(endian + "IIQQQQQQ", raw, offset)
                if not fields:
                    break
                ptype, pflags, poffset, _vaddr, _paddr, pfilesz, _memsz, _align = fields
            else:
                fields = _read_struct(endian + "IIIIIIII", raw, offset)
                if not fields:
                    break
                ptype, poffset, _vaddr, _paddr, pfilesz, _memsz, pflags, _align = fields
            programs.append((ptype, pflags, poffset, pfilesz))

    sections = []
    if shoff and shnum and shentsize >= (64 if is64 else 40):
        for index in range(min(shnum, 2048)):
            offset = shoff + index * shentsize
            if is64:
                fields = _read_struct(endian + "IIQQQQIIQQ", raw, offset)
                if not fields:
                    break
                sname, stype, sflags, saddr, soffset, ssize, slink, sinfo, _align, _entsize = fields
            else:
                fields = _read_struct(endian + "IIIIIIIIII", raw, offset)
                if not fields:
                    break
                sname, stype, sflags, saddr, soffset, ssize, slink, sinfo, _align, _entsize = fields
            sections.append({
                "name_offset": sname, "type": stype, "flags": sflags, "addr": saddr,
                "offset": soffset, "size": ssize, "link": slink, "info": sinfo,
            })

    names: List[str] = []
    if shstrndx < len(sections):
        table = sections[shstrndx]
        base = table["offset"]
        if 0 <= base < len(raw):
            for section in sections:
                name_offset = base + section["name_offset"]
                names.append(_c_string(raw, name_offset) or "")
        else:
            names = [""] * len(sections)
    else:
        names = [""] * len(sections)
    for index, section in enumerate(sections):
        section["name"] = names[index] if index < len(names) else ""
    by_name = {section["name"]: section for section in sections}

    interp = None
    exec_stack = False
    rwx_segment = False
    for ptype, pflags, poffset, pfilesz in programs:
        if ptype == 3 and interp is None:
            payload = raw[poffset:poffset + min(pfilesz, 512)]
            interp = payload.split(b"\x00", 1)[0].decode("utf-8", "replace")
        elif ptype == 0x6474E551 and pflags & 0x1:
            exec_stack = True
        elif ptype == 1 and (pflags & 0x7) == 0x7 and pfilesz:
            rwx_segment = True

    needed: List[str] = []
    search_paths: List[str] = []
    soname = None
    dynamic = by_name.get(".dynamic")
    dynstr = by_name.get(".dynstr")
    if dynamic and dynstr and 0 <= dynstr["offset"] < len(raw):
        str_base = dynstr["offset"]
        entry_size = 16 if is64 else 8
        fmt = endian + ("qQ" if is64 else "iI")
        count = min(dynamic["size"] // entry_size, 2048)
        for index in range(count):
            fields = _read_struct(fmt, raw, dynamic["offset"] + index * entry_size)
            if not fields:
                break
            tag, value = fields
            if tag == 0:
                break
            if tag == 1:
                text = _c_string(raw, str_base + value)
                if text:
                    needed.append(text)
            elif tag in (15, 29):
                text = _c_string(raw, str_base + value, 512)
                if text:
                    search_paths.append(text)
            elif tag == 14:
                soname = _c_string(raw, str_base + value)

    build_id = None
    note = by_name.get(".note.gnu.build-id")
    if note and 0 <= note["offset"] < len(raw):
        pos = note["offset"]
        stop = min(note["offset"] + note["size"], len(raw))
        while pos + 12 <= stop:
            fields = _read_struct(endian + "III", raw, pos)
            if not fields:
                break
            namesz, descsz, ntype = fields
            desc_start = pos + 12 + ((namesz + 3) // 4) * 4
            desc = raw[desc_start:desc_start + descsz]
            if ntype == 3 and desc:
                build_id = desc.hex()
                break
            pos = desc_start + ((descsz + 3) // 4) * 4

    toolchain = None
    comment = by_name.get(".comment")
    if comment and 0 <= comment["offset"] < len(raw):
        payload = raw[comment["offset"]:comment["offset"] + min(comment["size"], 200)]
        text = payload.replace(b"\x00", b"\n").decode("utf-8", "replace")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            toolchain = lines[0]

    has_symbols = any(section["type"] == 2 for section in sections)  # SHT_SYMTAB
    has_debug = any(name.startswith(".debug_") for name in names)

    if etype == 3 and interp:
        kind_label = "PIE executable"
        mime = "application/x-pie-executable"
    elif etype == 3:
        kind_label = "Shared object"
        mime = "application/x-sharedlib"
    elif etype == 2:
        kind_label = "Executable"
        mime = "application/x-executable"
    elif etype == 1:
        kind_label = "Relocatable object"
        mime = "application/x-object"
    else:
        kind_label = _ELF_TYPES.get(etype, "ELF binary")
        mime = "application/x-elf"

    arch = _ELF_MACHINES.get(machine, f"Machine {machine}")
    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format",
               f"ELF {bits}-bit {'LSB' if endian == '<' else 'MSB'} {kind_label} ({arch})"),
        _field("Technical", "architecture", "Architecture", arch),
        _field("Technical", "bitness", "Bitness", f"{bits}-bit"),
        _field("Technical", "endianness", "Endianness",
               "Little-endian" if endian == "<" else "Big-endian"),
        _field("Technical", "elfType", "ELF type",
               "PIE executable (ET_DYN)" if etype == 3 and interp
               else _ELF_TYPES.get(etype, str(etype))),
        _field("Technical", "osabi", "OS ABI", _ELF_OSABI.get(raw[7], f"ABI {raw[7]}")),
        _field("Technical", "entryPoint", "Entry point", f"0x{entry:x}"),
        _field("Technical", "sections", "Sections", len(sections)),
    ]
    if interp:
        fields.append(_field("Technical", "interpreter", "Dynamic loader", interp))
    if soname:
        fields.append(_field("Technical", "soname", "Library name", soname))
    if toolchain:
        fields.append(_field("Technical", "toolchain", "Toolchain", toolchain))
    fields.append(_field("Technical", "symbols", "Symbol table",
                         "Present (not stripped)" if has_symbols else "Stripped"))
    fields.append(_field("Technical", "debugInfo", "Debug information",
                         "Present" if has_debug else "None"))
    if build_id:
        fields.append(_field("Structural", "buildId", "Build ID", build_id))
    if needed:
        fields.append(_field("Structural", "neededLibraries", "Linked libraries",
                             ", ".join(needed[:12]) + (f" (+{len(needed) - 12})" if len(needed) > 12 else "")))
    if search_paths:
        fields.append(_field("Structural", "rpath", "Library search path",
                             "; ".join(search_paths[:4])))

    warnings: List[str] = []
    if exec_stack:
        warnings.append("The program asks for an executable stack, which weakens exploit protection.")
    if rwx_segment:
        warnings.append("A segment is both writable and executable (RWX), a common hardening weakness.")
    if search_paths:
        warnings.append(
            "An embedded library search path (RPATH/RUNPATH) can make the program load "
            "a different library than intended."
        )

    return _finish(
        "executable" if etype in (2, 3) else "file", mime, len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra_warnings=warnings or None,
    )


def _pe_rva_offset(sections: List[Dict[str, Any]], rva: int) -> Optional[int]:
    for section in sections:
        span = max(section["virtual_size"], section["raw_size"])
        if section["virtual_address"] <= rva < section["virtual_address"] + span:
            return section["raw_pointer"] + (rva - section["virtual_address"])
    return None


def _read_pe(raw: bytes, name: str) -> Dict[str, Any]:
    if len(raw) < 0x40:
        raise MetadataError("Could not read this Windows executable.")
    pe_offset = int.from_bytes(raw[0x3C:0x40], "little")
    if raw[pe_offset:pe_offset + 4] != b"PE\x00\x00":
        raise MetadataError("Could not read this Windows executable.")
    coff = _read_struct("<HHIIIHH", raw, pe_offset + 4)
    if not coff:
        raise MetadataError("Could not read this Windows executable.")
    machine, section_count, timestamp, _symptr, _symnum, optional_size, characteristics = coff

    optional = pe_offset + 24
    magic = _read_struct("<H", raw, optional)[0] if _read_struct("<H", raw, optional) else 0
    if magic not in (0x10B, 0x20B):
        raise MetadataError("Could not read this Windows executable.")
    plus = magic == 0x20B
    if optional_size < (112 if plus else 96):
        raise MetadataError("Could not read this Windows executable.")

    linker = (raw[optional + 2], raw[optional + 3])
    entry_rva = _read_struct("<I", raw, optional + 16)[0]
    if plus:
        image_base = _read_struct("<Q", raw, optional + 24)[0]
        directories_count = _read_struct("<I", raw, optional + 108)[0]
        directories_start = optional + 112
    else:
        image_base = _read_struct("<I", raw, optional + 28)[0]
        directories_count = _read_struct("<I", raw, optional + 92)[0]
        directories_start = optional + 96
    subsystem = _read_struct("<H", raw, optional + 68)[0]

    directories: List[Tuple[int, int]] = []
    for index in range(min(directories_count, 16)):
        entry = _read_struct("<II", raw, directories_start + index * 8)
        if not entry:
            break
        directories.append(entry)

    sections: List[Dict[str, Any]] = []
    section_base = optional + optional_size
    for index in range(min(section_count, 512)):
        offset = section_base + index * 40
        header = _read_struct("<8sIIII", raw, offset)
        if not header:
            break
        name_bytes, virtual_size, virtual_address, raw_size, raw_pointer = header
        sections.append({
            "name": name_bytes.rstrip(b"\x00").decode("latin-1", "replace"),
            "virtual_size": virtual_size,
            "virtual_address": virtual_address,
            "raw_size": raw_size,
            "raw_pointer": raw_pointer,
        })

    def directory(index: int) -> Tuple[int, int]:
        return directories[index] if index < len(directories) else (0, 0)

    imported: List[str] = []
    import_rva, import_size = directory(1)
    if import_rva and import_size:
        offset = _pe_rva_offset(sections, import_rva)
        if offset is not None:
            for index in range(64):
                descriptor = _read_struct("<IIIII", raw, offset + index * 20)
                if not descriptor:
                    break
                if not any(descriptor):
                    break
                name_rva = descriptor[3]
                name_offset = _pe_rva_offset(sections, name_rva)
                if name_offset is not None:
                    library = _c_string(raw, name_offset)
                    if library:
                        imported.append(library)

    clr_rva, clr_size = directory(14)
    security_rva, security_size = directory(4)
    debug_rva, debug_size = directory(6)

    end = 0
    for section in sections:
        if section["raw_size"]:
            end = max(end, section["raw_pointer"] + section["raw_size"])
    overlay = len(raw[end:].rstrip(b"\x00")) if end and end < len(raw) else 0

    arch = _PE_MACHINES.get(machine, f"Machine 0x{machine:x}")
    is_dll = bool(characteristics & 0x2000)
    subsystem_name = _PE_SUBSYSTEMS.get(subsystem, f"Subsystem {subsystem}")
    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format",
               f"PE32{'+' if plus else ''} {'DLL' if is_dll else 'executable'} "
               f"({subsystem_name}, {arch})"),
        _field("Technical", "architecture", "Architecture", arch),
        _field("Technical", "bitness", "Bitness", "64-bit" if plus else "32-bit"),
        _field("Technical", "subsystem", "Subsystem", subsystem_name),
        _field("Technical", "entryPoint", "Entry point", f"0x{entry_rva:x}"),
        _field("Technical", "imageBase", "Image base", f"0x{image_base:x}"),
        _field("Technical", "linkerVersion", "Linker version", f"{linker[0]}.{linker[1]}"),
        _field("Technical", "sections", "Sections", len(sections)),
        _field("Technical", "sectionNames", "Section names",
               ", ".join(section["name"] for section in sections) or "None"),
        _field("Technical", "machine", "Machine", arch),
    ]
    if timestamp:
        try:
            linked = datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        except (ValueError, OSError, OverflowError):
            linked = f"invalid ({timestamp})"
        fields.append(_field("Creation & History", "linked", "Linked (PE timestamp)", linked))
    fields.append(_field("Structural", "dotnet", ".NET assembly", "Yes" if clr_size else "No"))
    fields.append(_field("Structural", "signature", "Digital signature",
                         f"Present ({security_size} bytes, not verified)" if security_size else "None"))
    fields.append(_field("Structural", "debugInfo", "Debug information",
                         "Present" if debug_size else "None"))
    if imported:
        fields.append(_field("Structural", "imports", "Imported DLLs",
                             ", ".join(imported[:12])
                             + (f" (+{len(imported) - 12})" if len(imported) > 12 else "")))
    if overlay:
        fields.append(_field("Hidden Content", "trailingData", "Data after last section",
                             f"{overlay} bytes"))

    notes: List[str] = []
    if timestamp:
        notes.append("The PE timestamp is written by the linker; it can be altered and is not proof of age.")
    packed = [section["name"] for section in sections if section["name"].upper().startswith("UPX")]
    warnings: List[str] = []
    if packed:
        warnings.append(
            "Sections named " + ", ".join(packed[:4]) + " suggest the file is packed "
            "(UPX), so its code is compressed and hard to inspect."
        )

    return _finish(
        "executable", "application/vnd.microsoft.portable-executable", len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra={"notes": notes} if notes else None,
        extra_warnings=warnings or None,
    )


def _read_macho(raw: bytes, name: str) -> Dict[str, Any]:
    magic = raw[:4]
    if magic in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe"):
        is64 = False
    elif magic in (b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe"):
        is64 = True
    else:
        raise MetadataError("Could not read this Mach-O binary.")
    endian = ">" if magic in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf") else "<"
    fmt = endian + ("IIIIIIII" if is64 else "IIIIIII")
    values = _read_struct(fmt, raw, 0)
    if not values:
        raise MetadataError("Could not read this Mach-O binary.")
    if is64:
        _magic, cputype, _subtype, filetype, ncmds, _sizeofcmds, _flags, _reserved = values
    else:
        _magic, cputype, _subtype, filetype, ncmds, _sizeofcmds, _flags = values

    arch = _MACHO_CPUS.get(cputype, f"CPU 0x{cputype:x}")
    kind_label = _MACHO_TYPES.get(filetype, f"Type {filetype}")
    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format",
               f"Mach-O {'64' if is64 else '32'}-bit {kind_label.lower()} ({arch})"),
        _field("Technical", "architecture", "Architecture", arch),
        _field("Technical", "bitness", "Bitness", "64-bit" if is64 else "32-bit"),
        _field("Technical", "machoType", "Mach-O type", kind_label),
        _field("Technical", "loadCommands", "Load commands", ncmds),
        _field("Technical", "endianness", "Endianness",
               "Big-endian" if endian == ">" else "Little-endian"),
    ]
    return _finish(
        "executable", "application/x-mach-binary", len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
    )


# --------------------------------------------------------------------------- #
# Archives: ZIP family, TAR and GZIP
# --------------------------------------------------------------------------- #

_COMPRESSION_NAMES = {
    0: "Stored",
    8: "Deflate",
    12: "BZip2",
    14: "LZMA",
    93: "Zstandard",
    95: "XZ",
    98: "PPMd",
}
_EXCEL_ARCHIVE_LIMIT = 4 * 1024 * 1024 * 1024  # archive bomb guard


def _entry_suffix(name: str) -> str:
    base = name.rsplit("/", 1)[-1]
    if "." not in base:
        return "(no extension)"
    return base.rsplit(".", 1)[-1].lower() or "(no extension)"


def _entry_types(names: List[str]) -> str:
    counter = Counter(_entry_suffix(name) for name in names if name and not name.endswith("/"))
    if not counter:
        return "None"
    return ", ".join(f"{kind} x{count}" for kind, count in counter.most_common(8))


def _zip_trailing(raw: bytes) -> int:
    index = raw.rfind(b"PK\x05\x06")
    if index < 0 or index + 22 > len(raw):
        return 0
    comment = int.from_bytes(raw[index + 20:index + 22], "little")
    end = index + 22 + comment
    return len(raw[end:].rstrip(b"\x00"))


def _unsafe_entries(names: List[str]) -> List[str]:
    unsafe = []
    for name in names:
        normalized = name.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            unsafe.append(name)
    return unsafe


def _read_zip(raw: bytes, name: str) -> Dict[str, Any]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise MetadataError("Could not read this ZIP archive.") from exc
    try:
        infos = archive.infolist()
        comment = archive.comment.decode("utf-8", "replace").strip()
    finally:
        archive.close()

    files = [info for info in infos if not info.is_dir()]
    folders = [info for info in infos if info.is_dir()]
    compressed = sum(info.compress_size for info in files)
    uncompressed = sum(info.file_size for info in files)
    names = [info.filename for info in infos]

    package, mime = "ZIP archive", "application/zip"
    name_set = set(names)
    if "META-INF/MANIFEST.MF" in name_set:
        package, mime = "Java archive (JAR)", "application/java-archive"
    elif "AndroidManifest.xml" in name_set:
        package, mime = "Android package (APK)", "application/vnd.android.package-archive"
    elif "META-INF/container.xml" in name_set and "mimetype" in name_set:
        package, mime = "EPUB book", "application/epub+zip"

    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format", package),
        _field("Document", "entries", "Entries (files)", len(files)),
        _field("Document", "folders", "Folders", len(folders)),
        _field("Document", "firstEntries", "First entries", ", ".join(names[:10]) or "None"),
    ]
    if comment:
        fields.append(_field("Structural", "archiveComment", "Archive comment", comment))

    methods = Counter(_COMPRESSION_NAMES.get(info.compress_type, f"Method {info.compress_type}")
                      for info in files)
    fields.append(_field("Technical", "compression", "Compression",
                         ", ".join(f"{method} x{count}" for method, count in methods.most_common())))
    fields.append(_field("Technical", "compressedSize", "Compressed size", _short_size(compressed)))
    fields.append(_field("Technical", "uncompressedSize", "Uncompressed size", _short_size(uncompressed)))
    if compressed:
        fields.append(_field("Technical", "ratio", "Compression ratio",
                             f"{uncompressed / compressed:.1f}:1"))
    if files:
        largest = max(files, key=lambda info: info.file_size)
        fields.append(_field("Technical", "largestEntry", "Largest entry",
                             f"{largest.filename} - {_short_size(largest.file_size)}"))
    fields.append(_field("Technical", "fileTypes", "File types", _entry_types(names)))

    encrypted = sum(1 for info in infos if info.flag_bits & 0x1)
    fields.append(_field("Technical", "encryptedEntries", "Encrypted entries",
                         encrypted if encrypted else "None"))

    stamps = sorted(
        f"{info.date_time[0]:04d}-{info.date_time[1]:02d}-{info.date_time[2]:02d} "
        f"{info.date_time[3]:02d}:{info.date_time[4]:02d}"
        for info in infos if info.date_time[0] >= 1980
    )
    if stamps:
        fields.append(_field("Creation & History", "oldestEntry", "Oldest entry", stamps[0]))
        fields.append(_field("Creation & History", "newestEntry", "Newest entry", stamps[-1]))

    trailing = _zip_trailing(raw)
    if trailing:
        fields.append(_field("Hidden Content", "trailingData", "Data after end of archive",
                             f"{trailing} bytes"))
    first_header = raw.find(b"PK\x03\x04")
    leading = first_header if first_header > 0 else 0

    notes: List[str] = []
    warnings: List[str] = []
    if not infos:
        notes.append("This archive is empty.")
    if leading:
        notes.append(
            f"{leading} byte(s) come before the first entry; self-extracting stubs and "
            "appended payloads look like this."
        )
    duplicates = [entry for entry, count in Counter(names).items() if count > 1]
    if duplicates:
        notes.append("Duplicate entry names: " + ", ".join(duplicates[:8]) + ".")
    if encrypted:
        warnings.append(
            f"{encrypted} entry/entries are encrypted; their contents cannot be inspected "
            "without the password."
        )
    unsafe = _unsafe_entries(names)
    if unsafe:
        warnings.append(
            f"{len(unsafe)} entry/entries use unsafe paths (absolute or containing '..'); "
            "extracting them could write outside the target folder."
        )
    if uncompressed > _EXCEL_ARCHIVE_LIMIT or (compressed and uncompressed / compressed > 200
                                               and uncompressed > 100 * 1024 * 1024):
        warnings.append(
            "The archive expands to a very large size; it may be a compression bomb, so "
            "do not extract it blindly."
        )

    return _finish(
        "archive", mime, len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra={"notes": notes} if notes else None,
        extra_warnings=warnings or None,
    )


def _read_tar(raw: bytes, name: str) -> Dict[str, Any]:
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            members = archive.getmembers()
    except (tarfile.TarError, OSError) as exc:
        raise MetadataError("Could not read this TAR archive.") from exc

    files = [member for member in members if member.isfile()]
    folders = [member for member in members if member.isdir()]
    names = [member.name for member in members]
    uncompressed = sum(member.size for member in files)

    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format", "TAR archive"),
        _field("Document", "entries", "Entries (files)", len(files)),
        _field("Document", "folders", "Folders", len(folders)),
        _field("Document", "firstEntries", "First entries", ", ".join(names[:10]) or "None"),
        _field("Technical", "uncompressedSize", "Uncompressed size", _short_size(uncompressed)),
        _field("Technical", "fileTypes", "File types", _entry_types(names)),
    ]
    stamps = sorted(
        datetime.fromtimestamp(member.mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        for member in members if member.mtime
    )
    if stamps:
        fields.append(_field("Creation & History", "oldestEntry", "Oldest entry", stamps[0]))
        fields.append(_field("Creation & History", "newestEntry", "Newest entry", stamps[-1]))

    warnings: List[str] = []
    unsafe = _unsafe_entries(names)
    if unsafe:
        warnings.append(
            f"{len(unsafe)} entry/entries use unsafe paths (absolute or containing '..'); "
            "extracting them could write outside the target folder."
        )
    return _finish(
        "archive", "application/x-tar", len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra_warnings=warnings or None,
    )


def _read_gzip(raw: bytes, name: str) -> Dict[str, Any]:
    original = None
    if len(raw) > 10 and raw[3] & 0x08:  # FNAME flag
        end = raw.find(b"\x00", 10)
        if end > 10:
            original = raw[10:end].decode("latin-1", "replace")
    isize = int.from_bytes(raw[-4:], "little") if len(raw) >= 18 else 0
    modified = None
    if len(raw) >= 8:
        stamp = int.from_bytes(raw[4:8], "little")
        if stamp:
            try:
                modified = datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            except (ValueError, OSError, OverflowError):
                modified = None

    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format", "Gzip compressed stream"),
    ]
    if original:
        fields.append(_field("Document", "originalName", "Original file name", original))
    fields.append(_field("Technical", "compressedSize", "Compressed size", _short_size(len(raw))))
    if isize:
        fields.append(_field("Technical", "uncompressedSize", "Uncompressed size (last 4 GB)", _short_size(isize)))
        fields.append(_field("Technical", "ratio", "Compression ratio",
                             f"{isize / len(raw):.1f}:1"))
    if modified:
        fields.append(_field("Creation & History", "modified", "Original modification time", modified))

    notes = ["Gzip stores one stream; the inner file list is only visible after decompression."]
    return _finish(
        "archive", "application/gzip", len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra={"notes": notes},
    )


def _read_archive_stub(raw: bytes, name: str) -> Dict[str, Any]:
    if raw.startswith(b"Rar!"):
        label, mime = "RAR archive", "application/vnd.rar"
    else:
        label, mime = "7-Zip archive", "application/x-7z-compressed"
    fields = [
        _field("Document", "format", "Format", label),
        _field("Technical", "compressedSize", "Compressed size", _size_text(len(raw))),
    ]
    notes = ["This archive format is not indexed. Convert it to ZIP to inspect its contents."]
    return _finish(
        "archive", mime, len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra={"notes": notes},
    )


# --------------------------------------------------------------------------- #
# Text and CSV
# --------------------------------------------------------------------------- #

_TEXT_EXTENSIONS = {
    "csv", "tsv", "txt", "md", "log", "json", "xml", "yaml", "yml",
    "html", "htm", "css", "js", "ts", "ini", "cfg", "conf", "sql",
} | {
    "py", "pyi", "pyw", "mjs", "cjs", "jsx", "tsx", "mts", "cts", "vue",
    "svelte", "java", "kt", "kts", "scala", "groovy", "gradle", "c", "h",
    "cc", "cpp", "cxx", "hpp", "hxx", "m", "mm", "cs", "rs", "go", "swift",
    "php", "dart", "zig", "v", "rb", "pl", "pm", "r", "jl", "ex", "exs",
    "nim", "lua", "sh", "bash", "zsh", "fish", "ps1", "bat", "cmd", "scss",
    "sass", "less", "toml", "markdown", "rst", "tex", "asm", "s", "hs",
    "erl", "clj", "fs", "fsx", "vb", "sol", "tf", "hcl",
}
_CSV_MIME = {"text/csv", "text/tab-separated-values", "application/csv"}
_PII_WORDS = (
    "email", "e-mail", "phone", "mobile", "whatsapp", "name", "address",
    "passport", "nida", "national id", "tin", "salary", "birth", "dob",
)
_DELIMITER_NAMES = {",": "Comma", ";": "Semicolon", "\t": "Tab", "|": "Pipe"}


def _decode_text(raw: bytes) -> Tuple[Optional[str], Optional[str]]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", "replace"), "UTF-8 with BOM"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace"), "UTF-16"
    try:
        return raw.decode("utf-8"), "UTF-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252"), "Windows-1252"
    except UnicodeDecodeError:
        return None, None


def _looks_text(raw: bytes, name: str) -> bool:
    mime = _mime(raw, name)
    if mime.startswith("text/") or mime in _CSV_MIME:
        return True
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension:
        return extension in _TEXT_EXTENSIONS
    sample = raw[:4096]
    if not sample or b"\x00" in sample:
        return False
    printable = sum(1 for byte in sample if 32 <= byte < 127 or byte in (9, 10, 13))
    return printable / len(sample) > 0.95


def _line_endings(raw: bytes) -> Tuple[str, int, int, int]:
    crlf = raw.count(b"\r\n")
    lone_lf = raw.count(b"\n") - crlf
    lone_cr = raw.count(b"\r") - crlf
    kinds = []
    if crlf:
        kinds.append("CRLF")
    if lone_lf:
        kinds.append("LF")
    if lone_cr:
        kinds.append("CR")
    if not kinds:
        label = "None"
    elif len(kinds) > 1:
        label = "Mixed"
    else:
        label = kinds[0]
    return label, crlf, lone_lf, lone_cr


_INT_RE = re.compile(r"[+-]?\d+")
_DECIMAL_RE = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+)")
_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?")
_MONTH_RE = re.compile(r"(\d{4})[-/](\d{2})")
_SLASH_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_UNIT_RE = re.compile(r"[\(\[\{]([^\)\]\}]{1,12})[\)\]\}]")
_SEP_RE = re.compile(r"^sep=(.)$", re.IGNORECASE)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_EXCEL_ROWS = 1_048_576
_EXCEL_COLUMNS = 16_384
_EXCEL_CELL = 32_767
_SCHEMA_ROWS = 2_000

_TYPE_ORDER = {"empty": 0, "boolean": 1, "integer": 2, "decimal": 3, "date": 4, "text": 5}


def _date_key(text: str) -> Optional[Tuple[str, str]]:
    """Return (sortable, display) for a recognisable date, otherwise None."""
    match = _DATE_RE.fullmatch(text)
    if match:
        year, month, day, hour, minute, second = match.groups()
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            sortable = f"{year}-{month}-{day}"
            display = sortable
            if hour:
                display += f" {hour}:{minute}" + (f":{second}" if second else "")
            return sortable, display
    match = _MONTH_RE.fullmatch(text)
    if match and 1 <= int(match.group(2)) <= 12:
        value = f"{match.group(1)}-{match.group(2)}"
        return value, value
    match = _SLASH_DATE_RE.fullmatch(text)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year}-{month:02d}-{day:02d}", f"{day:02d}/{month:02d}/{year}"
    return None


def _cell_type(text: str) -> str:
    if not text:
        return "empty"
    if _date_key(text):
        return "date"
    if _INT_RE.fullmatch(text):
        return "integer"
    if _DECIMAL_RE.fullmatch(text):
        return "decimal"
    if text.lower() in ("true", "false", "yes", "no"):
        return "boolean"
    return "text"


def _formula_risk(cell: str) -> bool:
    """Cells that spreadsheet software may execute as a formula."""
    if not cell:
        return False
    if cell[0] in "\t\r":
        return True
    text = cell.lstrip()
    if not text:
        return False
    if text[0] in "=+@":
        return True
    return text[0] == "-" and len(text) > 1 and not text[1].isdigit() and text[1] != "."


def _column_label(header: Optional[List[str]], index: int) -> str:
    if header and index < len(header) and header[index]:
        return header[index]
    return f"Column {index + 1}"


def _csv_details(text: str, raw: bytes, extension: str, mime: str,
                 encoding: Optional[str]) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    fields: List[Dict[str, Any]] = []
    notes: List[str] = []
    warnings: List[str] = []

    body = text
    directive = None
    first_line, _, remainder = text.partition("\n")
    match = _SEP_RE.match(first_line.strip().rstrip("\r"))
    if match:
        directive = match.group(1)
        body = remainder

    sample = "\n".join(body.splitlines()[:50])
    delimiter: Optional[str]
    quotechar = '"'
    escapechar: Optional[str] = None
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
        quotechar = dialect.quotechar or '"'
        escapechar = dialect.escapechar
    except csv.Error:
        counts = {candidate: sample.count(candidate) for candidate in (",", ";", "\t", "|")}
        best = max(counts, key=counts.get)
        delimiter = best if counts[best] else None

    parse_delimiter = delimiter or ","
    reader = csv.reader(io.StringIO(body), delimiter=parse_delimiter, quotechar=quotechar)

    header: Optional[List[str]] = None
    rows = 0
    blank_lines = 0
    total_cells = 0
    empty_cells = 0
    ragged = 0
    longest = 0
    formulas = 0
    width = 0
    schema_rows = 0
    types: Dict[int, Counter] = {}
    empties: Dict[int, int] = {}
    date_range: Dict[int, List[str]] = {}

    for row in reader:
        if not row or not any(cell.strip() for cell in row):
            blank_lines += 1
            continue
        if header is None:
            header = row
            total_cells += len(row)
            width = len(row)
            for index, cell in enumerate(row):
                longest = max(longest, len(cell))
                if not cell.strip():
                    empty_cells += 1
                    empties[index] = empties.get(index, 0) + 1
            continue

        rows += 1
        width = max(width, len(row))
        if len(row) != len(header):
            ragged += 1
        total_cells += len(row)
        infer = schema_rows < _SCHEMA_ROWS
        for index, cell in enumerate(row):
            longest = max(longest, len(cell))
            text_cell = cell.strip()
            if not text_cell:
                empty_cells += 1
                empties[index] = empties.get(index, 0) + 1
                continue
            if _formula_risk(cell):
                formulas += 1
            if not infer:
                continue
            column_types = types.setdefault(index, Counter())
            kind = _cell_type(text_cell)
            column_types[kind] += 1
            if kind == "date":
                key = _date_key(text_cell)
                if key:
                    window = date_range.get(index)
                    if window is None:
                        date_range[index] = [key[0], key[1], key[0], key[1]]
                    else:
                        if key[0] < window[0]:
                            window[0], window[1] = key[0], key[1]
                        if key[0] > window[2]:
                            window[2], window[3] = key[0], key[1]
        if infer:
            schema_rows += 1

    columns = len(header) if header else width

    fields.append(_field("Document", "format", "Format",
                         "TSV (tab-separated)" if delimiter == "\t" else "CSV (separator delimited)"))
    fields.append(_field("Document", "header", "Header row",
                         ", ".join(header[:20]) if header else "None found"))
    if directive:
        fields.append(_field("Document", "excelDirective", "Excel directive", f"sep={directive}"))
    fields.append(_field("Technical", "columns", "Columns", columns))
    fields.append(_field("Technical", "rows", "Rows (excluding header)", rows))
    fields.append(_field("Technical", "delimiter", "Delimiter",
                         _DELIMITER_NAMES.get(delimiter, repr(delimiter))
                         if delimiter else "None (single column)"))
    fields.append(_field("Technical", "quoteCharacter", "Quote character", quotechar))
    fields.append(_field("Technical", "quoting", "Quoting",
                         "Present" if raw.count(quotechar.encode("utf-8", "ignore")) else "None"))
    fields.append(_field("Technical", "escapeCharacter", "Escape character", escapechar or "None"))
    fields.append(_field("Technical", "encoding", "Encoding", encoding or "Unknown"))

    ending, crlf, lf, cr = _line_endings(raw)
    if ending == "Mixed":
        parts = []
        if crlf:
            parts.append(f"CRLF x{crlf}")
        if lf:
            parts.append(f"LF x{lf}")
        if cr:
            parts.append(f"CR x{cr}")
        ending = "Mixed (" + ", ".join(parts) + ")"
    fields.append(_field("Technical", "lineEndings", "Line endings", ending))
    fields.append(_field("Technical", "finalNewline", "Ends with newline",
                         "Yes" if raw.endswith((b"\n", b"\r")) else "No"))
    fields.append(_field("Technical", "totalCells", "Total cells", total_cells))
    fields.append(_field("Technical", "emptyCells", "Empty cells", empty_cells))
    fields.append(_field("Technical", "longestCell", "Longest cell (characters)", longest))

    control = len(_CONTROL_RE.findall(text))
    fields.append(_field("Technical", "controlCharacters", "Control characters",
                         control if control else "None"))
    if blank_lines:
        fields.append(_field("Technical", "blankLines", "Blank lines", blank_lines))

    if types:
        described = []
        for index in range(columns):
            column_types = types.get(index)
            if column_types:
                kind = max(column_types.items(), key=lambda item: (item[1], _TYPE_ORDER[item[0]]))[0]
            else:
                kind = "empty"
            described.append(f"{_column_label(header, index)}: {kind}")
        fields.append(_field("Structural", "columnTypes", "Column types", "; ".join(described)))

    if date_range:
        windows = []
        for index in sorted(date_range):
            low, low_text, high, high_text = date_range[index]
            windows.append(f"{_column_label(header, index)}: {low_text} to {high_text}")
        fields.append(_field("Structural", "dateRange", "Date range", "; ".join(windows)))

    units = []
    if header:
        for index, name in enumerate(header):
            match = _UNIT_RE.search(name or "")
            if match:
                units.append(f"{name}: {match.group(1)}")
    if units:
        fields.append(_field("Structural", "units", "Units", "; ".join(units[:20])))

    fields.append(_field("Structural", "sha256", "SHA-256 fingerprint",
                         hashlib.sha256(raw).hexdigest()))

    if ragged:
        warnings.append(f"{ragged} row(s) have a different number of fields than the header.")
    if formulas:
        warnings.append(
            f"{formulas} cell(s) start with a formula character (=, +, - or @) "
            "and may run when the file is opened in a spreadsheet."
        )
    damage = text.count("\ufffd")
    if damage:
        warnings.append(f"{damage} replacement character(s) found; the text encoding may be wrong.")
    if rows + 1 > _EXCEL_ROWS:
        warnings.append(f"The file has more than {_EXCEL_ROWS:,} rows; Excel will not open all of it.")
    if columns > _EXCEL_COLUMNS:
        warnings.append(f"The file has more than {_EXCEL_COLUMNS:,} columns; Excel will not open all of it.")
    if longest > _EXCEL_CELL:
        warnings.append(
            f"The longest cell has {longest:,} characters; Excel truncates cells above "
            f"{_EXCEL_CELL:,}."
        )

    if header:
        personal = [name for name in header
                    if name and any(word in name.lower() for word in _PII_WORDS)]
        if personal:
            notes.append(
                "Column names suggest personal data: "
                + ", ".join(personal[:8])
                + ". Review the file before sharing."
            )
        duplicates = [name for name, count in Counter(name for name in header if name).items() if count > 1]
        if duplicates:
            notes.append("Duplicate column names: " + ", ".join(duplicates[:8]) + ".")
        unnamed = sum(1 for name in header if not name.strip())
        if unnamed:
            notes.append(f"{unnamed} column(s) have no name.")
    if schema_rows >= _SCHEMA_ROWS:
        notes.append(
            f"Column types are inferred from the first {_SCHEMA_ROWS:,} data rows; "
            "the counts above cover the whole file."
        )
    return fields, notes, warnings


# --------------------------------------------------------------------------- #
# Programming languages and structured text
# --------------------------------------------------------------------------- #

# extension -> (label, comment family, analysis family)
_CODE_LANGUAGES: Dict[str, Tuple[str, str, str]] = {
    "py": ("Python", "py", "py"), "pyi": ("Python stub", "py", "py"),
    "pyw": ("Python", "py", "py"),
    "js": ("JavaScript", "js", "js"), "mjs": ("JavaScript", "js", "js"),
    "cjs": ("JavaScript", "js", "js"), "jsx": ("React JSX", "js", "js"),
    "ts": ("TypeScript", "js", "js"), "tsx": ("React TSX", "js", "js"),
    "mts": ("TypeScript", "js", "js"), "cts": ("TypeScript", "js", "js"),
    "vue": ("Vue component", "html", "none"),
    "svelte": ("Svelte component", "html", "none"),
    "java": ("Java", "js", "java"), "kt": ("Kotlin", "js", "java"),
    "kts": ("Kotlin script", "js", "java"), "scala": ("Scala", "js", "java"),
    "groovy": ("Groovy", "js", "java"), "gradle": ("Gradle build script", "js", "java"),
    "c": ("C", "c", "c"), "h": ("C header", "c", "c"),
    "cc": ("C++", "c", "c"), "cpp": ("C++", "c", "c"), "cxx": ("C++", "c", "c"),
    "hpp": ("C++ header", "c", "c"), "hxx": ("C++ header", "c", "c"),
    "m": ("Objective-C / MATLAB", "c", "c"), "mm": ("Objective-C++", "c", "c"),
    "cs": ("C#", "c", "cs"), "rs": ("Rust", "c", "rs"),
    "go": ("Go", "c", "go"), "swift": ("Swift", "c", "swift"),
    "php": ("PHP", "c", "php"), "dart": ("Dart", "c", "c"),
    "zig": ("Zig", "c", "c"), "v": ("Verilog / V", "c", "c"),
    "sol": ("Solidity", "c", "c"), "hs": ("Haskell", "sql", "none"),
    "erb": ("Erlang", "sql", "none"),
    "rb": ("Ruby", "rb", "rb"), "pl": ("Perl", "rb", "rb"),
    "pm": ("Perl", "rb", "rb"), "r": ("R", "rb", "rb"),
    "jl": ("Julia", "rb", "rb"), "ex": ("Elixir", "rb", "rb"),
    "exs": ("Elixir script", "rb", "rb"), "nim": ("Nim", "rb", "rb"),
    "clj": ("Clojure", "asm", "none"),
    "lua": ("Lua", "lua", "rb"),
    "sh": ("Shell", "sh", "sh"), "bash": ("Bash script", "sh", "sh"),
    "zsh": ("Zsh script", "sh", "sh"), "fish": ("Fish script", "sh", "sh"),
    "ps1": ("PowerShell", "ps", "sh"),
    "bat": ("Windows batch", "none", "none"), "cmd": ("Windows batch", "none", "none"),
    "html": ("HTML", "html", "none"), "htm": ("HTML", "html", "none"),
    "xml": ("XML", "html", "none"), "md": ("Markdown", "html", "none"),
    "markdown": ("Markdown", "html", "none"), "rst": ("reStructuredText", "html", "none"),
    "css": ("CSS", "css", "css"), "scss": ("SCSS", "css", "css"),
    "sass": ("Sass", "css", "css"), "less": ("Less", "css", "css"),
    "sql": ("SQL", "sql", "none"),
    "texi": ("LaTeX", "tex", "none"), "tex": ("LaTeX", "tex", "none"),
    "json": ("JSON", "json", "none"), "yaml": ("YAML", "yaml", "none"),
    "yml": ("YAML", "yaml", "none"), "toml": ("TOML", "ini", "none"),
    "ini": ("Configuration file", "ini", "none"),
    "cfg": ("Configuration file", "ini", "none"),
    "conf": ("Configuration file", "ini", "none"),
    "asm": ("Assembly", "asm", "none"), "s": ("Assembly", "asm", "none"),
    "fs": ("F#", "js", "none"), "fsx": ("F# script", "js", "none"),
    "vb": ("Visual Basic", "none", "none"),
    "tf": ("Terraform", "sh", "none"), "hcl": ("HCL configuration", "sh", "none"),
}

_CODE_FILENAMES = {
    "dockerfile": ("Dockerfile", "sh", "sh", "dockerfile"),
    "makefile": ("Makefile", "sh", "sh", "makefile"),
    "cmakelists.txt": ("CMake", "sh", "none", "cmake"),
    "gemfile": ("Ruby (Bundler)", "rb", "rb", "rb"),
    "rakefile": ("Ruby (Rake)", "rb", "rb", "rb"),
    "vagrantfile": ("Ruby (Vagrant)", "rb", "rb", "rb"),
    "procfile": ("Procfile", "sh", "none", "procfile"),
    ".bashrc": ("Bash configuration", "sh", "sh", "sh"),
    ".zshrc": ("Zsh configuration", "sh", "sh", "sh"),
}

_CODE_MIME = {
    "py": "text/x-python", "pyi": "text/x-python", "pyw": "text/x-python",
    "js": "text/javascript", "mjs": "text/javascript", "cjs": "text/javascript",
    "jsx": "text/jsx", "ts": "text/typescript", "tsx": "text/tsx",
    "mts": "text/typescript", "cts": "text/typescript",
    "json": "application/json", "xml": "application/xml",
    "yaml": "text/yaml", "yml": "text/yaml", "toml": "text/x-toml",
    "html": "text/html", "htm": "text/html", "vue": "text/x-vue",
    "svelte": "text/x-svelte", "md": "text/markdown", "markdown": "text/markdown",
    "rst": "text/x-rst", "css": "text/css", "scss": "text/x-scss",
    "sass": "text/x-sass", "less": "text/x-less",
    "java": "text/x-java", "kt": "text/x-kotlin", "kts": "text/x-kotlin",
    "scala": "text/x-scala", "groovy": "text/x-groovy", "gradle": "text/x-gradle",
    "c": "text/x-c", "h": "text/x-c", "cc": "text/x-c++", "cpp": "text/x-c++",
    "cxx": "text/x-c++", "hpp": "text/x-c++", "hxx": "text/x-c++",
    "m": "text/x-objc", "mm": "text/x-objc++", "cs": "text/x-csharp",
    "rs": "text/x-rust", "go": "text/x-go", "swift": "text/x-swift",
    "php": "text/x-php", "dart": "text/x-dart", "zig": "text/x-zig",
    "rb": "text/x-ruby", "pl": "text/x-perl", "pm": "text/x-perl",
    "r": "text/x-r", "jl": "text/x-julia", "ex": "text/x-elixir",
    "exs": "text/x-elixir", "lua": "text/x-lua", "nim": "text/x-nim",
    "sh": "text/x-shellscript", "bash": "text/x-shellscript",
    "zsh": "text/x-shellscript", "fish": "text/x-shellscript",
    "ps1": "text/x-powershell", "bat": "text/x-batch", "cmd": "text/x-batch",
    "sql": "text/x-sql", "ini": "text/x-ini", "cfg": "text/x-ini",
    "conf": "text/x-ini", "asm": "text/x-asm", "s": "text/x-asm",
    "tex": "text/x-tex", "hs": "text/x-haskell", "clj": "text/x-clojure",
    "sol": "text/x-solidity", "tf": "text/x-terraform", "hcl": "text/x-hcl",
}


def _code_mime(extension: str) -> str:
    return _CODE_MIME.get(extension, f"text/x-{extension}")


_DOC_FORMATS = {
    "JSON": "JSON data", "XML": "XML document", "YAML": "YAML configuration",
    "TOML": "TOML configuration", "Markdown": "Markdown document",
    "reStructuredText": "reStructuredText document", "HTML": "HTML document",
    "CSS": "CSS stylesheet", "SCSS": "SCSS stylesheet", "Sass": "Sass stylesheet",
    "Less": "Less stylesheet", "SQL": "SQL script", "Shell": "Shell script",
    "Bash script": "Bash script", "Zsh script": "Zsh script",
    "Fish script": "Fish script", "PowerShell": "PowerShell script",
    "Windows batch": "Windows batch script", "LaTeX": "LaTeX document",
    "Configuration file": "Configuration file", "Dockerfile": "Dockerfile",
    "Makefile": "Makefile", "CMake": "CMake build script",
    "Terraform": "Terraform configuration", "HCL configuration": "HCL configuration",
    "Assembly": "Assembly source", "Solidity": "Solidity contract",
}

_COMMENT_LINE = {
    "py": ("#",), "js": ("//",), "c": ("//",), "rb": ("#",),
    "lua": ("--",), "sh": ("#",), "ps": ("#",), "sql": ("--",),
    "css": (), "html": (), "asm": (";",), "tex": ("%",),
    "json": (), "yaml": ("#",), "ini": (";", "#"), "none": (),
}

_COMMENT_BLOCK = {
    "py": (('"""', '"""'), (", ")),
    "js": (("/*", "*/"),), "c": (("/*", "*/"),), "css": (("/*", "*/"),),
    "html": (("<!--", "-->"),), "lua": (("--[[", "]]"),),
    "ps": (("<#", "#>"),), "sql": (("/*", "*/"),), "none": (),
}

_IMPORT_PATTERNS = {
    "py": (r"^\s*import\s+([\w\.]+)", r"^\s*from\s+([\w\.]+)\s+import\b"),
    "js": (r"""^\s*import\s+(?:[^'"
]*?\s+from\s+)?['"]([^'"]+)['"]""",
           r"""require\(\s*['"]([^'"]+)['"]"""),
    "java": (r"^\s*import\s+(?:static\s+)?([\w\.\*]+)\s*;",),
    "c": (r'^\s*#\s*include\s*[<"]([^>"]+)[>"]',),
    "cs": (r"^\s*using\s+([\w\.]+)\s*;",),
    "rs": (r"^\s*(?:pub\s+)?use\s+([\w:]+)",),
    "rb": (r"""^\s*require(?:_relative)?\s+['"]([^'"]+)['"]""",
           r"""^\s*load\s+['"]([^'"]+)['"]"""),
    "php": (r"""^\s*(?:require|include)(?:_once)?\s*\(?\s*['"]([^'"]+)['"]""",),
    "swift": (r"^\s*import\s+(\w+)",),
    "sh": (r"^\s*(?:source|\.)\s+(\S+)",),
    "css": (r"""@import\s+(?:url\()?\s*['"]?([^'"\)\s;]+)""",),
}

_DEF_PATTERNS = {
    "py": (r"^[ 	]*(?:async\s+)?def\s+\w+", r"^[ 	]*class\s+\w+"),
    "js": (r"\bfunction\s+\w+|\b=>\b", r"\bclass\s+\w+"),
    "java": (r"\b(?:public|private|protected|static|abstract|final|synchronized|override)\s+[\w<>\[\],\. ]+\s+\w+\s*\(",
             r"\b(?:class|interface|enum|record)\s+\w+"),
    "c": (r"^[ 	]*(?:static\s+|inline\s+|extern\s+|const\s+|unsigned\s+|signed\s+)*"
          r"[A-Za-z_][\w\*]*\s+\**([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{?",
          r"\b(?:class|struct|union|enum)\s+\w+"),
    "go": (r"^func\s+(?:\([^)]*\)\s*)?\w+", r"\btype\s+\w+\s+(?:struct|interface)\b"),
    "rs": (r"\bfn\s+\w+", r"\b(?:struct|enum|trait|impl)\s+\w+"),
    "rb": (r"^[ 	]*def\s+[\w\.\?!=]+", r"^[ 	]*class\s+\w+"),
    "php": (r"\bfunction\s+\w+", r"\b(?:class|interface|trait)\s+\w+"),
    "swift": (r"\bfunc\s+\w+", r"\b(?:class|struct|enum|protocol)\s+\w+"),
    "sh": (r"^[ 	]*(?:function\s+)?[\w-]+\s*\(\)", None),
}

_SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    "AWS access key": re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])"),
    "GitHub token": re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{36,}"),
    "Slack token": re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}"),
    "Google API key": re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{35}"),
    "assigned secret": re.compile(
        r"""(?i)(?:api[_-]?key|secret|passwd|password|access[_-]?token|auth[_-]?token)\s*[:=]\s*['"][^'"\s]{8,}['"]"""),
}

_SECRET_MARKERS = {
    "private key": ("PRIVATE KEY",),
    "AWS access key": ("AKIA",),
    "GitHub token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
    "Slack token": ("xox",),
    "Google API key": ("AIza",),
}

_SECRET_KEYWORDS = (
    "api_key", "apikey", "api-key", "secret", "passwd", "password",
    "access_token", "auth_token",
)


def _secret_hits(text: str) -> Tuple[int, int]:
    """Count credential-looking lines without ever returning their values."""
    hits = 0
    keys = 0
    for name, pattern in _SECRET_PATTERNS.items():
        markers = _SECRET_MARKERS.get(name)
        if markers and not any(marker in text for marker in markers):
            continue
        if not markers:
            continue
        found = len(pattern.findall(text))
        hits += found
        if name == "private key":
            keys = found
    lowered = text.lower()
    if any(keyword in lowered for keyword in _SECRET_KEYWORDS):
        hits += len(_SECRET_PATTERNS["assigned secret"].findall(text))
    return hits, keys


_GENERATED_RE = re.compile(
    r"@generated|do not edit|auto-?generated|automatically generated|generated by",
    re.IGNORECASE,
)
_SPDX_RE = re.compile(r"SPDX-License-Identifier:\s*([\w\.\-\+]+)")


def _code_language(name: str) -> Optional[Tuple[str, str, str, str]]:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    lower = base.lower()
    if lower in _CODE_FILENAMES:
        return _CODE_FILENAMES[lower]
    if "." not in lower:
        return None
    extension = lower.rsplit(".", 1)[-1]
    entry = _CODE_LANGUAGES.get(extension)
    if not entry:
        return None
    label, comment_style, group = entry
    return label, comment_style, group, extension


def _code_imports(group: str, text: str) -> List[str]:
    found: List[str] = []
    if group == "go":
        for body in re.findall(r"import\s*\((.*?)\)", text, re.S):
            found.extend(re.findall(r'"([^"]+)"', body))
        found.extend(re.findall(r'^\s*import\s+(?:[\w\.]+\s+)?"([^"]+)"', text, re.M))
    else:
        for pattern in _IMPORT_PATTERNS.get(group, ()):
            found.extend(re.findall(pattern, text, re.M))
    unique: List[str] = []
    for item in found:
        item = item.strip()
        if item and item not in unique:
            unique.append(item)
    return unique


def _code_definitions(group: str, text: str) -> Tuple[int, int]:
    patterns = _DEF_PATTERNS.get(group)
    if not patterns:
        return 0, 0
    if group == "c":
        matches = re.findall(patterns[0], text, re.M)
        keywords = {"if", "for", "while", "switch", "return", "sizeof", "catch", "do"}
        functions = sum(1 for name in matches if name not in keywords)
    else:
        functions = len(re.findall(patterns[0], text, re.M))
    classes = len(re.findall(patterns[1], text, re.M)) if patterns[1] else 0
    return functions, classes


def _structured_extras(extension: str, text: str, raw: bytes) -> Tuple[List[Dict[str, Any]], List[str]]:
    fields: List[Dict[str, Any]] = []
    notes: List[str] = []
    if len(raw) > 5 * 1024 * 1024:
        return fields, notes
    if extension == "json":
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError) as exc:
            line = getattr(exc, "lineno", "unknown")
            fields.append(_field("Structural", "jsonState", "JSON structure",
                                 f"Not valid (line {line})"))
        else:
            if isinstance(data, dict):
                described = f"Valid object with {len(data)} top-level key(s)"
            elif isinstance(data, list):
                described = f"Valid array with {len(data)} item(s)"
            else:
                described = "Valid single value"
            fields.append(_field("Structural", "jsonState", "JSON structure", described))
    elif extension == "xml" and "<!DOCTYPE" not in text[:4096].upper():
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError as exc:
            fields.append(_field("Structural", "xmlState", "XML structure",
                                 f"Not well-formed (line {exc.position[0]})"))
        else:
            tag = root.tag.rsplit("}", 1)[-1]
            fields.append(_field("Structural", "xmlState", "XML structure",
                                 f"Well-formed, root <{tag}>, {len(root)} direct child element(s)"))
    return fields, notes


def _code_details(text: str, raw: bytes, encoding: Optional[str], label: str,
                  comment_style: str, group: str, extension: str
                  ) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    lines = text.splitlines()
    total = len(lines)
    blank = 0
    comment = 0
    longest = 0
    tab_lines = 0
    space_lines = 0
    widths: Counter = Counter()

    prefixes = _COMMENT_LINE.get(comment_style, ())
    blocks = _COMMENT_BLOCK.get(comment_style, ())
    triggers = {prefix[0] for prefix in prefixes}
    triggers.update(opener[0] for opener, _closer in blocks)
    closing: Optional[str] = None

    for line in lines:
        stripped = line.lstrip()
        if not stripped:
            blank += 1
            continue
        if closing is not None:
            comment += 1
            if closing in stripped:
                closing = None
            continue
        line_length = len(line)
        if line_length > longest:
            longest = line_length
        indent = line[:line_length - len(stripped)]
        if indent:
            if indent[0] == "	":
                tab_lines += 1
            else:
                space_lines += 1
                widths[len(indent)] += 1
        if stripped[0] not in triggers:
            continue
        opened = False
        for opener, closer in blocks:
            if stripped.startswith(opener):
                comment += 1
                if closer not in stripped[len(opener):]:
                    closing = closer
                opened = True
                break
        if opened:
            continue
        if prefixes and stripped.startswith(prefixes):
            comment += 1

    code_lines = max(total - blank - comment, 0)
    interpreter = None
    if text.startswith("#!"):
        first = text.splitlines()[0][2:].strip()
        if first:
            interpreter = first.split()[0]

    if tab_lines and space_lines:
        indentation = "Mixed (tabs + spaces)"
    elif tab_lines:
        indentation = "Tabs"
    elif space_lines:
        width = max(widths, key=widths.get) if widths else 0
        indentation = f"{width} space(s)"
    else:
        indentation = "None"

    ending, crlf, lf, cr = _line_endings(raw)
    if ending == "Mixed":
        parts = []
        if crlf:
            parts.append(f"CRLF x{crlf}")
        if lf:
            parts.append(f"LF x{lf}")
        if cr:
            parts.append(f"CR x{cr}")
        ending = "Mixed (" + ", ".join(parts) + ")"

    format_label = _DOC_FORMATS.get(label, f"{label} source")
    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format", format_label),
        _field("Technical", "lines", "Lines", total),
        _field("Technical", "codeLines", "Code lines", code_lines),
        _field("Technical", "commentLines", "Comment lines", comment),
        _field("Technical", "blankLines", "Blank lines", blank),
        _field("Technical", "characters", "Characters", len(text)),
        _field("Technical", "encoding", "Encoding", encoding or "Unknown"),
        _field("Technical", "indentation", "Indentation", indentation),
        _field("Technical", "longestLine", "Longest line (characters)", longest),
        _field("Technical", "lineEndings", "Line endings", ending),
        _field("Technical", "finalNewline", "Ends with newline",
               "Yes" if raw.endswith((b"\n", b"\r")) else "No"),
    ]
    if interpreter:
        fields.append(_field("Technical", "interpreter", "Interpreter", interpreter))

    control = len(_CONTROL_RE.findall(text))
    fields.append(_field("Technical", "controlCharacters", "Control characters",
                         control if control else "None"))

    imports = _code_imports(group, text)
    if imports:
        shown = ", ".join(imports[:15])
        if len(imports) > 15:
            shown += f" (+{len(imports) - 15} more)"
        fields.append(_field("Structural", "imports", "Imports / dependencies", shown))

    functions, classes = _code_definitions(group, text)
    if functions or classes:
        described = []
        if functions:
            described.append(f"{functions} function(s)")
        if classes:
            described.append(f"{classes} class/type(s)")
        fields.append(_field("Structural", "definitions", "Definitions (approx.)",
                             ", ".join(described)))

    markers = Counter()
    for marker in ("TODO", "FIXME", "HACK", "XXX"):
        found = text.count(marker)
        if found:
            markers[marker] = found
    if markers:
        fields.append(_field("Structural", "markers", "TODO / FIXME markers",
                             ", ".join(f"{name} x{count}" for name, count in markers.most_common())))

    head = "\n".join(lines[:20])
    spdx = _SPDX_RE.search(head)
    if spdx:
        license_label = f"SPDX {spdx.group(1)}"
    elif re.search(r"\blicen[cs]e\b|\bcopyright\b|\(\bc\)\s*\d{4}", head, re.IGNORECASE):
        license_label = "Header present"
    else:
        license_label = "None detected"
    fields.append(_field("Structural", "license", "License header", license_label))

    generated = bool(_GENERATED_RE.search(head))
    fields.append(_field("Structural", "generated", "Generated file",
                         "Yes" if generated else "No"))

    minified = longest > 5000 or (total < 500 and total > 0 and len(text) / total > 250)
    if minified:
        fields.append(_field("Structural", "minified", "Minified / bundled",
                             "Yes (long lines, little structure)"))

    structured, structured_notes = _structured_extras(extension, text, raw)
    fields.extend(structured)

    secret_hits, private_keys = _secret_hits(text)
    if secret_hits:
        fields.append(_field("Structural", "credentialMarkers", "Credential-like patterns",
                             f"{secret_hits} match(es), values not shown"))

    fields.append(_field("Structural", "sha256", "SHA-256 fingerprint",
                         hashlib.sha256(raw).hexdigest()))

    notes: List[str] = list(structured_notes)
    warnings: List[str] = []
    if private_keys:
        warnings.append(
            f"{private_keys} private key block(s) found. Remove them before sharing this file."
        )
    if secret_hits - private_keys:
        warnings.append(
            f"{secret_hits - private_keys} line(s) look like they contain hardcoded "
            "credentials. Values are not shown; check them before sharing."
        )
    if tab_lines and space_lines:
        warnings.append("Indentation mixes tabs and spaces, which can break some languages.")
    if minified:
        notes.append("The file looks minified or machine-generated, so line-level fields are approximate.")
    if generated:
        notes.append("The file appears to be generated automatically; edits are usually overwritten.")
    damage = text.count("\ufffd")
    if damage:
        warnings.append(f"{damage} replacement character(s) found; the text encoding may be wrong.")
    return fields, notes, warnings


_SCRIPT_LABELS = {
    "sh": "Shell script", "bash": "Bash script", "zsh": "Zsh script",
    "bat": "Windows batch script", "cmd": "Windows batch script",
    "ps1": "PowerShell script", "py": "Python script", "pl": "Perl script",
    "rb": "Ruby script", "js": "JavaScript script",
}


def _plain_text_details(text: str, raw: bytes, encoding: Optional[str],
                        extension: str = "") -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    label = _SCRIPT_LABELS.get(extension, "Plain text")
    interpreter = None
    if text.startswith("#!"):
        first = text.splitlines()[0][2:].strip()
        if first:
            label = f"Script ({first[:60]})"
            interpreter = first.split()[0]
    fields: List[Dict[str, Any]] = [
        _field("Document", "format", "Format", label),
        _field("Technical", "lines", "Lines", len(text.splitlines())),
        _field("Technical", "characters", "Characters", len(text)),
        _field("Technical", "encoding", "Encoding", encoding or "Unknown"),
    ]
    ending, crlf, lf, cr = _line_endings(raw)
    if ending == "Mixed":
        parts = []
        if crlf:
            parts.append(f"CRLF x{crlf}")
        if lf:
            parts.append(f"LF x{lf}")
        if cr:
            parts.append(f"CR x{cr}")
        ending = "Mixed (" + ", ".join(parts) + ")"
    fields.append(_field("Technical", "lineEndings", "Line endings", ending))
    fields.append(_field("Technical", "finalNewline", "Ends with newline",
                         "Yes" if raw.endswith((b"\n", b"\r")) else "No"))
    control = len(_CONTROL_RE.findall(text))
    fields.append(_field("Technical", "controlCharacters", "Control characters",
                         control if control else "None"))
    if interpreter:
        fields.append(_field("Technical", "interpreter", "Interpreter", interpreter))
    fields.append(_field("Structural", "sha256", "SHA-256 fingerprint",
                         hashlib.sha256(raw).hexdigest()))

    warnings: List[str] = []
    damage = text.count("\ufffd")
    if damage:
        warnings.append(f"{damage} replacement character(s) found; the text encoding may be wrong.")
    return fields, [], warnings


def _read_text(raw: bytes, name: str) -> Dict[str, Any]:
    text, encoding = _decode_text(raw)
    mime = _mime(raw, name)
    if text is None:
        return _finish(
            _kind_from_mime(mime), mime, len(raw), [],
            editable=[], can_edit=False, can_strip=False,
            extra={"notes": ["The text encoding could not be detected."]},
        )

    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    is_csv = extension in ("csv", "tsv") or mime in _CSV_MIME
    code_info = None if is_csv else _code_language(name)
    if is_csv:
        fields, notes, warnings = _csv_details(text, raw, extension, mime, encoding)
    elif code_info:
        label, comment_style, group, code_extension = code_info
        mime = _code_mime(code_extension)
        fields, notes, warnings = _code_details(
            text, raw, encoding, label, comment_style, group, code_extension)
    else:
        fields, notes, warnings = _plain_text_details(text, raw, encoding, extension)

    return _finish(
        "document", mime, len(raw), fields,
        editable=[], can_edit=False, can_strip=False,
        extra={"notes": notes} if notes else None,
        extra_warnings=warnings or None,
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

_FILE_KIND = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "text": "document",
}


def _kind_from_mime(mime: str) -> str:
    major = (mime or "").split("/", 1)[0].lower()
    if major in _FILE_KIND:
        return _FILE_KIND[major]
    if "ole" in mime:
        return "document"
    if any(word in mime for word in ("executable", "portable-executable", "mach-binary", "sharedlib")):
        return "executable"
    if any(word in mime for word in ("zip", "rar", "tar", "gzip", "7z", "compressed")):
        return "archive"
    return "file"


def _size_text(size: int) -> str:
    """Human size in MB, with GB in brackets."""
    mb = size / (1024 ** 2)
    if mb < 1:
        kb = size / 1024
        return f"{kb:.1f} KB ({mb:.3f} MB)"
    gb = size / (1024 ** 3)
    return f"{mb:.1f} MB ({gb:.3f} GB)"


def _short_size(size: int) -> str:
    """Compact size for archive internals (bytes, KB or MB)."""
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    if size < 1024 ** 3:
        return f"{size / (1024 ** 2):.1f} MB"
    return f"{size / (1024 ** 3):.2f} GB"


def _file_fields(name: str, size: int, last_modified: Optional[float]) -> List[Dict[str, Any]]:
    """Facts every file has, whatever its format."""
    fields = [
        _field("File", "name", "File name", name),
        _field("File", "size", "Size", _size_text(size)),
    ]
    if last_modified:
        stamp = float(last_modified)
        if stamp > 1e11:  # browsers report milliseconds
            stamp /= 1000.0
        try:
            moment = datetime.fromtimestamp(stamp, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return fields
        fields.append(_field("File", "fileModified", "Last modified (system)",
                             moment.strftime("%Y-%m-%d %H:%M:%S UTC")))
    return fields


def read_metadata(raw: bytes, name: str = "file",
                  last_modified: Optional[float] = None) -> Dict[str, Any]:
    """Extract all readable metadata from any supported file.

    ``last_modified`` is the file's system modified time as epoch seconds or
    milliseconds. Browsers expose it as ``File.lastModified`` and it is the
    only OS timestamp a browser can give us; creation time stays with the
    operating system and is not available to a web upload.
    """
    _check(raw)
    name = name or "file"
    report = _read_any(raw, name)
    report["fields"] = _file_fields(name, len(raw), last_modified) + report["fields"]
    return report


def _read_any(raw: bytes, name: str) -> Dict[str, Any]:
    try:
        if raw.startswith(b"%PDF-"):
            return _read_pdf(raw, name)
        if raw.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            core = None
            try:
                archive, core = _core_xml(raw)
                archive.close()
            except Exception:  # noqa: BLE001
                core = None
            if core is not None:
                return _read_ooxml(raw, name)
            try:
                return _read_zip(raw, name)
            except MetadataError:
                pass
        if raw.startswith(b"\x7fELF"):
            return _read_elf(raw, name)
        if raw[:2] == b"MZ":
            stub = int.from_bytes(raw[0x3C:0x40], "little") if len(raw) >= 0x40 else 0
            if 0 <= stub < len(raw) - 4 and raw[stub:stub + 4] == b"PE\x00\x00":
                return _read_pe(raw, name)
            return _finish(
                "executable", "application/x-dosexec", len(raw),
                [_field("Document", "format", "Format", "MS-DOS executable or stub")],
                editable=[], can_edit=False, can_strip=False,
                extra={"notes": ["This is a DOS-style executable, not a modern PE file."]},
            )
        if raw[:4] in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                       b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe"):
            return _read_macho(raw, name)
        if raw.startswith(b"\x1f\x8b"):
            return _read_gzip(raw, name)
        if len(raw) > 262 and raw[257:262] == b"ustar":
            return _read_tar(raw, name)
        if raw.startswith((b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c")):
            return _read_archive_stub(raw, name)
        if (raw.startswith(b"\x89PNG") or raw.startswith(b"\xff\xd8\xff")
                or raw[:4] in (b"II*\x00", b"MM\x00*")
                or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")):
            return _read_image(raw, name)
        if raw[4:8] == b"ftyp":
            return _read_mp4(raw, name)
        if raw.startswith(b"\x1aE\xdf\xa3"):
            return _read_matroska(raw, name)
        if _looks_text(raw, name):
            return _read_text(raw, name)
    except MetadataError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MetadataError("Could not read metadata from this file.") from exc

    mime = _mime(raw, name)
    return _finish(
        _kind_from_mime(mime), mime, len(raw), [],
        editable=[], can_edit=False, can_strip=False,
    )


def write_metadata(raw: bytes, name: str = "file",
                   updates: Optional[Dict[str, str]] = None,
                   strip: bool = False) -> Tuple[bytes, str, str]:
    """Apply edits or remove metadata. Returns ``(bytes, filename, mime)``."""
    _check(raw)
    name = name or "file"
    updates = {str(k): "" if v is None else str(v) for k, v in (updates or {}).items()}
    if not updates and not strip:
        raise MetadataError("Nothing to change.")

    try:
        if raw.startswith(b"%PDF-"):
            data = _write_pdf(raw, updates, strip)
            mime = "application/pdf"
        elif raw.startswith(b"PK\x03\x04"):
            archive, core = _core_xml(raw)
            archive.close()
            if core is None:
                raise MetadataError("This file has no editable metadata.")
            data = _write_ooxml(raw, updates, strip)
            mime = "application/octet-stream"
        elif raw.startswith(b"\x89PNG") or raw.startswith(b"\xff\xd8\xff") or raw[:4] in (b"II*\x00", b"MM\x00*") or raw[:4] == b"RIFF":
            data, mime = _write_image(raw, updates, strip)
        else:
            raise MetadataError("This file type does not support metadata editing.")
    except MetadataError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MetadataError("Could not write metadata to this file.") from exc

    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if not stem.endswith("-metadata"):
        stem = f"{stem}-metadata"
    suffix = f".{ext}" if ext else ""
    filename = f"{stem}{suffix}"
    return data, filename, mime
