"""Adapter for OMSI's Empirical Theater — WordPress + Ticketure custom API.

The /ticketure-events route returns templates (films) and sessions (showtimes)
as separate lists joined on event_template_id. category=Theater does NOT scope
to one venue, so we filter on venue_short ourselves.

The Empirical programs in runs with gaps between them; when the window is empty
we look further ahead and raise EmptyForNow if a later run is scheduled.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta

import requests

from ..models import EmptyForNow, Event

ENDPOINT = "https://omsi.edu/wp-json/omsi/v1/ticketure-events"
THEATER = "OMSI Empirical Theater"
VENUE = "Empirical Theater"
USER_AGENT = "flicks/0.1 (local indie-cinema calendar)"
LOOKAHEAD_DAYS = 120  # how far to look for a next run when the window is empty


def fetch(*, days: int = 35) -> list[Event]:
    today = datetime.now().date()
    sessions = _sessions(today, today + timedelta(days=days))
    if not sessions:
        try:  # best-effort: the API is erratically slow on some ranges
            later = _sessions(today, today + timedelta(days=LOOKAHEAD_DAYS))
        except requests.RequestException:
            later = []  # can't tell a gap from breakage: report empty (gets flagged)
        if later:
            raise EmptyForNow(min(start for _, start in later))
    return [
        Event(
            title=html.unescape(tmpl.get("title") or "").strip(),
            start=start,
            theater=THEATER,
            url=tmpl.get("wp_post_url") or tmpl.get("external_url") or "",
            poster=tmpl.get("image_url") or tmpl.get("wp_featured_image"),
        )
        for tmpl, start in sessions
    ]


def _sessions(start, end) -> list[tuple[dict, datetime]]:
    """(template, start) for each Empirical Theater session in [start, end]."""
    params = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "include_wp_events": 1,
        "category": "Theater",
    }
    resp = requests.get(
        ENDPOINT, params=params, headers={"User-Agent": USER_AGENT}, timeout=30
    )
    resp.raise_for_status()
    data = resp.json()["data"]

    templates = {
        t["id"]: t
        for t in data["event_template"]["_data"]
        if t.get("venue_short") == VENUE
    }
    return [
        (templates[s["event_template_id"]], datetime.fromisoformat(s["start_datetime"]))
        for s in data["event_session"]["_data"]
        if s.get("event_template_id") in templates
    ]
