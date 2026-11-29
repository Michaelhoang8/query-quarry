"""Explicit local evidence-runner limits; browser experiments retain the default."""

import math

DEFAULT_QUERY_SECONDS = 2.0


def query_budget(value):
    if isinstance(value, bool):
        raise ValueError("Query budget must be between 2 and 10 seconds")
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Query budget must be between 2 and 10 seconds") from error
    if not math.isfinite(seconds) or not 2 <= seconds <= 10:
        raise ValueError("Query budget must be between 2 and 10 seconds")
    return seconds
