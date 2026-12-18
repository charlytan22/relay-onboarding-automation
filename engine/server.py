"""Loopback only. Stateless inference plus a short-lived synthetic operations ledger."""

import csv
import io
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .semantic import Model
else:
    from semantic import Model

HOME = Path(os.getenv("RELAY_HOME", Path(__file__).resolve().parents[1] / ".runtime")).resolve()
PORT = int(os.getenv("RELAY_PORT", "5693"))
ID = re.compile(r"[A-Za-z0-9_-]{1,72}")


def ensure(condition, reason):
    if not condition:
        raise ValueError(reason)


def roster(payload):
    raw = payload.get("csv", "")
    ensure(isinstance(raw, str) and len(raw) < 64000, "CSV size limit")
    rows = csv.DictReader(io.StringIO(raw.lstrip("\ufeff"), newline=""), strict=True)
    ensure(rows.fieldnames == ["employee_id", "status"], "Use employee_id,status headers")
    seen = set()
    duplicates = []
    invalid = []
    active = 0
    for i, r in enumerate(rows, 2):
        person = (r.get("employee_id") or "").strip()
        status = (r.get("status") or "").strip().lower()
        if not ID.fullmatch(person) or status not in ("active", "inactive") or None in r:
            invalid.append(i)
        elif person in seen:
            duplicates.append(i)
        else:
            seen.add(person)
            active += int(status == "active")
    return dict(
        active=active, unique_people=len(seen), duplicate_rows=duplicates, invalid_rows=invalid
    )


@contextmanager
def db():
    c = sqlite3.connect(HOME / "relay.sqlite", timeout=8)
    try:
        with c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS ledger (scope TEXT, mid TEXT, value TEXT, created INTEGER, PRIMARY KEY(scope,mid))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS outbox (scope TEXT, mid TEXT, preview TEXT, PRIMARY KEY(scope,mid))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS sessions (scope TEXT PRIMARY KEY, created INTEGER)"
            )
            yield c
    finally:
        c.close()


def new_scope():
    key = uuid.uuid4().hex
    with db() as c:
        c.execute("DELETE FROM sessions WHERE created < ?", (time.time() - 86400,))
        for table in ["ledger", "outbox"]:
            c.execute(f"DELETE FROM {table} WHERE scope NOT IN (SELECT scope FROM sessions)")
        c.execute("INSERT INTO sessions VALUES (?,?)", (key, int(time.time())))
    return {"scope": key}


def clean_case(r):
    keys = [
        "message_id",
        "thread_id",
        "client_id",
        "category",
        "reported_count",
        "expected_count",
        "reason",
        "queue",
        "similarity",
        "decision",
    ]
    ensure(isinstance(r, dict) and all(k in r for k in keys[:8]), "Invalid case")
    ensure(r["queue"] in ("review", "benefits", "onboarding", "payroll"), "Invalid queue")
    for k in ["message_id", "thread_id", "category", "reason", "queue"]:
        ensure(isinstance(r[k], str) and ID.fullmatch(r[k]), "Invalid field")
    ensure(r["client_id"] in ("ACME", "BIRCH", ""), "Demo clients only")
    for k in ["reported_count", "expected_count"]:
        ensure(r[k] is None or type(r[k]) is int and 0 < r[k] <= 999999, "Invalid count")
    ensure(type(r.get("similarity")) in (float, int, type(None)), "Invalid score")
    ensure(re.fullmatch("[a-z ]{0,32}", r.get("decision", "")), "Invalid decision")
    return {k: r.get(k) for k in keys}


def ledger(data):
    """Commit a case and its preview together. Replaying the same ID is a no-op."""
    scope = data.get("scope", "")
    incoming = data.get("cases", [])
    ensure(isinstance(incoming, list) and len(incoming) <= 100, "Invalid case batch")
    inserted = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        ensure(
            c.execute(
                "SELECT 1 FROM sessions WHERE scope=? AND created>=?",
                (scope, int(time.time()) - 86400),
            ).fetchone(),
            "Session missing",
        )
        for item in incoming:
            r = clean_case(item)
            mid = r["message_id"]
            changed = c.execute(
                "INSERT OR IGNORE INTO ledger VALUES (?,?,?,?)",
                (scope, mid, json.dumps(r), int(time.time())),
            ).rowcount
            if changed:
                parts = [mid, r["client_id"] or "Unmatched", r["queue"], r["reason"]]
                if r["category"] == "onboarding":
                    parts.extend(
                        [
                            f"Reported {r['reported_count'] or '?'}",
                            f"Tracker {r['expected_count'] or '?'}",
                        ]
                    )
                c.execute("INSERT INTO outbox VALUES (?,?,?)", (scope, mid, " | ".join(parts)))
                inserted += 1
        rows = [
            json.loads(v)
            for (v,) in c.execute(
                "SELECT value FROM ledger WHERE scope=? ORDER BY rowid", (scope,)
            )
        ]
        alerts = [
            v
            for (v,) in c.execute(
                "SELECT preview FROM outbox WHERE scope=? ORDER BY rowid", (scope,)
            )
        ]
    return dict(
        scope=scope,
        inserted=inserted,
        skipped=len(incoming) - inserted,
        cases=rows,
        previews=alerts,
    )


def dispatch(model, path, payload):
    ensure(isinstance(payload, dict), "JSON object required")
    if path == "/v1/session":
        return new_scope()
    if path == "/v1/ledger":
        return ledger(payload)
    if path == "/v1/roster":
        return roster(payload)
    if path == "/v1/classify":
        s = payload.get("text", "")
        ensure(isinstance(s, str) and 0 < len(s) <= 8000, "Text length outside limits")
        return model.classify(s)
    if path == "/v1/search":
        query = payload.get("question", "").strip()
        records = payload.get("sources", [])
        tenant = payload.get("client_id")
        ensure(tenant in ("ACME", "BIRCH"), "Unsupported demo tenant")
        ensure(
            1 <= len(query) <= 300 and isinstance(records, list) and len(records) <= 40,
            "Invalid search",
        )
        # Filter the supplied synthetic context before embedding. Production requires an authenticated tenant.
        allowed = [
            {k: r[k] for k in ["source", "title", "text"]}
            for r in records
            if r["client_id"] == tenant
        ]
        ranked = model.search(query, allowed)
        best = ranked[0] if ranked and ranked[0]["similarity"] >= 0.36 else None
        return dict(
            question=query,
            client_id=tenant,
            eligible=len(allowed),
            excluded=len(records) - len(allowed),
            answer=best["text"] if best else "Insufficient evidence. Ask the case owner.",
            citation=best["source"] if best else None,
            score=ranked[0]["similarity"] if ranked else None,
        )
    raise ValueError("Unknown route")


class Handler(BaseHTTPRequestHandler):
    server_version = "Relay/1.0"

    def log_message(self, *args):
        pass

    def reply(self, status, obj):
        raw = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def valid(self):
        return self.headers.get("Host") in (
            f"127.0.0.1:{PORT}",
            f"localhost:{PORT}",
        ) and not self.headers.get("Origin")

    def do_GET(self):
        if self.path == "/health" and self.valid():
            return self.reply(
                200,
                {"status": "ok", "service": "Relay", "model": "MiniLM-L6-v2", "version": "1.0"},
            )
        self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if not self.valid() or self.headers.get_content_type() != "application/json":
            return self.reply(
                403, {"error": "Use the local server directly with application/json."}
            )
        try:
            size = int(self.headers.get("Content-Length", "0"))
            ensure(1 <= size <= 131072, "Payload size outside limits")
            body = json.loads(self.rfile.read(size))
            response = dispatch(self.server.model, urlsplit(self.path).path, body)
            self.reply(200, response)
        except (ValueError, TypeError, KeyError, AttributeError, csv.Error):
            self.reply(400, {"error": "Invalid synthetic input, context, or request."})
        except Exception as exc:
            print("Relay error:", type(exc).__name__, flush=True)
            self.reply(500, {"error": "Local processor unavailable. Review manually."})


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server:
        server.model = Model(HOME / "model")
        print(f"Relay ready at http://127.0.0.1:{PORT}/health", flush=True)
        server.serve_forever()
