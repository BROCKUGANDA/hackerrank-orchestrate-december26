"""Projection helpers for signed-block and reservation templates.

Both templates define projection explicitly in the request text: scale the
historical outcomes-per-dollar of the same delivery to the quoted/reservation
amount and round down to whole outcomes. No saturation curve is invented.
"""
from __future__ import annotations

import math


def project_outcomes(amount_usd: float, hist_spend_usd: float, hist_outcomes: int | None) -> int | None:
    if hist_outcomes is None or 0 >= hist_spend_usd:
        return None
    return math.floor(amount_usd * hist_outcomes / hist_spend_usd)


def reservation_net(projected_outcomes: int, unit_contribution: float,
                    incentive_usd: float, reservation_price: float) -> float:
    return projected_outcomes * (unit_contribution - incentive_usd) - reservation_price
