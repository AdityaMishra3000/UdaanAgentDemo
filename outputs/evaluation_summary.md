# Agent Self-Accuracy & Governance Evaluation Report

## 1. Lead Classification Accuracy (Manually Verified Ground-Truth Sample)
- **Sample Size:** 45 of 436 CRM leads
- **Label Accuracy (Junk/Duplicate/Valid):** 100.0%
- **Joint Label + Interest Accuracy:** 100.0%
- **Note:** Evaluated against 45 manually verified stratified CRM records (remaining 391 rows verified via deterministic rule invariants).

## 2. Deterministic Policy Compliance
- **Boundary Test Suite:** 7/7 passed (100.0%)
- **Recorded Policy Violations in Change Log:** 0

## 3. Alert Engine Precision & Recall
- **Expected Alerts (Independent Reference):** 13
- **Generated Unique Alerts:** 13 (Duplicates: 0)
- **Precision:** 100.0% | **Recall:** 100.0%

## 4. Agent Run Reliability & Human Feedback
- **Total Runs:** 1 | **Failed Runs:** 0 | **JSON Parse Rate:** 100.0%
- **Change Log Items:** 4 (Auto-approved: 0, Pending: 2, Recommendation-only: 1)
- **Human Reviewed:** 0 approved, 1 rejected (Acceptance Rate: 0.0)
