"""Validate one-message-per-line UCI XML against the UCI XSD.

    python3 validate_xml.py <path/to/UCI_MessageDefinitions_v2_6_0.xsd> messages.xml

Exits non-zero if any message fails; prints counts per message type.
"""
import collections
import sys

from lxml import etree

xsd_path, msgs_path = sys.argv[1], sys.argv[2]
schema = etree.XMLSchema(etree.parse(xsd_path))
ok = collections.Counter()
bad = collections.Counter()
for n, line in enumerate(open(msgs_path, "rb"), 1):
    line = line.strip()
    if not line:
        continue
    doc = etree.fromstring(line)
    name = etree.QName(doc).localname
    if schema.validate(doc):
        ok[name] += 1
    else:
        bad[name] += 1
        if sum(bad.values()) <= 5:
            print(f"line {n} {name}: {schema.error_log.last_error}")
for name in sorted(set(ok) | set(bad)):
    print(f"{name:20s} valid={ok[name]} invalid={bad[name]}")
sys.exit(1 if bad else 0)
