"""TMDB release footprint -> an early wide-release signal.

Indie theaters sometimes list a wide release before Cinemark's coming-soon page
has it, so multiplex-subtract can't see it yet. TMDB carries studio release
schedules well ahead, per country. Its release *type* doesn't separate wide from
limited (arthouse first-runs are tagged "Theatrical" too), but the *footprint*
does: a studio wide release opens in dozens of countries within weeks of its US
date, while indie first-runs open in a handful.

Per film we record an anchor (the original US theatrical date, so a revival of an
old blockbuster anchors decades back) and how many countries have a theatrical
release within ±30 days of it. `filter.py` turns that into a decision.

Auth from the environment: TMDB_ACCESS_TOKEN (v4 bearer) or TMDB_API_KEY (v3).
Without either, the last cached footprints are used as-is.
"""

from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import requests

from . import filter as filters
from .models import Event
from .titles import normalize

CACHE = Path(__file__).parent.parent / "tmdb.json"
API = "https://api.themoviedb.org/3"
REFRESH_DAYS = 3  # schedules fill in as release nears; re-check recent films this often
SETTLED_DAYS = 365  # a film anchored longer ago than this never changes footprint
WINDOW_DAYS = 30  # "opened at about the same time" (day-and-date) tolerance
_TT = re.compile(r"(tt\d+)")


def footprints(events: list[Event], network: bool = True) -> dict[str, dict]:
    """filter key -> {"anchor": "YYYY-MM-DD", "countries": n} for films TMDB matched."""
    cache = _load()
    auth = _auth() if network else None
    if network and not auth:
        print("tmdb: no TMDB_ACCESS_TOKEN/TMDB_API_KEY; using cached footprints")

    if auth:
        films: dict[str, tuple[str, str | None]] = {}
        for e in events:
            k = filters.key(e.title)
            m = _TT.search(e.imdb or "")
            if k not in films or (m and not films[k][1]):
                films[k] = (e.title, m.group(1) if m else None)
        todo = [(k, *v) for k, v in films.items() if _stale(cache.get(k))]
        if todo:
            with ThreadPoolExecutor(max_workers=8) as pool:
                for (k, _, _), entry in zip(todo, pool.map(lambda t: _lookup(auth, *t), todo)):
                    if entry is not None:  # None == request failed: keep the old entry
                        cache[k] = entry
            CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")

    return {k: v for k, v in cache.items() if v.get("anchor")}


def _stale(entry: dict | None) -> bool:
    if not entry:
        return True
    today = date.today()
    anchor = entry.get("anchor")
    if anchor and date.fromisoformat(anchor) < today - timedelta(days=SETTLED_DAYS):
        return False
    return date.fromisoformat(entry["fetched"]) < today - timedelta(days=REFRESH_DAYS)


def _lookup(auth: dict, k: str, title: str, tt: str | None) -> dict | None:
    fetched = {"fetched": date.today().isoformat()}
    try:
        tmdb_id = _by_imdb(auth, tt) if tt else _by_title(auth, k, title)
        if not tmdb_id:
            return fetched
        movie = _get(auth, f"/movie/{tmdb_id}", append_to_response="release_dates")
    except (requests.RequestException, ValueError):
        return None
    return {**fetched, **_footprint(movie)}


def _by_imdb(auth: dict, tt: str) -> int | None:
    res = _get(auth, f"/find/{tt}", external_source="imdb_id").get("movie_results") or []
    return res[0]["id"] if res else None


def _by_title(auth: dict, k: str, title: str) -> int | None:
    """Conservative: only when exactly one result's title matches our loose key,
    so an ambiguous title (a remake sharing a revival's name) decides nothing."""
    loose = lambda s: filters.key(s.replace("&", " and "))
    target = loose(title)
    res = _get(auth, "/search/movie", query=normalize(title)).get("results") or []
    hits = [r["id"] for r in res if target in (loose(r.get("title", "")), loose(r.get("original_title", "")))]
    return hits[0] if len(hits) == 1 else None


def _footprint(movie: dict) -> dict:
    by_country = {
        c["iso_3166_1"]: [(date.fromisoformat(d["release_date"][:10]), d["type"]) for d in c["release_dates"]]
        for c in (movie.get("release_dates") or {}).get("results", [])
    }
    us = by_country.get("US", [])
    # Original US theatrical (type 3), else limited (2), else TMDB's primary date.
    anchor = (
        min((d for d, t in us if t == 3), default=None)
        or min((d for d, t in us if t == 2), default=None)
        or (date.fromisoformat(movie["release_date"]) if movie.get("release_date") else None)
    )
    if not anchor:
        return {}
    window = timedelta(days=WINDOW_DAYS)
    countries = sum(
        any(t in (2, 3) and abs(d - anchor) <= window for d, t in dates) for dates in by_country.values()
    )
    return {"anchor": anchor.isoformat(), "countries": countries, "tmdb": movie.get("id")}


def _get(auth: dict, path: str, **params) -> dict:
    resp = requests.get(API + path, params={**params, **auth.get("params", {})},
                        headers=auth.get("headers", {}), timeout=20)
    resp.raise_for_status()
    return resp.json()


def _auth() -> dict | None:
    if token := os.environ.get("TMDB_ACCESS_TOKEN"):
        return {"headers": {"Authorization": f"Bearer {token}"}}
    if key := os.environ.get("TMDB_API_KEY"):
        return {"params": {"api_key": key}}
    return None


def _load() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
