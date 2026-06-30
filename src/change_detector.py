"""Haiku-based change detection gate."""
from __future__ import annotations

import json
import logging
import time

import anthropic

from feeds import _call_with_retry

logger = logging.getLogger(__name__)

HAIKU_MODEL = "claude-haiku-4-5-20251001"

CHANGE_DETECT_SYSTEM = """You are a financial news change detector.
Compare two news snapshots and determine if there is materially new information
that would affect investment decisions.

"Material" means: new events, price moves, policy changes, earnings, geopolitical developments.
"Not material" means: different wording of the same events, minor updates, rephrasing.

Return ONLY a JSON object (no markdown):
{"changed": true/false, "reason": "one sentence explanation"}"""


def detect_change(
    client: anthropic.Anthropic,
    previous_feeds: dict[str, list[dict]],
    new_feeds: dict[str, list[dict]],
) -> dict:
    """
    Compare previous and new news feeds using Haiku.

    Args:
        client: Anthropic client.
        previous_feeds: feeds_snapshot from last_brief.json.
        new_feeds: freshly fetched feeds.

    Returns:
        Dict with 'changed' (bool) and 'reason' (str).
    """
    prev_text = json.dumps(previous_feeds, indent=2)
    new_text = json.dumps(new_feeds, indent=2)

    prompt = f"""PREVIOUS FEEDS SNAPSHOT:
{prev_text}

NEW FEEDS:
{new_text}

Compare these. Return JSON: {{"changed": bool, "reason": "str"}}"""

    try:
        response = _call_with_retry(
            client,
            model=HAIKU_MODEL,
            max_tokens=256,
            system=CHANGE_DETECT_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            timeout=30,
        )

        text = ""
        for block in response.content:
            if hasattr(block, "text"):
                text += block.text

        result = json.loads(text.strip())
        return {
            "changed": bool(result.get("changed", True)),
            "reason": result.get("reason", "Unknown"),
        }
    except Exception as e:
        logger.error("Change detection failed: %s. Defaulting to changed=True.", e)
        return {"changed": True, "reason": f"Detection error: {e}"}
