"""Flask web dashboard for Portfolio Intel."""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template_string, request, url_for

# Add parent to path so we can import parser
sys.path.insert(0, str(Path(__file__).parent.parent))
from parser import parse_portfolio

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent.parent.parent
BRIEFS_DIR = BASE_DIR / "briefs"
STATE_DIR = BASE_DIR / "state"
DATA_DIR = BASE_DIR / "data"
CONFIG_DIR = BASE_DIR / "config"

app = Flask(__name__)

INDEX_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Portfolio Intel</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 800px; margin: 0 auto; padding: 16px; color: #1a1a1a; }
  nav a { margin-right: 16px; color: #2563eb; text-decoration: none; }
  nav a:hover { text-decoration: underline; }
  .brief-meta { color: #666; font-size: 13px; }
  .brief-body { font-size: 15px; line-height: 1.6; white-space: pre-wrap; }
  .no-brief { color: #666; }
  .badge { background: #f0f0f0; padding: 2px 6px; border-radius: 4px; font-size: 12px; }
  .badge-skipped { background: #fef9c3; }
  hr { border: none; border-top: 1px solid #ddd; margin: 16px 0; }
</style>
</head>
<body>
<nav>
  <a href="/">Latest Brief</a>
  <a href="/briefs">History</a>
  <a href="/portfolio">Portfolio</a>
  <a href="/config">Config</a>
</nav>
<hr>
{% if brief %}
  <h2>{{ run_type_label }} — {{ date_str }}</h2>
  <div class="brief-meta">
    Model: {{ brief.model_used }} &nbsp;|&nbsp;
    {{ "SKIPPED" if brief.skipped else "SENT" }}
    {% if brief.skipped %} — {{ brief.skip_reason }}{% endif %}
  </div>
  <hr>
  <div class="brief-body">{{ brief.synthesis }}</div>
{% else %}
  <p class="no-brief">No briefs found. Run the orchestrator to generate one.</p>
{% endif %}
</body>
</html>
"""

BRIEFS_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brief History — Portfolio Intel</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 800px; margin: 0 auto; padding: 16px; }
  nav a { margin-right: 16px; color: #2563eb; text-decoration: none; }
  table { width: 100%; border-collapse: collapse; }
  th { background: #f5f5f5; padding: 8px; text-align: left; }
  td { padding: 8px; border-top: 1px solid #eee; }
  a { color: #2563eb; }
  hr { border: none; border-top: 1px solid #ddd; margin: 16px 0; }
</style>
</head>
<body>
<nav>
  <a href="/">Latest Brief</a>
  <a href="/briefs">History</a>
  <a href="/portfolio">Portfolio</a>
  <a href="/config">Config</a>
</nav>
<hr>
<h2>Brief History</h2>
<table>
<tr><th>ID</th><th>Type</th><th>Model</th><th>Status</th></tr>
{% for b in briefs %}
<tr>
  <td><a href="/briefs/{{ b.id }}">{{ b.id }}</a></td>
  <td>{{ b.run_type }}</td>
  <td>{{ b.model_used or "—" }}</td>
  <td>{{ "Skipped" if b.skipped else "Sent" }}</td>
</tr>
{% endfor %}
</table>
</body>
</html>
"""

PORTFOLIO_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Portfolio — Portfolio Intel</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 800px; margin: 0 auto; padding: 16px; }
  nav a { margin-right: 16px; color: #2563eb; text-decoration: none; }
  table { width: 100%; border-collapse: collapse; margin: 16px 0; }
  th { background: #f5f5f5; padding: 8px; text-align: left; }
  td { padding: 8px; border-top: 1px solid #eee; }
  .pos { color: #16a34a; } .neg { color: #dc2626; }
  hr { border: none; border-top: 1px solid #ddd; margin: 16px 0; }
  .upload { margin: 16px 0; }
</style>
</head>
<body>
<nav>
  <a href="/">Latest Brief</a>
  <a href="/briefs">History</a>
  <a href="/portfolio">Portfolio</a>
  <a href="/config">Config</a>
</nav>
<hr>
{% if error %}
  <p style="color:red">{{ error }}</p>
{% elif portfolio %}
  <h2>Portfolio — {{ portfolio.as_of }}</h2>
  <p>Total: ${{ "{:,.2f}".format(portfolio.total_value) }} &nbsp;|&nbsp;
     Cash: ${{ "{:,.2f}".format(portfolio.available_cash) }} &nbsp;|&nbsp;
     Pending: ${{ "{:,.2f}".format(portfolio.pending) }}</p>
  <table>
  <tr><th>Symbol</th><th>Value</th><th>Qty</th><th>Avg Cost</th><th>P/L $</th><th>P/L %</th><th>Theme</th></tr>
  {% for p in portfolio.positions %}
  <tr>
    <td><b>{{ p.symbol }}</b></td>
    <td>${{ "{:,.2f}".format(p.current_value) }}</td>
    <td>{{ "{:.3f}".format(p.quantity) }}</td>
    <td>${{ "{:.2f}".format(p.avg_cost) if p.avg_cost else "—" }}</td>
    <td class="{{ 'pos' if p.gain_loss_dollar and p.gain_loss_dollar >= 0 else 'neg' }}">
      {{ "${:,.2f}".format(p.gain_loss_dollar) if p.gain_loss_dollar is not none else "—" }}</td>
    <td class="{{ 'pos' if p.gain_loss_pct and p.gain_loss_pct >= 0 else 'neg' }}">
      {{ "{:+.1f}%".format(p.gain_loss_pct) if p.gain_loss_pct is not none else "—" }}</td>
    <td>{{ p.theme or "—" }}</td>
  </tr>
  {% endfor %}
  </table>
  <h3>Allocation</h3>
  <table>
  <tr><th>Theme</th><th>Current</th><th>Target</th><th>Gap</th></tr>
  {% for theme in ["tech","energy","defense"] %}
  <tr>
    <td>{{ theme }}</td>
    <td>{{ "{:.1f}%".format(portfolio.allocation.current.get(theme, 0)*100) }}</td>
    <td>{{ "{:.1f}%".format(portfolio.allocation.target.get(theme, 0)*100) }}</td>
    <td class="{{ 'pos' if portfolio.allocation.gap.get(theme, 0) >= 0 else 'neg' }}">
      {{ "{:+.1f}%".format(portfolio.allocation.gap.get(theme, 0)*100) }}</td>
  </tr>
  {% endfor %}
  <tr><td>cash</td><td>{{ "{:.1f}%".format(portfolio.allocation.current.get("cash", 0)*100) }}</td><td>—</td><td>—</td></tr>
  </table>
{% endif %}
<div class="upload">
  <h3>Update Portfolio CSV</h3>
  <form method="post" action="/upload-csv" enctype="multipart/form-data">
    <input type="file" name="csv_file" accept=".csv" required>
    <button type="submit">Upload</button>
  </form>
</div>
</body>
</html>
"""

CONFIG_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Config — Portfolio Intel</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 800px; margin: 0 auto; padding: 16px; }
  nav a { margin-right: 16px; color: #2563eb; text-decoration: none; }
  textarea { width: 100%; font-family: monospace; font-size: 13px; padding: 8px; box-sizing: border-box; }
  button { margin-top: 8px; padding: 8px 16px; background: #2563eb; color: white; border: none;
           border-radius: 4px; cursor: pointer; }
  hr { border: none; border-top: 1px solid #ddd; margin: 16px 0; }
  .saved { color: #16a34a; }
</style>
</head>
<body>
<nav>
  <a href="/">Latest Brief</a>
  <a href="/briefs">History</a>
  <a href="/portfolio">Portfolio</a>
  <a href="/config">Config</a>
</nav>
<hr>
{% if saved %}<p class="saved">Saved.</p>{% endif %}
<h2>mindset.md</h2>
<form method="post" action="/config">
  <input type="hidden" name="file" value="mindset">
  <textarea name="content" rows="24">{{ mindset }}</textarea>
  <button type="submit">Save mindset.md</button>
</form>
<hr>
<h2>plans.md</h2>
<form method="post" action="/config">
  <input type="hidden" name="file" value="plans">
  <textarea name="content" rows="12">{{ plans }}</textarea>
  <button type="submit">Save plans.md</button>
</form>
</body>
</html>
"""

BRIEF_DETAIL_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brief {{ brief_id }} — Portfolio Intel</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 800px; margin: 0 auto; padding: 16px; }
  nav a { margin-right: 16px; color: #2563eb; text-decoration: none; }
  .meta { color: #666; font-size: 13px; }
  .brief-body { white-space: pre-wrap; line-height: 1.6; }
  hr { border: none; border-top: 1px solid #ddd; margin: 16px 0; }
</style>
</head>
<body>
<nav>
  <a href="/">Latest Brief</a>
  <a href="/briefs">History</a>
  <a href="/portfolio">Portfolio</a>
  <a href="/config">Config</a>
</nav>
<hr>
<h2>{{ brief.run_type }} — {{ brief.id }}</h2>
<div class="meta">
  Model: {{ brief.model_used or "—" }} &nbsp;|&nbsp;
  {{ "Skipped: " + brief.skip_reason if brief.skipped else "Sent" }}
</div>
<hr>
<div class="brief-body">{{ brief.synthesis or brief.skip_reason or "(no content)" }}</div>
</body>
</html>
"""


def _load_latest_brief() -> dict | None:
    last = STATE_DIR / "last_brief.json"
    if last.exists():
        try:
            return json.loads(last.read_text())
        except Exception:
            pass
    # Fall back to most recent brief file
    briefs = sorted(BRIEFS_DIR.glob("*.json"), reverse=True)
    if briefs:
        try:
            return json.loads(briefs[0].read_text())
        except Exception:
            pass
    return None


def _load_all_briefs() -> list[dict]:
    briefs = []
    for p in sorted(BRIEFS_DIR.glob("*.json"), reverse=True):
        try:
            b = json.loads(p.read_text())
            briefs.append(b)
        except Exception:
            pass
    return briefs


@app.route("/")
def index():
    brief = _load_latest_brief()
    run_type_label = ""
    date_str = ""
    if brief:
        rt = brief.get("run_type", "brief")
        run_type_label = {"premarket": "Pre-Market Brief", "intraday": "Midday Update", "eod": "EOD Brief"}.get(rt, "Brief")
        ts = brief.get("timestamp", "")
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(ts)
            date_str = dt.strftime("%b %d, %Y %H:%M")
        except Exception:
            date_str = ts[:16] if ts else ""
    return render_template_string(INDEX_TEMPLATE, brief=brief, run_type_label=run_type_label, date_str=date_str)


@app.route("/briefs")
def briefs_list():
    briefs = _load_all_briefs()
    return render_template_string(BRIEFS_TEMPLATE, briefs=briefs)


@app.route("/briefs/<brief_id>")
def brief_detail(brief_id: str):
    path = BRIEFS_DIR / f"{brief_id}.json"
    if not path.exists():
        return "Brief not found", 404
    brief = json.loads(path.read_text())
    return render_template_string(BRIEF_DETAIL_TEMPLATE, brief=brief, brief_id=brief_id)


@app.route("/portfolio")
def portfolio_view():
    csv_path = DATA_DIR / "portfolio.csv"
    portfolio = None
    error = None
    if not csv_path.exists():
        error = "No portfolio.csv found. Drop your Fidelity export into data/ or upload below."
    else:
        try:
            portfolio = parse_portfolio(csv_path)
        except Exception as e:
            error = f"Failed to parse portfolio: {e}"
    return render_template_string(PORTFOLIO_TEMPLATE, portfolio=portfolio, error=error)


@app.route("/upload-csv", methods=["POST"])
def upload_csv():
    f = request.files.get("csv_file")
    if not f or not f.filename:
        return "No file provided", 400
    DATA_DIR.mkdir(exist_ok=True)
    f.save(str(DATA_DIR / "portfolio.csv"))
    return redirect(url_for("portfolio_view"))


@app.route("/config", methods=["GET"])
def config_view():
    mindset = (CONFIG_DIR / "mindset.md").read_text() if (CONFIG_DIR / "mindset.md").exists() else ""
    plans = (CONFIG_DIR / "plans.md").read_text() if (CONFIG_DIR / "plans.md").exists() else ""
    saved = request.args.get("saved") == "1"
    return render_template_string(CONFIG_TEMPLATE, mindset=mindset, plans=plans, saved=saved)


@app.route("/config", methods=["POST"])
def config_save():
    file_key = request.form.get("file")
    content = request.form.get("content", "")
    if file_key == "mindset":
        (CONFIG_DIR / "mindset.md").write_text(content)
    elif file_key == "plans":
        (CONFIG_DIR / "plans.md").write_text(content)
    else:
        return "Unknown file", 400
    return redirect(url_for("config_view") + "?saved=1")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(host="0.0.0.0", port=5000, debug=False)
