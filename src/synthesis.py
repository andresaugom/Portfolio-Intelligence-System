"""Claude API synthesis: model routing, prompt construction, response parsing."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Optional

import anthropic

from feeds import _call_with_retry

logger = logging.getLogger(__name__)

SONNET_MODEL = "claude-sonnet-4-6"
OPUS_MODEL = "claude-opus-4-6"


def select_model(plans_md: str) -> str:
    """Route to Opus if active plans exist, Sonnet otherwise."""
    stripped = plans_md.strip()
    # plans.md has only HTML comment if empty
    if stripped and not stripped.startswith("<!--"):
        # Check if there's any non-comment content
        import re
        content_without_comments = re.sub(r"<!--.*?-->", "", stripped, flags=re.DOTALL).strip()
        if content_without_comments:
            return OPUS_MODEL
    return SONNET_MODEL


def _format_positions(positions: list[dict]) -> str:
    lines = []
    for p in positions:
        gl = f"{p['gain_loss_pct']:+.1f}%" if p.get("gain_loss_pct") is not None else "N/A"
        theme = p.get("theme") or "unclassified"
        lines.append(
            f"  {p['symbol']:6s} | ${p['current_value']:>10,.2f} | "
            f"avg cost ${p.get('avg_cost') or 0:.2f} | P/L: {gl} | theme: {theme}"
        )
    return "\n".join(lines)


def _format_allocation(allocation: dict) -> str:
    lines = []
    for theme in ["tech", "energy", "defense"]:
        current = allocation["current"].get(theme, 0.0) * 100
        target = allocation["target"].get(theme, 0.0) * 100
        gap = allocation["gap"].get(theme, 0.0) * 100
        gap_str = f"{gap:+.1f}%"
        lines.append(f"  {theme:10s} | current {current:.1f}% | target {target:.1f}% | gap {gap_str}")
    cash_pct = allocation["current"].get("cash", 0.0) * 100
    lines.append(f"  {'cash':10s} | current {cash_pct:.1f}%")
    return "\n".join(lines)


def _format_feeds(feeds: dict[str, list[dict]]) -> str:
    sections = []
    for theme, items in feeds.items():
        if not items:
            sections.append(f"[{theme.upper()}]: No new items.")
            continue
        item_lines = []
        for item in items:
            item_lines.append(
                f"  - {item.get('headline', 'N/A')} ({item.get('source', 'N/A')})\n"
                f"    {item.get('summary', '')}\n"
                f"    Relevance: {item.get('relevance', '')}"
            )
        sections.append(f"[{theme.upper()}]:\n" + "\n".join(item_lines))
    return "\n\n".join(sections)


def build_system_prompt(
    mindset_md: str,
    plans_md: str,
    portfolio: dict,
) -> str:
    positions_text = _format_positions(portfolio["positions"])
    allocation_text = _format_allocation(portfolio["allocation"])
    plans_content = plans_md.strip() if plans_md.strip() else "None. Generate deployment recommendations."

    return f"""You are a personal portfolio intelligence analyst for a specific investor.
Your job is to synthesize market news into actionable, direct briefs.

=== INVESTOR MINDSET ===
{mindset_md}

=== CURRENT PORTFOLIO STATE ===
Date: {portfolio.get('as_of', 'Unknown')}
Total value: ${portfolio['total_value']:,.2f}
Cash available: ${portfolio['available_cash']:,.2f}
Pending: ${portfolio['pending']:,.2f}

Positions:
{positions_text}

Allocation vs target:
{allocation_text}

=== ACTIVE PLANS ===
{plans_content}"""


def build_premarket_prompt(portfolio: dict, feeds: dict, now: datetime) -> str:
    feeds_text = _format_feeds(feeds)
    return f"""Produce a pre-market brief. Today is {now.strftime('%A, %B %d, %Y')}.

=== TODAY'S NEWS ===
{feeds_text}

=== YOUR TASK ===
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

Be direct. Max 600 words total. No filler."""


def build_intraday_prompt(feeds: dict, changed_reason: str, hours_open: float, now: datetime) -> str:
    feeds_text = _format_feeds(feeds)
    return f"""Intraday update. Market has been open {hours_open:.1f} hours.

=== NEW DEVELOPMENTS ===
{feeds_text}

Change detection: {changed_reason}

=== YOUR TASK ===
If nothing is materially new, say so in one sentence and stop.
If something changed: explain what, why it matters to this portfolio specifically,
and whether it warrants any action before close.

Max 200 words. Direct."""


def synthesize(
    client: anthropic.Anthropic,
    model: str,
    system_prompt: str,
    task_prompt: str,
) -> str:
    """
    Call Claude for synthesis. Returns the response text.

    Args:
        client: Anthropic client.
        model: Model ID to use.
        system_prompt: System prompt with investor context.
        task_prompt: Task-specific user prompt.

    Returns:
        Plain prose response from Claude.
    """
    logger.info("Calling %s for synthesis...", model)
    response = _call_with_retry(
        client,
        model=model,
        max_tokens=2048,
        system=system_prompt,
        messages=[{"role": "user", "content": task_prompt}],
        timeout=120,
    )

    text = ""
    for block in response.content:
        if hasattr(block, "text"):
            text += block.text

    return text.strip()
