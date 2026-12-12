"""Idempotent Change Log, explicit human approval/rejection, and simulated execution."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import FEEDBACK_FILE_PATH, STATE_FILE_PATH
from src.policy.policy_engine import PolicyDecision


@dataclass
class ChangeLogEntry:
    action_id: str
    dedup_key: str
    date: str
    timestamp: str
    campaign: str
    action_type: str
    setting_name: str
    original_setting: str
    proposed_setting: str
    change_percentage: Optional[float]
    reason: str
    evidence: str
    approval_requirement: str
    approval_status: str
    approver: str
    execution_status: str
    execution_timestamp: str
    error_details: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def default_state() -> Dict[str, Any]:
    return {
        "change_log": [],
        "alerts": [],
        "run_log": [],
        "last_bid_suggestions": [],
        "last_whatsapp_update": "",
    }


def load_state(state_path: Path = STATE_FILE_PATH) -> Dict[str, Any]:
    if not state_path.exists():
        return default_state()
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        base = default_state()
        base.update(data)
        return base
    except (json.JSONDecodeError, OSError):
        return default_state()


def save_state(state: Dict[str, Any], state_path: Path = STATE_FILE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _make_action_id(date_str: str, d: PolicyDecision) -> tuple[str, str]:
    dedup_key = f"{date_str}|{d.campaign}|{d.action_type}|{d.current_display}|{d.proposed_display}"
    digest = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:8].upper()
    return f"CHG-{date_str.replace('-', '')}-{digest}", dedup_key


def record_decisions_idempotently(
    state: Dict[str, Any],
    decisions: List[PolicyDecision],
    report_date: str,
    now_iso: Optional[str] = None,
) -> tuple[List[Dict[str, Any]], int]:
    """Record every recommendation in Change Log BEFORE execution, without duplicates on rerun."""
    ts = now_iso or _now_iso()
    change_log: List[Dict[str, Any]] = state.setdefault("change_log", [])
    existing_by_key = {entry["dedup_key"]: entry for entry in change_log if "dedup_key" in entry}
    added = 0
    current_entries: List[Dict[str, Any]] = []

    for d in decisions:
        action_id, dedup_key = _make_action_id(report_date, d)
        if dedup_key in existing_by_key:
            current_entries.append(existing_by_key[dedup_key])
            continue

        if d.approval_status == "Auto-approved":
            approval_req = "Auto-approved (Policy <=5% or No-Op)"
            approver = "Deterministic Policy Engine"
            exec_status = "Queued (Auto-approved)" if d.execution_permitted else "No change required"
        elif d.approval_status == "Recommendation only":
            approval_req = "Blocked by Creative Rule (Recommendation only)"
            approver = "N/A (AI cannot edit creatives)"
            exec_status = "Recommendation only"
        else:
            approval_req = "Human approval required"
            approver = ""
            exec_status = "Not executed (Pending approval)"

        entry = ChangeLogEntry(
            action_id=action_id,
            dedup_key=dedup_key,
            date=report_date,
            timestamp=ts,
            campaign=d.campaign,
            action_type=d.action_type,
            setting_name=d.setting_name,
            original_setting=d.current_display,
            proposed_setting=d.proposed_display,
            change_percentage=d.pct_change,
            reason=d.reason,
            evidence=d.evidence,
            approval_requirement=approval_req,
            approval_status=d.approval_status,
            approver=approver,
            execution_status=exec_status,
            execution_timestamp="",
            error_details="",
        ).to_dict()
        change_log.append(entry)
        existing_by_key[dedup_key] = entry
        current_entries.append(entry)
        added += 1

    return current_entries, added


def execute_permitted_actions(
    state: Dict[str, Any],
    decisions_by_campaign: Optional[Dict[str, PolicyDecision]] = None,
    simulation_mode: bool = True,
    only_auto_approved: bool = False,
    now_iso: Optional[str] = None,
) -> int:
    """Execute ONLY permitted Approved/Auto-approved actions (never Pending, Rejected, or Creative edits)."""
    ts = now_iso or _now_iso()
    executed_count = 0
    for entry in state.get("change_log", []):
        status = entry.get("approval_status")
        exec_status = entry.get("execution_status", "")
        if exec_status.startswith("Executed"):
            continue
        if status == "Recommendation only" or entry.get("action_type") == "recommend_creative_refresh":
            entry["execution_status"] = "Recommendation only"
            continue
        if status in ("Pending approval", "Rejected"):
            continue
        if only_auto_approved and status != "Auto-approved":
            continue
        if status in ("Auto-approved", "Approved"):
            if entry.get("action_type") == "maintain":
                entry["execution_status"] = "No change required"
                continue
            if decisions_by_campaign and entry["campaign"] in decisions_by_campaign:
                dec = decisions_by_campaign[entry["campaign"]]
                if dec.approval_status == "Recommendation only":
                    entry["execution_status"] = "Recommendation only"
                    continue
            if simulation_mode:
                entry["execution_status"] = "Executed (Simulated)"
                entry["execution_timestamp"] = ts
                executed_count += 1
            else:
                entry["execution_status"] = "Failed"
                entry["error_details"] = "Live Google Ads / Meta API credentials not configured; use simulation mode."
    return executed_count


def approve_action(
    state: Dict[str, Any],
    action_id: str,
    approver: str = "Human Reviewer",
) -> Dict[str, Any]:
    """Explicit human approval; updates approval_status to Approved WITHOUT auto-executing."""
    for entry in state.get("change_log", []):
        if entry["action_id"] == action_id:
            if entry["approval_status"] == "Recommendation only":
                raise ValueError("Creative/ad-text recommendations cannot be approved for automated AI execution.")
            if entry["approval_status"] == "Rejected":
                raise ValueError(f"Action {action_id} was already rejected.")
            entry["approval_status"] = "Approved"
            entry["approver"] = approver
            if not entry["execution_status"].startswith("Executed"):
                entry["execution_status"] = "Approved (Awaiting Execution)"
            return entry
    raise KeyError(f"Action ID not found: {action_id}")


def reject_action(
    state: Dict[str, Any],
    action_id: str,
    approver: str = "Human Reviewer",
    feedback_note: str = "",
    feedback_path: Path = FEEDBACK_FILE_PATH,
) -> Dict[str, Any]:
    """Explicit human rejection; records feedback constraint for future AI prompts."""
    for entry in state.get("change_log", []):
        if entry["action_id"] == action_id:
            entry["approval_status"] = "Rejected"
            entry["approver"] = approver
            entry["execution_status"] = "Rejected (Not Executed)"
            note = feedback_note or f"Rejected {entry['action_type']} ({entry['original_setting']} -> {entry['proposed_setting']})"
            _append_feedback_constraint(
                feedback_path=feedback_path,
                entry=entry,
                feedback_note=note,
            )
            return entry
    raise KeyError(f"Action ID not found: {action_id}")


def _append_feedback_constraint(
    feedback_path: Path,
    entry: Dict[str, Any],
    feedback_note: str,
) -> None:
    feedback_path.parent.mkdir(parents=True, exist_ok=True)
    items: List[Dict[str, Any]] = []
    if feedback_path.exists():
        try:
            loaded = json.loads(feedback_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                items = loaded
        except (json.JSONDecodeError, OSError):
            items = []
    items.append(
        {
            "timestamp": _now_iso(),
            "action_id": entry["action_id"],
            "campaign": entry["campaign"],
            "action_type": entry["action_type"],
            "feedback_note": feedback_note,
        }
    )
    feedback_path.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
