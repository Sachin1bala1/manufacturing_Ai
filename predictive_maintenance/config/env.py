"""
Environment configuration for deterministic backend behavior.
"""

import os
from datetime import date


def get_default_date() -> date:
    value = os.getenv("DEFAULT_TIME_ANCHOR_DATE")
    if value:
        return date.fromisoformat(value)
    return date.today()

