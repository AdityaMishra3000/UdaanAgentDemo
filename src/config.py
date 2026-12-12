"""Central configuration and constants for the Nova Institute AI Automation Agent."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PROMPTS_DIR = PROJECT_ROOT / "prompts"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
DOCS_DIR = PROJECT_ROOT / "docs"

DEFAULT_INPUT_WORKBOOK = DATA_DIR / "Nova Institute Campaign Data.xlsx"
GROUND_TRUTH_SAMPLE_CSV = DATA_DIR / "crm_ground_truth_sample.csv"
CAMPAIGN_ANALYSIS_PROMPT = PROMPTS_DIR / "campaign_analysis.txt"

REPORT_WORKBOOK_PATH = OUTPUTS_DIR / "Nova_Campaign_Report.xlsx"
WHATSAPP_UPDATE_PATH = OUTPUTS_DIR / "whatsapp_update.txt"
STATE_FILE_PATH = OUTPUTS_DIR / "state.json"
FEEDBACK_FILE_PATH = OUTPUTS_DIR / "feedback_constraints.json"
EVALUATION_REPORT_JSON = OUTPUTS_DIR / "evaluation_report.json"
EVALUATION_SUMMARY_MD = OUTPUTS_DIR / "evaluation_summary.md"
AGENT_LOG_PATH = OUTPUTS_DIR / "agent_run.log"

# Client performance targets
TARGET_VALID_LEADS_PER_DAY = 25.0
TARGET_MAX_CPVL_INR = 800.0

# Agency policy & alert thresholds
AUTO_APPROVE_MAX_PCT = 5.0
ALERT_CPVL_THRESHOLD_INR = 1200.0
ALERT_OVERSPEND_MULTIPLIER = 1.20

CAMPAIGNS = [
    "Google Search – Brand",
    "Google Search – MBA Admissions",
    "Google Performance Max",
    "Meta Lead Form",
]

VALID_COURSES = {"MBA", "PGDM", "Executive MBA"}

DUMMY_PHONES = {
    "9999999999",
    "9876543210",
    "8888888888",
    "7777777777",
    "6666666666",
    "1234567890",
    "0123456789",
    "0000000000",
    "6789012345",
    "7890123456",
    "8901234567",
    "9012345678",
}

JUNK_NAME_EXACT = {
    "test",
    "test lead",
    "test test",
    "asdf",
    "qwerty",
    "hjkl",
    "xyz",
    "abc",
    "abc abc",
    "aaa",
    "dummy",
    "fake",
    "sample",
    "demo",
    "na",
    "none",
}

JUNK_NAME_TOKENS = {
    "test",
    "asdf",
    "qwerty",
    "hjkl",
    "xyz",
    "abc",
    "dummy",
    "fake",
}

UNRELATED_MESSAGE_PATTERNS = (
    "part time job",
    "job vacancy",
    "hr number",
    "second hand laptop",
    "11th commerce",
    "12th science",
    "bcom admission",
    "seo services",
)

HOT_KEYWORDS = (
    "admission process",
    "how to apply",
    "apply",
    "pay",
    "instalment",
    "installment",
    "call",
    "visit",
    "campus",
)

WARM_KEYWORDS = (
    "fee",
    "placement",
    "eligib",
    "mah-cet",
    "scholarship",
    "hostel",
    "batch",
    "specialisation",
    "specialization",
)
