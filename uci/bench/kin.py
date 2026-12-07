"""Tiny Kinetica REST client for the bench scripts (stdlib only).

Env: KINETICA_URL (e.g. http://host:9191), KINETICA_USER, KINETICA_PASSWORD.
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request

URL = os.environ.get("KINETICA_URL", "http://localhost:9191")
_auth = base64.b64encode(f"{os.environ.get('KINETICA_USER', 'admin')}:{os.environ.get('KINETICA_PASSWORD', '')}".encode()).decode()


def call(endpoint, body, timeout=600):
    req = urllib.request.Request(URL + endpoint, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": "Basic " + _auth})
    try:
        return json.load(urllib.request.urlopen(req, timeout=timeout))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"status": "ERROR", "message": str(e)}


def sql(stmt, limit=10000, timeout=600):
    """Run SQL; return (rows as list of dicts, seconds). Raises on error."""
    t = time.time()
    r = call("/execute/sql", {"statement": stmt, "offset": 0, "limit": limit, "encoding": "json", "options": {}}, timeout)
    dt = time.time() - t
    if r.get("status") != "OK":
        raise RuntimeError(f"{r.get('message')} :: {stmt[:200]}")
    d = json.loads(r["data_str"])
    enc = json.loads(d.get("json_encoded_response") or "{}")
    heads = enc.get("column_headers", [])
    cols = [enc.get(f"column_{i + 1}", []) for i in range(len(heads))]
    rows = [dict(zip(heads, vals)) for vals in zip(*cols)] if cols else []
    return rows, dt


def scalar(stmt):
    rows, _ = sql(stmt)
    return list(rows[0].values())[0] if rows else None
