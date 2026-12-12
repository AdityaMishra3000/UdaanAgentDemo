"""Deterministic CRM lead classification package."""

from .crm_classifier import (
    ClassificationSummary,
    ClassifiedLead,
    classify_crm_leads,
    clean_phone,
    is_junk_name,
    is_unrelated_enquiry,
    is_valid_indian_mobile,
    validate_classifications,
)

__all__ = [
    "ClassificationSummary",
    "ClassifiedLead",
    "classify_crm_leads",
    "clean_phone",
    "is_junk_name",
    "is_unrelated_enquiry",
    "is_valid_indian_mobile",
    "validate_classifications",
]
