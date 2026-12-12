"""Deterministic daily alert engine with idempotent deduplication."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.config import ALERT_CPVL_THRESHOLD_INR, ALERT_OVERSPEND_MULTIPLIER
from src.metrics.kpi_calculator import CampaignDayMetrics


@dataclass
class AlertRecord:
    alert_id: str
    dedup_key: str
    date: str
    campaign: str
    alert_type: str
    observed_values: str
    threshold: str
    explanation: str
    timestamp: str
    status: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def make_alert_id(date_iso: str, campaign: str, alert_type: str) -> tuple[str, str]:
    """Generate a deterministic dedup key and short Alert ID."""
    dedup_key = f"{date_iso}|{campaign}|{alert_type}"
    digest = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:8].upper()
    return f"ALT-{date_iso.replace('-', '')}-{digest}", dedup_key


def evaluate_daily_alerts(
    campaign_days: List[CampaignDayMetrics],
    now_iso: str | None = None,
) -> List[AlertRecord]:
    """Evaluate all three deterministic daily alert rules across campaign-days."""
    ts = now_iso or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    alerts: List[AlertRecord] = []

    for day in sorted(campaign_days, key=lambda d: (d.date_iso, d.campaign)):
        # Rule 1: Clicks > 0 AND platform leads == 0
        if day.clicks > 0 and day.platform_leads == 0:
            alert_type = "CLICKS_ZERO_LEADS"
            alert_id, dedup_key = make_alert_id(day.date_iso, day.campaign, alert_type)
            alerts.append(
                AlertRecord(
                    alert_id=alert_id,
                    dedup_key=dedup_key,
                    date=day.date_iso,
                    campaign=day.campaign,
                    alert_type=alert_type,
                    observed_values=f"Clicks={day.clicks}, Platform Leads=0, CRM Valid Leads={day.valid_leads}, Spend=₹{day.spend:,.0f}",
                    threshold="Clicks > 0 AND Platform Leads = 0",
                    explanation=(
                        f"{day.campaign} recorded {day.clicks} clicks on {day.date_iso} (₹{day.spend:,.0f} spend) "
                        f"with 0 platform-reported leads, indicating conversion tracking or landing-page attribution failure."
                    ),
                    timestamp=ts,
                    status="Active",
                )
            )

        # Rule 2: Cost per valid lead exceeds ₹1,200 (explicitly handle zero valid leads)
        if day.valid_leads == 0 and day.spend > 0:
            alert_type = "ZERO_VALID_LEADS_WITH_SPEND"
            alert_id, dedup_key = make_alert_id(day.date_iso, day.campaign, alert_type)
            alerts.append(
                AlertRecord(
                    alert_id=alert_id,
                    dedup_key=dedup_key,
                    date=day.date_iso,
                    campaign=day.campaign,
                    alert_type=alert_type,
                    observed_values=f"Spend=₹{day.spend:,.0f}, Valid Leads=0, CPVL=Undefined (No Valid Leads)",
                    threshold=f"CPVL > ₹{ALERT_CPVL_THRESHOLD_INR:,.0f} (or 0 Valid Leads with Spend > ₹0)",
                    explanation=(
                        f"{day.campaign} spent ₹{day.spend:,.0f} on {day.date_iso} but generated 0 valid CRM leads; "
                        f"CPVL cannot be calculated and is flagged as undefined rather than ₹0."
                    ),
                    timestamp=ts,
                    status="Active",
                )
            )
        elif day.cpvl is not None and day.cpvl > ALERT_CPVL_THRESHOLD_INR:
            alert_type = "CPVL_ABOVE_1200"
            alert_id, dedup_key = make_alert_id(day.date_iso, day.campaign, alert_type)
            alerts.append(
                AlertRecord(
                    alert_id=alert_id,
                    dedup_key=dedup_key,
                    date=day.date_iso,
                    campaign=day.campaign,
                    alert_type=alert_type,
                    observed_values=f"CPVL=₹{day.cpvl:,.2f} (Spend=₹{day.spend:,.0f}, Valid Leads={day.valid_leads}, Platform Leads={day.platform_leads})",
                    threshold=f"CPVL > ₹{ALERT_CPVL_THRESHOLD_INR:,.0f}",
                    explanation=(
                        f"{day.campaign} CPVL reached ₹{day.cpvl:,.2f} on {day.date_iso} "
                        f"({day.valid_leads} valid CRM leads from ₹{day.spend:,.0f} spend), exceeding the ₹{ALERT_CPVL_THRESHOLD_INR:,.0f} alert ceiling."
                    ),
                    timestamp=ts,
                    status="Active",
                )
            )

        # Rule 3: Daily spend strictly exceeds 120% of configured daily budget
        overspend_limit = day.daily_budget * ALERT_OVERSPEND_MULTIPLIER
        if day.daily_budget > 0 and day.spend > overspend_limit:
            alert_type = "SPEND_ABOVE_120_PCT_BUDGET"
            alert_id, dedup_key = make_alert_id(day.date_iso, day.campaign, alert_type)
            pct = (day.spend / day.daily_budget) * 100.0
            alerts.append(
                AlertRecord(
                    alert_id=alert_id,
                    dedup_key=dedup_key,
                    date=day.date_iso,
                    campaign=day.campaign,
                    alert_type=alert_type,
                    observed_values=f"Spend=₹{day.spend:,.0f} ({pct:.1f}% of ₹{day.daily_budget:,.0f} budget)",
                    threshold=f"Spend > ₹{overspend_limit:,.0f} (120% of ₹{day.daily_budget:,.0f})",
                    explanation=(
                        f"{day.campaign} spent ₹{day.spend:,.0f} on {day.date_iso}, exceeding the 120% daily budget "
                        f"threshold of ₹{overspend_limit:,.0f} ({pct:.1f}% utilisation)."
                    ),
                    timestamp=ts,
                    status="Active",
                )
            )

    return alerts


def merge_alerts_idempotently(
    existing_alerts: List[Dict[str, Any]],
    new_alerts: List[AlertRecord],
) -> tuple[List[Dict[str, Any]], int]:
    """Merge new alerts into existing store without duplicating (date, campaign, alert_type)."""
    seen_keys = {a["dedup_key"] for a in existing_alerts if "dedup_key" in a}
    merged = list(existing_alerts)
    added = 0
    for alert in new_alerts:
        if alert.dedup_key not in seen_keys:
            merged.append(alert.to_dict())
            seen_keys.add(alert.dedup_key)
            added += 1
    merged.sort(key=lambda a: (a["date"], a["campaign"], a["alert_type"]))
    return merged, added
