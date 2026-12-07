"""UCI message (XML or JSON form) -> flat rows for Kinetica.

    rows = flatten(raw_bytes_or_str)
    # {"msg_raw": {...}, "track_point": {...}, "entity_current": {...}, ...}

Every message gives one `msg_raw` row: header fields, the subject ID, any
position, and the full original payload as a string. Messages we normalize also
give rows for the entity tables:

    PositionReport  -> track_point + entity_current (kind PLATFORM)
    Entity          -> track_point (kind ENTITY) + entity_current
    EntityLost      -> entity_lost
    SystemStatus    -> system_current
    SubsystemStatus -> subsystem_current

Angles in UCI are radians; the rows carry degrees (x = longitude, y = latitude),
the shape Kinetica's track functions expect. Timestamps become
'YYYY-MM-DD HH:MM:SS.fff' (UTC).

Unknown message types still land in msg_raw (with msg_type and header fields),
so nothing is lost; add an extractor when a type needs its own table.

XML is parsed with the standard library (expat): no DTDs or external entities
are fetched. Validate against the XSD upstream if you need schema checks.
"""
import json
import math
import xml.etree.ElementTree as ET

NS = "{https://www.vdl.afrl.af.mil/programs/oam}"


def _xml_to_obj(el):
    """Element -> nested dict in the JSON form (repeated children become lists)."""
    kids = list(el)
    if not kids:
        return el.text
    out = {}
    for k in kids:
        name = k.tag[len(NS):] if k.tag.startswith(NS) else k.tag
        v = _xml_to_obj(k)
        if name in out:
            if not isinstance(out[name], list):
                out[name] = [out[name]]
            out[name].append(v)
        else:
            out[name] = v
    return out


def parse(raw):
    """Return (message_name, body dict) from XML or JSON text."""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    s = raw.lstrip()
    if s.startswith("<"):
        root = ET.fromstring(s)
        name = root.tag[len(NS):] if root.tag.startswith(NS) else root.tag
        return name, _xml_to_obj(root)
    obj = json.loads(s)
    (name, body), = obj.items()
    return name, body


def g(d, *path):
    """Walk a path through dicts; lists take their first element."""
    for p in path:
        if isinstance(d, list):
            d = d[0] if d else None
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    if isinstance(d, list):
        d = d[0] if d else None
    return d


def f(v):
    return None if v is None else float(v)


def kts(v):
    """UCI xs:dateTime ('...T...Z') -> Kinetica timestamp string."""
    if not v:
        return None
    v = v.rstrip("Z").replace("T", " ")
    if "." in v:
        head, frac = v.split(".", 1)
        return f"{head}.{(frac + '000')[:3]}"
    return v + ".000"


def deg(rad):
    return None if rad is None else round(math.degrees(float(rad)), 7)


def course_speed(vn, ve):
    if vn is None or ve is None:
        return None, None
    vn, ve = float(vn), float(ve)
    return round((math.degrees(math.atan2(ve, vn)) + 360.0) % 360.0, 2), round(math.hypot(vn, ve), 3)


def flatten(raw, produced_ms=None):
    name, b = parse(raw)
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    h = b.get("MessageHeader") or {}
    md = b.get("MessageData") or {}
    sender = g(h, "SystemID", "UUID")
    msg_ts = kts(g(h, "Timestamp"))
    base = {
        "msg_type": name,
        "system_id": sender,
        "msg_ts": msg_ts,
        "mode": g(h, "Mode"),
        "classification": g(b, "SecurityInformation", "Classification"),
        "schema_version": g(h, "SchemaVersion"),
        "subject_id": None, "x": None, "y": None, "alt_m": None,
        "produced_ms": produced_ms,
        "payload": text,
    }
    out = {"msg_raw": base}

    if name == "PositionReport":
        sid = g(md, "SystemID", "UUID")
        pos = g(md, "InertialState", "Position") or {}
        vel = g(md, "InertialState", "DomainVelocity") or {}
        course, speed = course_speed(vel.get("NorthSpeed"), vel.get("EastSpeed"))
        x, y, alt = deg(pos.get("Longitude")), deg(pos.get("Latitude")), f(pos.get("Altitude"))
        base.update(subject_id=sid, x=x, y=y, alt_m=alt)
        t = kts(pos.get("Timestamp")) or msg_ts
        common = {
            "x": x, "y": y, "alt_m": alt, "speed_mps": speed, "course_deg": course, "kind": "PLATFORM",
            "reporter_id": sender, "label": g(md, "SystemID", "DescriptiveLabel"),
            "identity": None, "environment": g(md, "CurrentOperatingDomain"), "produced_ms": produced_ms,
        }
        out["track_point"] = {"TRACKID": sid, "TIMESTAMP": t, **common}
        # A platform is an entity too: its own position goes into the same current table.
        out["entity_current"] = {"entity_id": sid, "last_ts": t, "status": None,
                                 "source_type": "SELF_REPORT", **common}
    elif name == "Entity":
        eid = g(md, "EntityID", "UUID")
        kin = g(md, "Kinematics") or {}
        fp = g(kin, "Position", "FixedPositionType", "FixedPoint") or {}
        vel = g(kin, "Velocity") or {}
        course, speed = course_speed(vel.get("NorthSpeed"), vel.get("EastSpeed"))
        x, y, alt = deg(fp.get("Longitude")), deg(fp.get("Latitude")), f(fp.get("Altitude"))
        t = kts(g(kin, "KinematicsTimeStamp")) or msg_ts
        base.update(subject_id=eid, x=x, y=y, alt_m=alt)
        common = {
            "x": x, "y": y, "alt_m": alt, "speed_mps": speed, "course_deg": course,
            "reporter_id": g(md, "Source", "SystemID", "UUID") or sender,
            "identity": g(md, "Identity", "Standard", "StandardIdentity"),
            "environment": g(md, "Identity", "Environment", "Environment"),
            "kind": "ENTITY", "label": g(md, "EntityID", "DescriptiveLabel"),
            "produced_ms": produced_ms,
        }
        if x is not None:
            out["track_point"] = {"TRACKID": eid, "TIMESTAMP": t, **common}
        out["entity_current"] = {
            "entity_id": eid, "last_ts": t, "status": g(md, "EntityStatus"),
            "source_type": g(md, "Source", "SourceType"), **common,
        }
    elif name == "EntityLost":
        eid = g(md, "EntityID", "UUID")
        base.update(subject_id=eid)
        out["entity_lost"] = {
            "entity_id": eid, "lost_ts": msg_ts, "last_observed_ts": kts(g(md, "LastObservationTime")),
            "reporter_id": g(md, "Source", "SystemID", "UUID") or sender, "produced_ms": produced_ms,
        }
    elif name == "SystemStatus":
        sid = g(md, "SystemID", "UUID")
        base.update(subject_id=sid)
        subs = md.get("SubsystemID") or []
        if isinstance(subs, dict):
            subs = [subs]
        out["system_current"] = {
            "system_id": sid, "label": g(md, "SystemID", "DescriptiveLabel"), "last_ts": msg_ts,
            "state": g(md, "SystemState"), "source": g(md, "Source"), "subsystem_count": len(subs),
            "produced_ms": produced_ms,
        }
    elif name == "SubsystemStatus":
        ssid = g(md, "SubsystemID", "UUID")
        base.update(subject_id=ssid)
        out["subsystem_current"] = {
            "subsystem_id": ssid, "system_id": sender, "label": g(md, "SubsystemID", "DescriptiveLabel"),
            "last_ts": msg_ts, "state": g(md, "SubsystemState"), "model": g(md, "About", "Model"),
            "produced_ms": produced_ms,
        }
    return out


if __name__ == "__main__":
    import sys
    for line in sys.stdin:
        if line.strip():
            print(json.dumps(flatten(line.strip())))
