from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


class EmptyForNow(Exception):
    """Raised by an adapter whose source works but has nothing in the fetch window,
    though it does have something later (a programming gap, not a broken scraper).
    The health check treats it as healthy rather than flagging the theater."""

    def __init__(self, next_start: datetime):
        super().__init__(f"nothing until {next_start:%Y-%m-%d}")
        self.next_start = next_start


@dataclass(frozen=True)
class Event:
    """A single film screening at one theater."""

    title: str
    start: datetime  # timezone-aware, in the theater's local zone
    theater: str
    url: str
    poster: str | None = None
    imdb: str | None = None  # canonical https://www.imdb.com/title/tt…/ when known
    rating: float | None = None  # IMDb average rating, attached at build time

    @property
    def date_key(self) -> str:
        return self.start.strftime("%Y-%m-%d")

    @property
    def time_label(self) -> str:
        # e.g. "7:00pm"; strip a leading zero from the hour
        return self.start.strftime("%I:%M%p").lstrip("0").lower()
