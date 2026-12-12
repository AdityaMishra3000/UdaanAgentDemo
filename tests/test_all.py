"""Comprehensive automated test suite (Tests A through S + Workbook Integrity)."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.alerts import evaluate_daily_alerts, merge_alerts_idempotently
from src.approvals import (
    approve_action,
    execute_permitted_actions,
    load_state,
    record_decisions_idempotently,
    reject_action,
)
from src.classification import (
    classify_crm_leads,
    clean_phone,
    is_junk_name,
    is_unrelated_enquiry,
    is_valid_indian_mobile,
)
from src.config import DEFAULT_INPUT_WORKBOOK
from src.ingestion import load_workbook_data
from src.metrics import CampaignDayMetrics, calculate_metrics
from src.pipeline import run_full_pipeline
from src.policy import evaluate_recommendation_policy


def _make_crm_row(
    lead_id: str,
    date_serial: int = 46342,
    time: str = "10:00",
    source: str = "Google Search – Brand",
    name: str = "Aarav Kulkarni",
    phone: str = "9876500001",
    course: str = "MBA",
    message: str = "",
) -> dict:
    return {
        "Lead ID": lead_id,
        "Date": date_serial,
        "Date_Serial": date_serial,
        "Date_ISO": "2026-11-16",
        "Time": time,
        "Source": source,
        "Name": name,
        "Phone": phone,
        "Email": "user@example.com",
        "City": "Pune",
        "Course Interested": course,
        "Message": message,
    }


class TestCRMClassification(unittest.TestCase):
    # A. Phone cleaning and validation
    def test_a_phone_cleaning_and_validation(self) -> None:
        self.assertEqual(clean_phone("+91 98765 43211"), "9876543211")
        self.assertEqual(clean_phone("+91-8123456789"), "8123456789")
        self.assertEqual(clean_phone("70123 45678"), "7012345678")
        self.assertTrue(is_valid_indian_mobile("6000000001"))
        self.assertFalse(is_valid_indian_mobile("5551234567"))
        self.assertFalse(is_valid_indian_mobile("98765"))

    # B. Dummy numbers
    def test_b_dummy_numbers_rejected(self) -> None:
        for dummy in ("9999999999", "9876543210", "8888888888", "0000000000", "1234567890"):
            self.assertFalse(is_valid_indian_mobile(clean_phone(dummy)), f"Failed to reject dummy {dummy}")

    # C. Junk name detection (without false positives on Indian names)
    def test_c_junk_name_detection(self) -> None:
        for bad in ("test", "Test Lead", "TEST TEST", "asdf", "qwerty", "hjkl", "abc abc", "xyz", "aaa"):
            self.assertTrue(is_junk_name(bad), f"Expected junk name: {bad}")
        for real in ("Aditi", "Omkar", "Aarav Kulkarni", "Ananya S", "Rushikesh Deshmukh", "Tanvi More"):
            self.assertFalse(is_junk_name(real), f"False positive on Indian name: {real}")

    # D. Irrelevant enquiries
    def test_d_irrelevant_enquiries(self) -> None:
        self.assertTrue(is_unrelated_enquiry("Other", "Want admission for 11th commerce"))
        self.assertTrue(is_unrelated_enquiry("MBA", "We offer SEO services for colleges"))
        self.assertFalse(is_unrelated_enquiry("MBA", "What is the fee structure?"))
        self.assertFalse(is_unrelated_enquiry("PGDM", ""))
        self.assertFalse(is_unrelated_enquiry("Executive MBA", "Weekend batches?"))

    # E & F. Duplicate detection across sources, chronological first vs subsequent
    def test_ef_duplicate_across_sources_and_chronology(self) -> None:
        rows = [
            _make_crm_row("L1", date_serial=46342, time="09:00", source="Meta Lead Form", phone="+91 91234 56789", message="What is the fee structure?"),
            _make_crm_row("L2", date_serial=46342, time="11:00", source="Google Search – Brand", phone="9123456789", message="Please call"),
            # Junk row with invalid name but valid phone should NOT poison Duplicate tracking for later real lead
            _make_crm_row("L3", date_serial=46342, time="12:00", source="Google Performance Max", name="test", phone="9234567890"),
            _make_crm_row("L4", date_serial=46342, time="13:00", source="Google Search – Brand", name="Priya Joshi", phone="9234567890"),
        ]
        leads, _ = classify_crm_leads(rows)
        self.assertEqual(leads[0].label, "Valid")
        self.assertEqual(leads[1].label, "Duplicate")
        self.assertEqual(leads[1].duplicate_of_lead_id, "L1")
        self.assertEqual(leads[2].label, "Junk")
        self.assertEqual(leads[3].label, "Valid")

    # G & H. Hot/Warm/Cold classification & blank Interest for Junk and Duplicate
    def test_gh_interest_classification_and_blank_for_non_valid(self) -> None:
        rows = [
            _make_crm_row("L1", phone="9111111112", message="Admission process kya hai?"),
            _make_crm_row("L2", phone="9111111113", message="I want to visit the campus"),
            _make_crm_row("L3", phone="9111111114", message="Please call after 6 pm"),
            _make_crm_row("L4", phone="9111111115", message="Can I pay fees in instalments?"),
            _make_crm_row("L5", phone="9111111116", message="What is the fee structure?"),
            _make_crm_row("L6", phone="9111111117", message="Is any scholarship available?"),
            _make_crm_row("L7", phone="9111111118", message=""),
            _make_crm_row("L8", phone="9999999999", message="I want to visit the campus"),  # Junk
            _make_crm_row("L9", phone="9111111112", time="18:00", message="Please call"),  # Duplicate
        ]
        leads, _ = classify_crm_leads(rows)
        self.assertEqual(leads[0].interest, "Hot")
        self.assertEqual(leads[1].interest, "Hot")
        self.assertEqual(leads[2].interest, "Hot")
        self.assertEqual(leads[3].interest, "Hot")
        self.assertEqual(leads[4].interest, "Warm")
        self.assertEqual(leads[5].interest, "Warm")
        self.assertEqual(leads[6].interest, "Cold")
        self.assertEqual((leads[7].label, leads[7].interest), ("Junk", ""))
        self.assertEqual((leads[8].label, leads[8].interest), ("Duplicate", ""))


class TestPolicyEngine(unittest.TestCase):
    # I. Exactly 5% bid change
    def test_i_exact_5_percent_bid_change_auto_approved(self) -> None:
        d_up = evaluate_recommendation_policy({
            "campaign": "Google Search – Brand",
            "action_type": "increase_max_cpc",
            "setting_name": "Max CPC (₹)",
            "current_value": 25.0,
            "proposed_value": 26.25,
        })
        self.assertFalse(d_up.approval_required)
        self.assertEqual(d_up.approval_status, "Auto-approved")
        self.assertTrue(d_up.execution_permitted)

        d_down = evaluate_recommendation_policy({
            "campaign": "Google Search – MBA Admissions",
            "action_type": "decrease_target_cpa",
            "setting_name": "Target CPA (₹)",
            "current_value": 600.0,
            "proposed_value": 570.0,
        })
        self.assertFalse(d_down.approval_required)
        self.assertEqual(d_down.approval_status, "Auto-approved")

    # J. 5.01% bid change
    def test_j_5_01_percent_requires_human_approval(self) -> None:
        d = evaluate_recommendation_policy({
            "campaign": "Google Search – Brand",
            "action_type": "increase_max_cpc",
            "setting_name": "Max CPC (₹)",
            "current_value": 100.0,
            "proposed_value": 105.01,
        })
        self.assertTrue(d.approval_required)
        self.assertEqual(d.approval_status, "Pending approval")
        self.assertFalse(d.execution_permitted)

    # K. Budget change requiring approval (even <= 5%)
    def test_k_budget_change_requires_approval(self) -> None:
        d = evaluate_recommendation_policy({
            "campaign": "Google Search – Brand",
            "action_type": "increase_budget",
            "setting_name": "Daily Budget (₹)",
            "current_value": 5000.0,
            "proposed_value": 5100.0,
        })
        self.assertTrue(d.approval_required)
        self.assertEqual(d.approval_status, "Pending approval")
        self.assertFalse(d.execution_permitted)

    # L. Pause requiring approval
    def test_l_pause_requires_approval(self) -> None:
        d = evaluate_recommendation_policy({
            "campaign": "Google Performance Max",
            "action_type": "pause_campaign",
            "setting_name": "Campaign Status",
            "current_value": 4000.0,
            "proposed_value": 0.0,
        })
        self.assertTrue(d.approval_required)
        self.assertEqual(d.approval_status, "Pending approval")
        self.assertFalse(d.execution_permitted)

    # M. Creative editing prohibition
    def test_m_creative_editing_prohibited(self) -> None:
        d = evaluate_recommendation_policy({
            "campaign": "Meta Lead Form",
            "action_type": "edit_ad_text",
            "setting_name": "Ad Creatives / Headlines",
            "current_value": None,
            "proposed_value": None,
        })
        self.assertTrue(d.approval_required)
        self.assertEqual(d.approval_status, "Recommendation only")
        self.assertFalse(d.execution_permitted)

    def test_zero_baseline_blocked(self) -> None:
        d = evaluate_recommendation_policy({
            "campaign": "Meta Lead Form",
            "action_type": "increase_max_cpc",
            "setting_name": "Max CPC (₹)",
            "current_value": 0.0,
            "proposed_value": 10.0,
        })
        self.assertTrue(d.approval_required)
        self.assertIsNone(d.pct_change)
        self.assertFalse(d.execution_permitted)


class TestAlertsAndZeroDenominator(unittest.TestCase):
    def _day(self, **kwargs) -> CampaignDayMetrics:
        base = dict(
            date_iso="2026-11-26",
            date_serial=46352,
            platform="Google Ads",
            campaign="Google Performance Max",
            bid_strategy="Maximize Conversions",
            target_cpa=None,
            max_cpc=None,
            daily_budget=4000.0,
            impressions=1000,
            clicks=100,
            spend=4000.0,
            platform_leads=10,
            crm_leads=5,
            valid_leads=4,
            junk_leads=1,
            duplicate_leads=0,
            cpvl=1000.0,
            search_impr_share=None,
            impr_share_lost_budget=None,
            impr_share_lost_rank=None,
            frequency=None,
        )
        base.update(kwargs)
        return CampaignDayMetrics(**base)

    # N. Clicks with zero leads alert
    def test_n_clicks_zero_leads_alert(self) -> None:
        alerts = evaluate_daily_alerts([self._day(clicks=66, platform_leads=0, valid_leads=4, cpvl=500.0)])
        types = {a.alert_type for a in alerts}
        self.assertIn("CLICKS_ZERO_LEADS", types)

    # O. CPVL above ₹1,200
    def test_o_cpvl_above_1200_alert(self) -> None:
        alerts = evaluate_daily_alerts([self._day(spend=3900.0, valid_leads=3, cpvl=1300.0)])
        self.assertTrue(any(a.alert_type == "CPVL_ABOVE_1200" for a in alerts))

    # P. Spend above 120% budget (4800 threshold for 4000 budget)
    def test_p_spend_above_120_budget_alert(self) -> None:
        # Exactly 120% (4800) must NOT trigger
        alerts_exact = evaluate_daily_alerts([self._day(spend=4800.0, daily_budget=4000.0, valid_leads=5, cpvl=960.0)])
        self.assertFalse(any(a.alert_type == "SPEND_ABOVE_120_PCT_BUDGET" for a in alerts_exact))
        # Above 120% (4801) MUST trigger
        alerts_over = evaluate_daily_alerts([self._day(spend=4801.0, daily_budget=4000.0, valid_leads=5, cpvl=960.2)])
        self.assertTrue(any(a.alert_type == "SPEND_ABOVE_120_PCT_BUDGET" for a in alerts_over))

    # Q. Alert deduplication across repeated runs
    def test_q_alert_deduplication(self) -> None:
        day = [self._day(clicks=50, platform_leads=0, spend=5612.0, valid_leads=2, cpvl=2806.0)]
        first = evaluate_daily_alerts(day)
        merged1, added1 = merge_alerts_idempotently([], first)
        second = evaluate_daily_alerts(day)
        merged2, added2 = merge_alerts_idempotently(merged1, second)
        self.assertEqual(added1, 3)
        self.assertEqual(added2, 0)
        self.assertEqual(len(merged2), 3)

    # R. No valid leads handling (CPVL is None, never treated as 0)
    def test_r_no_valid_leads_handling(self) -> None:
        camp_rows = [{
            "Date": 46342, "Date_Serial": 46342, "Date_ISO": "2026-11-16",
            "Platform": "Google Ads", "Campaign": "Google Performance Max",
            "Bid Strategy": "Maximize Conversions", "Target CPA (₹)": None,
            "Max CPC (₹)": None, "Daily Budget (₹)": 4000, "Impressions": 1000,
            "Clicks": 50, "Cost (₹)": 2500, "Leads (platform)": 5,
        }]
        metrics = calculate_metrics(camp_rows, [])
        self.assertIsNone(metrics.overall_cpvl)
        self.assertIsNone(metrics.campaigns[0].cpvl)
        alerts = evaluate_daily_alerts(metrics.campaign_days)
        self.assertTrue(any(a.alert_type == "ZERO_VALID_LEADS_WITH_SPEND" for a in alerts))


class TestEndToEndIdempotencyAndApprovals(unittest.TestCase):
    # S. Re-running full agent without duplicate records or actions + approval workflow
    def test_s_full_pipeline_idempotency_and_human_approvals(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="nova_test_"))
        try:
            out_wb = tmp / "report.xlsx"
            state_file = tmp / "state.json"
            wa_file = tmp / "wa.txt"
            eval_json = tmp / "eval.json"
            eval_md = tmp / "eval.md"
            fb_file = tmp / "feedback.json"

            res1 = run_full_pipeline(
                input_workbook=DEFAULT_INPUT_WORKBOOK,
                output_workbook=out_wb,
                state_path=state_file,
                whatsapp_path=wa_file,
                eval_json_path=eval_json,
                eval_md_path=eval_md,
                feedback_path=fb_file,
                ai_mode="simulated",
            )
            state1 = load_state(state_file)
            self.assertEqual(len(state1["change_log"]), 4)
            self.assertEqual(len(state1["alerts"]), 13)
            self.assertTrue(out_wb.exists())
            self.assertLessEqual(len(res1["whatsapp_update"].splitlines()), 6)

            # Second run must NOT duplicate Change Log entries or Alerts
            run_full_pipeline(
                input_workbook=DEFAULT_INPUT_WORKBOOK,
                output_workbook=out_wb,
                state_path=state_file,
                whatsapp_path=wa_file,
                eval_json_path=eval_json,
                eval_md_path=eval_md,
                feedback_path=fb_file,
                ai_mode="simulated",
            )
            state2 = load_state(state_file)
            self.assertEqual(len(state2["change_log"]), 4)
            self.assertEqual(len(state2["alerts"]), 13)
            self.assertEqual(len(state2["run_log"]), 2)

            # Verify Pending approval is NOT auto-executed, and approving does NOT auto-execute
            pending = [e for e in state2["change_log"] if e["approval_status"] == "Pending approval"]
            self.assertGreaterEqual(len(pending), 1)
            target_id = pending[0]["action_id"]
            approved_entry = approve_action(state2, target_id, approver="Tester")
            self.assertEqual(approved_entry["approval_status"], "Approved")
            self.assertEqual(approved_entry["execution_status"], "Approved (Awaiting Execution)")

            # Now explicitly execute approved actions (simulated)
            exec_cnt = execute_permitted_actions(state2, simulation_mode=True)
            self.assertEqual(exec_cnt, 1)
            self.assertEqual(approved_entry["execution_status"], "Executed (Simulated)")

            # Rejection records feedback constraint without executing
            if len(pending) > 1:
                rej_entry = reject_action(state2, pending[1]["action_id"], approver="Tester", feedback_note="Do not pause yet", feedback_path=fb_file)
                self.assertEqual(rej_entry["approval_status"], "Rejected")
                self.assertTrue(fb_file.exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
