"""Count forward passes that reach a team-mate, to see whether passing appears.

Nothing is paid for them (docs/design.md): this only shows, next to the
scoring rate, how the bot gets the ball up the pitch.
"""

from __future__ import annotations

from sensi_player.game.match_view import MatchView
from sensi_player.game.state import Point

FORWARD = 40.0  # pitch units up the pitch, an eighth of a half; shorter is a touch
AT_FEET = 15.0  # pitch units; further from the ball he has let it go


class PassCounter:
    """Make a new one per episode and show it every view in turn."""

    def __init__(self) -> None:
        self.forward = 0
        self._man: int | None = None  # ours who touched the ball last
        self._from: Point | None = None  # where the ball last was at his feet

    def see(self, view: MatchView) -> None:
        man = view.our_last_toucher
        if not view.in_play or man is None:
            self._man, self._from = None, None  # theirs, or a restart: no pass of ours
            return
        if man != self._man:
            if self._from is not None and view.ball.y - self._from.y >= FORWARD:
                self.forward += 1
            self._man, self._from = man, view.ball
        elif view.us[man].at.distance(view.ball) <= AT_FEET:
            self._from = view.ball
