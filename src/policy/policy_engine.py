"""Deterministic agency policy engine governing AI-proposed campaign actions."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

from src.config import AUTO_APPROVE_MAX_PCT

BID_TARGET_ACTIONS = {
    "increase_max_cpc",
    "decrease_max_cpc",
    "increase_target_cpa",
    "decrease_target_cpa",
}
BUDGET_ACTIONS = {"increase_budget", "decrease_budget"}
CREATIVE_ACTIONS = {"recommend_creative_refresh", "edit_creative", "edit_ad_text"}
PAUSE_ACTIONS = {"pause_campaign"}
MAINTAIN_ACTIONS = {"maintain"}


@dataclass
class PolicyDecision:
    campaign: str
    action_type: str
    setting_name: str
    current_value: Optional[float]
    current_display: str
    proposed_value: Optional[float]
    proposed_display: str
    pct_change: Optional[float]
    reason: str
    evidence: str
    expected_impact: str
    confidence: str
    approval_required: bool
    approval_status: str
    execution_permitted: bool
    execution_status: str
    policy_rule_applied: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _is_creative_setting(action_type: str, setting_name: str) -> bool:
    if action_type in CREATIVE_ACTIONS:
        return True
    s = setting_name.lower()
    return any(tok in s for tok in ("creative", "ad text", "ad copy", "headline", "description"))


def _is_budget_setting(action_type: str, setting_name: str) -> bool:
    if action_type in BUDGET_ACTIONS:
        return True
    return "budget" in setting_name.lower()


def evaluate_recommendation_policy(rec: Dict[str, Any]) -> PolicyDecision:
    """Apply deterministic Digital Udaan agency rules to an AI recommendation."""
    campaign = str(rec.get("campaign", "")).strip()
    action_type = str(rec.get("action_type", "maintain")).strip().lower()
    setting_name = str(rec.get("setting_name", "")).strip()
    current_val = rec.get("current_value")
    proposed_val = rec.get("proposed_value")
    current_val_f = float(current_val) if current_val is not None else None
    proposed_val_f = float(proposed_val) if proposed_val is not None else None

    pct_change: Optional[float] = None
    if current_val_f is not None and current_val_f > 0 and proposed_val_f is not None:
        pct_change = round(((proposed_val_f - current_val_f) / current_val_f) * 100.0, 4)

    # Rule 5/6: Creative / ad-text changes can never be executed by AI
    if _is_creative_setting(action_type, setting_name):
        return PolicyDecision(
            campaign=campaign,
            action_type="recommend_creative_refresh",
            setting_name=setting_name or "Ad Creatives / Ad Text",
            current_value=current_val_f,
            current_display=str(rec.get("current_display") or "Existing creatives"),
            proposed_value=proposed_val_f,
            proposed_display=str(rec.get("proposed_display") or "Creative refresh recommended"),
            pct_change=None,
            reason=str(rec.get("reason", "")),
            evidence=str(rec.get("evidence", "")),
            expected_impact=str(rec.get("expected_impact", "")),
            confidence=str(rec.get("confidence", "medium")),
            approval_required=True,
            approval_status="Recommendation only",
            execution_permitted=False,
            execution_status="Recommendation only",
            policy_rule_applied="Rule 5: AI never edits ad text or creatives; recommendation only.",
        )

    # Rule 4: Pausing a campaign always requires human approval
    if action_type in PAUSE_ACTIONS:
        return PolicyDecision(
            campaign=campaign,
            action_type=action_type,
            setting_name=setting_name or "Campaign Status",
            current_value=current_val_f,
            current_display=str(rec.get("current_display") or "Active"),
            proposed_value=proposed_val_f,
            proposed_display=str(rec.get("proposed_display") or "Paused"),
            pct_change=pct_change,
            reason=str(rec.get("reason", "")),
            evidence=str(rec.get("evidence", "")),
            expected_impact=str(rec.get("expected_impact", "")),
            confidence=str(rec.get("confidence", "medium")),
            approval_required=True,
            approval_status="Pending approval",
            execution_permitted=False,
            execution_status="Pending approval",
            policy_rule_applied="Rule 4: Pausing a campaign always requires human approval.",
        )

    # Rule 3: Every budget change requires human approval
    if _is_budget_setting(action_type, setting_name):
        return PolicyDecision(
            campaign=campaign,
            action_type=action_type,
            setting_name=setting_name or "Daily Budget (₹)",
            current_value=current_val_f,
            current_display=str(rec.get("current_display") or (f"₹{current_val_f:,.2f}" if current_val_f is not None else "N/A")),
            proposed_value=proposed_val_f,
            proposed_display=str(rec.get("proposed_display") or (f"₹{proposed_val_f:,.2f}" if proposed_val_f is not None else "N/A")),
            pct_change=pct_change,
            reason=str(rec.get("reason", "")),
            evidence=str(rec.get("evidence", "")),
            expected_impact=str(rec.get("expected_impact", "")),
            confidence=str(rec.get("confidence", "medium")),
            approval_required=True,
            approval_status="Pending approval",
            execution_permitted=False,
            execution_status="Pending approval",
            policy_rule_applied="Rule 3: Every daily budget change requires human approval.",
        )

    # Maintain: no modification requested
    if action_type in MAINTAIN_ACTIONS:
        return PolicyDecision(
            campaign=campaign,
            action_type="maintain",
            setting_name=setting_name or "Current Settings",
            current_value=current_val_f,
            current_display=str(rec.get("current_display") or "Current configuration"),
            proposed_value=proposed_val_f,
            proposed_display=str(rec.get("proposed_display") or "Maintain current setting"),
            pct_change=0.0 if current_val_f and current_val_f > 0 else None,
            reason=str(rec.get("reason", "")),
            evidence=str(rec.get("evidence", "")),
            expected_impact=str(rec.get("expected_impact", "")),
            confidence=str(rec.get("confidence", "medium")),
            approval_required=False,
            approval_status="Auto-approved",
            execution_permitted=False,
            execution_status="No change required",
            policy_rule_applied="No change requested; current setting maintained.",
        )

    # Rule 1 & 2: Bid or target changes
    if action_type in BID_TARGET_ACTIONS:
        if current_val_f is None or current_val_f <= 0 or proposed_val_f is None or pct_change is None:
            return PolicyDecision(
                campaign=campaign,
                action_type=action_type,
                setting_name=setting_name or "Bid / Target",
                current_value=current_val_f,
                current_display=str(rec.get("current_display") or "N/A (No baseline)"),
                proposed_value=proposed_val_f,
                proposed_display=str(rec.get("proposed_display") or "N/A"),
                pct_change=None,
                reason=str(rec.get("reason", "")),
                evidence=str(rec.get("evidence", "")),
                expected_impact=str(rec.get("expected_impact", "")),
                confidence=str(rec.get("confidence", "low")),
                approval_required=True,
                approval_status="Pending approval",
                execution_permitted=False,
                execution_status="Pending approval",
                policy_rule_applied="Edge case: Zero or missing baseline prevents auto-approval; requires human review.",
            )

        if abs(pct_change) <= AUTO_APPROVE_MAX_PCT:
            return PolicyDecision(
                campaign=campaign,
                action_type=action_type,
                setting_name=setting_name or "Bid / Target",
                current_value=current_val_f,
                current_display=str(rec.get("current_display") or f"₹{current_val_f:,.2f}"),
                proposed_value=proposed_val_f,
                proposed_display=str(rec.get("proposed_display") or f"₹{proposed_val_f:,.2f}"),
                pct_change=round(pct_change, 2),
                reason=str(rec.get("reason", "")),
                evidence=str(rec.get("evidence", "")),
                expected_impact=str(rec.get("expected_impact", "")),
                confidence=str(rec.get("confidence", "medium")),
                approval_required=False,
                approval_status="Auto-approved",
                execution_permitted=True,
                execution_status="Auto-approved (Ready for simulated execution)",
                policy_rule_applied=f"Rule 1: Bid/target change ({pct_change:+.2f}%) is within ±{AUTO_APPROVE_MAX_PCT:.0f}% threshold.",
            )

        return PolicyDecision(
            campaign=campaign,
            action_type=action_type,
            setting_name=setting_name or "Bid / Target",
            current_value=current_val_f,
            current_display=str(rec.get("current_display") or f"₹{current_val_f:,.2f}"),
            proposed_value=proposed_val_f,
            proposed_display=str(rec.get("proposed_display") or f"₹{proposed_val_f:,.2f}"),
            pct_change=round(pct_change, 2),
            reason=str(rec.get("reason", "")),
            evidence=str(rec.get("evidence", "")),
            expected_impact=str(rec.get("expected_impact", "")),
            confidence=str(rec.get("confidence", "medium")),
            approval_required=True,
            approval_status="Pending approval",
            execution_permitted=False,
            execution_status="Pending approval",
            policy_rule_applied=f"Rule 2: Bid/target change ({pct_change:+.2f}%) exceeds ±{AUTO_APPROVE_MAX_PCT:.0f}% threshold; human approval required.",
        )

    # Unknown action fallback: safe human gate
    return PolicyDecision(
        campaign=campaign,
        action_type=action_type,
        setting_name=setting_name or "Unknown",
        current_value=current_val_f,
        current_display=str(rec.get("current_display") or "N/A"),
        proposed_value=proposed_val_f,
        proposed_display=str(rec.get("proposed_display") or "N/A"),
        pct_change=pct_change,
        reason=str(rec.get("reason", "")),
        evidence=str(rec.get("evidence", "")),
        expected_impact=str(rec.get("expected_impact", "")),
        confidence=str(rec.get("confidence", "low")),
        approval_required=True,
        approval_status="Pending approval",
        execution_permitted=False,
        execution_status="Pending approval",
        policy_rule_applied="Fallback safety rule: unrecognized action requires human approval.",
    )
