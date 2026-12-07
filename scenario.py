"""Ground-truth objects: who flies where, and the injected scenarios.

Each object gets a truth trajectory sampled at 10 Hz in local metres
(see config.py). Sensors in generate.py sample these trajectories.

Scenario times are given in minutes of a 30-minute run and stretched or
squeezed to the requested duration, so every scenario happens in any run of
10 minutes or more.
"""

import math

import numpy as np

DT = 0.1  # truth sample interval, seconds

# Serials in the authorised registry. The generator uses the first few for the
# survey drones; the rest exist so --scale can add more authorised drones.
REGISTERED_UAS = [(f"TFD-UAS-{i:04d}", f"Survey operator {chr(65 + i % 6)}", "survey") for i in range(1, 17)]


class Track:
    """Builds a piecewise trajectory: straight legs, orbits, holds."""

    def __init__(self, t0, e, n, u):
        self.t, self.e, self.n, self.u = [t0], [e], [n], [u]

    @property
    def now(self):
        return self.t[-1]

    def go(self, e, n, u, speed):
        e0, n0, u0 = self.e[-1], self.n[-1], self.u[-1]
        dist = math.dist((e0, n0, u0), (e, n, u))
        steps = max(1, int(round(dist / speed / DT)))
        for k in range(1, steps + 1):
            f = k / steps
            self.t.append(self.t[-1] + DT)
            self.e.append(e0 + (e - e0) * f)
            self.n.append(n0 + (n - n0) * f)
            self.u.append(u0 + (u - u0) * f)
        return self

    def orbit(self, ce, cn, radius, speed, duration, clockwise=True):
        """Circle (ce, cn). Joins the circle at the point nearest the current position."""
        e0, n0 = self.e[-1], self.n[-1]
        ang = math.atan2(e0 - ce, n0 - cn)
        self.go(ce + radius * math.sin(ang), cn + radius * math.cos(ang), self.u[-1], speed)
        w = speed / radius * (1 if clockwise else -1)
        for _ in range(int(duration / DT)):
            ang += w * DT
            self.t.append(self.t[-1] + DT)
            self.e.append(ce + radius * math.sin(ang))
            self.n.append(cn + radius * math.cos(ang))
            self.u.append(self.u[-1])
        return self

    def hold(self, duration):
        for _ in range(int(duration / DT)):
            self.t.append(self.t[-1] + DT)
            self.e.append(self.e[-1]); self.n.append(self.n[-1]); self.u.append(self.u[-1])
        return self

    def arrays(self):
        t = np.array(self.t); e = np.array(self.e); n = np.array(self.n); u = np.array(self.u)
        ve = np.gradient(e, DT); vn = np.gradient(n, DT); vu = np.gradient(u, DT)
        return dict(t=t, e=e, n=n, u=u, ve=ve, vn=vn, vu=vu)


def lawnmower(tr, e0, e1, n0, n1, spacing, speed, alt, until):
    """Survey pattern inside a box, flown forwards then backwards until `until`.

    Retracing the pattern (instead of flying back to the start corner and
    repeating) keeps the turns cancelling out, as real survey flights do.
    """
    wps, n, leg = [], n0, 0
    while n <= n1:
        ea, eb = (e0, e1) if leg % 2 == 0 else (e1, e0)
        wps += [(ea, n), (eb, n)]
        n += spacing
        leg += 1
    tr.go(e0, n0, alt, 3.0)  # climb out
    forward = True
    while tr.now < until:
        for e, n in (wps if forward else wps[::-1]):
            tr.go(e, n, alt, speed)
            if tr.now >= until:
                break
        forward = not forward
    tr.go(tr.e[0], tr.n[0], alt, speed).go(tr.e[0], tr.n[0], 0, 3.0)  # return and land
    return tr


def build_objects(duration_s, scale, rng, real_aircraft=None):
    """Return the list of truth objects. rng is a numpy Generator (seeded).

    real_aircraft: optional list of tracks from a real ADS-B feed (see
    load_adsb_csv). When given, they replace the synthetic manned aircraft.
    """

    def T(minute):  # scenario minute in a 30-minute run -> seconds into this run
        return minute / 30.0 * duration_s

    objs = []
    hexid = lambda: "".join(rng.choice(list("0123456789ABCDEF"), 6))

    def add(obj_id, kind, scenario, desc, tr, **kw):
        o = dict(object_id=obj_id, kind=kind, scenario=scenario, description=desc,
                 uas_id=None, registered=False, icao24=None, callsign=None,
                 emitter_id=None, protocol=None, freq_mhz=None, eoir_class=None, rcs_dbsm=-18.0,
                 rid_outages=[], adsb_real=False)
        o.update(kw)
        o.update(tr.arrays())
        objs.append(o)
        return o

    def emitter(o_kw, protocol="digital_video_link"):
        o_kw.update(emitter_id=f"EM-{hexid()}", protocol=protocol,
                    freq_mhz=float(rng.choice([2412.0, 2437.0, 2462.0, 5745.0, 5785.0, 5825.0])))
        return o_kw

    # --- authorised survey drones (cooperative: Remote ID + RF link) -------
    boxes = [(-2000, -1500, -2000, -1600), (1400, 1900, -2100, -1700),
             (1600, 2100, 1200, 1600), (-2000, -1500, 1300, 1700)]
    n_survey = min(len(REGISTERED_UAS) - 1, 4 * scale)
    for i in range(n_survey):
        if i < len(boxes):
            e0, e1, n0, n1 = boxes[i]
        else:  # extra boxes for --scale > 1, inside the alert ring, clear of the approach corridor
            while True:
                r = rng.uniform(1700, 2500); a = rng.uniform(0, 2 * math.pi)
                ce, cn = r * math.sin(a), r * math.cos(a)
                if not (ce < -1000 and abs(cn) < 900):
                    break
            e0, e1, n0, n1 = ce - 250, ce + 250, cn - 200, cn + 200
        start = rng.uniform(0, T(3))
        tr = Track(start, e0 - 30, n0 - 30, 0)
        lawnmower(tr, e0, e1, n0, n1, spacing=100, speed=10.0, alt=float(rng.uniform(70, 100)),
                  until=start + duration_s * 0.85)
        uas_id = REGISTERED_UAS[i][0]
        kw = emitter(dict(uas_id=uas_id, registered=True, eoir_class="small_uas", rcs_dbsm=-18.0))
        scen, desc = "background", "Authorised survey drone (lawnmower pattern)"
        if i == 1:
            scen, desc = "signal_loss", "Authorised drone whose Remote ID broadcast fades then stops for 90 s"
            kw["rid_outages"] = [(T(17), T(18), "fade"), (T(18), T(18) + 90, "silent")]
        add(f"OBJ-A{i + 1}", "uas", scen, desc, tr, **kw)

    # --- unauthorised but cooperative drone (broadcasts Remote ID, not registered)
    tr = Track(T(3), 3600, -1200, 0).go(3600, -1200, 60, 3).go(2600, -700, 60, 9).go(2200, 300, 60, 9) \
        .go(2700, 1300, 60, 9).go(3800, 1500, 60, 9).go(3800, 1500, 0, 3)
    add("OBJ-U1", "uas", "unauthorised_coop", "Broadcasts Remote ID but is not in the registry", tr,
        **emitter(dict(uas_id="TFD-UAS-9001", registered=False, eoir_class="small_uas")))

    # --- loiter: circles a point in the alert ring for 4 minutes ------------
    tr = Track(0, 3500, 3000, 50)
    approach = math.dist((3500, 3000), (1300, 1300)) / 10.0
    tr.t[0] = max(0.0, T(8) - approach)
    tr.go(1300, 1300, 80, 10.0).orbit(1300, 1300, 120, 8.0, duration=240).go(3800, 1000, 80, 10.0)
    add("OBJ-N1", "uas", "loiter", "Non-cooperative drone circles inside the alert ring", tr,
        **emitter(dict(eoir_class="small_uas"), protocol="rc_control_900"))

    # --- no-fly breach -------------------------------------------------------
    p0, p1, p2 = (-1500, -3800), (-300, -500), (2500, -3500)
    to_edge = math.dist(p0, p1) * 0.75 / 12.0  # roughly when it crosses the 1.2 km boundary
    tr = Track(max(0.0, T(12) - to_edge), *p0, 90).go(*p1, 90, 12.0).go(*p2, 90, 12.0)
    add("OBJ-N2", "uas", "no_fly_breach", "Non-cooperative drone flies into the airfield core", tr,
        **emitter(dict(eoir_class="small_uas")))

    # --- fast transit: fixed-wing, no RF link, crosses the approach corridor --
    tr = Track(T(22), -4500, -3500, 120).go(-2500, 3500, 120, 42.0)
    add("OBJ-N3", "uas", "fast_transit", "Fast fixed-wing drone (42 m/s, no RF link) crosses the approach corridor",
        tr, eoir_class="fixed_wing_uas", rcs_dbsm=-12.0)

    # --- crossing pair: two drones pass within ~15 m at a shallow angle -----
    pe, pn, leg = -200.0, -2200.0, 1500.0
    for oid, hdg, off, alt, coop in (("OBJ-X1", 75.0, 0.0, 70.0, True), ("OBJ-X2", 105.0, 15.0, 76.0, False)):
        h = math.radians(hdg)
        de, dn = math.sin(h), math.cos(h)
        oe, on = off * math.cos(h), -off * math.sin(h)  # perpendicular offset
        a = (pe + oe - de * leg, pn + on - dn * leg)
        b = (pe + oe + de * leg, pn + on + dn * leg)
        tr = Track(T(15) - leg / 12.0, *a, alt).go(*b, alt, 12.0)
        kw = emitter(dict(eoir_class="small_uas"))
        if coop:
            kw.update(uas_id=REGISTERED_UAS[-1][0], registered=True)
        add(oid, "uas", "crossing_pair",
            "Crossing pair: passes the other drone within ~15 m (tests association)", tr, **kw)

    # --- manned aircraft with ADS-B ----------------------------------------
    if real_aircraft is not None:
        for k, ra in enumerate(real_aircraft):
            tr = Track(ra["t"][0], ra["e"][0], ra["n"][0], ra["u"][0])
            tr.t, tr.e, tr.n, tr.u = list(ra["t"]), list(ra["e"]), list(ra["n"]), list(ra["u"])
            add(ra["object_id"], "aircraft", "real_adsb", "Real aircraft from your ADS-B feed", tr,
                icao24=ra["icao24"], callsign=ra["callsign"], adsb_real=True, eoir_class="aircraft", rcs_dbsm=10.0)
        real_aircraft = []  # handled; skip the synthetic ones below
    arrivals = [] if real_aircraft == [] else None
    if arrivals is None:
        arrivals = [T(5), T(25)] + [T(5) + T(20) * k / max(1, scale) for k in range(1, scale)]
        for k, t0 in enumerate(arrivals):
            tr = Track(t0, -12000, rng.uniform(-60, 60), 600).go(-1250, 0, 0, 65.0)
            add(f"OBJ-M{k + 1}", "aircraft", "background", "Manned aircraft on approach (ADS-B)", tr,
                icao24=f"f0{hexid()[:4].lower()}", callsign=f"TFD{101 + k}", eoir_class="aircraft", rcs_dbsm=10.0)
        tr = Track(T(13), 1250, 0, 0).go(4000, 0, 120, 60.0).go(12000, 200, 900, 70.0)
        add(f"OBJ-M{len(arrivals) + 1}", "aircraft", "background", "Manned aircraft departing east (ADS-B)", tr,
            icao24=f"f0{hexid()[:4].lower()}", callsign="TFD301", eoir_class="aircraft", rcs_dbsm=10.0)

    # clip everything to the run window
    for o in objs:
        keep = (o["t"] >= 0) & (o["t"] <= duration_s)
        for k in ("t", "e", "n", "u", "ve", "vn", "vu"):
            o[k] = o[k][keep]
    return [o for o in objs if len(o["t"]) > 1]


def load_adsb_csv(path, to_local, start):
    """Read aircraft tracks exported from a real ADS-B table.

    CSV columns (header required): icao24, callsign, ts, lat, lon, alt_ft
    ts is UTC, 'YYYY-MM-DD HH:MM:SS[.fff]'. Returns tracks resampled to 10 Hz in
    local metres, split where the feed has a gap of more than 30 s (no
    positions are invented across a gap). Object ids are 'ADSB-<icao24>',
    matching corr_id in sql/optional/adsb_from_your_table.sql.
    """
    import csv
    from datetime import datetime

    by_icao = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if not r.get("lat") or not r.get("lon") or not r.get("ts"):
                continue
            t = (datetime.fromisoformat(r["ts"].replace("Z", "").replace("T", " ")) - start).total_seconds()
            alt_m = float(r["alt_ft"] or 0) * 0.3048
            by_icao.setdefault(r["icao24"].strip().lower(), []).append(
                (t, float(r["lat"]), float(r["lon"]), alt_m, (r.get("callsign") or "").strip()))
    out = []
    for icao, pts in sorted(by_icao.items()):
        pts.sort()
        t = np.array([p[0] for p in pts])
        seg = np.concatenate([[0], np.cumsum(np.diff(t) > 30)])
        for sid in np.unique(seg):
            m = seg == sid
            if m.sum() < 5:
                continue
            ts = t[m]
            e, n = to_local(np.array([p[1] for p, k in zip(pts, m) if k]), np.array([p[2] for p, k in zip(pts, m) if k]))
            u = np.array([p[3] for p, k in zip(pts, m) if k])
            grid = np.arange(ts[0], ts[-1], DT)
            if len(grid) < 2:
                continue
            callsign = next((p[4] for p, k in zip(pts, m) if k and p[4]), "")
            out.append(dict(object_id=f"ADSB-{icao}", icao24=icao, callsign=callsign, t=grid,
                            e=np.interp(grid, ts, e), n=np.interp(grid, ts, n), u=np.interp(grid, ts, u)))
    return out
