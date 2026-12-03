"""Build data/almaty.json for the Pollu-Map page.

Reads hourly PM2.5 for Almaty from the AirData.kz open dataset
(https://github.com/qazybekb/AirDatakz-OpenData, CC BY-NC 4.0) and produces:
  * the latest reading from each AirGradient sensor
  * a leave-one-out test of how well sensors can be estimated from their neighbours
  * a 24-hour forecast for every sensor, plus a test against "same as now"

Usage:  python scripts/build_data.py path/to/pm25.csv.gz data/almaty.json
Needs only pandas and numpy.
"""
import json
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

SOURCE = "airgradient"      # one sensor type, so readings are comparable
HISTORY_DAYS = 120          # history used to train the forecast
EVAL_DAYS = 30              # window for the estimate test
FORECAST_TEST_DAYS = 14     # last days held out to test the forecast
HORIZON = 24                # hours ahead
K_NEAREST = 5               # sensors used for each estimate
MAX_EST_KM = 5.0            # no estimate further than this from a sensor
FRESH_HOURS = 3             # a reading older than this is "stale"
LOCAL_OFFSET = 5            # Almaty is UTC+5
DIST_BANDS = [(0, 1), (1, 2), (2, 3), (3, 5)]


def to_km(lat, lon):
    lat0 = np.radians(43.25)
    return np.c_[np.asarray(lon) * 111.32 * np.cos(lat0), np.asarray(lat) * 110.57]


def knn_idw(values, dists, k=K_NEAREST):
    """Inverse-distance-squared average of the k nearest values."""
    idx = np.argsort(dists)[:k]
    w = 1.0 / np.maximum(dists[idx], 0.05) ** 2
    return float((w * values[idx]).sum() / w.sum())


def load(path):
    df = pd.read_csv(path, parse_dates=["datetime_utc"])
    df = df[df.source == SOURCE]
    df = df[(df.value_ugm3 >= 0) & (df.value_ugm3 < 1000)]
    end = df.datetime_utc.max()
    df = df[df.datetime_utc > end - timedelta(days=HISTORY_DAYS)]
    wide = df.pivot_table(index="datetime_utc", columns="station_id", values="value_ugm3")
    wide = wide.reindex(pd.date_range(wide.index.min(), end, freq="h"))
    # drop readings from sensors stuck on one value for 12+ hours
    stuck = wide.rolling(12, min_periods=12).std() == 0
    for lag in range(12):
        wide = wide.mask(stuck.shift(-lag, fill_value=False))
    meta = df.sort_values("datetime_utc").groupby("station_id")[["station_name", "lat", "lon"]].last()
    return wide, meta.loc[wide.columns]


def spatial_test(wide, meta):
    """Hide each sensor in turn and estimate it from the others."""
    xy = to_km(meta.lat, meta.lon)
    D = np.sqrt(((xy[:, None] - xy[None]) ** 2).sum(-1))
    np.fill_diagonal(D, np.inf)
    recent = wide[wide.index > wide.index.max() - timedelta(days=EVAL_DAYS)]
    rows = []
    for _, v in recent.iterrows():
        v = v.values
        ok = ~np.isnan(v)
        if ok.sum() < 30:
            continue
        for i in np.where(ok)[0]:
            o = ok.copy()
            o[i] = False
            d, vv = D[i, o], v[o]
            rows.append((i, v[i], d.min(), knn_idw(vv, d), vv[np.argmin(d)], np.median(vv)))
    r = pd.DataFrame(rows, columns=["i", "truth", "dist", "knn", "nearest", "median"])
    err = (r.knn - r.truth).abs()
    methods = {
        "knn": "Weighted average of 5 nearest sensors (used on the map)",
        "nearest": "Copy the nearest sensor",
        "median": "City-wide median",
    }
    result = {
        "days": EVAL_DAYS,
        "tests": int(len(r)),
        "methods": [
            {"name": label, "mae": round(float((r[m] - r.truth).abs().mean()), 1),
             "median_error": round(float((r[m] - r.truth).abs().median()), 1)}
            for m, label in methods.items()
        ],
        "bands": [],
    }
    for lo, hi in DIST_BANDS:
        m = (r.dist >= lo) & (r.dist < hi)
        if m.sum() >= 50:
            result["bands"].append({
                "from_km": lo, "to_km": hi, "tests": int(m.sum()),
                "median_error": round(float(err[m].median()), 1),
                "p80_error": round(float(err[m].quantile(0.8)), 1),
            })
    # sensors that disagree strongly and consistently with their neighbours
    ratio = np.log((r.truth + 5) / (r.knn + 5))
    per = ratio.groupby(r.i).agg(["median", "size"])
    suspect = per[(per["size"] >= 100) & (per["median"].abs() > np.log(2))].index
    return result, set(meta.index[suspect]), D


def features(L, C, h):
    """Forecast features for every sensor, target h hours ahead (log space)."""
    hour = (L.index + pd.Timedelta(hours=h + LOCAL_OFFSET)).hour
    trig = {
        "s1": np.sin(2 * np.pi * hour / 24), "c1": np.cos(2 * np.pi * hour / 24),
        "s2": np.sin(4 * np.pi * hour / 24), "c2": np.cos(4 * np.pi * hour / 24),
    }
    c_m24 = C.rolling(24, min_periods=18).mean()
    frames = []
    for s in L.columns:
        x = L[s]
        f = pd.DataFrame({
            "l0": x, "l1": x.shift(1), "l3": x.shift(3), "lday": x.shift(24 - h),
            "m24": x.rolling(24, min_periods=18).mean(),
            "c0": C, "cday": C.shift(24 - h), "cm24": c_m24, **trig,
            "y": x.shift(-h),
        }, index=L.index)
        f["station"] = s
        frames.append(f)
    return pd.concat(frames)


COLS = ["l0", "l1", "l3", "lday", "m24", "c0", "cday", "cm24", "s1", "c1", "s2", "c2"]


def fit(f):
    A = np.c_[np.ones(len(f)), f[COLS].values]
    return np.linalg.solve(A.T @ A + np.eye(A.shape[1]), A.T @ f.y.values)


def predict(w, f):
    return np.expm1(np.c_[np.ones(len(f)), f[COLS].values] @ w).clip(min=0)


def forecast(wide):
    L = np.log1p(wide)
    C = L.median(axis=1)
    split = wide.index.max() - timedelta(days=FORECAST_TEST_DAYS)
    now = wide.index.max()
    tests, preds = [], {}
    for h in range(1, HORIZON + 1):
        f = features(L, C, h)
        train = f.dropna()
        test = train[train.index > split]
        w_test = fit(train[train.index <= split - timedelta(hours=h)])
        if h in (1, 3, 6, 12, 24) and len(test):
            truth = np.expm1(test.y.values)
            mae = lambda p: float(np.abs(p - truth).mean())
            model, same = mae(predict(w_test, test)), mae(np.expm1(test.l0.values))
            tests.append({"hours": h, "model_error": round(model, 1),
                          "same_as_now_error": round(same, 1),
                          "improvement_pct": round(100 * (1 - model / same))})
        w = fit(train)  # refit on everything for the real forecast
        live = f.loc[[now]].drop(columns="y").dropna()
        for s, p in zip(live.station, predict(w, live)):
            preds.setdefault(s, [None] * HORIZON)[h - 1] = round(float(p), 1)
    return tests, preds


def main(src, out):
    wide, meta = load(src)
    now = wide.index.max()
    spatial, suspect, _ = spatial_test(wide, meta)
    tests, preds = forecast(wide)
    stations = []
    for s in wide.columns:
        col = wide[s].dropna()
        if col.empty:
            continue
        last_t = col.index.max()
        age = (now - last_t).total_seconds() / 3600
        if age > 48:
            continue
        last24 = wide[s].iloc[-24:]
        stations.append({
            "id": s, "name": meta.station_name[s],
            "lat": round(float(meta.lat[s]), 5), "lon": round(float(meta.lon[s]), 5),
            "pm25": round(float(col.iloc[-1]), 1),
            "time": last_t.isoformat(), "age_hours": round(age),
            "stale": age > FRESH_HOURS, "suspect": s in suspect,
            "last24": [None if np.isnan(v) else round(float(v), 1) for v in last24],
            "forecast": preds.get(s) if age <= FRESH_HOURS else None,
        })
    usable = [s["pm25"] for s in stations if not s["stale"] and not s["suspect"]]
    city_fc = [s["forecast"] for s in stations if s["forecast"] and not s["suspect"]]
    city_fc = [round(float(np.median([f[h] for f in city_fc if f[h] is not None])), 1)
               for h in range(HORIZON)] if city_fc else None
    out_data = {
        "city": "Almaty",
        "data_as_of": now.isoformat(),
        "generated": pd.Timestamp.now(tz="UTC").floor("min").isoformat(),
        "city_median": round(float(np.median(usable)), 1) if usable else None,
        "city_forecast": city_fc,
        "settings": {"k_nearest": K_NEAREST, "max_estimate_km": MAX_EST_KM,
                     "fresh_hours": FRESH_HOURS, "source": SOURCE},
        "estimate_test": spatial,
        "forecast_test": {"days": FORECAST_TEST_DAYS, "horizons": tests},
        "stations": stations,
    }
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(out_data, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(stations)} sensors, data as of {now}, {len(suspect)} flagged, wrote {out}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
