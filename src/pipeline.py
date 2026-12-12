"""End-to-end one-trigger AI Automation Agent pipeline."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from src.ai import build_campaign_analysis_prompt, run_ai_analysis
from src.alerts import evaluate_daily_alerts, merge_alerts_idempotently
from src.approvals import (
    approve_action,
    execute_permitted_actions,
    load_state,
    record_decisions_idempotently,
    reject_action,
    save_state,
)
from src.classification import ClassificationSummary, ClassifiedLead, classify_crm_leads
from src.config import (
    AGENT_LOG_PATH,
    CAMPAIGN_ANALYSIS_PROMPT,
    DEFAULT_INPUT_WORKBOOK,
    EVALUATION_REPORT_JSON,
    EVALUATION_SUMMARY_MD,
    FEEDBACK_FILE_PATH,
    GROUND_TRUTH_SAMPLE_CSV,
    REPORT_WORKBOOK_PATH,
    STATE_FILE_PATH,
    WHATSAPP_UPDATE_PATH,
)
from src.evaluation import evaluate_agent_accuracy, save_evaluation_reports
from src.ingestion import WorkbookData, load_workbook_data
from src.metrics import PortfolioMetrics, calculate_metrics
from src.policy import PolicyDecision, evaluate_recommendation_policy
from src.reporting import (
    build_report_workbook,
    format_whatsapp_update,
    save_whatsapp_update,
)


def _setup_logger(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("nova_agent")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    return logger


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _sync_bid_suggestions_from_changelog(
    decisions: list[PolicyDecision],
    state: Dict[str, Any],
    report_date: str,
) -> list[Dict[str, Any]]:
    """Build Bid Suggestions rows reflecting latest Change Log approval & execution state."""
    latest_by_campaign: Dict[str, Dict[str, Any]] = {}
    for entry in state.get("change_log", []):
        latest_by_campaign[entry["campaign"]] = entry

    rows = []
    for d in decisions:
        chg = latest_by_campaign.get(d.campaign, {})
        rows.append(
            {
                "date": report_date,
                "campaign": d.campaign,
                "current_value": d.current_value,
                "current_display": d.current_display,
                "proposed_value": d.proposed_value,
                "proposed_display": d.proposed_display,
                "pct_change": d.pct_change,
                "action_type": d.action_type,
                "reason": d.reason,
                "evidence": d.evidence,
                "expected_impact": d.expected_impact,
                "approval_required": d.approval_required,
                "approval_status": chg.get("approval_status", d.approval_status),
                "execution_status": chg.get("execution_status", d.execution_status),
            }
        )
    return rows


def run_full_pipeline(
    input_workbook: Path = DEFAULT_INPUT_WORKBOOK,
    output_workbook: Path = REPORT_WORKBOOK_PATH,
    state_path: Path = STATE_FILE_PATH,
    whatsapp_path: Path = WHATSAPP_UPDATE_PATH,
    eval_json_path: Path = EVALUATION_REPORT_JSON,
    eval_md_path: Path = EVALUATION_SUMMARY_MD,
    prompt_path: Path = CAMPAIGN_ANALYSIS_PROMPT,
    feedback_path: Path = FEEDBACK_FILE_PATH,
    ground_truth_path: Path = GROUND_TRUTH_SAMPLE_CSV,
    ai_mode: str = "auto",
) -> Dict[str, Any]:
    """Execute the full AI Automation Agent workflow end-to-end from a single call."""
    logger = _setup_logger(AGENT_LOG_PATH)
    run_id = f"RUN-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
    ts = _now_iso()
    logger.info("Starting pipeline %s (ai_mode=%s)", run_id, ai_mode)

    # 1. Ingest workbook
    wb: WorkbookData = load_workbook_data(input_workbook)

    # 2. Classify CRM leads deterministically
    classified_leads: list[ClassifiedLead]
    class_summary: ClassificationSummary
    classified_leads, class_summary = classify_crm_leads(wb.crm_rows)

    # 3. Compute metrics deterministically
    metrics: PortfolioMetrics = calculate_metrics(wb.campaign_rows, classified_leads)

    # 4. Build prompt & call AI adapter
    prompt = build_campaign_analysis_prompt(metrics, prompt_path=prompt_path, feedback_path=feedback_path)
    ai_result = run_ai_analysis(prompt, metrics, mode=ai_mode)

    state = load_state(state_path)
    if not ai_result.json_valid:
        state.setdefault("run_log", []).append(
            {
                "run_id": run_id,
                "timestamp": ts,
                "mode": ai_result.mode,
                "model_name": ai_result.model_name,
                "source_sha256": wb.source_sha256,
                "leads_processed": class_summary.total_leads,
                "new_alerts_added": 0,
                "total_alerts": len(state.get("alerts", [])),
                "new_changelog_added": 0,
                "json_valid": False,
                "status": "FAILED",
                "notes": ai_result.parse_error or "AI JSON parsing failed.",
            }
        )
        save_state(state, state_path)
        raise RuntimeError(f"Agent run {run_id} failed: {ai_result.parse_error}")

    # 5. Deterministic policy validation on every AI recommendation
    decisions: list[PolicyDecision] = [
        evaluate_recommendation_policy(rec) for rec in ai_result.parsed_json["recommendations"]
    ]
    decisions_by_campaign = {d.campaign: d for d in decisions}

    # 6. Record recommendations into Change Log BEFORE any execution (idempotent)
    report_date = metrics.date_range_end
    _, new_chg_count = record_decisions_idempotently(state, decisions, report_date=report_date, now_iso=ts)

    # 7. Execute ONLY auto-approved non-creative actions in simulation mode
    exec_count = execute_permitted_actions(
        state,
        decisions_by_campaign=decisions_by_campaign,
        simulation_mode=True,
        only_auto_approved=True,
        now_iso=ts,
    )

    # 8. Deterministic daily alerts with idempotent deduplication
    daily_alerts = evaluate_daily_alerts(metrics.campaign_days, now_iso=ts)
    merged_alerts, new_alerts_count = merge_alerts_idempotently(state.get("alerts", []), daily_alerts)
    state["alerts"] = merged_alerts

    # 9. Format & save WhatsApp client update (<= 6 lines)
    whatsapp_text = format_whatsapp_update(
        metrics,
        merged_alerts,
        state["change_log"],
        ai_whatsapp_text=ai_result.parsed_json.get("whatsapp_update", ""),
    )
    save_whatsapp_update(whatsapp_text, whatsapp_path)
    state["last_whatsapp_update"] = whatsapp_text

    # 10. Sync Bid Suggestions view from Change Log state
    bid_suggestions = _sync_bid_suggestions_from_changelog(decisions, state, report_date)
    state["last_bid_suggestions"] = bid_suggestions

    # 11. Append Agent Run Log entry
    notes = ai_result.fallback_reason or "Completed successfully."
    if exec_count:
        notes += f" Auto-approved actions executed (simulated): {exec_count}."
    state.setdefault("run_log", []).append(
        {
            "run_id": run_id,
            "timestamp": ts,
            "mode": ai_result.mode,
            "model_name": ai_result.model_name,
            "source_sha256": wb.source_sha256,
            "leads_processed": class_summary.total_leads,
            "new_alerts_added": new_alerts_count,
            "total_alerts": len(merged_alerts),
            "new_changelog_added": new_chg_count,
            "json_valid": ai_result.json_valid,
            "status": "SUCCESS",
            "notes": notes,
        }
    )

    # 12. Evaluate self-accuracy
    eval_report = evaluate_agent_accuracy(
        classified_leads=classified_leads,
        campaign_days=metrics.campaign_days,
        state=state,
        ground_truth_csv=ground_truth_path,
    )
    save_evaluation_reports(eval_report, eval_json_path, eval_md_path)
    save_state(state, state_path)

    # 13. Build 7-tab Excel / Google-Sheets-compatible workbook
    build_report_workbook(
        output_path=output_workbook,
        campaign_headers=wb.campaign_headers,
        campaign_rows=wb.campaign_rows,
        crm_headers=wb.crm_headers,
        crm_rows=wb.crm_rows,
        classified_leads=classified_leads,
        metrics=metrics,
        bid_suggestions=bid_suggestions,
        change_log=state["change_log"],
        alerts=merged_alerts,
        run_log=state["run_log"],
        whatsapp_text=whatsapp_text,
    )

    logger.info(
        "Completed %s | valid=%d/%d | CPVL=₹%.2f | new_alerts=%d | new_chg=%d | sim_exec=%d",
        run_id,
        class_summary.valid_count,
        class_summary.total_leads,
        metrics.overall_cpvl or 0.0,
        new_alerts_count,
        new_chg_count,
        exec_count,
    )

    return {
        "run_id": run_id,
        "mode": ai_result.mode,
        "model_name": ai_result.model_name,
        "classification_summary": class_summary,
        "metrics": metrics,
        "bid_suggestions": bid_suggestions,
        "change_log": state["change_log"],
        "alerts": merged_alerts,
        "whatsapp_update": whatsapp_text,
        "evaluation": eval_report,
        "workbook_path": str(output_workbook),
        "whatsapp_path": str(whatsapp_path),
    }


def refresh_workbook_from_state(
    input_workbook: Path = DEFAULT_INPUT_WORKBOOK,
    output_workbook: Path = REPORT_WORKBOOK_PATH,
    state_path: Path = STATE_FILE_PATH,
    eval_json_path: Path = EVALUATION_REPORT_JSON,
    eval_md_path: Path = EVALUATION_SUMMARY_MD,
    ground_truth_path: Path = GROUND_TRUTH_SAMPLE_CSV,
) -> Dict[str, Any]:
    """Re-render workbook & evaluation after human Approve/Reject/Execute actions."""
    wb = load_workbook_data(input_workbook)
    classified_leads, _ = classify_crm_leads(wb.crm_rows)
    metrics = calculate_metrics(wb.campaign_rows, classified_leads)
    state = load_state(state_path)

    latest_by_camp = {e["campaign"]: e for e in state.get("change_log", [])}
    bid_suggestions = []
    for b in state.get("last_bid_suggestions", []):
        chg = latest_by_camp.get(b["campaign"], {})
        updated = dict(b)
        updated["approval_status"] = chg.get("approval_status", b["approval_status"])
        updated["execution_status"] = chg.get("execution_status", b["execution_status"])
        bid_suggestions.append(updated)
    state["last_bid_suggestions"] = bid_suggestions

    eval_report = evaluate_agent_accuracy(classified_leads, metrics.campaign_days, state, ground_truth_path)
    save_evaluation_reports(eval_report, eval_json_path, eval_md_path)
    save_state(state, state_path)

    whatsapp_text = state.get("last_whatsapp_update") or format_whatsapp_update(
        metrics, state.get("alerts", []), state.get("change_log", [])
    )
    build_report_workbook(
        output_path=output_workbook,
        campaign_headers=wb.campaign_headers,
        campaign_rows=wb.campaign_rows,
        crm_headers=wb.crm_headers,
        crm_rows=wb.crm_rows,
        classified_leads=classified_leads,
        metrics=metrics,
        bid_suggestions=bid_suggestions,
        change_log=state.get("change_log", []),
        alerts=state.get("alerts", []),
        run_log=state.get("run_log", []),
        whatsapp_text=whatsapp_text,
    )
    return {"evaluation": eval_report, "workbook_path": str(output_workbook)}


def human_approve_and_refresh(action_id: str, approver: str = "Human Reviewer") -> Dict[str, Any]:
    state = load_state(STATE_FILE_PATH)
    entry = approve_action(state, action_id, approver=approver)
    save_state(state, STATE_FILE_PATH)
    refresh_workbook_from_state()
    return entry


def human_reject_and_refresh(action_id: str, approver: str = "Human Reviewer", note: str = "") -> Dict[str, Any]:
    state = load_state(STATE_FILE_PATH)
    entry = reject_action(state, action_id, approver=approver, feedback_note=note, feedback_path=FEEDBACK_FILE_PATH)
    save_state(state, STATE_FILE_PATH)
    refresh_workbook_from_state()
    return entry


def execute_approved_and_refresh() -> int:
    state = load_state(STATE_FILE_PATH)
    count = execute_permitted_actions(state, simulation_mode=True, only_auto_approved=False)
    save_state(state, STATE_FILE_PATH)
    refresh_workbook_from_state()
    return count
