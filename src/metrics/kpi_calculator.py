"""Deterministic campaign and CRM metrics calculator with zero-denominator safety."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from src.classification.crm_classifier import ClassifiedLead
from src.config import CAMPAIGNS, TARGET_MAX_CPVL_INR, TARGET_VALID_LEADS_PER_DAY


def _safe_div(num: float, den: float) -> Optional[float]:
    return (num / den) if den and den > 0 else None


def _safe_pct(num: float, den: float) -> Optional[float]:
    val = _safe_div(num, den)
    return (val * 100.0) if val is not None else None


def _opt_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    return float(val)


@dataclass
class CampaignDayMetrics:
    date_iso: str
    date_serial: int
    platform: str
    campaign: str
    bid_strategy: str
    target_cpa: Optional[float]
    max_cpc: Optional[float]
    daily_budget: float
    impressions: int
    clicks: int
    spend: float
    platform_leads: int
    crm_leads: int
    valid_leads: int
    junk_leads: int
    duplicate_leads: int
    cpvl: Optional[float]
    search_impr_share: Optional[float]
    impr_share_lost_budget: Optional[float]
    impr_share_lost_rank: Optional[float]
    frequency: Optional[float]


@dataclass
class CampaignMetrics:
    campaign: str
    platform: str
    bid_strategy: str
    configured_daily_budget: float
    total_period_budget: float
    latest_target_cpa: Optional[float]
    latest_max_cpc: Optional[float]
    impressions: int
    clicks: int
    spend: float
    platform_leads: int
    crm_leads: int
    valid_leads: int
    junk_leads: int
    duplicate_leads: int
    valid_lead_rate_pct: Optional[float]
    hot_leads: int
    warm_leads: int
    cold_leads: int
    ctr_pct: Optional[float]
    avg_cpc: Optional[float]
    platform_cpl: Optional[float]
    cpvl: Optional[float]
    budget_utilisation_pct: Optional[float]
    avg_search_impr_share_pct: Optional[float]
    avg_impr_share_lost_budget_pct: Optional[float]
    avg_impr_share_lost_rank_pct: Optional[float]
    avg_frequency: Optional[float]
    start_frequency: Optional[float]
    end_frequency: Optional[float]
    week1_valid_leads: int
    week2_valid_leads: int
    week1_cpvl: Optional[float]
    week2_cpvl: Optional[float]
    week1_spend: float
    week2_spend: float


@dataclass
class PortfolioMetrics:
    date_range_start: str
    date_range_end: str
    num_days: int
    total_impressions: int
    total_clicks: int
    total_spend: float
    total_period_budget: float
    configured_daily_budget: float
    budget_utilisation_pct: Optional[float]
    total_platform_leads: int
    total_crm_leads: int
    total_valid_leads: int
    total_junk_leads: int
    total_duplicate_leads: int
    valid_lead_rate_pct: Optional[float]
    hot_leads: int
    warm_leads: int
    cold_leads: int
    overall_ctr_pct: Optional[float]
    overall_avg_cpc: Optional[float]
    overall_platform_cpl: Optional[float]
    overall_cpvl: Optional[float]
    valid_leads_per_day: float
    target_valid_leads_per_day: float
    target_max_cpvl: float
    volume_target_met: bool
    cpvl_target_met: bool
    overall_target_met: bool
    campaigns: List[CampaignMetrics]
    daily_totals: List[Dict[str, Any]]
    campaign_days: List[CampaignDayMetrics]

    def to_ai_payload(self) -> Dict[str, Any]:
        """Serialize deterministic metrics cleanly for LLM prompt input."""
        return {
            "date_range": f"{self.date_range_start} to {self.date_range_end}",
            "num_days": self.num_days,
            "targets": {
                "min_valid_leads_per_day": self.target_valid_leads_per_day,
                "max_cpvl_inr": self.target_max_cpvl,
            },
            "portfolio": {
                "total_impressions": self.total_impressions,
                "total_clicks": self.total_clicks,
                "total_spend_inr": round(self.total_spend, 2),
                "configured_daily_budget_inr": round(self.configured_daily_budget, 2),
                "total_period_budget_inr": round(self.total_period_budget, 2),
                "budget_utilisation_pct": round(self.budget_utilisation_pct, 2) if self.budget_utilisation_pct is not None else None,
                "total_platform_leads": self.total_platform_leads,
                "total_crm_leads": self.total_crm_leads,
                "total_valid_leads": self.total_valid_leads,
                "valid_leads_per_day": round(self.valid_leads_per_day, 2),
                "total_junk_leads": self.total_junk_leads,
                "total_duplicate_leads": self.total_duplicate_leads,
                "valid_lead_rate_pct": round(self.valid_lead_rate_pct, 2) if self.valid_lead_rate_pct is not None else None,
                "interest_breakdown": {"hot": self.hot_leads, "warm": self.warm_leads, "cold": self.cold_leads},
                "platform_cpl_inr": round(self.overall_platform_cpl, 2) if self.overall_platform_cpl is not None else None,
                "overall_cpvl_inr": round(self.overall_cpvl, 2) if self.overall_cpvl is not None else None,
                "volume_target_met": self.volume_target_met,
                "cpvl_target_met": self.cpvl_target_met,
                "overall_target_met": self.overall_target_met,
            },
            "campaigns": [
                {
                    k: (round(v, 2) if isinstance(v, float) else v)
                    for k, v in asdict(c).items()
                }
                for c in self.campaigns
            ],
            "notable_days": [
                d for d in self.daily_totals
                if d["platform_leads"] < 15 or d["spend"] > 14000 or d["valid_leads"] >= 25
            ],
        }


def calculate_metrics(
    campaign_rows: List[Dict[str, Any]],
    classified_leads: List[ClassifiedLead],
) -> PortfolioMetrics:
    """Compute campaign, daily, and portfolio KPIs strictly from source rows and classified leads."""
    if not campaign_rows:
        raise ValueError("Cannot calculate metrics on empty campaign_rows.")

    crm_by_camp_day: Dict[tuple[str, str], List[ClassifiedLead]] = defaultdict(list)
    crm_by_camp: Dict[str, List[ClassifiedLead]] = defaultdict(list)
    for lead in classified_leads:
        crm_by_camp_day[(lead.date_iso, lead.source)].append(lead)
        crm_by_camp[lead.source].append(lead)

    sorted_camp_rows = sorted(campaign_rows, key=lambda r: (str(r["Date_ISO"]), str(r["Campaign"])))
    unique_dates = sorted({str(r["Date_ISO"]) for r in sorted_camp_rows})
    midpoint_idx = len(unique_dates) // 2
    week1_dates = set(unique_dates[:midpoint_idx])
    week2_dates = set(unique_dates[midpoint_idx:])

    campaign_days: List[CampaignDayMetrics] = []
    rows_by_camp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for row in sorted_camp_rows:
        date_iso = str(row["Date_ISO"])
        camp_name = str(row["Campaign"]).strip()
        rows_by_camp[camp_name].append(row)

        leads_today = crm_by_camp_day[(date_iso, camp_name)]
        valid_today = sum(1 for x in leads_today if x.label == "Valid")
        junk_today = sum(1 for x in leads_today if x.label == "Junk")
        dup_today = sum(1 for x in leads_today if x.label == "Duplicate")
        spend_today = float(row["Cost (₹)"] or 0)

        campaign_days.append(
            CampaignDayMetrics(
                date_iso=date_iso,
                date_serial=int(row["Date_Serial"]),
                platform=str(row["Platform"]).strip(),
                campaign=camp_name,
                bid_strategy=str(row["Bid Strategy"]).strip(),
                target_cpa=_opt_float(row.get("Target CPA (₹)")),
                max_cpc=_opt_float(row.get("Max CPC (₹)")),
                daily_budget=float(row["Daily Budget (₹)"] or 0),
                impressions=int(row["Impressions"] or 0),
                clicks=int(row["Clicks"] or 0),
                spend=spend_today,
                platform_leads=int(row["Leads (platform)"] or 0),
                crm_leads=len(leads_today),
                valid_leads=valid_today,
                junk_leads=junk_today,
                duplicate_leads=dup_today,
                cpvl=_safe_div(spend_today, valid_today),
                search_impr_share=_opt_float(row.get("Search Impr. Share (%)")),
                impr_share_lost_budget=_opt_float(row.get("Impr. Share Lost – Budget (%)")),
                impr_share_lost_rank=_opt_float(row.get("Impr. Share Lost – Rank (%)")),
                frequency=_opt_float(row.get("Frequency")),
            )
        )

    ordered_camp_names = [c for c in CAMPAIGNS if c in rows_by_camp] + [
        c for c in rows_by_camp if c not in CAMPAIGNS
    ]

    campaign_metrics_list: List[CampaignMetrics] = []
    for camp_name in ordered_camp_names:
        crows = sorted(rows_by_camp[camp_name], key=lambda r: str(r["Date_ISO"]))
        cleads = crm_by_camp[camp_name]

        imp = sum(int(r["Impressions"] or 0) for r in crows)
        clk = sum(int(r["Clicks"] or 0) for r in crows)
        spend = sum(float(r["Cost (₹)"] or 0) for r in crows)
        pl = sum(int(r["Leads (platform)"] or 0) for r in crows)
        period_bgt = sum(float(r["Daily Budget (₹)"] or 0) for r in crows)
        latest_row = crows[-1]
        conf_daily_bgt = float(latest_row["Daily Budget (₹)"] or 0)

        crm_n = len(cleads)
        valid_n = sum(1 for x in cleads if x.label == "Valid")
        junk_n = sum(1 for x in cleads if x.label == "Junk")
        dup_n = sum(1 for x in cleads if x.label == "Duplicate")
        hot_n = sum(1 for x in cleads if x.interest == "Hot")
        warm_n = sum(1 for x in cleads if x.interest == "Warm")
        cold_n = sum(1 for x in cleads if x.interest == "Cold")

        sis_vals = [_opt_float(r.get("Search Impr. Share (%)")) for r in crows]
        sis_vals_clean = [v for v in sis_vals if v is not None]
        is_bgt_vals = [v for v in (_opt_float(r.get("Impr. Share Lost – Budget (%)")) for r in crows) if v is not None]
        is_rnk_vals = [v for v in (_opt_float(r.get("Impr. Share Lost – Rank (%)")) for r in crows) if v is not None]
        freq_vals = [v for v in (_opt_float(r.get("Frequency")) for r in crows) if v is not None]

        w1_spend = sum(float(r["Cost (₹)"] or 0) for r in crows if str(r["Date_ISO"]) in week1_dates)
        w2_spend = sum(float(r["Cost (₹)"] or 0) for r in crows if str(r["Date_ISO"]) in week2_dates)
        w1_valid = sum(1 for x in cleads if x.label == "Valid" and x.date_iso in week1_dates)
        w2_valid = sum(1 for x in cleads if x.label == "Valid" and x.date_iso in week2_dates)

        campaign_metrics_list.append(
            CampaignMetrics(
                campaign=camp_name,
                platform=str(latest_row["Platform"]).strip(),
                bid_strategy=str(latest_row["Bid Strategy"]).strip(),
                configured_daily_budget=conf_daily_bgt,
                total_period_budget=period_bgt,
                latest_target_cpa=_opt_float(latest_row.get("Target CPA (₹)")),
                latest_max_cpc=_opt_float(latest_row.get("Max CPC (₹)")),
                impressions=imp,
                clicks=clk,
                spend=spend,
                platform_leads=pl,
                crm_leads=crm_n,
                valid_leads=valid_n,
                junk_leads=junk_n,
                duplicate_leads=dup_n,
                valid_lead_rate_pct=_safe_pct(valid_n, crm_n),
                hot_leads=hot_n,
                warm_leads=warm_n,
                cold_leads=cold_n,
                ctr_pct=_safe_pct(clk, imp),
                avg_cpc=_safe_div(spend, clk),
                platform_cpl=_safe_div(spend, pl),
                cpvl=_safe_div(spend, valid_n),
                budget_utilisation_pct=_safe_pct(spend, period_bgt),
                avg_search_impr_share_pct=(sum(sis_vals_clean) / len(sis_vals_clean)) if sis_vals_clean else None,
                avg_impr_share_lost_budget_pct=(sum(is_bgt_vals) / len(is_bgt_vals)) if is_bgt_vals else None,
                avg_impr_share_lost_rank_pct=(sum(is_rnk_vals) / len(is_rnk_vals)) if is_rnk_vals else None,
                avg_frequency=(sum(freq_vals) / len(freq_vals)) if freq_vals else None,
                start_frequency=freq_vals[0] if freq_vals else None,
                end_frequency=freq_vals[-1] if freq_vals else None,
                week1_valid_leads=w1_valid,
                week2_valid_leads=w2_valid,
                week1_cpvl=_safe_div(w1_spend, w1_valid),
                week2_cpvl=_safe_div(w2_spend, w2_valid),
                week1_spend=w1_spend,
                week2_spend=w2_spend,
            )
        )

    daily_totals: List[Dict[str, Any]] = []
    for d in unique_dates:
        cd_rows = [cd for cd in campaign_days if cd.date_iso == d]
        d_spend = sum(cd.spend for cd in cd_rows)
        d_pl = sum(cd.platform_leads for cd in cd_rows)
        d_valid = sum(cd.valid_leads for cd in cd_rows)
        d_crm = sum(cd.crm_leads for cd in cd_rows)
        d_cpvl = _safe_div(d_spend, d_valid)
        daily_totals.append(
            {
                "date_iso": d,
                "date_serial": cd_rows[0].date_serial,
                "spend": round(d_spend, 2),
                "platform_leads": d_pl,
                "crm_leads": d_crm,
                "valid_leads": d_valid,
                "cpvl": round(d_cpvl, 2) if d_cpvl is not None else None,
            }
        )

    tot_imp = sum(c.impressions for c in campaign_metrics_list)
    tot_clk = sum(c.clicks for c in campaign_metrics_list)
    tot_spend = sum(c.spend for c in campaign_metrics_list)
    tot_period_bgt = sum(c.total_period_budget for c in campaign_metrics_list)
    conf_daily_bgt = sum(c.configured_daily_budget for c in campaign_metrics_list)
    tot_pl = sum(c.platform_leads for c in campaign_metrics_list)
    tot_crm = sum(c.crm_leads for c in campaign_metrics_list)
    tot_valid = sum(c.valid_leads for c in campaign_metrics_list)
    tot_junk = sum(c.junk_leads for c in campaign_metrics_list)
    tot_dup = sum(c.duplicate_leads for c in campaign_metrics_list)
    tot_hot = sum(c.hot_leads for c in campaign_metrics_list)
    tot_warm = sum(c.warm_leads for c in campaign_metrics_list)
    tot_cold = sum(c.cold_leads for c in campaign_metrics_list)

    num_days = len(unique_dates)
    valid_per_day = tot_valid / num_days if num_days else 0.0
    overall_cpvl = _safe_div(tot_spend, tot_valid)
    volume_met = valid_per_day >= TARGET_VALID_LEADS_PER_DAY
    cpvl_met = (overall_cpvl is not None) and (overall_cpvl <= TARGET_MAX_CPVL_INR)

    return PortfolioMetrics(
        date_range_start=unique_dates[0],
        date_range_end=unique_dates[-1],
        num_days=num_days,
        total_impressions=tot_imp,
        total_clicks=tot_clk,
        total_spend=tot_spend,
        total_period_budget=tot_period_bgt,
        configured_daily_budget=conf_daily_bgt,
        budget_utilisation_pct=_safe_pct(tot_spend, tot_period_bgt),
        total_platform_leads=tot_pl,
        total_crm_leads=tot_crm,
        total_valid_leads=tot_valid,
        total_junk_leads=tot_junk,
        total_duplicate_leads=tot_dup,
        valid_lead_rate_pct=_safe_pct(tot_valid, tot_crm),
        hot_leads=tot_hot,
        warm_leads=tot_warm,
        cold_leads=tot_cold,
        overall_ctr_pct=_safe_pct(tot_clk, tot_imp),
        overall_avg_cpc=_safe_div(tot_spend, tot_clk),
        overall_platform_cpl=_safe_div(tot_spend, tot_pl),
        overall_cpvl=overall_cpvl,
        valid_leads_per_day=valid_per_day,
        target_valid_leads_per_day=TARGET_VALID_LEADS_PER_DAY,
        target_max_cpvl=TARGET_MAX_CPVL_INR,
        volume_target_met=volume_met,
        cpvl_target_met=cpvl_met,
        overall_target_met=volume_met and cpvl_met,
        campaigns=campaign_metrics_list,
        daily_totals=daily_totals,
        campaign_days=campaign_days,
    )
