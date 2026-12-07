"""Minimal Kinetica REST client (standard library only).

Settings come from environment variables:
    KINETICA_URL       default http://localhost:9191
    KINETICA_USER      default admin
    KINETICA_PASSWORD  default empty
    TFD_SCHEMA         default track_fusion  (the SQL files use track_fusion;
                       it is replaced with this name before running)
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request

URL = os.environ.get("KINETICA_URL", "http://localhost:9191").rstrip("/")
USER = os.environ.get("KINETICA_USER", "admin")
PASSWORD = os.environ.get("KINETICA_PASSWORD", "")
SCHEMA = os.environ.get("TFD_SCHEMA", "track_fusion")


class KineticaError(RuntimeError):
    pass


def _post(endpoint, body, timeout=900):
    data = body if isinstance(body, (bytes, str)) else json.dumps(body)
    if isinstance(data, str):
        data = data.encode()
    headers = {"Content-Type": "application/json"}
    if USER:
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    req = urllib.request.Request(URL + endpoint, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            resp = json.loads(e.read())
        except ValueError:
            raise KineticaError(f"HTTP {e.code} from {endpoint}") from None
    if resp.get("status") != "OK":
        raise KineticaError(resp.get("message", "unknown error"))
    return resp


def with_schema(text):
    """Swap the schema name used in the SQL files for TFD_SCHEMA."""
    return re.sub(r"\btrack_fusion\b", SCHEMA, text) if SCHEMA != "track_fusion" else text


def sql(statement, limit=1000000):
    """Run one SQL statement. Returns (headers, rows) for queries, else (None, count_affected)."""
    resp = _post("/execute/sql", {"statement": with_schema(statement), "offset": 0, "limit": limit,
                                  "encoding": "json", "options": {}})
    data = json.loads(resp["data_str"])
    enc = data.get("json_encoded_response") or ""
    if enc:
        j = json.loads(enc)
        headers = j.get("column_headers") or []
        if headers and headers != ["dummy"]:
            cols = [j[f"column_{i + 1}"] for i in range(len(headers))]
            return headers, [list(r) for r in zip(*cols)]
    return None, data.get("count_affected", 0)


def insert_json(table, records):
    """Insert a list of dicts into schema.table. Returns the inserted count."""
    resp = _post(f"/insert/records/json?table_name={SCHEMA}.{table}", json.dumps(records))
    d = resp["data"] if isinstance(resp.get("data"), dict) else json.loads(resp["data_str"])
    return d.get("count_inserted", 0)


def split_statements(text):
    """Split a .sql file into (leading_comment, statement) pairs on ';' outside quotes."""
    out, buf, comment, quote = [], [], [], None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
        elif c in ("'", '"'):
            quote = c
            buf.append(c)
        elif text.startswith("--", i):
            j = text.find("\n", i)
            j = len(text) if j < 0 else j
            if not "".join(buf).strip():
                comment.append(text[i + 2:j].strip())
            i = j
            continue
        elif c == "\n" and text.startswith("\n\n", i) and not "".join(buf).strip():
            comment = []  # a blank line ends a comment block that isn't attached to a statement
            buf.append(c)
        elif c == ";":
            stmt = "".join(buf).strip()
            if stmt:
                out.append(("\n".join(comment).strip(), stmt))
            buf, comment = [], []
        else:
            buf.append(c)
        i += 1
    stmt = "".join(buf).strip()
    if stmt:
        out.append(("\n".join(comment).strip(), stmt))
    return out


def format_table(headers, rows, max_rows=60):
    def fmt(v):
        if isinstance(v, float):
            return f"{v:.4g}" if abs(v) < 1e6 else f"{v:.0f}"
        return "" if v is None else str(v)

    rows = [[fmt(v) for v in r] for r in rows[:max_rows]]
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(headers, widths)),
             "  ".join("-" * w for w in widths)]
    lines += ["  ".join(v.ljust(w) for v, w in zip(r, widths)) for r in rows]
    return "\n".join(lines)
