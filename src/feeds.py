"""News fetching via Claude API with web_search tool."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

import anthropic

logger = logging.getLogger(__name__)

HAIKU_MODEL = "claude-haiku-4-5-20251001"

SEARCH_QUERIES: dict[str, str] = {
    "tech": "AI semiconductor cloud hyperscaler news today NVDA MSFT GOOGL AAPL TSM ORCL AMZN",
    "energy": "oil gas LNG energy geopolitical supply news today",
    "defense": "defense spending NATO Ukraine Indo-Pacific procurement news today",
    "macro": "US Federal Reserve inflation interest rates geopolitical risk market news today",
}

FETCH_SYSTEM_PROMPT = """You are a financial news filter. Search the web for recent news matching the query.
Return ONLY a JSON array (no markdown, no explanation) of up to 5 items from the LAST 24 HOURS (48 hours if today is Monday).
Each item must have exactly these fields:
{
  "headline": "exact or paraphrased headline",
  "source": "publication name",
  "summary": "one sentence explaining what happened",
  "relevance": "one sentence on why this matters to a tech/energy/defense equity investor"
}
If fewer than 5 relevant items exist, return what you find. If nothing relevant from last 24h, return [].
Return ONLY the JSON array."""


def _call_with_retry(client: anthropic.Anthropic, **kwargs) -> Any:
    """Call Claude API with exponential backoff retry (max 3 attempts)."""
    for attempt in range(3):
        try:
            return client.messages.create(**kwargs)
        except (anthropic.RateLimitError, anthropic.APIConnectionError) as e:
            if attempt == 2:
                raise
            wait = 2 ** attempt
            logger.warning("API call failed (attempt %d/3): %s. Retrying in %ds.", attempt + 1, e, wait)
            time.sleep(wait)
        except anthropic.APIStatusError as e:
            if e.status_code >= 500 and attempt < 2:
                wait = 2 ** attempt
                logger.warning("Server error %d (attempt %d/3). Retrying in %ds.", e.status_code, attempt + 1, wait)
                time.sleep(wait)
            else:
                raise


def fetch_news(client: anthropic.Anthropic, is_monday: bool = False) -> dict[str, list[dict]]:
    """
    Fetch and filter news for each theme using Claude with web_search.

    Args:
        client: Anthropic client instance.
        is_monday: If True, extend lookback to 48h for weekend coverage.

    Returns:
        Dict mapping theme name to list of news items.
    """
    results: dict[str, list[dict]] = {}

    for theme, query in SEARCH_QUERIES.items():
        logger.info("Fetching news for theme: %s", theme)
        try:
            response = _call_with_retry(
                client,
                model=HAIKU_MODEL,
                max_tokens=1024,
                system=FETCH_SYSTEM_PROMPT,
                tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}],
                messages=[{"role": "user", "content": f"Search for: {query}"}],
                timeout=60,
            )

            # Extract text from response
            text_content = ""
            for block in response.content:
                if hasattr(block, "text"):
                    text_content += block.text

            # Parse JSON from response
            # Find JSON array in response (model might add surrounding text)
            json_match = None
            text_stripped = text_content.strip()
            if text_stripped.startswith("["):
                json_match = text_stripped
            else:
                import re
                m = re.search(r"\[.*\]", text_stripped, re.DOTALL)
                if m:
                    json_match = m.group(0)

            if json_match:
                items = json.loads(json_match)
                results[theme] = items[:5]  # hard cap
            else:
                logger.warning("No JSON array found in feeds response for theme %s", theme)
                results[theme] = []

        except json.JSONDecodeError as e:
            logger.error("Failed to parse feeds JSON for theme %s: %s", theme, e)
            results[theme] = []
        except Exception as e:
            logger.error("Failed to fetch news for theme %s: %s", theme, e)
            results[theme] = []

    return results
