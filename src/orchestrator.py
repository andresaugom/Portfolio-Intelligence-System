"""Portfolio Intelligence System orchestrator."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

# Allow running from src/ or project root
BASE_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))

import anthropic

from parser import parse_portfolio
from feeds import fetch_news
from change_detector import detect_change
from synthesis import select_model, build_system_prompt, build_premarket_prompt, build_intraday_prompt, synthesize
from delivery import send_brief

# Logging setup
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.handlers.TimedRotatingFileHandler(
            LOG_DIR / "portfolio-intel.log",
            when="midnight",
            backupCount=7,
        ),
    ],
)
logger = logging.getLogger(__name__)

DATA_DIR = BASE_DIR / "data"
CONFIG_DIR = BASE_DIR / "config"
STATE_DIR = BASE_DIR / "state"
BRIEFS_DIR = BASE_DIR / "briefs"


def load_config() -> tuple[str, str]:
    """Load mindset.md and plans.md."""
    mindset_path = CONFIG_DIR / "mindset.md"
    plans_path = CONFIG_DIR / "plans.md"

    if not mindset_path.exists():
        raise FileNotFoundError(f"mindset.md not found at {mindset_path}")
    if not plans_path.exists():
        raise FileNotFoundError(f"plans.md not found at {plans_path}")

    return mindset_path.read_text(), plans_path.read_text()


def load_last_brief() -> dict | None:
    last_path = STATE_DIR / "last_brief.json"
    if last_path.exists():
        try:
            return json.loads(last_path.read_text())
        except Exception as e:
            logger.warning("Could not load last_brief.json: %s", e)
    return None


def save_brief(brief: dict) -> None:
    BRIEFS_DIR.mkdir(exist_ok=True)
    STATE_DIR.mkdir(exist_ok=True)
    brief_path = BRIEFS_DIR / f"{brief['id']}.json"
    brief_path.write_text(json.dumps(brief, indent=2, default=str))
    (STATE_DIR / "last_brief.json").write_text(json.dumps(brief, indent=2, default=str))
    logger.info("Brief saved: %s", brief_path)


def run_setup_check() -> bool:
    """Validate environment before running. Returns True if OK."""
    ok = True
    for key in ["ANTHROPIC_API_KEY", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"]:
        if not os.environ.get(key):
            print(f"MISSING: {key} not set in .env")
            ok = False

    csv_path = DATA_DIR / "portfolio.csv"
    if not csv_path.exists():
        print(f"MISSING: {csv_path} — drop your Fidelity CSV export there")
        ok = False

    mindset = (CONFIG_DIR / "mindset.md").read_text() if (CONFIG_DIR / "mindset.md").exists() else ""
    if "[USER TO FILL]" in mindset:
        print("WARNING: mindset.md still has [USER TO FILL] placeholders — edit it before running")

    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Portfolio Intelligence System")
    parser.add_argument(
        "--run-type",
        choices=["premarket", "intraday", "eod"],
        default="premarket",
        help="Type of run to execute",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print output instead of sending email")
    parser.add_argument("--setup", action="store_true", help="Run setup validation and exit")
    args = parser.parse_args()

    load_dotenv(BASE_DIR / ".env")

    if args.setup:
        ok = run_setup_check()
        sys.exit(0 if ok else 1)

    if not run_setup_check() and not args.dry_run:
        logger.error("Setup check failed. Run with --setup for details.")
        sys.exit(1)

    now = datetime.now(timezone.utc)
    # Use ET offset: UTC-4 (EDT) or UTC-5 (EST). Approximate with US/Eastern via dateutil if available.
    try:
        from zoneinfo import ZoneInfo
        now_et = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        now_et = now

    brief_id = now_et.strftime("%Y-%m-%d-%H")

    # Check if it's Monday (for extended news lookback)
    is_monday = now_et.weekday() == 0

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    # Step 1: Parse portfolio
    csv_path = DATA_DIR / "portfolio.csv"
    logger.info("Parsing portfolio from %s", csv_path)
    portfolio = parse_portfolio(csv_path)
    logger.info("Portfolio: %d positions, total $%.2f", len(portfolio["positions"]), portfolio["total_value"])

    # Step 2: Load config
    mindset_md, plans_md = load_config()

    # Step 3: Fetch news
    logger.info("Fetching news feeds...")
    feeds = fetch_news(client, is_monday=is_monday)

    # Step 4: Change detection (skip for premarket — always runs)
    change_result = {"changed": True, "reason": "Pre-market always runs"}
    if args.run_type != "premarket":
        last_brief = load_last_brief()
        if last_brief and "feeds_snapshot" in last_brief:
            logger.info("Running change detection...")
            change_result = detect_change(client, last_brief["feeds_snapshot"], feeds)
            logger.info("Change detected: %s — %s", change_result["changed"], change_result["reason"])
        else:
            logger.info("No previous brief found; skipping change detection.")

    # Step 5: Check if we should skip
    if not change_result["changed"]:
        skip_brief = {
            "id": brief_id,
            "run_type": args.run_type,
            "timestamp": now.isoformat(),
            "model_used": None,
            "portfolio_snapshot": portfolio,
            "feeds_snapshot": feeds,
            "change_detected": False,
            "synthesis": None,
            "skipped": True,
            "skip_reason": change_result["reason"],
        }
        save_brief(skip_brief)
        logger.info("Skipped: %s", change_result["reason"])
        return

    # Step 6: Model routing
    model = select_model(plans_md)
    logger.info("Selected model: %s", model)

    # Step 7: Build prompts
    system_prompt = build_system_prompt(mindset_md, plans_md, portfolio)

    if args.run_type == "premarket":
        task_prompt = build_premarket_prompt(portfolio, feeds, now_et)
    else:
        # Intraday / EOD
        market_open_et = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
        hours_open = max(0.0, (now_et - market_open_et).total_seconds() / 3600)
        changed_reason = change_result.get("reason", "")
        task_prompt = build_intraday_prompt(feeds, changed_reason, hours_open, now_et)

    # Step 8: Synthesize
    synthesis_text = synthesize(client, model, system_prompt, task_prompt)
    logger.info("Synthesis complete (%d chars)", len(synthesis_text))

    # Step 9: Build and save brief
    brief = {
        "id": brief_id,
        "run_type": args.run_type,
        "timestamp": now.isoformat(),
        "model_used": model,
        "portfolio_snapshot": portfolio,
        "feeds_snapshot": feeds,
        "change_detected": change_result["changed"],
        "synthesis": synthesis_text,
        "skipped": False,
        "skip_reason": None,
    }
    save_brief(brief)

    # Step 10: Deliver
    smtp_host = os.environ.get("SMTP_HOST", "smtp.sendgrid.net")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER", "apikey")
    smtp_pass = os.environ.get("SMTP_PASS", "")
    email_to = os.environ.get("EMAIL_TO", "")

    send_brief(
        brief,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_pass=smtp_pass,
        email_to=email_to,
        dry_run=args.dry_run,
    )

    logger.info("Run complete: %s / %s", args.run_type, brief_id)


if __name__ == "__main__":
    main()
