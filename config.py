"""Site, sensor and zone definitions shared by the generator and the reference SQL.

Everything here is fictional. The site is a made-up airfield at an arbitrary
rural location; change SITE_LAT / SITE_LON to move the whole scene.

Local coordinates are metres east (e) and north (n) of the site centre.
"""

import math
import os

SITE_NAME = "Demo Airfield"
# Override with TFD_SITE_LAT / TFD_SITE_LON to put the scene (sensors, zones,
# synthetic traffic) around your own airfield, then regenerate the reference
# SQL: python3 config.py > sql/02_reference.sql
SITE_LAT = float(os.environ.get("TFD_SITE_LAT", "38.6000"))
SITE_LON = float(os.environ.get("TFD_SITE_LON", "-98.4000"))

M_PER_DEG_LAT = 111_132.0
M_PER_DEG_LON = 111_320.0 * math.cos(math.radians(SITE_LAT))


def to_latlon(e, n):
    """Local metres -> (lat, lon). Works on floats or numpy arrays."""
    return SITE_LAT + n / M_PER_DEG_LAT, SITE_LON + e / M_PER_DEG_LON


def to_local(lat, lon):
    """(lat, lon) -> local metres (e, n). Works on floats or numpy arrays."""
    return (lon - SITE_LON) * M_PER_DEG_LON, (lat - SITE_LAT) * M_PER_DEG_LAT


# ---------------------------------------------------------------------------
# Sensors
# ---------------------------------------------------------------------------
# clock_offset_ms: how far the sensor's clock runs ahead of true time.
#   A record stamped ts was really measured at ts - clock_offset_ms.
# calibrated_offset_ms: what a site survey measured. It is close to, but not
#   exactly, the true offset. The SQL only ever sees the calibrated value.
# gate: association gate used by blind fusion (metres or degrees).
SENSORS = [
    dict(sensor_id="RADAR-1", sensor_type="radar", e=0, n=-300, alt_m=12,
         range_m=10_000, rate_hz=1.0, clock_offset_ms=400, calibrated_offset_ms=420,
         gate_m=None, gate_deg=None,
         note="Non-cooperative surveillance radar. Tracker output: position, velocity, RCS."),
    dict(sensor_id="RF-1", sensor_type="rf", e=500, n=200, alt_m=8,
         range_m=6_000, rate_hz=2.0, clock_offset_ms=-1800, calibrated_offset_ms=-1750,
         gate_m=None, gate_deg=7.5,
         note="Passive RF detector. Bearing only, plus emitter fingerprint and protocol."),
    dict(sensor_id="EOIR-1", sensor_type="eoir", e=-400, n=300, alt_m=15,
         range_m=5_000, rate_hz=5.0, clock_offset_ms=1200, calibrated_offset_ms=1180,
         gate_m=None, gate_deg=1.0,
         note="EO/IR camera. Accurate bearing/elevation, rough range, object class."),
    dict(sensor_id="RID-1", sensor_type="remoteid", e=0, n=0, alt_m=5,
         range_m=4_000, rate_hz=1.0, clock_offset_ms=0, calibrated_offset_ms=0,
         gate_m=60.0, gate_deg=None,
         note="Remote ID receiver. Cooperative drones broadcast GNSS position and serial."),
    dict(sensor_id="ADSB-1", sensor_type="adsb", e=0, n=0, alt_m=5,
         range_m=150_000, rate_hz=1.0, clock_offset_ms=0, calibrated_offset_ms=0,
         gate_m=120.0, gate_deg=None,
         note="ADS-B receiver. Cooperative manned aircraft."),
]
SENSOR_BY_TYPE = {s["sensor_type"]: s for s in SENSORS}

# ---------------------------------------------------------------------------
# Zones
# ---------------------------------------------------------------------------
RUNWAY_HALF_LEN = 1250  # runway runs east-west through the centre


def _circle(cx, cy, r, n=48):
    return [(cx + r * math.sin(2 * math.pi * i / n), cy + r * math.cos(2 * math.pi * i / n))
            for i in range(n)]


def _ring_wkt(pts):
    ll = [to_latlon(e, n) for e, n in pts] + [to_latlon(*pts[0])]
    return "(" + ", ".join(f"{lon:.6f} {lat:.6f}" for lat, lon in ll) + ")"


def _poly(*rings):
    return "POLYGON(" + ", ".join(_ring_wkt(r) for r in rings) + ")"


ZONES = [
    dict(zone_id="Z1", zone_name="Airfield core", zone_type="no_fly", floor_m=0, ceiling_m=150,
         wkt=_poly(_circle(0, 0, 1200))),
    dict(zone_id="Z2", zone_name="Fuel farm", zone_type="restricted", floor_m=0, ceiling_m=300,
         wkt=_poly([(700, 600), (1000, 600), (1000, 900), (700, 900)])),
    dict(zone_id="Z3", zone_name="West approach corridor", zone_type="restricted", floor_m=0, ceiling_m=600,
         wkt=_poly([(-6000, -400), (-RUNWAY_HALF_LEN, -400), (-RUNWAY_HALF_LEN, 400), (-6000, 400)])),
    dict(zone_id="Z4", zone_name="Outer alert ring", zone_type="alert", floor_m=0, ceiling_m=400,
         wkt=_poly(list(reversed(_circle(0, 0, 3000))), _circle(0, 0, 1200))),
]

# ---------------------------------------------------------------------------
# Remote ID registry: which cooperative drones are authorised to fly here.
# Serials listed here match drones the generator creates.
# ---------------------------------------------------------------------------
REGISTRY_VALID_FROM = "2026-01-01 00:00:00"
REGISTRY_VALID_TO = "2027-12-31 23:59:59"


def reference_sql(schema="track_fusion"):
    """Emit sql/02_reference.sql (keeps the SQL file in step with this module)."""
    out = ["-- Reference data. Generated by: python config.py > sql/02_reference.sql",
           "-- Sensors, zones (WKT polygons) and the authorised drone registry.", ""]
    out.append(f"DELETE FROM {schema}.sensors WHERE 1 = 1;")
    for s in SENSORS:
        lat, lon = to_latlon(s["e"], s["n"])
        gm = "NULL" if s["gate_m"] is None else s["gate_m"]
        gd = "NULL" if s["gate_deg"] is None else s["gate_deg"]
        out.append(
            f"INSERT INTO {schema}.sensors VALUES ('{s['sensor_id']}', '{s['sensor_type']}', "
            f"{lat:.6f}, {lon:.6f}, {s['alt_m']}, {s['range_m']}, {s['rate_hz']}, "
            f"{s['calibrated_offset_ms']}, {gm}, {gd}, '{s['note']}');")
    out.append("")
    out.append(f"DELETE FROM {schema}.zones WHERE 1 = 1;")
    for z in ZONES:
        out.append(
            f"INSERT INTO {schema}.zones VALUES ('{z['zone_id']}', '{z['zone_name']}', '{z['zone_type']}', "
            f"{z['floor_m']}, {z['ceiling_m']}, '{z['wkt']}');")
    out.append("")
    out.append(f"DELETE FROM {schema}.uas_registry WHERE 1 = 1;")
    from scenario import REGISTERED_UAS  # noqa: E402  (avoid a cycle at import time)
    for uas_id, operator, purpose in REGISTERED_UAS:
        out.append(
            f"INSERT INTO {schema}.uas_registry VALUES ('{uas_id}', '{operator}', '{purpose}', "
            f"'{REGISTRY_VALID_FROM}', '{REGISTRY_VALID_TO}');")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(reference_sql(), end="")
