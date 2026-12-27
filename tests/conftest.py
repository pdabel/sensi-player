"""Match rows read from real RAM dumps, and a way to change them."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

Rows = Callable[..., dict[str, int]]
DATA = Path(__file__).parent / "data" / "match_rows.json"


@pytest.fixture
def match_row() -> Rows:
    """``match_row(name, **{"ball.x": 300})``: one sampled row, with changes.

    Rows from Paul's matches: kickoff (we are block A, first half),
    open_play_second_half (we are block A), two_sent_off (our #3 and #11 are
    off) and their_free_kick (we are block B).
    """
    rows = json.loads(DATA.read_text())

    def row(name: str = "kickoff", **changes: int) -> dict[str, int]:
        return {**rows[name], **changes}

    return row
