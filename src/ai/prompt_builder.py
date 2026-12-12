"""Prompt assembly and human-rejection feedback injection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from src.config import CAMPAIGN_ANALYSIS_PROMPT, FEEDBACK_FILE_PATH
from src.metrics.kpi_calculator import PortfolioMetrics


def load_feedback_constraints(feedback_path: Path = FEEDBACK_FILE_PATH) -> List[Dict[str, Any]]:
    """Load persisted human rejection feedback constraints (never modifying policy rules)."""
    if not feedback_path.exists():
        return []
    try:
        data = json.loads(feedback_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def build_campaign_analysis_prompt(
    metrics: PortfolioMetrics,
    prompt_path: Path = CAMPAIGN_ANALYSIS_PROMPT,
    feedback_path: Path = FEEDBACK_FILE_PATH,
) -> str:
    """Render the saved campaign analysis prompt with live metrics and rejection feedback."""
    template = prompt_path.read_text(encoding="utf-8")
    feedback_items = load_feedback_constraints(feedback_path)
    if feedback_items:
        lines = ["PREVIOUS HUMAN FEEDBACK / REJECTED RECOMMENDATIONS (INCORPORATE INTO REASONING):"]
        for item in feedback_items[-10:]:
            lines.append(
                f"- Campaign: {item.get('campaign')} | Rejected action: {item.get('action_type')} "
                f"| Note: {item.get('feedback_note', 'Human rejected prior suggestion')}"
            )
        feedback_block = "\n".join(lines)
    else:
        feedback_block = "PREVIOUS HUMAN FEEDBACK: None recorded yet."

    metrics_json = json.dumps(metrics.to_ai_payload(), indent=2, ensure_ascii=False)
    rendered = template.replace("{{FEEDBACK_CONSTRAINTS}}", feedback_block)
    rendered = rendered.replace("{{METRICS_JSON}}", metrics_json)
    return rendered
