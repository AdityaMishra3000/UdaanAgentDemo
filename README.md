# Nova Institute AI Automation Agent

AI-assisted PPC reporting, deterministic CRM lead classification, policy-gated bid suggestions, daily alerts, and self-accuracy evaluation for **Nova Institute of Management, Pune** (16–29 November 2026).

## Run the Agent (One Command)

```bash
python3 run_agent.py
```

### CLI Commands

- `python3 run_agent.py` — Runs the full pipeline (`auto` mode: uses `GEMINI_API_KEY` / `GOOGLE_API_KEY` if configured and reachable, otherwise uses the explicitly labeled `SimulatedLLMAdapter`).
- `python3 run_agent.py approve <ACTION_ID>` — Records explicit human approval without auto-executing.
- `python3 run_agent.py reject <ACTION_ID> --note "Reason"` — Rejects a suggestion and stores feedback for future prompts.
- `python3 run_agent.py execute-approved` — Executes human-approved actions in simulation mode (`Executed (Simulated)`).
- `python3 run_agent.py evaluate` — Prints the self-accuracy report (`outputs/evaluation_report.json`).

## Run Tests

```bash
python3 -m unittest discover -s tests -v
```

## Outputs & Google Sheets Import

- `outputs/Nova_Campaign_Report.xlsx` — Formula-driven 7-tab report (`Summary`, `Campaign Data`, `CRM Leads`, `Bid Suggestions`, `Change Log`, `Alerts`, `Agent Run Log`). Import into Google Sheets via **File → Import → Upload**.
- `outputs/whatsapp_update.txt` — ≤6-line client WhatsApp update.
- `outputs/state.json` & `outputs/evaluation_report.json` — Idempotent Change Log, Alerts, Run Log, and accuracy evaluation.

## Simulation Disclosure

When offline or without live ad-platform/Sheets credentials, the agent runs `SimulatedLLMAdapter` and labels permitted executions `Executed (Simulated)`. Saved AI prompt: `prompts/campaign_analysis.txt`.
