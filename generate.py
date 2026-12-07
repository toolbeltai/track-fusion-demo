#!/usr/bin/env python3
"""Generate synthetic multi-sensor track data for a fictional airfield.

Five sensors watch the same airspace: radar, RF detector, EO/IR camera,
Remote ID receiver and ADS-B receiver. Each has its own rate, noise, clock
offset, dropouts and false alarms. Output is one file per sensor (CSV and/or
JSON Lines) plus ground truth.

Every sensor record carries `corr_id`: the ground-truth object it came from
(empty for false alarms). The simple fusion approach joins on it; the blind
approach ignores it and the accuracy query scores blind fusion against it.

    python3 generate.py                      # 30 min, scale 1, seed 42
    python3 generate.py --duration-min 10 --scale 2 --format json

Requires Python 3.9+ and numpy.
"""

import argparse
import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone

import numpy as np

import config
from scenario import build_objects, load_adsb_csv

FIELDS = {
    "radar": ["seq", "ts", "sensor_id", "radar_track_id", "lat", "lon", "alt_m", "speed_mps",
              "heading_deg", "vz_mps", "rcs_dbsm", "quality", "corr_id"],
    "rf": ["seq", "ts", "sensor_id", "emitter_id", "protocol", "classification", "freq_mhz",
           "rssi_dbm", "bearing_deg", "corr_id"],
    "eoir": ["seq", "ts", "sensor_id", "eoir_track_id", "object_class", "class_conf", "bearing_deg",
             "elevation_deg", "est_range_m", "est_lat", "est_lon", "est_alt_m", "corr_id"],
    "remoteid": ["seq", "ts", "sensor_id", "uas_id", "operator_lat", "operator_lon", "lat", "lon",
                 "alt_m", "speed_mps", "heading_deg", "status", "corr_id"],
    "adsb": ["seq", "ts", "sensor_id", "icao24", "callsign", "squawk", "lat", "lon", "alt_ft",
             "gs_kts", "track_deg", "vrate_fpm", "on_ground", "corr_id"],
}


def bearing(de, dn):
    return np.degrees(np.arctan2(de, dn)) % 360.0


def sample(o, times):
    """Interpolate an object's truth state at the given times."""
    return {k: np.interp(times, o["t"], o[k]) for k in ("e", "n", "u", "ve", "vn", "vu")}


def scan_times(o, rate, rng):
    """Measurement times for one object: a fixed rate with a per-object phase."""
    period = 1.0 / rate
    t0 = o["t"][0] + rng.uniform(0, period)
    return np.arange(t0, o["t"][-1], period)


def segment_ids(times, gap_s):
    """Split a sorted time series into segments wherever the gap exceeds gap_s."""
    if len(times) == 0:
        return np.array([], dtype=int)
    return np.concatenate([[0], np.cumsum(np.diff(times) > gap_s)])


class Gen:
    def __init__(self, args):
        self.rng = np.random.default_rng(args.seed)
        self.dur = args.duration_min * 60.0
        self.scale = args.scale
        self.start = args.start
        self.rows = {k: [] for k in FIELDS}

    # timestamps -------------------------------------------------------------
    def stamp(self, sensor, t_true):
        """True measurement time -> the timestamp the sensor writes (its clock)."""
        off = sensor["clock_offset_ms"] / 1000.0
        jitter = self.rng.normal(0, 0.010, size=np.shape(t_true))
        return t_true + off + jitter

    def iso(self, t):
        return (self.start + timedelta(seconds=float(t))).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    # sensors ----------------------------------------------------------------
    def radar(self, objs):
        s = config.SENSOR_BY_TYPE["radar"]
        segs = []  # (first_time, obj, times, state)
        for o in objs:
            tm = scan_times(o, s["rate_hz"], self.rng)
            st = sample(o, tm)
            rng_h = np.hypot(st["e"] - s["e"], st["n"] - s["n"])
            ok = (rng_h < s["range_m"]) & (st["u"] > 8) & (self.rng.random(len(tm)) < 0.97)
            tm = tm[ok]; st = {k: v[ok] for k, v in st.items()}
            seg = segment_ids(tm, 60.0)  # tracker drops a track after 60 s without updates
            for sid in np.unique(seg):
                m = seg == sid
                segs.append((tm[m][0], o, tm[m], {k: v[m] for k, v in st.items()}))
        # radar clutter: short-lived false tracks
        n_fa = self.rng.poisson(0.6 * self.scale * self.dur / 60.0)
        for _ in range(n_fa):
            t0 = self.rng.uniform(0, self.dur - 15)
            life = self.rng.uniform(3, 12)
            tm = np.arange(t0, t0 + life, 1.0)
            r = self.rng.uniform(500, 6000); a = self.rng.uniform(0, 2 * math.pi)
            v = self.rng.uniform(0.5, 3.0); h = self.rng.uniform(0, 2 * math.pi)
            dt = tm - t0
            st = dict(e=r * math.sin(a) + v * math.sin(h) * dt, n=r * math.cos(a) + v * math.cos(h) * dt,
                      u=np.full(len(tm), self.rng.uniform(20, 200)), ve=np.full(len(tm), v * math.sin(h)),
                      vn=np.full(len(tm), v * math.cos(h)), vu=np.zeros(len(tm)))
            segs.append((t0, dict(object_id=None, rcs_dbsm=-24.0), tm, st))
        segs.sort(key=lambda x: x[0])
        for k, (_, o, tm, st) in enumerate(segs, start=1):
            n = len(tm)
            de, dn = st["e"] - s["e"], st["n"] - s["n"]
            r = np.hypot(de, dn) + self.rng.normal(0, 5.0, n)
            az = np.radians(bearing(de, dn) + self.rng.normal(0, 0.15, n))
            e = s["e"] + r * np.sin(az); nn = s["n"] + r * np.cos(az)
            lat, lon = config.to_latlon(e, nn)
            ve = st["ve"] + self.rng.normal(0, 0.4, n); vn = st["vn"] + self.rng.normal(0, 0.4, n)
            rcs = o["rcs_dbsm"] + self.rng.normal(0, 2.5, n)
            q = np.clip(0.99 - r / 40000 + (rcs + 20) / 200 + self.rng.normal(0, 0.03, n), 0.3, 0.99)
            ts = self.stamp(s, tm)
            for i in range(n):
                self.rows["radar"].append(dict(
                    ts=ts[i], sensor_id=s["sensor_id"], radar_track_id=f"RT-{k:04d}",
                    lat=round(lat[i], 7), lon=round(lon[i], 7), alt_m=round(st["u"][i] + self.rng.normal(0, 10), 1),
                    speed_mps=round(math.hypot(ve[i], vn[i]), 2), heading_deg=round(math.degrees(math.atan2(ve[i], vn[i])) % 360, 1),
                    vz_mps=round(st["vu"][i] + self.rng.normal(0, 0.5), 2), rcs_dbsm=round(rcs[i], 1),
                    quality=round(q[i], 3), corr_id=o["object_id"]))

    def rf(self, objs):
        s = config.SENSOR_BY_TYPE["rf"]
        for o in objs:
            if not o["emitter_id"]:
                continue
            tm = scan_times(o, s["rate_hz"], self.rng)
            st = sample(o, tm)
            de, dn = st["e"] - s["e"], st["n"] - s["n"]
            rng_h = np.hypot(de, dn)
            ok = (rng_h < s["range_m"]) & (st["u"] > 3) & (self.rng.random(len(tm)) < 0.85)
            tm, de, dn, rng_h = tm[ok], de[ok], dn[ok], rng_h[ok]
            brg = (bearing(de, dn) + self.rng.normal(0, 2.5, len(tm))) % 360
            rssi = 10 - 20 * np.log10(np.maximum(rng_h, 50)) + self.rng.normal(0, 3, len(tm))
            ts = self.stamp(s, tm)
            for i in range(len(tm)):
                self.rows["rf"].append(dict(
                    ts=ts[i], sensor_id=s["sensor_id"], emitter_id=o["emitter_id"], protocol=o["protocol"],
                    classification="drone_controller", freq_mhz=o["freq_mhz"], rssi_dbm=round(rssi[i], 1),
                    bearing_deg=round(brg[i], 1), corr_id=o["object_id"]))
        # false alarms: Wi-Fi access points that burst now and then
        for k in range(3 * self.scale):
            brg0 = self.rng.uniform(0, 360); r = self.rng.uniform(800, 4000)
            fp = f"EM-WIFI{k:02d}"
            for t in np.arange(0, self.dur, 0.5):
                if self.rng.random() < 0.3:
                    self.rows["rf"].append(dict(
                        ts=self.stamp(s, t), sensor_id=s["sensor_id"], emitter_id=fp, protocol="wifi",
                        classification="wifi", freq_mhz=2437.0,
                        rssi_dbm=round(10 - 20 * math.log10(r) + self.rng.normal(0, 3), 1),
                        bearing_deg=round((brg0 + self.rng.normal(0, 2.5)) % 360, 1), corr_id=None))

    def eoir(self, objs):
        s = config.SENSOR_BY_TYPE["eoir"]
        dets = []  # (obj, tm, st)
        for o in objs:
            tm = scan_times(o, s["rate_hz"], self.rng)
            st = sample(o, tm)
            rng_h = np.hypot(st["e"] - s["e"], st["n"] - s["n"])
            ok = (rng_h < s["range_m"]) & (st["u"] > 5) & (self.rng.random(len(tm)) < 0.92)
            tm = tm[ok]; st = {k: v[ok] for k, v in st.items()}
            seg = segment_ids(tm, 3.0)  # camera tracker loses lock after 3 s
            for sid in np.unique(seg):
                m = seg == sid
                dets.append((tm[m][0], o, tm[m], {k: v[m] for k, v in st.items()}))
        # false alarms: birds
        for _ in range(self.rng.poisson(0.5 * self.scale * self.dur / 60.0)):
            t0 = self.rng.uniform(0, self.dur - 10); life = self.rng.uniform(2, 8)
            tm = np.arange(t0, t0 + life, 0.2)
            r = self.rng.uniform(300, 3000); a = self.rng.uniform(0, 2 * math.pi); h = self.rng.uniform(0, 2 * math.pi)
            dt = tm - t0
            st = dict(e=s["e"] + r * math.sin(a) + 8 * math.sin(h) * dt, n=s["n"] + r * math.cos(a) + 8 * math.cos(h) * dt,
                      u=np.full(len(tm), self.rng.uniform(10, 120)))
            dets.append((t0, dict(object_id=None, eoir_class="bird"), tm, st))
        dets.sort(key=lambda x: x[0])
        confuse = {"small_uas": "bird", "fixed_wing_uas": "small_uas", "aircraft": "fixed_wing_uas", "bird": "small_uas"}
        for k, (_, o, tm, st) in enumerate(dets, start=1):
            n = len(tm)
            de, dn = st["e"] - s["e"], st["n"] - s["n"]
            rh = np.hypot(de, dn)
            brg = (bearing(de, dn) + self.rng.normal(0, 0.12, n)) % 360
            elev = np.degrees(np.arctan2(st["u"] - s["alt_m"], rh)) + self.rng.normal(0, 0.12, n)
            est_r = rh * (1 + self.rng.normal(0, 0.04, n))
            ee = s["e"] + est_r * np.sin(np.radians(brg)); en = s["n"] + est_r * np.cos(np.radians(brg))
            lat, lon = config.to_latlon(ee, en)
            est_alt = s["alt_m"] + est_r * np.tan(np.radians(elev))
            ts = self.stamp(s, tm)
            for i in range(n):
                cls = o["eoir_class"]
                if self.rng.random() < 0.08:
                    cls = confuse[cls]
                self.rows["eoir"].append(dict(
                    ts=ts[i], sensor_id=s["sensor_id"], eoir_track_id=f"EO-{k:05d}", object_class=cls,
                    class_conf=round(float(self.rng.uniform(0.55, 0.97)), 2), bearing_deg=round(brg[i], 3),
                    elevation_deg=round(elev[i], 3), est_range_m=round(est_r[i], 1),
                    est_lat=round(lat[i], 7), est_lon=round(lon[i], 7), est_alt_m=round(est_alt[i], 1),
                    corr_id=o["object_id"]))

    def remoteid(self, objs):
        s = config.SENSOR_BY_TYPE["remoteid"]
        for o in objs:
            if not o["uas_id"]:
                continue
            tm = scan_times(o, s["rate_hz"], self.rng)
            st = sample(o, tm)
            rng_h = np.hypot(st["e"] - s["e"], st["n"] - s["n"])
            p_keep = np.full(len(tm), 0.95)
            for a, b, mode in o["rid_outages"]:
                m = (tm >= a) & (tm < b)
                p_keep[m] = 0.0 if mode == "silent" else 0.7 - 0.65 * (tm[m] - a) / (b - a)
            ok = (rng_h < s["range_m"]) & (st["u"] > 2) & (self.rng.random(len(tm)) < p_keep)
            tm = tm[ok]; st = {k: v[ok] for k, v in st.items()}
            n = len(tm)
            lat, lon = config.to_latlon(st["e"] + self.rng.normal(0, 3, n), st["n"] + self.rng.normal(0, 3, n))
            olat, olon = config.to_latlon(o["e"][0], o["n"][0])
            ts = self.stamp(s, tm)
            for i in range(n):
                self.rows["remoteid"].append(dict(
                    ts=ts[i], sensor_id=s["sensor_id"], uas_id=o["uas_id"], operator_lat=round(olat, 6),
                    operator_lon=round(olon, 6), lat=round(lat[i], 7), lon=round(lon[i], 7),
                    alt_m=round(st["u"][i] + self.rng.normal(0, 3), 1),
                    speed_mps=round(math.hypot(st["ve"][i], st["vn"][i]), 1),
                    heading_deg=round(math.degrees(math.atan2(st["ve"][i], st["vn"][i])) % 360, 0),
                    status="airborne", corr_id=o["object_id"]))

    def adsb(self, objs):
        s = config.SENSOR_BY_TYPE["adsb"]
        for o in objs:
            if not o["icao24"] or o["adsb_real"]:  # real aircraft come from your own ADS-B table
                continue
            tm = scan_times(o, s["rate_hz"], self.rng)
            st = sample(o, tm)
            ok = (st["u"] > 1) & (self.rng.random(len(tm)) < 0.98)
            tm = tm[ok]; st = {k: v[ok] for k, v in st.items()}
            n = len(tm)
            lat, lon = config.to_latlon(st["e"] + self.rng.normal(0, 8, n), st["n"] + self.rng.normal(0, 8, n))
            ts = self.stamp(s, tm)
            squawk = f"{self.rng.integers(1, 7)}{self.rng.integers(0, 7)}{self.rng.integers(0, 7)}{self.rng.integers(0, 7)}"
            for i in range(n):
                self.rows["adsb"].append(dict(
                    ts=ts[i], sensor_id=s["sensor_id"], icao24=o["icao24"], callsign=o["callsign"], squawk=squawk,
                    lat=round(lat[i], 7), lon=round(lon[i], 7), alt_ft=int(round(st["u"][i] * 3.28084 / 25) * 25),
                    gs_kts=round(math.hypot(st["ve"][i], st["vn"][i]) * 1.94384, 0),
                    track_deg=round(math.degrees(math.atan2(st["ve"][i], st["vn"][i])) % 360, 0),
                    vrate_fpm=int(round(st["vu"][i] * 196.85 / 64) * 64), on_ground=False, corr_id=o["object_id"]))

    # output -----------------------------------------------------------------
    def write(self, objs, out, fmt):
        os.makedirs(out, exist_ok=True)
        counts = {}
        for name, rows in self.rows.items():
            rows.sort(key=lambda r: r["ts"])
            for i, r in enumerate(rows, start=1):
                r["seq"] = i
                r["ts"] = self.iso(r["ts"])
            counts[name] = len(rows)
            if fmt in ("csv", "both"):
                with open(os.path.join(out, f"{name}.csv"), "w", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=FIELDS[name])
                    w.writeheader()
                    w.writerows(rows)
            if fmt in ("json", "both"):
                with open(os.path.join(out, f"{name}.jsonl"), "w") as f:
                    for r in rows:
                        f.write(json.dumps({k: r[k] for k in FIELDS[name]}) + "\n")
        # ground truth: object catalogue and 1 Hz positions
        cat_fields = ["object_id", "kind", "scenario", "description", "uas_id", "registered",
                      "icao24", "callsign", "emitter_id", "eoir_class"]
        with open(os.path.join(out, "truth_objects.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cat_fields)
            w.writeheader()
            for o in objs:
                w.writerow({k: o[k] for k in cat_fields})
        with open(os.path.join(out, "truth_positions.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["object_id", "ts", "lat", "lon", "alt_m"])
            for o in objs:
                for t in np.arange(math.ceil(o["t"][0]), o["t"][-1], 1.0):
                    st = sample(o, np.array([t]))
                    lat, lon = config.to_latlon(st["e"][0], st["n"][0])
                    w.writerow([o["object_id"], self.iso(t), round(lat, 7), round(lon, 7), round(st["u"][0], 1)])
        return counts


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--duration-min", type=float, default=None,
                   help="length of the run in minutes (min 10; default 30, or the span of --adsb-csv)")
    p.add_argument("--scale", type=int, default=1, help="multiplies background traffic and false alarms")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--start", default="2026-01-15T14:00:00Z",
                   help="UTC start time (ISO 8601) or 'now' (minus the duration, so data ends now)")
    p.add_argument("--out", default="data")
    p.add_argument("--format", choices=["csv", "json", "both"], default="both")
    p.add_argument("--adsb-csv", help="aircraft tracks exported from your real ADS-B table "
                   "(icao24,callsign,ts,lat,lon,alt_ft). Radar and EO/IR then observe those aircraft, "
                   "no synthetic ADS-B is written, and the run starts at the first timestamp in the file.")
    args = p.parse_args()
    real = None
    if args.adsb_csv:
        with open(args.adsb_csv, newline="") as f:
            stamps = sorted(r["ts"] for r in csv.DictReader(f) if r.get("ts"))
        if not stamps:
            p.error(f"no rows in {args.adsb_csv}")
        first = datetime.fromisoformat(stamps[0].replace("Z", "").replace("T", " "))
        last = datetime.fromisoformat(stamps[-1].replace("Z", "").replace("T", " "))
        args.start = first.strftime("%Y-%m-%dT%H:%M:%S.%f")
        if args.duration_min is None:
            args.duration_min = max(10.0, (last - first).total_seconds() / 60.0)
    if args.duration_min is None:
        args.duration_min = 30.0
    if args.duration_min < 10:
        p.error("--duration-min must be at least 10 so every scenario fits")
    if args.start == "now":
        args.start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=args.duration_min)
    else:
        args.start = datetime.fromisoformat(args.start.replace("Z", "+00:00"))
        if args.start.tzinfo is None:  # no offset given: it is already UTC
            args.start = args.start.replace(tzinfo=timezone.utc)
        args.start = args.start.astimezone(timezone.utc)
    args.start = args.start.replace(tzinfo=None)

    g = Gen(args)
    if args.adsb_csv:
        real = load_adsb_csv(args.adsb_csv, config.to_local, args.start)
        print(f"{len(real)} aircraft track segments from {args.adsb_csv}")
    objs = build_objects(g.dur, args.scale, g.rng, real_aircraft=real)
    g.radar(objs); g.rf(objs); g.eoir(objs); g.remoteid(objs); g.adsb(objs)
    counts = g.write(objs, args.out, args.format)
    print(f"start {args.start} UTC, {args.duration_min:g} min, scale {args.scale}, seed {args.seed}")
    print(f"{len(objs)} truth objects -> {args.out}/truth_objects.csv")
    for k, v in counts.items():
        print(f"  {k:9s} {v:7d} rows")
    print(f"  total     {sum(counts.values()):7d} rows")


if __name__ == "__main__":
    main()
