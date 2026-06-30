# Portfolio Intelligence System

Automated pre-market, intraday, and EOD briefs for a focused equity portfolio. Uses Claude (Haiku for news fetching + change detection, Sonnet/Opus for synthesis) and delivers via email with a local Flask dashboard.

## Prerequisites

- Python 3.11+
- systemd (Linux)
- SMTP relay account (SendGrid recommended — free tier is sufficient)
- Anthropic API key

## Quick Setup

```bash
# 1. Clone and enter the project directory
cd intelligent-portfolio

# 2. Create virtual environment and install dependencies
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Configure secrets
cp .env.template .env
# Edit .env — fill in ANTHROPIC_API_KEY, SMTP_*, EMAIL_TO

# 4. Configure your investment mindset and thesis
# Edit config/mindset.md — replace [USER TO FILL] placeholders for Energy and Defense theses

# 5. Drop your Fidelity CSV export
cp ~/Downloads/Portfolio_Positions_*.csv data/portfolio.csv

# 6. Validate setup
python src/orchestrator.py --setup

# 7. Test dry run (no email sent)
python src/orchestrator.py --run-type premarket --dry-run
```

## Updating Your Portfolio CSV

Export from Fidelity: Accounts > Portfolio > Download (CSV). Then either:
- Drop file as `data/portfolio.csv`, or
- Upload via the web dashboard at `http://localhost:5000/portfolio`

The parser handles Fidelity's footer boilerplate, BOM encoding, pending activity rows, and FCASH cash balance rows automatically.

## Updating Mindset and Plans

**Direct edit:**
```bash
# Edit your thesis and investment parameters
nano config/mindset.md

# Add active trade intentions (triggers Opus routing for deeper reasoning)
nano config/plans.md
```

**Via web UI:** Navigate to `http://localhost:5000/config`

When `plans.md` contains non-comment content, the synthesizer routes to Opus for deeper plan evaluation. When empty, Sonnet handles synthesis with general deployment recommendations.

## Web Dashboard

```bash
# Start the dashboard (or install as systemd service — see below)
source venv/bin/activate
python src/web/app.py
```

Open `http://localhost:5000` to view:
- `/` — Latest brief
- `/briefs` — Full brief history
- `/portfolio` — Current positions and allocation vs target
- `/config` — Edit mindset.md and plans.md

## systemd Installation

Edit each service file in `systemd/` to replace `YOUR_USER` and `/path/to/intelligent-portfolio` with your actual username and absolute path.

```bash
# Copy unit files
sudo cp systemd/*.service systemd/*.timer /etc/systemd/system/

# Reload and enable
sudo systemctl daemon-reload

# Web dashboard (persistent)
sudo systemctl enable --now intelligent-portfolio-web.service

# Scheduled brief timers
sudo systemctl enable --now intelligent-portfolio-premarket.timer
sudo systemctl enable --now intelligent-portfolio-intraday.timer
sudo systemctl enable --now intelligent-portfolio-eod.timer

# Check timer schedule
systemctl list-timers intelligent-portfolio-*
```

Briefs run at:
- **06:30 ET Mon-Fri** — Pre-market (always synthesizes)
- **12:00 ET Mon-Fri** — Midday update (skips if no new material news)
- **15:45 ET Mon-Fri** — EOD (skips if no new material news)

## Cost Estimate

Approximate monthly API cost:
- News fetching: 4 themes x 3 runs/day x 22 days = ~264 Haiku calls (~$0.50-1.00)
- Change detection: ~176 Haiku calls (~$0.25-0.50)
- Synthesis: ~22 Sonnet calls + Opus calls when plans active (~$1.50-6.00)

**Total: ~$2-8/month**, varying with Opus usage frequency (active plans = Opus = higher cost).

## Directory Layout

```
intelligent-portfolio/
├── config/          # mindset.md + plans.md (edit these)
├── data/            # portfolio.csv goes here (gitignored)
├── src/             # Python source
│   ├── orchestrator.py   # Pipeline entry point
│   ├── parser.py         # Fidelity CSV parser
│   ├── feeds.py          # News fetching via Claude web_search
│   ├── change_detector.py # Haiku-based change gate
│   ├── synthesis.py      # Prompt construction + Claude synthesis
│   ├── delivery.py       # SMTP email delivery
│   └── web/app.py        # Flask dashboard
├── state/           # last_brief.json (gitignored)
├── briefs/          # Historical brief JSONs (gitignored)
├── logs/            # Rotating log files (gitignored)
└── systemd/         # systemd unit files
```
