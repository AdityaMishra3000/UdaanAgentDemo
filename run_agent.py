#!/usr/bin/env python3
"""Simple CLI entrypoint for the Nova Institute AI Automation Agent."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import EVALUATION_REPORT_JSON, REPORT_WORKBOOK_PATH
from src.pipeline import (
    execute_approved_and_refresh,
    human_approve_and_refresh,
    human_reject_and_refresh,
    run_full_pipeline,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Nova Institute PPC + AI Automation Agent"
    )
    sub = parser.add_subparsers(dest="command")

    run_p = sub.add_parser("run", help="Run full end-to-end pipeline (default)")
    run_p.add_argument("--mode", choices=["auto", "simulated", "live"], default="auto")

    app_p = sub.add_parser("approve", help="Approve a pending Change Log action")
    app_p.add_argument("action_id")
    app_p.add_argument("--approver", default="Performance Marketing Lead")

    rej_p = sub.add_parser("reject", help="Reject a pending Change Log action and record feedback")
    rej_p.add_argument("action_id")
    rej_p.add_argument("--approver", default="Performance Marketing Lead")
    rej_p.add_argument("--note", default="")

    sub.add_parser("execute-approved", help="Execute human-approved actions in simulation mode")
    sub.add_parser("evaluate", help="Print the latest self-accuracy evaluation report")

    args = parser.parse_args()
    cmd = args.command or "run"

    if cmd == "run":
        mode = getattr(args, "mode", "auto")
        res = run_full_pipeline(ai_mode=mode)
        m = res["metrics"]
        cs = res["classification_summary"]
        print(f"Run ID        : {res['run_id']}")
        print(f"AI Mode       : {res['mode']} ({res['model_name']})")
        print(f"CRM Leads     : {cs.total_leads} total -> Valid={cs.valid_count}, Junk={cs.junk_count}, Duplicate={cs.duplicate_count}")
        print(f"Interest      : Hot={cs.hot_count}, Warm={cs.warm_count}, Cold={cs.cold_count}")
        print(f"Portfolio     : Spend=₹{m.total_spend:,.0f}, Valid/Day={m.valid_leads_per_day:.2f}, CPVL=₹{m.overall_cpvl:,.2f}, TargetMet={m.overall_target_met}")
        print(f"Alerts        : {len(res['alerts'])} unique alerts")
        print(f"Workbook      : {res['workbook_path']}")
        print(f"WhatsApp File : {res['whatsapp_path']}")
        print("\n--- WhatsApp Update ---")
        print(res["whatsapp_update"])
        return 0

    if cmd == "approve":
        entry = human_approve_and_refresh(args.action_id, approver=args.approver)
        print(f"Approved {entry['action_id']} ({entry['campaign']}) -> {entry['execution_status']}")
        return 0

    if cmd == "reject":
        entry = human_reject_and_refresh(args.action_id, approver=args.approver, note=args.note)
        print(f"Rejected {entry['action_id']} ({entry['campaign']}) -> {entry['execution_status']}")
        return 0

    if cmd == "execute-approved":
        count = execute_approved_and_refresh()
        print(f"Executed {count} approved action(s) in simulation mode. Updated {REPORT_WORKBOOK_PATH}")
        return 0

    if cmd == "evaluate":
        if not EVALUATION_REPORT_JSON.exists():
            run_full_pipeline(ai_mode="simulated")
        print(EVALUATION_REPORT_JSON.read_text(encoding="utf-8"))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
