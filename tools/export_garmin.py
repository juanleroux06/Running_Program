"""Read-only Garmin export for fitness analysis.

Writes raw JSON files into an output folder. Never writes to Garmin.
Every call is wrapped so one failing endpoint does not stop the export.

Usage: python tools/export_garmin.py OUT_DIR START END   (dates YYYY-MM-DD)
Tokens come from the GARMIN_TOKENS environment variable (path or token JSON).
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from datetime import date, timedelta

from garminconnect import Garmin

PAUSE = 0.35


def chunks(start: date, end: date, days: int):
    s = start
    while s <= end:
        e = min(end, s + timedelta(days=days - 1))
        yield s, e
        s = e + timedelta(days=1)


def main() -> None:
    out, start_s, end_s = sys.argv[1], sys.argv[2], sys.argv[3]
    start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
    os.makedirs(out, exist_ok=True)
    api = Garmin()
    api.login(tokenstore=os.environ["GARMIN_TOKENS"])
    errors: dict[str, str] = {}

    def save(name, data):
        with open(os.path.join(out, name + ".json"), "w") as f:
            json.dump(data, f, default=str)

    def call(name, fn, *args, **kw):
        try:
            r = fn(*args, **kw)
            time.sleep(PAUSE)
            return r
        except Exception as e:  # keep going
            errors[name] = f"{type(e).__name__}: {str(e)[:200]}"
            return None

    def ranged(name, fn, days, **kw):
        res = []
        for s, e in chunks(start, end, days):
            r = call(f"{name}:{s}", fn, s.isoformat(), e.isoformat(), **kw)
            if r is not None:
                res.append({"start": s.isoformat(), "end": e.isoformat(), "data": r})
        save(name, res)

    # Activities (all types, to see gym sessions too)
    acts = call("activities", api.get_activities_by_date, start.isoformat(), end.isoformat()) or []
    save("activities", acts)
    runs = [a for a in acts if "run" in ((a.get("activityType") or {}).get("typeKey") or "")]
    splits = {}
    for a in runs[:120]:
        aid = str(a.get("activityId"))
        splits[aid] = {
            "splits": call(f"splits:{aid}", api.get_activity_splits, aid),
            "hr_zones": call(f"hrzones:{aid}", api.get_activity_hr_in_timezones, aid),
        }
    save("run_details", splits)

    ranged("rhr_daily", api.get_rhr_daily, 28)
    ranged("max_metrics", api.get_max_metrics_range, 28)
    ranged("hrv", api.get_hrv_data_range, 28)
    ranged("sleep", api.get_sleep_daily, 28)
    ranged("stress", api.get_daily_stress_stats, 28)
    ranged("daily_hr", api.get_daily_heart_rate_stats, 28)
    ranged("training_readiness", api.get_training_readiness_range, 28)
    ranged("weigh_ins", api.get_weigh_ins, 90)
    ranged("body_composition", api.get_body_composition, 90)
    save("endurance_score", call("endurance", api.get_endurance_score, start.isoformat(), end.isoformat()))
    save("race_predictions", call("race_pred", api.get_race_predictions, start.isoformat(), end.isoformat(), "daily"))
    save("race_predictions_latest", call("race_pred_latest", api.get_race_predictions))
    save("lactate_threshold", call("lt", api.get_lactate_threshold, latest=False,
                                   start_date=start.isoformat(), end_date=end.isoformat()))
    save("hr_zones", call("hr_zones", api.get_heart_rate_zones))
    # Training status sampled weekly
    ts = {}
    d = end
    while d >= start:
        ts[d.isoformat()] = call(f"training_status:{d}", api.get_training_status, d.isoformat())
        d -= timedelta(days=7)
    save("training_status", ts)
    save("user_profile", call("profile", api.get_user_profile))
    save("_errors", errors)
    print(f"Exported {len(acts)} activities ({len(runs)} runs); {len(errors)} call errors")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
