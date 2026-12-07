"""Simulated UCI 2.6 message traffic: platforms, their sensors, and the tracks they report.

Emits schema-valid UCI messages as XML (the form the UCI XSD defines) or as JSON
(element names as keys, root element name as the top key, repeated elements as
arrays; the form used by the open-arsenal hello-world reference code).

Message types: PositionReport, Entity, EntityLost, SystemStatus, SubsystemStatus.
Angles are radians and speeds m/s, as the schema defines them.

Usage as a library:
    sim = Sim(platforms=50, tracks=2000, seed=1)
    for name, model in sim.messages(seconds=60): ...
    to_xml(name, model) / to_json(name, model)
"""
import json
import math
import random
import uuid
from datetime import datetime, timedelta, timezone

NS = "https://www.vdl.afrl.af.mil/programs/oam"
SCHEMA_VERSION = "002.6.0"
EPOCH = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
EARTH_R = 6371000.0


def ts(t):
    return (EPOCH + timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml(parts, name, v):
    if isinstance(v, list):
        for item in v:
            _xml(parts, name, item)
    elif isinstance(v, dict):
        parts.append(f"<{name}>")
        for k, c in v.items():
            _xml(parts, k, c)
        parts.append(f"</{name}>")
    else:
        if isinstance(v, float):
            v = repr(v)
        parts.append(f"<{name}>{_esc(str(v))}</{name}>")


def to_xml(name, model):
    parts = [f'<{name} xmlns="{NS}">']
    for k, c in model.items():
        _xml(parts, k, c)
    parts.append(f"</{name}>")
    return "".join(parts)


def to_json(name, model):
    return json.dumps({name: model}, separators=(",", ":"))


def security():
    return {"Classification": "U", "OwnerProducer": [{"GovernmentIdentifier": "USA"}]}


def header(system_id, t, mode="SIMULATION"):
    return {"SystemID": {"UUID": system_id}, "Timestamp": ts(t), "SchemaVersion": SCHEMA_VERSION, "Mode": mode}


class Mover:
    """Great-circle-ish dead reckoning with occasional turns."""

    def __init__(self, rng, lat0, lon0, spread_deg, speed, alt, env):
        self.lat = math.radians(lat0 + rng.uniform(-spread_deg, spread_deg))
        self.lon = math.radians(lon0 + rng.uniform(-spread_deg, spread_deg))
        self.course = rng.uniform(-math.pi, math.pi)
        self.speed = speed
        self.alt = alt
        self.env = env
        self.rng = rng

    def step(self, dt):
        if self.rng.random() < 0.01:
            self.course += self.rng.uniform(-0.6, 0.6)
            self.course = (self.course + math.pi) % (2 * math.pi) - math.pi
        d = self.speed * dt / EARTH_R
        self.lat = max(-1.5, min(1.5, self.lat + d * math.cos(self.course)))
        self.lon += d * math.sin(self.course) / max(0.05, math.cos(self.lat))
        self.lon = (self.lon + math.pi) % (2 * math.pi) - math.pi

    @property
    def vn(self):
        return self.speed * math.cos(self.course)

    @property
    def ve(self):
        return self.speed * math.sin(self.course)


ENVS = [("AIR", 220.0, 9000.0), ("SEA_SURFACE", 9.0, 0.0), ("GROUND", 14.0, 30.0)]
IDENTITIES = ["UNKNOWN", "FRIEND", "NEUTRAL", "SUSPECT", "HOSTILE", "ASSUMED_FRIEND", "PENDING"]
SENSOR_MODELS = ["RADAR-A", "EO-IR-B", "ESM-C"]
# EntitySourceEnum value each simulated sensor reports as
SENSOR_SOURCE = {"RADAR-A": "CAPABILITY_AMTI", "EO-IR-B": "CAPABILITY_PASSIVE_OPTICAL", "ESM-C": "CAPABILITY_ESM"}


class Sim:
    def __init__(self, platforms=50, tracks=2000, sensors_per_platform=2, seed=1,
                 lat0=21.0, lon0=-158.0, spread_deg=4.0, status_every=10, lose_prob=0.0005,
                 mode="SIMULATION"):
        self.rng = rng = random.Random(seed)
        self.mode = mode
        self.status_every = status_every
        self.lose_prob = lose_prob
        u = lambda: str(uuid.UUID(int=rng.getrandbits(128), version=4))
        self._u = u
        self.platforms = []
        for i in range(platforms):
            env, speed, alt = ENVS[i % len(ENVS)]
            self.platforms.append({
                "id": u(), "label": f"PLATFORM-{i:03d}",
                "mover": Mover(rng, lat0, lon0, spread_deg, speed * 0.8, alt, env),
                "sensors": [{"id": u(), "model": SENSOR_MODELS[(i + j) % 3]} for j in range(sensors_per_platform)],
            })
        self.tracks = []
        for k in range(tracks):
            env, speed, alt = ENVS[k % len(ENVS)]
            self.tracks.append(self._new_track(k, env, speed, alt, lat0, lon0, spread_deg))
        self.t = 0.0

    def _new_track(self, k, env, speed, alt, lat0, lon0, spread):
        rng = self.rng
        reporter = rng.choice(self.platforms)
        return {
            "entity_id": self._u(), "reporter": reporter, "sensor": rng.choice(reporter["sensors"]),
            "mover": Mover(rng, lat0, lon0, spread, speed * rng.uniform(0.5, 1.2), alt, env),
            "identity": rng.choice(IDENTITIES), "created": self.t if hasattr(self, "t") else 0.0,
            "k": k, "env": (env, speed, alt),
        }

    # ---- message builders -------------------------------------------------
    def position_report(self, p):
        m = p["mover"]
        return {
            "SecurityInformation": security(),
            "MessageHeader": header(p["id"], self.t, self.mode),
            "MessageData": {
                "SystemID": {"UUID": p["id"], "DescriptiveLabel": p["label"]},
                "Source": "ACTUAL",
                "CurrentOperatingDomain": m.env,
                "InertialState": {
                    "Position": {"Latitude": round(m.lat, 9), "Longitude": round(m.lon, 9),
                                 "Altitude": m.alt, "Timestamp": ts(self.t)},
                    "DomainVelocity": {"NorthSpeed": round(m.vn, 3), "EastSpeed": round(m.ve, 3), "DownSpeed": 0.0},
                },
            },
        }

    def entity(self, tr):
        m = tr["mover"]
        return {
            "SecurityInformation": security(),
            "MessageHeader": header(tr["reporter"]["id"], self.t, self.mode),
            "MessageData": {
                "EntityID": {"UUID": tr["entity_id"]},
                "CreationTimestamp": {"DateTime": ts(tr["created"])},
                "Source": {"SystemID": {"UUID": tr["reporter"]["id"]}, "SourceType": SENSOR_SOURCE[tr["sensor"]["model"]]},
                "EntityStatus": "CONFIRMED",
                "Identity": {
                    "Standard": [{"StandardIdentity": tr["identity"], "Confidence": 80.0}],
                    "Environment": [{"Environment": m.env, "Confidence": 90.0}],
                    "IdentityTimestamp": ts(self.t),
                },
                "Kinematics": {
                    "KinematicsTimeStamp": ts(self.t),
                    "Position": {"FixedPositionType": {"FixedPoint": {
                        "Latitude": round(m.lat, 9), "Longitude": round(m.lon, 9), "Altitude": m.alt}}},
                    "Velocity": {"NorthSpeed": round(m.vn, 3), "EastSpeed": round(m.ve, 3)},
                },
                "CapabilityID": [],
            },
        }

    def entity_lost(self, tr):
        return {
            "SecurityInformation": security(),
            "MessageHeader": header(tr["reporter"]["id"], self.t, self.mode),
            "MessageData": {
                "EntityID": {"UUID": tr["entity_id"]},
                "LastObservationTime": ts(self.t - 1),
                "MissingCount": 3, "Probability": 0.1, "PreviousProbability": 0.6,
                "Source": {"SystemID": {"UUID": tr["reporter"]["id"]}},
            },
        }

    def system_status(self, p):
        state = "OPERATIONAL" if self.rng.random() > 0.05 else "DEGRADED"
        return {
            "SecurityInformation": security(),
            "MessageHeader": header(p["id"], self.t, self.mode),
            "MessageData": {
                "SystemID": {"UUID": p["id"], "DescriptiveLabel": p["label"]},
                "SystemState": state, "Source": "ACTUAL",
                "SubsystemID": [{"UUID": s["id"]} for s in p["sensors"]],
            },
        }

    def subsystem_status(self, p, s):
        state = "OPERATE" if self.rng.random() > 0.05 else "STANDBY"
        return {
            "SecurityInformation": security(),
            "MessageHeader": header(p["id"], self.t, self.mode),
            "MessageData": {
                "SubsystemID": {"UUID": s["id"], "DescriptiveLabel": s["model"]},
                "SubsystemState": state,
                "About": {"Model": s["model"]},
            },
        }

    # ---- traffic ----------------------------------------------------------
    def tick(self, dt=1.0):
        """Advance dt seconds; yield (message_name, model) for this tick."""
        self.t += dt
        for p in self.platforms:
            p["mover"].step(dt)
            yield "PositionReport", self.position_report(p)
        for i, tr in enumerate(self.tracks):
            tr["mover"].step(dt)
            if self.rng.random() < self.lose_prob:
                yield "EntityLost", self.entity_lost(tr)
                env, speed, alt = tr["env"]
                m = tr["mover"]
                self.tracks[i] = self._new_track(tr["k"], env, speed, alt,
                                                 math.degrees(m.lat), math.degrees(m.lon), 0.5)
                continue
            yield "Entity", self.entity(tr)
        if int(self.t) % self.status_every == 0:
            for p in self.platforms:
                yield "SystemStatus", self.system_status(p)
                for s in p["sensors"]:
                    yield "SubsystemStatus", self.subsystem_status(p, s)

    def messages(self, seconds):
        for _ in range(int(seconds)):
            yield from self.tick(1.0)


def _drop_empty(model):
    """Remove empty lists (zero occurrences) so XML and JSON agree."""
    if isinstance(model, dict):
        return {k: _drop_empty(v) for k, v in model.items() if v != []}
    if isinstance(model, list):
        return [_drop_empty(v) for v in model]
    return model


if __name__ == "__main__":
    import argparse
    import sys
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--platforms", type=int, default=20)
    ap.add_argument("--tracks", type=int, default=200)
    ap.add_argument("--seconds", type=int, default=10)
    ap.add_argument("--format", choices=["xml", "json"], default="xml")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--lose-prob", type=float, default=0.0005)
    a = ap.parse_args()
    sim = Sim(platforms=a.platforms, tracks=a.tracks, seed=a.seed, lose_prob=a.lose_prob)
    enc = to_xml if a.format == "xml" else to_json
    for name, model in sim.messages(a.seconds):
        sys.stdout.write(enc(name, _drop_empty(model)) + "\n")
