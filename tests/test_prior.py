"""The 90-day prior: this repo's own history first, Yahoo's column only as a fallback.

Yahoo's 90daysAgo column froze for 544 of 1,208 names across 23/11, 30/11 and
07/12/2026 (NVDA 12.9992 all three weeks, +27.7% against a true +7.0%).
"""
import json
import os
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fetch import PRICE_DAYS, BASE_TOLERANCE_DAYS, history_prior, load_history   # noqa: E402


def _runs(*rows):
    return [{"asof": d, "eps_now": str(e), "revision_pct": str(r)} for d, e, r in rows]


# NVDA as recorded, 30/08 - 07/12/2026
NVDA = _runs(("2026-08-23", 13.0273, 3.52), ("2026-08-30", 15.306, 21.47),
             ("2026-09-06", 15.4581, 22.42), ("2026-09-13", 15.5675, 22.85),
             ("2026-10-12", 15.9146, 25.21), ("2026-11-23", 16.6053, 27.74),
             ("2026-12-07", 16.6053, 27.74))

# TNE.AX rolled a fiscal year on 23/11: eps_now +20% on a -0.33% revision
TNE = _runs(("2026-09-06", 0.6064, -0.5), ("2026-09-13", 0.6064, -0.5),
            ("2026-10-12", 0.6022, -0.68), ("2026-11-16", 0.6014, -0.82),
            ("2026-11-23", 0.7213, -0.33), ("2026-11-30", 0.7226, -0.15),
            ("2026-12-07", 0.7226, -0.15))


def test_nvda_prior_comes_from_history_not_the_frozen_column():
    prior, src = history_prior(NVDA, date(2026, 12, 13), 12.9992)
    assert (prior, src) == (15.5675, "history 2026-09-13")
    assert round((16.6517 / prior - 1) * 100, 1) == 7.0


def test_no_history_falls_back_to_yahoo():
    assert history_prior([], date(2026, 12, 13), 12.9992)[0] is None
    far = _runs(("2026-11-30", 16.6, 1.0))
    assert history_prior(far, date(2026, 12, 13), 12.9992) == (
        None, "yahoo: no run near 90 days back")


def test_tne_roll_falls_back_on_yahoos_rebased_prior():
    # Yahoo re-bases its own 90daysAgo at the roll: 0.7237 sits outside every
    # eps_now recorded around the base date
    assert history_prior(TNE, date(2026, 12, 13), 0.7237) == (
        None, "yahoo: fiscal-year roll in window")


def test_tne_roll_falls_back_on_the_weekly_step_alone():
    # Yahoo's prior missing: the +20% step on a flat revision still marks the roll
    assert history_prior(TNE, date(2026, 12, 13), None) == (
        None, "yahoo: fiscal-year roll in window")


def test_a_real_revision_is_not_read_as_a_roll():
    # MPC's estimate rose 10%+ in a week on a big revision, which is not a roll
    mpc = _runs(("2026-09-13", 37.0154, 50.24), ("2026-09-20", 43.3949, 78.66),
                ("2026-10-18", 55.9316, 121.3), ("2026-12-07", 57.3574, 69.56))
    assert history_prior(mpc, date(2026, 12, 13), 37.6951)[1] == "history 2026-09-13"


def _last_two_weekly_runs(hist):
    # Runs a day apart (13 and 14/12/2026) share one base 90 days back, so nothing can move
    dates = sorted({r["asof"] for rows in hist.values() for r in rows})
    week_before = (date.fromisoformat(dates[-1]) - timedelta(days=5)).isoformat()
    return max(d for d in dates if d <= week_before), dates[-1]


def test_priors_are_not_frozen_across_consecutive_runs():
    # Where the run 90 days back moved between the two weeks, the prior must move too.
    # 07/12/2026 (Yahoo column): 171 of 523 unchanged. 13/12 (history): 30 of 559.
    hist = load_history(os.path.join(ROOT, "data", "history.csv"))
    d1, d2 = _last_two_weekly_runs(hist)
    moved = frozen = 0
    for rows in hist.values():
        by = {r["asof"]: r for r in rows}
        if d1 not in by or d2 not in by:
            continue
        bases = []
        for d in (d1, d2):
            target = date.fromisoformat(d) - timedelta(days=PRICE_DAYS)
            past = [r for r in rows if r["asof"] < d]
            if not past:
                break
            b = min(past, key=lambda r: abs((date.fromisoformat(r["asof"]) - target).days))
            bases.append(b["eps_now"])
        if len(bases) < 2 or bases[0] == bases[1]:
            continue
        moved += 1
        frozen += by[d1]["eps_prior"] == by[d2]["eps_prior"]
    assert moved, "no names to compare"
    assert frozen <= 0.15 * moved, f"{frozen} of {moved} priors unchanged {d1} -> {d2}"


def test_history_prior_is_used_wherever_history_has_one():
    hist = load_history(os.path.join(ROOT, "data", "history.csv"))
    data = json.load(open(os.path.join(ROOT, "data", "latest.json"), encoding="utf-8"))
    asof = date.fromisoformat(data["generated_utc"][:10])
    target = asof - timedelta(days=PRICE_DAYS)
    used = 0
    for r in data["names"]:
        src = r.get("prior_source")
        assert src, f"{r['ticker']} has no prior_source"
        past = [h for h in hist.get(r["ticker"], []) if h["asof"] < asof.isoformat()]
        near = [h for h in past
                if abs((date.fromisoformat(h["asof"]) - target).days) <= BASE_TOLERANCE_DAYS]
        if src.startswith("history "):
            used += 1
            base = [h for h in past if h["asof"] == src.split()[1]]
            assert base and float(base[0]["eps_now"]) == r["eps_prior"], r["ticker"]
        elif near:
            assert src == "yahoo: fiscal-year roll in window", (r["ticker"], src)
    assert used >= 0.70 * len(data["names"]), f"history prior on {used} of {len(data['names'])}"
