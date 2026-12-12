"""Deterministic CRM lead classifier following exact client business rules."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.config import (
    DUMMY_PHONES,
    HOT_KEYWORDS,
    JUNK_NAME_EXACT,
    JUNK_NAME_TOKENS,
    UNRELATED_MESSAGE_PATTERNS,
    VALID_COURSES,
    WARM_KEYWORDS,
)


@dataclass
class ClassifiedLead:
    lead_id: str
    date_iso: str
    date_serial: int
    time: str
    source: str
    name: str
    raw_phone: str
    cleaned_phone: str
    course_interested: str
    message: str
    label: str
    interest: str
    junk_reasons: List[str] = field(default_factory=list)
    duplicate_of_lead_id: Optional[str] = None


@dataclass
class ClassificationSummary:
    total_leads: int
    valid_count: int
    junk_count: int
    duplicate_count: int
    hot_count: int
    warm_count: int
    cold_count: int
    junk_reason_counts: Dict[str, int]
    by_source: Dict[str, Dict[str, int]]


def clean_phone(phone: Any) -> str:
    """Remove +91 prefix, spaces, and hyphens from a phone number string."""
    raw = str(phone or "").strip()
    if raw.startswith("+91"):
        raw = raw[3:]
    elif raw.startswith("91") and len(re.sub(r"[\s\-]", "", raw)) == 12:
        raw = raw[2:]
    return raw.replace(" ", "").replace("-", "")


def is_valid_indian_mobile(cleaned: str) -> bool:
    """Check whether cleaned string is a valid, non-dummy 10-digit Indian mobile number."""
    if not re.fullmatch(r"[6-9]\d{9}", cleaned):
        return False
    if cleaned in DUMMY_PHONES:
        return False
    if len(set(cleaned)) == 1:
        return False
    return True


def is_junk_name(name: Any) -> bool:
    """Conservative test/gibberish name detector preserving ordinary Indian names."""
    normalized = re.sub(r"\s+", " ", str(name or "").strip().lower())
    if not normalized:
        return True
    if normalized in JUNK_NAME_EXACT:
        return True
    tokens = [t for t in re.split(r"[^a-z0-9]+", normalized) if t]
    if not tokens:
        return True
    if any(tok in JUNK_NAME_TOKENS for tok in tokens):
        return True
    compact = "".join(tokens)
    if len(compact) >= 3 and len(set(compact)) == 1:
        return True
    return False


def is_unrelated_enquiry(course_interested: Any, message: Any) -> bool:
    """Return True if enquiry is unrelated to MBA, PGDM, or Executive MBA."""
    course = str(course_interested or "").strip()
    if course not in VALID_COURSES:
        return True
    msg_lower = str(message or "").strip().lower()
    if msg_lower and any(pat in msg_lower for pat in UNRELATED_MESSAGE_PATTERNS):
        return True
    return False


def classify_interest(message: Any) -> str:
    """Classify Valid lead interest as Hot, Warm, or Cold."""
    msg_lower = str(message or "").strip().lower()
    if not msg_lower:
        return "Cold"
    if any(kw in msg_lower for kw in HOT_KEYWORDS):
        return "Hot"
    if any(kw in msg_lower for kw in WARM_KEYWORDS):
        return "Warm"
    return "Cold"


def _sort_key(idx_and_row: Tuple[int, Dict[str, Any]]) -> Tuple[int, str, int]:
    idx, row = idx_and_row
    date_serial = int(row.get("Date_Serial") or 0)
    time_str = str(row.get("Time") or "00:00").strip()
    return (date_serial, time_str, idx)


def classify_crm_leads(
    crm_rows: List[Dict[str, Any]],
) -> Tuple[List[ClassifiedLead], ClassificationSummary]:
    """Classify CRM rows in chronological order: Junk -> Duplicate -> Valid."""
    indexed_rows = sorted(enumerate(crm_rows), key=_sort_key)
    seen_phones: Dict[str, str] = {}
    classified_by_orig_idx: Dict[int, ClassifiedLead] = {}
    junk_reason_counter: Counter[str] = Counter()

    for orig_idx, row in indexed_rows:
        lead_id = str(row.get("Lead ID") or "").strip()
        date_iso = str(row.get("Date_ISO") or "")
        date_serial = int(row.get("Date_Serial") or 0)
        time_str = str(row.get("Time") or "").strip()
        source = str(row.get("Source") or "").strip()
        name = str(row.get("Name") or "").strip()
        raw_phone = str(row.get("Phone") or "").strip()
        cleaned = clean_phone(raw_phone)
        course = str(row.get("Course Interested") or "").strip()
        message = str(row.get("Message") or "").strip()

        junk_reasons: List[str] = []
        if not is_valid_indian_mobile(cleaned):
            junk_reasons.append("invalid_phone")
        if is_junk_name(name):
            junk_reasons.append("junk_name")
        if is_unrelated_enquiry(course, message):
            junk_reasons.append("unrelated_enquiry")

        dup_of: Optional[str] = None
        if junk_reasons:
            label = "Junk"
            interest = ""
            for reason in junk_reasons:
                junk_reason_counter[reason] += 1
        elif cleaned in seen_phones:
            label = "Duplicate"
            interest = ""
            dup_of = seen_phones[cleaned]
        else:
            label = "Valid"
            seen_phones[cleaned] = lead_id
            interest = classify_interest(message)

        classified_by_orig_idx[orig_idx] = ClassifiedLead(
            lead_id=lead_id,
            date_iso=date_iso,
            date_serial=date_serial,
            time=time_str,
            source=source,
            name=name,
            raw_phone=raw_phone,
            cleaned_phone=cleaned,
            course_interested=course,
            message=message,
            label=label,
            interest=interest,
            junk_reasons=junk_reasons,
            duplicate_of_lead_id=dup_of,
        )

    ordered_results = [classified_by_orig_idx[i] for i in range(len(crm_rows))]
    validate_classifications(ordered_results)

    by_source: Dict[str, Dict[str, int]] = {}
    for item in ordered_results:
        bucket = by_source.setdefault(
            item.source,
            {"total": 0, "Valid": 0, "Junk": 0, "Duplicate": 0, "Hot": 0, "Warm": 0, "Cold": 0},
        )
        bucket["total"] += 1
        bucket[item.label] += 1
        if item.interest:
            bucket[item.interest] += 1

    summary = ClassificationSummary(
        total_leads=len(ordered_results),
        valid_count=sum(1 for x in ordered_results if x.label == "Valid"),
        junk_count=sum(1 for x in ordered_results if x.label == "Junk"),
        duplicate_count=sum(1 for x in ordered_results if x.label == "Duplicate"),
        hot_count=sum(1 for x in ordered_results if x.interest == "Hot"),
        warm_count=sum(1 for x in ordered_results if x.interest == "Warm"),
        cold_count=sum(1 for x in ordered_results if x.interest == "Cold"),
        junk_reason_counts=dict(junk_reason_counter),
        by_source=by_source,
    )
    return ordered_results, summary


def validate_classifications(leads: List[ClassifiedLead]) -> None:
    """Assert invariant: every lead has one permitted Label and only Valid rows have Interest."""
    permitted_labels = {"Valid", "Junk", "Duplicate"}
    permitted_interests = {"Hot", "Warm", "Cold"}
    for lead in leads:
        if lead.label not in permitted_labels:
            raise ValueError(f"Invalid label {lead.label!r} for lead {lead.lead_id}")
        if lead.label == "Valid":
            if lead.interest not in permitted_interests:
                raise ValueError(f"Valid lead {lead.lead_id} missing valid interest: {lead.interest!r}")
        else:
            if lead.interest != "":
                raise ValueError(f"Non-Valid lead {lead.lead_id} ({lead.label}) must have blank interest, got {lead.interest!r}")
