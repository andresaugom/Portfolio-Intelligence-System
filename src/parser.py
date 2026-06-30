"""Fidelity CSV portfolio parser."""
from __future__ import annotations

import csv
import io
import logging
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

THEME_MAP: dict[str, str] = {
    "AAPL": "tech",
    "AMZN": "tech",
    "GOOGL": "tech",
    "MSFT": "tech",
    "NVDA": "tech",
    "ORCL": "tech",
    "TSM": "tech",
    # Energy and Defense tickers added as user deploys:
    # "XOM": "energy", "CVX": "energy",
    # "LMT": "defense", "RTX": "defense", "NOC": "defense",
    # TODO: expand as user builds positions
}

TARGET_ALLOCATION: dict[str, float] = {
    "tech": 0.45,
    "energy": 0.275,
    "defense": 0.275,
}


def _clean_numeric(value: str) -> Optional[float]:
    """Strip $, +, %, commas and cast to float. Returns None if blank."""
    if not value or value.strip() in ("--", "N/A", ""):
        return None
    cleaned = re.sub(r"[$+%,]", "", value.strip())
    try:
        return float(cleaned)
    except ValueError:
        logger.warning("Could not parse numeric value: %r", value)
        return None


def _parse_date_from_footer(footer_text: str) -> Optional[str]:
    """Extract 'Date downloaded' from Fidelity footer."""
    match = re.search(r"Date downloaded\s+(\d{2}/\d{2}/\d{4})", footer_text)
    if match:
        # Convert MM/DD/YYYY to Mon-DD-YYYY
        from datetime import datetime
        try:
            dt = datetime.strptime(match.group(1), "%m/%d/%Y")
            return dt.strftime("%b-%d-%Y")
        except ValueError:
            return match.group(1)
    return None


def parse_portfolio(csv_path: str | Path) -> dict:
    """
    Parse a Fidelity CSV export and return portfolio state dict.

    Args:
        csv_path: Path to the Fidelity CSV file.

    Returns:
        Portfolio state dict with positions, cash, allocation analysis.

    Raises:
        FileNotFoundError: If csv_path does not exist.
        ValueError: If CSV cannot be parsed as expected Fidelity format.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"Portfolio CSV not found: {path}")

    raw_text = path.read_text(encoding="utf-8-sig")  # Handle BOM

    # Split into data section and footer
    footer_marker = "The data and information"
    if footer_marker in raw_text:
        data_section, footer_section = raw_text.split(footer_marker, 1)
    else:
        data_section = raw_text
        footer_section = ""

    as_of = _parse_date_from_footer(footer_section)

    # Parse CSV rows
    reader = csv.DictReader(io.StringIO(data_section.strip()))

    cash_balance: float = 0.0
    pending_cash: float = 0.0
    positions: list[dict] = []
    total_value: float = 0.0

    for row in reader:
        symbol = (row.get("Symbol") or "").strip()
        if not symbol:
            continue

        current_value = _clean_numeric(row.get("Current Value", "")) or 0.0

        if symbol == "FCASH":
            cash_balance = current_value
            total_value += current_value
            continue

        if symbol.lower().startswith("pending"):
            pending_cash = current_value  # may be negative
            continue

        # Real position
        quantity = _clean_numeric(row.get("Quantity", "")) or 0.0
        cost_basis_total = _clean_numeric(row.get("Cost Basis Total", ""))
        avg_cost = _clean_numeric(row.get("Average Cost Basis", ""))
        gain_loss_dollar = _clean_numeric(row.get("Total Gain/Loss Dollar", ""))
        gain_loss_pct = _clean_numeric(row.get("Total Gain/Loss Percent", ""))

        theme = THEME_MAP.get(symbol)

        positions.append({
            "symbol": symbol,
            "description": (row.get("Description") or "").strip(),
            "quantity": quantity,
            "current_value": current_value,
            "cost_basis_total": cost_basis_total,
            "avg_cost": avg_cost,
            "gain_loss_dollar": gain_loss_dollar,
            "gain_loss_pct": gain_loss_pct,
            "theme": theme,
        })
        total_value += current_value

    available_cash = cash_balance + pending_cash

    # Compute theme allocations
    theme_values: dict[str, float] = {}
    for pos in positions:
        t = pos["theme"] or "other"
        theme_values[t] = theme_values.get(t, 0.0) + pos["current_value"]

    current_alloc: dict[str, float] = {}
    for theme, value in theme_values.items():
        current_alloc[theme] = value / total_value if total_value else 0.0
    current_alloc["cash"] = available_cash / total_value if total_value else 0.0

    gap: dict[str, float] = {}
    for theme, target in TARGET_ALLOCATION.items():
        current = current_alloc.get(theme, 0.0)
        gap[theme] = current - target  # positive = overweight, negative = underdeployed

    allocation = {
        "target": TARGET_ALLOCATION,
        "current": current_alloc,
        "gap": gap,
    }

    return {
        "as_of": as_of,
        "cash": cash_balance,
        "pending": pending_cash,
        "available_cash": available_cash,
        "total_value": total_value,
        "positions": positions,
        "allocation": allocation,
    }
