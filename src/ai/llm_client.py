"""LLM client adapters (Live Gemini REST + explicitly labeled Simulation Adapter) and strict JSON validation."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from src.config import CAMPAIGNS
from src.metrics.kpi_calculator import CampaignMetrics, PortfolioMetrics

REQUIRED_REC_KEYS = {
    "campaign",
    "action_type",
    "setting_name",
    "current_value",
    "current_display",
    "proposed_value",
    "proposed_display",
    "reason",
    "evidence",
    "expected_impact",
    "confidence",
}


@dataclass
class AIAnalysisResult:
    mode: str
    model_name: str
    raw_response: str
    parsed_json: Dict[str, Any]
    json_valid: bool
    parse_error: Optional[str] = None
    fallback_reason: Optional[str] = None


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_and_validate_ai_json(
    raw_text: str,
    expected_campaigns: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Strictly parse and validate AI JSON output for required fields and 1 action per campaign."""
    expected = expected_campaigns or CAMPAIGNS
    cleaned = _strip_json_fences(raw_text)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("AI output must be a JSON object.")
    for top_key in ("analysis_summary", "recommendations", "whatsapp_update"):
        if top_key not in data:
            raise ValueError(f"AI output missing top-level key: {top_key}")
    recs = data["recommendations"]
    if not isinstance(recs, list) or len(recs) != len(expected):
        raise ValueError(f"Expected {len(expected)} recommendations (1 per campaign), got {len(recs) if isinstance(recs, list) else type(recs).__name__}")

    seen_campaigns = set()
    for rec in recs:
        if not isinstance(rec, dict):
            raise ValueError("Each recommendation must be a JSON object.")
        missing = REQUIRED_REC_KEYS - set(rec.keys())
        if missing:
            raise ValueError(f"Recommendation missing required keys: {sorted(missing)}")
        cname = str(rec["campaign"]).strip()
        if cname not in expected:
            raise ValueError(f"Unexpected campaign name in recommendation: {cname!r}")
        if cname in seen_campaigns:
            raise ValueError(f"Duplicate recommendation for campaign: {cname!r}")
        seen_campaigns.add(cname)

    if seen_campaigns != set(expected):
        raise ValueError(f"Recommendations do not cover all campaigns: missing {set(expected) - seen_campaigns}")
    return data


class GeminiLiveAdapter:
    """Live Google Gemini API adapter using GEMINI_API_KEY or GOOGLE_API_KEY."""

    def __init__(self, api_key: Optional[str] = None, model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.model = model

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate(self, prompt: str, timeout_sec: int = 25) -> str:
        if not self.api_key:
            raise RuntimeError("No GEMINI_API_KEY or GOOGLE_API_KEY configured.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=timeout_sec)
        resp.raise_for_status()
        body = resp.json()
        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini API returned no candidates.")
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts)


class SimulatedLLMAdapter:
    """Explicitly labeled deterministic mock AI adapter for offline/credential-free runs."""

    model_name = "SimulatedLLMAdapter (Deterministic Mock AI - Not Live LLM)"

    def generate(self, metrics: PortfolioMetrics) -> str:
        by_name: Dict[str, CampaignMetrics] = {c.campaign: c for c in metrics.campaigns}
        recommendations: List[Dict[str, Any]] = []

        # 1. Google Search - Brand
        brand = by_name["Google Search – Brand"]
        if brand.latest_max_cpc and brand.latest_max_cpc > 0:
            proposed_cpc = round(brand.latest_max_cpc * 1.05, 2)
            recommendations.append(
                {
                    "campaign": brand.campaign,
                    "action_type": "increase_max_cpc",
                    "setting_name": "Max CPC (₹)",
                    "current_value": brand.latest_max_cpc,
                    "current_display": f"₹{brand.latest_max_cpc:,.2f}",
                    "proposed_value": proposed_cpc,
                    "proposed_display": f"₹{proposed_cpc:,.2f}",
                    "reason": (
                        f"Brand delivers the lowest CPVL (₹{brand.cpvl:,.2f}) and highest valid lead rate "
                        f"({brand.valid_lead_rate_pct:.1f}%, {brand.valid_leads} valid leads including {brand.hot_leads} Hot), "
                        f"with {brand.avg_search_impr_share_pct:.1f}% Search Impr. Share; a 5.0% Max CPC increase tests capturing slightly more high-intent brand clicks within the ±5% auto-approval policy."
                    ),
                    "evidence": (
                        f"Valid leads={brand.valid_leads}/{brand.crm_leads} ({brand.valid_lead_rate_pct:.1f}%), "
                        f"CPVL=₹{brand.cpvl:,.2f}, Avg CPC=₹{brand.avg_cpc:,.2f} vs Max CPC=₹{brand.latest_max_cpc:,.2f}, "
                        f"IS={brand.avg_search_impr_share_pct:.1f}%, IS Lost Budget={brand.avg_impr_share_lost_budget_pct:.1f}%, IS Lost Rank={brand.avg_impr_share_lost_rank_pct:.1f}%."
                    ),
                    "expected_impact": "Marginal capture of lost rank share (5.0%); overall volume upside constrained until daily budget (₹1,500) is reviewed by a human.",
                    "confidence": "medium",
                }
            )

        # 2. Google Search - MBA Admissions
        mba = by_name["Google Search – MBA Admissions"]
        if mba.latest_target_cpa and mba.latest_target_cpa > 0:
            proposed_tcpa = 600.0 if mba.latest_target_cpa < 550 else mba.latest_target_cpa
            recommendations.append(
                {
                    "campaign": mba.campaign,
                    "action_type": "increase_target_cpa" if proposed_tcpa != mba.latest_target_cpa else "maintain",
                    "setting_name": "Target CPA (₹)",
                    "current_value": mba.latest_target_cpa,
                    "current_display": f"₹{mba.latest_target_cpa:,.2f}",
                    "proposed_value": proposed_tcpa,
                    "proposed_display": f"₹{proposed_tcpa:,.2f}",
                    "reason": (
                        f"Reducing Target CPA from ₹600 to ₹400 in Week 2 starved auction competitiveness: "
                        f"valid leads dropped from {mba.week1_valid_leads} (W1) to {mba.week2_valid_leads} (W2), "
                        f"budget utilisation fell to {mba.budget_utilisation_pct:.1f}%, and Search IS Lost to Rank averaged {mba.avg_impr_share_lost_rank_pct:.1f}% (>81% in W2). Restoring ₹600 Target CPA recovers volume while keeping CPVL near W1's ₹{mba.week1_cpvl:,.2f} (<₹800 target)."
                    ),
                    "evidence": (
                        f"W1 (Target CPA ₹600): {mba.week1_valid_leads} valid leads, ₹{mba.week1_cpvl:,.2f} CPVL, ₹{mba.week1_spend:,.0f} spend; "
                        f"W2 (Target CPA ₹400): {mba.week2_valid_leads} valid leads, ₹{mba.week2_cpvl:,.2f} CPVL, ₹{mba.week2_spend:,.0f} spend; "
                        f"Overall budget utilisation={mba.budget_utilisation_pct:.1f}%."
                    ),
                    "expected_impact": "Expected to restore non-brand search impression share and recover ~4–5 additional valid leads/day toward W1 pace (requires human approval as +50% > 5%).",
                    "confidence": "high",
                }
            )

        # 3. Google Performance Max
        pmax = by_name["Google Performance Max"]
        recommendations.append(
            {
                "campaign": pmax.campaign,
                "action_type": "pause_campaign",
                "setting_name": "Campaign Status (Budget ₹4,000/day)",
                "current_value": pmax.configured_daily_budget,
                "current_display": f"Active (₹{pmax.configured_daily_budget:,.0f}/day)",
                "proposed_value": 0.0,
                "proposed_display": "Paused (Pending human approval)",
                "reason": (
                    f"Performance Max consumed ₹{pmax.spend:,.0f} (34.6% of total spend) for only {pmax.valid_leads} valid CRM leads "
                    f"at ₹{pmax.cpvl:,.2f} CPVL—nearly double the ₹800 ceiling—with {pmax.junk_leads} Junk and {pmax.duplicate_leads} Duplicate leads "
                    f"({pmax.valid_lead_rate_pct:.1f}% VLR) while platform reported {pmax.platform_leads} conversions (severe over-attribution)."
                ),
                "evidence": (
                    f"Spend=₹{pmax.spend:,.0f} ({pmax.budget_utilisation_pct:.1f}% util, Nov 20 overspend ₹5,612), "
                    f"Platform Leads={pmax.platform_leads}, CRM Enquiries={pmax.crm_leads}, Valid={pmax.valid_leads} ({pmax.valid_lead_rate_pct:.1f}% VLR), "
                    f"Junk={pmax.junk_leads}, Dup={pmax.duplicate_leads}, CPVL=₹{pmax.cpvl:,.2f}."
                ),
                "expected_impact": "Eliminates ~₹4,000/day of high-junk spend (₹1,543.68 CPVL) pending conversion-action audit and human reallocation approval.",
                "confidence": "high",
            }
        )

        # 4. Meta Lead Form
        meta = by_name["Meta Lead Form"]
        recommendations.append(
            {
                "campaign": meta.campaign,
                "action_type": "recommend_creative_refresh",
                "setting_name": "Ad Creatives / Lead Form Copy",
                "current_value": None,
                "current_display": f"Highest volume (Advantage+); Freq {meta.start_frequency:.2f} -> {meta.end_frequency:.2f}",
                "proposed_value": None,
                "proposed_display": "Refresh creatives & test new hooks (Recommendation only)",
                "reason": (
                    f"Meta Lead Form delivers strong overall CPVL (₹{meta.cpvl:,.2f}, {meta.valid_leads} valid leads), "
                    f"but rising frequency from {meta.start_frequency:.2f} (Nov 16) to {meta.end_frequency:.2f} (Nov 29) caused "
                    f"valid leads to drop from {meta.week1_valid_leads} (W1, ₹{meta.week1_cpvl:,.2f} CPVL) to {meta.week2_valid_leads} (W2, ₹{meta.week2_cpvl:,.2f} CPVL). "
                    f"No numeric bid cap is configured to adjust; creative refresh is needed (AI recommendation only per policy)."
                ),
                "evidence": (
                    f"Frequency: {meta.start_frequency:.2f} -> {meta.end_frequency:.2f} (avg {meta.avg_frequency:.2f}); "
                    f"W1 valid={meta.week1_valid_leads} (₹{meta.week1_cpvl:,.2f} CPVL) vs W2 valid={meta.week2_valid_leads} (₹{meta.week2_cpvl:,.2f} CPVL); "
                    f"Overall VLR={meta.valid_lead_rate_pct:.1f}% ({meta.valid_leads}/{meta.crm_leads})."
                ),
                "expected_impact": "Refreshing creative hooks and audience exclusions should reduce ad fatigue and recover CTR/lead velocity; human creative execution required.",
                "confidence": "high",
            }
        )

        p = metrics.portfolio if hasattr(metrics, "portfolio") else metrics
        cpvl_val = metrics.overall_cpvl or 0.0
        target_status = "MET" if metrics.overall_target_met else f"NOT MET ({metrics.valid_leads_per_day:.2f}/day vs 25/day target; CPVL ₹{cpvl_val:,.2f} <= ₹800)"
        whatsapp = (
            f"Nova Institute PPC Update ({metrics.date_range_start} to {metrics.date_range_end}): "
            f"{metrics.total_valid_leads} valid leads ({metrics.valid_leads_per_day:.1f}/day) at ₹{cpvl_val:,.2f} CPVL from ₹{metrics.total_spend:,.0f} spend.\n"
            f"Target Status: {target_status}.\n"
            f"Key Issue: Performance Max CPVL is ₹{pmax.cpvl:,.2f} ({pmax.junk_leads} junk of {pmax.crm_leads} CRM leads), while Search MBA Admissions lost >81% rank share in W2 after Target CPA dropped to ₹400.\n"
            f"Critical Alerts: 3 zero-lead tracking alerts on Nov 26 (Google Ads), 1 PMax overspend alert on Nov 20 (₹5,612 vs ₹4,000 budget), and 9 daily PMax CPVL >₹1,200 alerts.\n"
            f"Approvals Needed: Approve restoring MBA Admissions Target CPA to ₹600 (+50%) and pausing Performance Max (pending human sign-off); Meta creative refresh recommended."
        )

        payload = {
            "analysis_summary": (
                f"Over {metrics.num_days} days, Nova Institute generated {metrics.total_valid_leads} valid CRM leads "
                f"({metrics.valid_leads_per_day:.2f}/day vs 25/day target) at ₹{cpvl_val:,.2f} overall CPVL (below ₹800 ceiling). "
                f"Week 1 met targets (25.43 valid/day, ₹524.62 CPVL), but Week 2 dropped to 18.00 valid/day due to the MBA Admissions Target CPA cut (₹600->₹400) and Meta creative fatigue (frequency 1.38->3.77), while PMax inflated platform lead counts (274 vs 37 valid)."
            ),
            "recommendations": recommendations,
            "whatsapp_update": whatsapp,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)


def run_ai_analysis(
    prompt: str,
    metrics: PortfolioMetrics,
    mode: str = "auto",
) -> AIAnalysisResult:
    """Run AI analysis via live Gemini API (if requested/reachable) or explicitly labeled simulation adapter."""
    mode_norm = mode.lower().strip()
    gemini = GeminiLiveAdapter()

    if mode_norm in ("live", "auto") and gemini.is_configured():
        try:
            raw = gemini.generate(prompt)
            parsed = parse_and_validate_ai_json(raw)
            return AIAnalysisResult(
                mode="LIVE_GEMINI",
                model_name=f"Google Gemini ({gemini.model})",
                raw_response=raw,
                parsed_json=parsed,
                json_valid=True,
            )
        except Exception as exc:
            if mode_norm == "live":
                return AIAnalysisResult(
                    mode="LIVE_GEMINI_FAILED",
                    model_name=f"Google Gemini ({gemini.model})",
                    raw_response="",
                    parsed_json={},
                    json_valid=False,
                    parse_error=str(exc),
                )
            fallback_reason = f"Live Gemini call unavailable ({type(exc).__name__}); using explicitly documented SimulatedLLMAdapter."
    else:
        fallback_reason = "Simulation mode selected or no live API key/network available."

    sim = SimulatedLLMAdapter()
    raw = sim.generate(metrics)
    parsed = parse_and_validate_ai_json(raw)
    return AIAnalysisResult(
        mode="SIMULATED_LLM",
        model_name=sim.model_name,
        raw_response=raw,
        parsed_json=parsed,
        json_valid=True,
        fallback_reason=fallback_reason,
    )
