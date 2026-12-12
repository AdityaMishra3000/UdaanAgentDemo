"""Workbook ingestion module using standard library OOXML parsing."""

from __future__ import annotations

import datetime
import hashlib
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

REQUIRED_CAMPAIGN_COLUMNS = [
    "Date",
    "Platform",
    "Campaign",
    "Bid Strategy",
    "Target CPA (₹)",
    "Max CPC (₹)",
    "Daily Budget (₹)",
    "Impressions",
    "Clicks",
    "Cost (₹)",
    "Leads (platform)",
    "Search Impr. Share (%)",
    "Impr. Share Lost – Budget (%)",
    "Impr. Share Lost – Rank (%)",
    "Frequency",
]

REQUIRED_CRM_COLUMNS = [
    "Lead ID",
    "Date",
    "Time",
    "Source",
    "Name",
    "Phone",
    "Email",
    "City",
    "Course Interested",
    "Message",
]


@dataclass
class WorkbookData:
    campaign_headers: List[str]
    campaign_rows: List[Dict[str, Any]]
    crm_headers: List[str]
    crm_rows: List[Dict[str, Any]]
    source_sha256: str


def excel_serial_to_iso(serial: Any) -> str:
    """Convert an Excel 1900-epoch serial date or ISO string into YYYY-MM-DD."""
    if serial is None or serial == "":
        return ""
    if isinstance(serial, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", serial.strip()):
        return serial.strip()
    days = int(float(serial))
    return (datetime.date(1899, 12, 30) + datetime.timedelta(days=days)).isoformat()


def iso_to_excel_serial(iso_date: str) -> int:
    """Convert YYYY-MM-DD into an Excel 1900-epoch serial integer."""
    d = datetime.date.fromisoformat(iso_date)
    return (d - datetime.date(1899, 12, 30)).days


def _col_index(cell_ref: str) -> int:
    match = re.match(r"([A-Z]+)", cell_ref)
    if not match:
        raise ValueError(f"Invalid Excel cell reference: {cell_ref}")
    idx = 0
    for ch in match.group(1):
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _load_shared_strings(zf: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    ns = {"s": MAIN_NS}
    strings: List[str] = []
    for si in root.findall("s:si", ns):
        strings.append("".join(t.text or "" for t in si.findall(".//s:t", ns)))
    return strings


def _get_sheet_paths(zf: zipfile.ZipFile) -> Dict[str, str]:
    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
    rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rel_map: Dict[str, str] = {}
    for rel in rels_root:
        rid = rel.attrib.get("Id")
        target = rel.attrib.get("Target", "")
        if rid:
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            rel_map[rid] = target

    ns = {"s": MAIN_NS}
    sheets: Dict[str, str] = {}
    for sh in wb_root.findall(".//s:sheet", ns):
        name = sh.attrib.get("name", "")
        rid = sh.attrib.get(f"{{{REL_NS}}}id", "")
        if name and rid in rel_map:
            sheets[name] = rel_map[rid]
    return sheets


def _read_sheet_rows(zf: zipfile.ZipFile, sheet_path: str, shared_strings: List[str]) -> List[List[Any]]:
    root = ET.fromstring(zf.read(sheet_path))
    ns = {"s": MAIN_NS}
    rows: List[List[Any]] = []
    for row_el in root.findall(".//s:sheetData/s:row", ns):
        row_dict: Dict[int, Any] = {}
        for cell in row_el.findall("s:c", ns):
            ref = cell.attrib.get("r", "")
            idx = _col_index(ref)
            cell_type = cell.attrib.get("t", "")
            val: Any = None
            if cell_type == "inlineStr":
                is_el = cell.find("s:is", ns)
                if is_el is not None:
                    val = "".join(t.text or "" for t in is_el.findall(".//s:t", ns))
            elif cell_type == "s":
                v_el = cell.find("s:v", ns)
                if v_el is not None and v_el.text is not None:
                    val = shared_strings[int(v_el.text)]
            elif cell_type in ("str", "b"):
                v_el = cell.find("s:v", ns)
                val = v_el.text if v_el is not None else None
            else:
                v_el = cell.find("s:v", ns)
                if v_el is not None and v_el.text is not None:
                    raw = v_el.text
                    try:
                        num = float(raw)
                        val = int(num) if num.is_integer() else num
                    except ValueError:
                        val = raw
            row_dict[idx] = val
        if row_dict:
            max_col = max(row_dict.keys())
            rows.append([row_dict.get(i) for i in range(max_col + 1)])
    return rows


def _to_records(rows: List[List[Any]], required_cols: List[str], sheet_name: str) -> tuple[List[str], List[Dict[str, Any]]]:
    if not rows:
        raise ValueError(f"Sheet '{sheet_name}' is empty.")
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    missing = [col for col in required_cols if col not in headers]
    if missing:
        raise ValueError(f"Sheet '{sheet_name}' missing required columns: {missing}")

    records: List[Dict[str, Any]] = []
    for raw_row in rows[1:]:
        padded = raw_row + [None] * (len(headers) - len(raw_row))
        if all(v is None or str(v).strip() == "" for v in padded):
            continue
        rec = {headers[i]: padded[i] for i in range(len(headers))}
        records.append(rec)
    return headers, records


def load_workbook_data(path: Path | str) -> WorkbookData:
    """Read Campaign Data and CRM Leads from an .xlsx workbook with schema validation."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Workbook not found: {path}")

    raw_bytes = path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    with zipfile.ZipFile(path, "r") as zf:
        sheet_paths = _get_sheet_paths(zf)
        for required_sheet in ("Campaign Data", "CRM Leads"):
            if required_sheet not in sheet_paths:
                raise ValueError(f"Workbook missing required tab: '{required_sheet}'")
        shared_strings = _load_shared_strings(zf)

        camp_raw = _read_sheet_rows(zf, sheet_paths["Campaign Data"], shared_strings)
        crm_raw = _read_sheet_rows(zf, sheet_paths["CRM Leads"], shared_strings)

    camp_headers, camp_records = _to_records(camp_raw, REQUIRED_CAMPAIGN_COLUMNS, "Campaign Data")
    crm_headers, crm_records = _to_records(crm_raw, REQUIRED_CRM_COLUMNS, "CRM Leads")

    for rec in camp_records:
        rec["Date_Serial"] = int(float(rec["Date"]))
        rec["Date_ISO"] = excel_serial_to_iso(rec["Date"])

    for rec in crm_records:
        rec["Date_Serial"] = int(float(rec["Date"]))
        rec["Date_ISO"] = excel_serial_to_iso(rec["Date"])

    return WorkbookData(
        campaign_headers=camp_headers,
        campaign_rows=camp_records,
        crm_headers=crm_headers,
        crm_rows=crm_records,
        source_sha256=sha256,
    )
