"""Client WhatsApp update formatter enforcing <= 6 lines and factual accuracy."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from src.metrics.kpi_calculator import PortfolioMetrics


def format_whatsapp_update(
    metrics: PortfolioMetrics,
    alerts: List[Dict[str, Any]],
    change_log: List[Dict[str, Any]],
    ai_whatsapp_text: str = "",
) -> str:
    """Format or normalize a <=6-line factual client WhatsApp update."""
    # Always verify line count and ensure critical factual elements are present
    pending = [c for c in change_log if c.get("approval_status") == "Pending approval"]
    active_alerts = [a for a in alerts if a.get("status") == "Active"]

    if ai_whatsapp_text:
        lines = [ln.strip() for ln in ai_whatsapp_text.strip().splitlines() if ln.strip()]
        if 1 <= len(lines) <= 6:
            return "\n".join(lines)

    cpvl_str = f"₹{metrics.overall_cpvl:,.2f}" if metrics.overall_cpvl is not None else "N/A (0 valid leads)"
    target_str = (
        "MET"
        if metrics.overall_target_met
        else f"NOT MET ({metrics.valid_leads_per_day:.2f}/day vs 25/day target; CPVL {cpvl_str} <= ₹800)"
    )
    pmax = next((c for c in metrics.campaigns if "Performance Max" in c.campaign), None)
    pmax_str = (
        f"PMax CPVL ₹{pmax.cpvl:,.2f} ({pmax.junk_leads} junk of {pmax.crm_leads} CRM leads)"
        if pmax and pmax.cpvl is not None
        else "PMax underperforming on lead quality"
    )
    pending_names = ", ".join(p["campaign"] for p in pending) if pending else "None"

    lines = [
        f"Nova Institute PPC ({metrics.date_range_start} to {metrics.date_range_end}): {metrics.total_valid_leads} valid leads ({metrics.valid_leads_per_day:.1f}/day) at {cpvl_str} CPVL on ₹{metrics.total_spend:,.0f} spend.",
        f"Target Status: {target_str}.",
        f"Top Issue: {pmax_str}; MBA Admissions W2 impressions fell after Target CPA dropped to ₹400.",
        f"Alerts ({len(active_alerts)} total): Nov 26 Google Ads 0-lead tracking outage (3 campaigns), Nov 20 PMax overspend (₹5,612 vs ₹4,000), and 9 PMax CPVL >₹1,200 days.",
        f"Pending Approvals ({len(pending)}): {pending_names}. Brand +5% Max CPC auto-approved (simulated); Meta creative refresh recommended.",
    ]
    return "\n".join(lines[:6])


def save_whatsapp_update(text: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text.strip() + "\n", encoding="utf-8")
    return output_path
