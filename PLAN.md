# Portfolio Intelligence System — Implementation Plan

## Prerequisites and External Services

### Anthropic
Two separate products — both required:
- **claude.ai Pro Plan** ($20/month): used interactively via Claude Code to build this system. Already active.
- **Anthropic API** (pay-per-token, separate billing): used at runtime for news synthesis. Create account at console.anthropic.com, add credits. Estimated runtime cost: $3-10/month. Load $20 to start.

### Financial and News Data — no paid APIs required
All data sources are free. Do not add paid financial API dependencies.

- **News**: Claude API with `web_search` tool enabled. No separate news API needed. Claude searches the open web in real-time as part of the synthesis call. This is already paid via API tokens.
- **Market prices + earnings calendar**: `yfinance` (free, no API key, unofficial Yahoo Finance). Sufficient for a 3x/day brief. Not used for real-time intraday prices — only for daily snapshots and earnings dates.
- **SEC filings**: EDGAR free API (https://efts.sec.gov/LATEST/search-index). No API key required.

Revisit paid data sources only if a specific gap emerges (e.g. need pre-market Level 2, institutional flow, or sub-minute price data). None of those apply to this system.

### Email delivery — SendGrid free tier
- 100 emails/day free. 3/day usage is well within limit.
- Create account at sendgrid.com, verify a single sender email address.
- SMTP credentials:
  - `SMTP_HOST=smtp.sendgrid.net`
  - `SMTP_PORT=587`
  - `SMTP_USER=apikey`  ← literal string "apikey", not your username
  - `SMTP_PASS=SG.xxxxx`  ← your SendGrid API key

`.env` template:
```
ANTHROPIC_API_KEY=sk-ant-...
SMTP_HOST=smtp.sendgrid.net
SMTP_PORT=587
SMTP_USER=apikey
SMTP_PASS=SG.your_sendgrid_api_key
EMAIL_TO=your@email.com
```

---

## Context for Claude Code

This plan was designed in collaboration with the user across a detailed conversation. Read it fully before touching any file. The system is a **self-hosted portfolio intelligence backend** that delivers scheduled financial briefs via email and a local web UI. It runs on a low-power home server (i5-10400F, 16GB RAM, Arch/Debian Linux). It is not a trading bot — it synthesizes information and surfaces recommendations; the human makes all decisions.

### User profile (relevant to implementation decisions)
- CS/Engineering student + Intel Cloud Software Engineer intern
- Arch Linux, systems-oriented, comfortable with Python, C++, low-level tooling
- $76K Fidelity brokerage account: ~$59K cash, ~$17K in 7 tech positions (AAPL, AMZN, GOOGL, MSFT, NVDA, ORCL, TSM), ~$3K lots each
- Target allocation: 45% Tech, 27.5% Energy, 27.5% Defense — Energy and Defense entirely undeployed
- No API keys to financial data providers yet, willing to pay for Anthropic API
- Prefers dense, direct output — no filler, no hand-holding

### What this system does
1. Parses a Fidelity-exported CSV to understand current portfolio state
2. Fetches relevant news across three macro themes: Tech, Energy, Defense
3. Routes to Claude API (model chosen based on context — see routing logic)
4. Delivers a structured brief by email AND renders it on a local web UI
5. Runs on a cron schedule: pre-market (6:30am ET), midday (12:00pm ET), end-of-day (3:45pm ET)
6. Uses a Haiku-gated change detection pass on intraday runs to avoid unnecessary Sonnet/Opus calls

---

## Repository Structure

```
intelligent-portfolio/
├── config/
│   ├── mindset.md          # User's investment thesis and current worldview. Editable anytime.
│   └── plans.md            # Active trade intentions, freeform prose. If non-empty → Opus routing.
├── data/
│   └── portfolio.csv       # Drop latest Fidelity export here. Auto-detected on each run.
├── src/
│   ├── orchestrator.py     # Entry point. Reads schedule type, coordinates full pipeline.
│   ├── parser.py           # Fidelity CSV ingestion → clean internal portfolio state dict
│   ├── feeds.py            # News fetching via Claude web_search tool + yfinance for price context
│   ├── synthesis.py        # Claude API calls. Handles model routing, prompt construction, response parsing.
│   ├── delivery.py         # Email via SMTP (configurable). Renders HTML brief.
│   ├── change_detector.py  # Haiku-based gate: compares new feeds against last_brief.json
│   └── web/
│       └── app.py          # Flask app. Serves latest brief + history. Local network only.
├── state/
│   └── last_brief.json     # Serialized summary of last full synthesis. Used for change detection.
├── briefs/
│   └── YYYY-MM-DD-HH.json  # Persisted brief history (JSON). Web UI reads these.
├── .env                    # ANTHROPIC_API_KEY, SMTP credentials, EMAIL_TO. Never commit.
├── requirements.txt
├── systemd/
│   ├── intelligent-portfolio-scheduler.service
│   └── intelligent-portfolio-web.service
└── README.md
```

---

## Phase 1 — Foundation

### 1.1 Project bootstrap

```bash
mkdir -p intelligent-portfolio/{config,data,src/web,state,briefs,systemd}
cd intelligent-portfolio
python -m venv venv
```

`requirements.txt`:
```
anthropic>=0.25.0
flask>=3.0.0
yfinance>=0.2.40
python-dotenv>=1.0.0
schedule>=1.2.0
requests>=2.31.0
jinja2>=3.1.0
```

`.env` — see Prerequisites section for the full template with correct SendGrid values. Never commit this file.

### 1.2 `src/parser.py` — Fidelity CSV ingestion

Parse the Fidelity CSV format as exported (see sample structure below). The file has a boilerplate footer starting with `"The data and information..."` — strip everything from that line onward before parsing.

Expected CSV columns (from actual Fidelity export):
```
Account Number, Account Name, Sleeve Name, Symbol, Description,
Quantity, Last Price, Last Price Change, Current Value,
Today's Gain/Loss Dollar, Today's Gain/Loss Percent,
Total Gain/Loss Dollar, Total Gain/Loss Percent,
Percent Of Account, Cost Basis Total, Average Cost Basis, Type
```

The parser must:
- Skip rows where Symbol is `FCASH` — treat that row's `Current Value` as `cash_balance`
- Skip rows where Symbol is `Pending activity` — treat as `pending_cash` (negative = outgoing)
- For each real position, extract: `symbol`, `description`, `quantity` (float), `current_value` (float), `cost_basis_total` (float), `avg_cost_basis` (float), `total_gain_loss_dollar` (float), `total_gain_loss_pct` (float)
- Strip `$`, `+`, `%`, commas from all numeric fields before casting
- Return a dict:

```python
{
    "as_of": "Jun-28-2026",          # parsed from footer "Date downloaded" line
    "cash": 59338.08,
    "pending": -2999.72,
    "available_cash": 56338.36,      # cash + pending
    "total_value": 76514.95,
    "positions": [
        {
            "symbol": "NVDA",
            "description": "NVIDIA CORPORATION COM",
            "quantity": 14.327,
            "current_value": 2758.37,
            "cost_basis_total": 2999.93,
            "avg_cost": 209.39,
            "gain_loss_dollar": -241.56,
            "gain_loss_pct": -8.06,
            "theme": None            # to be filled by theme classifier
        },
        ...
    ]
}
```

After parsing, classify each position into a theme using a static map (hardcoded initially):
```python
THEME_MAP = {
    "AAPL": "tech", "AMZN": "tech", "GOOGL": "tech",
    "MSFT": "tech", "NVDA": "tech", "ORCL": "tech", "TSM": "tech",
    # Energy and Defense tickers to be added as user deploys
}
```

Compute allocation state:
```python
{
    "target": {"tech": 0.45, "energy": 0.275, "defense": 0.275},
    "current": {"tech": 0.228, "energy": 0.0, "defense": 0.0, "cash": 0.772},
    "gap": {"tech": +0.222, "energy": -0.275, "defense": -0.275}
    # positive gap = overweight target, negative = underdeployed
}
```

### 1.3 `config/mindset.md` — initial template

Claude Code should create this file with the following initial content, which the user will edit over time:

```markdown
# Investment Mindset

## Time Horizon
Medium-term (1-3 years) with active tactical management within a strategic framework.

## Risk Tolerance
Moderate-aggressive. Willing to hold through volatility if thesis is intact.
Capital preservation matters — this is a 3-year living fund drawdown account.
Do not suggest positions that could impair capital by more than 15% of total account.

## Macro Themes

### Tech (target 45%)
Focus: AI infrastructure, semiconductors, cloud hyperscalers.
Current thesis: AI capex supercycle still early. Semiconductor supply constraints
are easing but demand from datacenter buildout will sustain pricing power.
Watch: NVDA earnings, TSM capacity announcements, MSFT Azure growth rate.

### Energy (target 27.5%)
Entirely undeployed. Looking to enter.
Thesis: [USER TO FILL — e.g. "Geopolitical risk premium in oil, LNG export thesis,
domestic production constraints under current policy..."]

### Defense (target 27.5%)
Entirely undeployed. Looking to enter.
Thesis: [USER TO FILL — e.g. "NATO spending commitments, Ukraine war sustainment,
Indo-Pacific buildup, domestic procurement cycle..."]

## What I want from this system
- Surface macro news that confirms or challenges my thesis before I act on it
- Flag when geopolitical events directly reprice Energy or Defense
- Track known catalysts for held positions (earnings dates, product launches, analyst days)
- When I have no plans, suggest sectors/conditions favorable for deployment
- Be direct. No hedging soup. Tell me what matters and why.

## What I do NOT want
- Noise. If nothing changed, say so after checking.
- Generic market commentary I can get from CNBC.
- Suggestions that ignore my cost basis or tax implications (taxes: TODO).
```

### 1.4 `config/plans.md` — initial template

```markdown
# Active Plans

<!-- 
Write your active trade intentions here in plain prose.
If this file has content, the system routes synthesis to Opus for deeper reasoning.
If empty, Sonnet handles synthesis and generates general deployment recommendations.

Examples:
- "Considering adding to NVDA position if it drops below $185. Current avg cost $209."
- "Want to initiate Energy exposure. Watching XOM and CVX. Prefer XOM for dividend."
- "ORCL is underwater -9.6%. Evaluating whether to average down or cut."
-->
```

---

## Phase 2 — News Fetching and Change Detection

### 2.1 `src/feeds.py` — news ingestion

Use the **Claude API with web_search tool enabled** to fetch and pre-filter news. This avoids paying for a separate news API and leverages Claude's ability to filter for relevance in one pass.

For each run, construct three targeted search calls (one per theme), plus one geopolitical/macro call:

```python
SEARCH_QUERIES = {
    "tech": "AI semiconductor cloud hyperscaler news today NVDA MSFT GOOGL AAPL TSM ORCL AMZN",
    "energy": "oil gas LNG energy geopolitical supply news today",
    "defense": "defense spending NATO Ukraine Indo-Pacific procurement news today",
    "macro": "US Federal Reserve inflation interest rates geopolitical risk market news today"
}
```

Use `claude-haiku-4-5-20251001` for these fetch+filter calls. Each call should instruct the model to:
- Search for the query
- Return only items from the last 24 hours (48 hours for weekend pre-market Monday brief)
- Output structured JSON: list of `{headline, source, summary_1_sentence, relevance_to_investor}`
- Hard cap: 5 items per theme max

Store the raw result as `feeds_raw: dict[theme, list[item]]`.

### 2.2 `src/change_detector.py` — Haiku gate

Load `state/last_brief.json`. Extract the `feeds_snapshot` field (the same structured list from the previous run).

Call Haiku with:
- Previous feeds snapshot
- New feeds raw
- Instruction: "Compare these two news snapshots. Return JSON: `{changed: bool, reason: str}`. Changed means materially new information that would affect investment decisions, not just different wording of the same events."

If `changed == false`:
- Log the skip with timestamp and reason
- Append a `{timestamp, status: "no_change", reason}` entry to the current brief slot
- Do NOT call Sonnet/Opus
- Do NOT send email (unless it's the pre-market brief — pre-market always sends, even if unchanged, with a "no material change since yesterday close" note)

If `changed == true`: proceed to synthesis.

**Cost profile per intraday check when nothing changes:** ~2 Haiku calls (~$0.002 total). Acceptable.

---

## Phase 3 — Synthesis

### 3.1 `src/synthesis.py` — model routing and prompt construction

**Model routing:**
```python
def select_model(plans_md: str) -> str:
    if plans_md.strip() and not plans_md.strip().startswith("<!--"):
        return "claude-opus-4-6"   # has active plans
    return "claude-sonnet-4-6"     # no plans, general synthesis
```

**System prompt construction** (assemble dynamically each run):
```
You are a personal portfolio intelligence analyst for a specific investor.
Your job is to synthesize market news into actionable, direct briefs.

=== INVESTOR MINDSET ===
{mindset.md content}

=== CURRENT PORTFOLIO STATE ===
Date: {as_of}
Total value: ${total_value}
Cash available: ${available_cash}
Pending: ${pending}

Positions:
{for each position: SYMBOL | ${current_value} | avg_cost ${avg_cost} | P/L: {gain_loss_pct}% | theme: {theme}}

Allocation vs target:
{for each theme: theme | current {current_pct}% | target {target_pct}% | gap {gap_pct}%}

=== ACTIVE PLANS ===
{plans.md content or "None. Generate deployment recommendations."}

=== YOUR TASK ===
{task prompt — see below}
```

**Task prompts by run type:**

Pre-market (6:30am):
```
Produce a pre-market brief. Today is {date}. Market opens in ~{N} hours.

For each macro theme (Tech, Energy, Defense), summarize what happened overnight
and how it affects the investor's positions or deployment thesis. Be specific —
reference actual headlines, name the mechanisms (e.g. "TSM ADR up 2% premarket
on TSMC capacity expansion announcement, reinforces AI infrastructure thesis").

Then:
- If active plans exist: evaluate each plan against current news. Is the thesis
  still valid? Any new information that should change timing or target price?
  Use your reasoning capacity fully here.
- If no active plans: given current allocation gaps (Energy -27.5%, Defense -27.5%),
  identify 2-3 specific conditions or tickers worth watching for entry. Be concrete.

End with a one-line "Signal strength" rating per theme: STRONG / NEUTRAL / WEAK,
and a single sentence rationale for each.

Be direct. Max 600 words total. No filler.
```

Intraday (12:00pm / 3:45pm):
```
Intraday update. Market has been open {N} hours.

New developments since last brief: {changed_items_only}

If nothing is materially new, say so in one sentence and stop.
If something changed: explain what, why it matters to this portfolio specifically,
and whether it warrants any action before close.

Max 200 words. Direct.
```

### 3.2 Response parsing

Expect plain prose from the model (not JSON). Store the full response text in the brief object. The web UI and email both render it as formatted HTML.

---

## Phase 4 — Delivery

### 4.1 Brief storage format

`briefs/YYYY-MM-DD-HH.json`:
```json
{
    "id": "2026-06-28-06",
    "run_type": "premarket",
    "timestamp": "2026-06-28T06:30:00-04:00",
    "model_used": "claude-opus-4-6",
    "portfolio_snapshot": { ... },
    "feeds_snapshot": { ... },
    "change_detected": true,
    "synthesis": "full prose response from Claude",
    "skipped": false,
    "skip_reason": null
}
```

Also write `state/last_brief.json` as a symlink or copy of the latest non-skipped brief.

### 4.2 `src/delivery.py` — email

Use Python `smtplib` + `email.mime`. Target Gmail App Password or any SMTP provider.

HTML email template structure:
```
Subject: [Portfolio Intel] Pre-Market Brief — Jun 28, 2026

Header: date, run type, model used, total portfolio value, cash available
─────────────────────────────────────────────────────
{synthesis prose, rendered as HTML paragraphs}
─────────────────────────────────────────────────────
Signal Strength: Tech: STRONG | Energy: NEUTRAL | Defense: WEAK
─────────────────────────────────────────────────────
Positions snapshot table: Symbol | Value | P/L% | Theme
─────────────────────────────────────────────────────
[View full brief on dashboard] → http://server-local-ip:5000
```

Mobile-readable: single column, 600px max-width, system fonts. No JavaScript in email.

### 4.3 `src/web/app.py` — Flask dashboard

Routes:
- `GET /` — latest brief, rendered full HTML
- `GET /briefs` — list of all brief history (date, run type, model, skipped/sent)
- `GET /briefs/<id>` — specific brief
- `GET /portfolio` — current parsed portfolio state (re-parses CSV on load)
- `POST /upload-csv` — accepts multipart CSV upload, writes to `data/portfolio.csv`
- `GET /config` — renders mindset.md and plans.md as editable textareas
- `POST /config` — saves updated mindset.md or plans.md

The dashboard should be clean and readable on mobile (phone). Use minimal CSS — no frameworks needed, just well-structured HTML. The web UI is the "full brief" version; email is the summary push.

Bind to `0.0.0.0:5000`. Local network only — do NOT expose to internet. No auth needed (it's behind your router).

---

## Phase 5 — Scheduling and systemd

### 5.1 `src/orchestrator.py`

Entry point. Accepts a `--run-type` argument: `premarket`, `intraday`, `eod`.

```python
# python orchestrator.py --run-type premarket
```

Full pipeline:
1. Parse `data/portfolio.csv`
2. Load `config/mindset.md` and `config/plans.md`
3. Fetch news via `feeds.py`
4. If run_type != premarket: run change detection gate
5. If skipped: write skip record, exit
6. Select model via routing logic
7. Build system prompt + task prompt
8. Call Claude API via `synthesis.py`
9. Persist brief to `briefs/` and update `state/last_brief.json`
10. Deliver via email and update web UI state

### 5.2 systemd services

`systemd/intelligent-portfolio-web.service`:
```ini
[Unit]
Description=Portfolio Intel Web Dashboard
After=network.target

[Service]
Type=simple
User=YOUR_USER
WorkingDirectory=/path/to/intelligent-portfolio
ExecStart=/path/to/intelligent-portfolio/venv/bin/python src/web/app.py
Restart=always

[Install]
WantedBy=multi-user.target
```

`systemd/intelligent-portfolio-scheduler.service` + `.timer` (use systemd timers, not cron):

Create three timers:
- `intelligent-portfolio-premarket.timer` → triggers at `06:30 America/New_York`
- `intelligent-portfolio-intraday.timer` → triggers at `12:00 America/New_York`
- `intelligent-portfolio-eod.timer` → triggers at `15:45 America/New_York`

Each timer calls the corresponding `--run-type`. Use `OnCalendar` with timezone:
```ini
OnCalendar=Mon-Fri 06:30 America/New_York
```

---

## Phase 6 — Configuration and first run

### 6.1 `.env` setup

Document exactly what keys are needed and where to get them:
- `ANTHROPIC_API_KEY`: console.anthropic.com — runtime API key, separate from Pro Plan subscription
- `SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS`: SendGrid free tier — sendgrid.com, verify a single sender email, generate an API key. SMTP_USER is literally the string `apikey`; SMTP_PASS is the `SG.xxx` API key.
- `EMAIL_TO`: destination address for briefs

### 6.2 First-run checklist

Claude Code should implement a `setup.py` or a `--setup` flag on orchestrator that:
1. Verifies `.env` exists and all keys are present
2. Verifies `data/portfolio.csv` exists (exits with helpful message if not)
3. Verifies `config/mindset.md` has been edited (checks for `[USER TO FILL]` strings)
4. Does a dry-run synthesis with `--dry-run` flag (calls API, prints to stdout, does not email)

### 6.3 README.md

Write a concise README covering:
- Prerequisites (Python 3.11+, systemd, SMTP access)
- Setup steps (clone, venv, .env, drop CSV, edit mindset.md)
- How to update portfolio (drop new Fidelity CSV → system picks it up next run)
- How to update mindset/plans (edit files directly or use web UI at :5000/config)
- systemd service installation commands
- Cost estimate: ~$2-8/month depending on Opus usage frequency

---

## Implementation Order for Claude Code

Execute phases in order. Do not skip ahead.

1. **Phase 1 first**: Get the file structure, parser, and config templates right. The parser is the foundation — if it's wrong, everything downstream is wrong. Test it against the actual CSV at `data/portfolio.csv`.

2. **Phase 2**: Feeds and change detection. Test the change detector in isolation with mock data before wiring it to live API calls.

3. **Phase 3**: Synthesis module. Test prompt construction output (print to stdout) before making live API calls. Verify model routing logic with unit tests.

4. **Phase 4**: Delivery. Test email with `--dry-run` mode that prints HTML to stdout instead of sending. Test Flask app independently.

5. **Phase 5**: Scheduling last. Only set up systemd after the pipeline runs clean end-to-end manually.

6. **Phase 6**: Setup tooling and README after everything works.

---

## Known TODOs (do not implement yet, but note in code with TODO comments)

- **Tax lot awareness**: Cost basis per lot, short-term vs long-term gain classification, wash sale detection. The CSV already has `Cost Basis Total` but not per-lot breakdown. Will need manual input or a supplemental file.
- **Position sizing suggestions**: When recommending entry, suggest lot size based on available cash and target allocation math.
- **Watchlist**: Tickers not yet held but being monitored. Add to config as `watchlist.md`.
- **Alert thresholds**: Notify immediately (outside scheduled runs) if a held position moves >X% intraday. Requires a lightweight polling loop or yfinance streaming.
- **S&P Global MCP integration**: User has S&P Global MCP connected — could be used for deeper fundamental data on positions. Explore as a feeds.py enhancement.

---

## Notes on code style

- Python 3.11+. Type hints throughout.
- No ORM, no database — flat files are intentional. The state is simple enough.
- All monetary values stored as `float`. No `Decimal` unless tax lot precision becomes a requirement.
- Logging via Python `logging` module to `logs/intelligent-portfolio.log`. Rotate daily.
- Fail loudly on missing config. No silent fallbacks that produce wrong briefs.
- Every Claude API call should have a timeout and retry (max 3 attempts, exponential backoff).
