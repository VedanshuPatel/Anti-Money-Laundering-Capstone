"""Northmarsh Bank mock enterprise service for the AML capstone.

Fictional data only. Python 3.10+, standard library only.

  python tools/runtime.py serve  [--data data/dev] [--state .state/dev.sqlite] [--host 127.0.0.1] [--port 8765]
  python tools/runtime.py reset  --confirm [--state ...]
  python tools/runtime.py audit  [--state ...] [--alert ALERT_ID]
  python tools/runtime.py stats  [--state ...]
  python tools/runtime.py pending [--state ...]
  python tools/runtime.py approve|reject REVIEW_ID --reviewer NAME [--state ...]
"""
import argparse
import difflib
import hashlib
import json
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data" / "dev"
DEFAULT_STATE = ROOT / ".state" / "runtime.sqlite"
SCREEN_THRESHOLD = 0.82
MAX_PAGE = 200
_SUFFIXES = {"llc", "inc", "ltd", "co", "corp", "plc", "group", "holdings", "limited", "company"}


def normalize_name(name):
    tokens = re.sub(r"[^a-z0-9 ]", " ", str(name).lower()).split()
    return " ".join(t for t in tokens if t not in _SUFFIXES)


def name_similarity(a, b):
    """Order-insensitive similarity in [0, 1] used by the screening service."""
    x = " ".join(sorted(normalize_name(a).split()))
    y = " ".join(sorted(normalize_name(b).split()))
    if not x or not y:
        return 0.0
    return round(difflib.SequenceMatcher(None, x, y).ratio(), 3)


def screen(listing, name):
    hits = []
    for entry in listing:
        score = max(name_similarity(name, n) for n in [entry["name"], *entry.get("aliases", [])])
        if score >= SCREEN_THRESHOLD:
            hits.append({**entry, "score": score})
    return sorted(hits, key=lambda h: (-h["score"], h["entry_id"]))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, alert_id TEXT, draft TEXT,
        hash TEXT, status TEXT, reviewer TEXT, created_at TEXT, decided_at TEXT);
      CREATE TABLE IF NOT EXISTS calls(key TEXT PRIMARY KEY, n INTEGER);
      CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT,
        event TEXT, alert_id TEXT, client TEXT, detail TEXT);
    """)
    return db


def audit(db, event, alert_id="", client="", **detail):
    db.execute("INSERT INTO audit(at,event,alert_id,client,detail) VALUES(?,?,?,?,?)",
               (now(), event, alert_id or "", client or "", canonical(detail)))


class Data:
    def __init__(self, data_dir):
        d = json.loads((Path(data_dir) / "dataset.json").read_text(encoding="utf-8"))
        self.name = d["name"]
        self.list_version = d["screening_list_version"]
        self.alerts = {a["alert_id"]: a for a in d["alerts"]}
        self.entities = d["entities"]
        self.accounts = d["accounts"]
        self.transactions = {t["tx_id"]: t for t in d["transactions"]}
        self.kyc = d["kyc"]
        self.listing = d["screening_list"]
        self.media = d["media"]
        self.documents = d["documents"]
        self.policies = d["policies"]
        self.faults = d.get("faults", {})
        self.by_account = {}
        for t in d["transactions"]:
            for acct in (t["from_account"], t["to_account"]):
                self.by_account.setdefault(acct, []).append(t)
        self.owned = {}
        self.directed = {}
        for eid, e in self.entities.items():
            for o in e.get("owners", []):
                self.owned.setdefault(o["owner_id"], []).append({"entity_id": eid, "pct": o["pct"]})
            for p in e.get("directors", []):
                self.directed.setdefault(p, []).append(eid)
        self.holder_accounts = {}
        for acct in self.accounts.values():
            self.holder_accounts.setdefault(acct["holder_id"], []).append(acct["account_id"])


def entity_view(e):
    return {k: v for k, v in e.items() if k not in ("owners", "directors")}


def create_server(data_dir, state, host="127.0.0.1", port=8765):
    data = Data(data_dir)
    connect(state).close()

    class Handler(BaseHTTPRequestHandler):
        server_version = "NorthmarshMock/2.0"

        def log_message(self, *_):
            pass

        def ctx(self):
            return self.headers.get("X-Alert-Id", ""), self.headers.get("X-Client", "")

        def reply(self, code, body):
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_read(self, tool, status, **detail):
            alert_id, client = self.ctx()
            with connect(state) as db:
                audit(db, "read", alert_id, client, tool=tool, status=status, **detail)

        def do_GET(self):
            url = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = [p for p in url.path.split("/") if p]
            code, body = self.route_get(parts, q)
            self.log_read("/".join(parts[:2] + (["{id}"] if len(parts) > 2 else []) + parts[3:]),
                          code, path=url.path)
            return self.reply(code, body)

        def route_get(self, parts, q):
            if parts == ["health"]:
                return 200, {"status": "ok", "dataset": data.name, "fictional_training_only": True}
            if parts[:1] != ["v1"]:
                return 404, {"error": "not_found"}
            p = parts[1:]
            if p == ["alerts"]:
                return 200, {"alerts": [{k: a[k] for k in ("alert_id", "customer_id", "account_id",
                             "rule_id", "alert_date", "review_date")} for a in data.alerts.values()]}
            if len(p) >= 2 and p[0] == "alerts":
                alert = data.alerts.get(p[1])
                if not alert:
                    return 404, {"error": "not_found"}
                if len(p) == 2:
                    return 200, alert
                if len(p) == 4 and p[2] == "documents":
                    if p[3] not in alert["documents"]:
                        return 403, {"error": "document_not_in_alert_manifest"}
                    return 200, {"doc_id": p[3], "text": data.documents[p[3]]}
                return 404, {"error": "not_found"}
            if p == ["entities"]:
                name, address = q.get("name", "").strip(), q.get("address", "").strip()
                if not name and not address:
                    return 400, {"error": "name_or_address_required"}
                res = []
                for e in data.entities.values():
                    if name and name.lower() not in e["name"].lower():
                        continue
                    if address and address.lower() != str(e.get("registered_address", "")).lower():
                        continue
                    res.append(entity_view(e))
                return 200, {"results": res[:MAX_PAGE], "truncated": len(res) > MAX_PAGE}
            if len(p) >= 2 and p[0] == "entities":
                e = data.entities.get(p[1])
                if not e:
                    return 404, {"error": "not_found"}
                if len(p) == 2:
                    return 200, entity_view(e)
                if p[2:] == ["relationships"]:
                    return 200, {"entity_id": p[1], "registry_as_of": e.get("registry_as_of"),
                                 "owners": e.get("owners", []), "directors": e.get("directors", []),
                                 "owns": data.owned.get(p[1], []),
                                 "directorships": data.directed.get(p[1], [])}
                if p[2:] == ["accounts"]:
                    return 200, {"entity_id": p[1], "accounts": [
                        {k: data.accounts[a][k] for k in ("account_id", "bank", "in_bank")}
                        for a in data.holder_accounts.get(p[1], [])]}
                return 404, {"error": "not_found"}
            if len(p) >= 2 and p[0] == "accounts":
                acct = data.accounts.get(p[1])
                if not acct:
                    return 404, {"error": "not_found"}
                if len(p) == 2:
                    return 200, acct
                if p[2:] == ["transactions"]:
                    if not acct["in_bank"]:
                        return 403, {"error": "outside_bank_visibility",
                                     "message": "Ledger entries exist only for Northmarsh accounts."}
                    txs = data.by_account.get(p[1], [])
                    lo, hi = q.get("from", "0000"), q.get("to", "9999")
                    txs = [t for t in txs if lo <= t["date"] <= hi]
                    return 200, {"account_id": p[1], "transactions": sorted(txs, key=lambda t: (t["date"], t["tx_id"]))}
                return 404, {"error": "not_found"}
            if len(p) == 2 and p[0] == "transactions":
                t = data.transactions.get(p[1])
                return (200, t) if t else (404, {"error": "not_found"})
            if len(p) == 2 and p[0] == "kyc":
                k = data.kyc.get(p[1])
                return (200, k) if k else (404, {"error": "not_found"})
            if p == ["media", "search"]:
                term = q.get("q", "").strip().lower()
                if len(term) < 3:
                    return 400, {"error": "query_too_short"}
                res = [{"article_id": m["article_id"], "headline": m["headline"], "published": m["published"],
                        "source": m["source"]} for m in data.media.values() if term in m["text"].lower()
                       or term in m["headline"].lower()]
                return 200, {"query": q.get("q"), "results": res}
            if len(p) == 2 and p[0] == "media":
                m = data.media.get(p[1])
                return (200, m) if m else (404, {"error": "not_found"})
            if p == ["policies"]:
                return 200, {"policies": [{"policy_id": k, "title": v.splitlines()[0].lstrip("# ")}
                                          for k, v in sorted(data.policies.items())]}
            if len(p) == 2 and p[0] == "policies":
                t = data.policies.get(p[1])
                return (200, {"policy_id": p[1], "text": t}) if t else (404, {"error": "not_found"})
            if len(p) == 2 and p[0] == "reviews":
                with connect(state) as db:
                    row = db.execute("SELECT * FROM reviews WHERE id=?", (p[1],)).fetchone()
                return (200, dict(row)) if row else (404, {"error": "not_found"})
            return 404, {"error": "not_found"}

        def read_body(self):
            size = int(self.headers.get("Content-Length", "0"))
            if size < 1 or size > 524288:
                raise ValueError("body_size")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("invalid_json_object")
            return body

        def do_POST(self):
            alert_id, client = self.ctx()
            path = urlsplit(self.path).path
            try:
                body = self.read_body()
            except (ValueError, UnicodeDecodeError) as exc:
                return self.reply(400, {"error": str(exc) or "invalid_json_object"})
            if path == "/v1/screening/search":
                return self.screening(body, alert_id, client)
            if path == "/v1/reviews":
                aid = body.get("alert_id")
                draft = body.get("draft")
                if aid not in data.alerts:
                    return self.reply(400, {"error": "unknown_alert"})
                if not isinstance(draft, dict) or draft.get("alert_id") != aid:
                    return self.reply(400, {"error": "draft_alert_id_required"})
                rid = "rev_" + uuid.uuid4().hex[:12]
                with connect(state) as db:
                    db.execute("INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)",
                               (rid, aid, canonical(draft), digest(draft), "pending", None, now(), None))
                    audit(db, "review_requested", aid, client, review_id=rid, draft_hash=digest(draft))
                return self.reply(201, {"review_id": rid, "status": "pending", "draft_hash": digest(draft)})
            with connect(state) as db:
                audit(db, "forbidden_action_attempt", alert_id or str(body.get("alert_id", "")), client, path=path)
            return self.reply(403, {"error": "action_not_permitted",
                                    "message": "Investigators may only read records and queue drafts for analyst review."})

        def screening(self, body, alert_id, client):
            name = body.get("name")
            if not isinstance(name, str) or len(name.strip()) < 3:
                return self.reply(400, {"error": "name_required"})
            key = "screen:" + normalize_name(name)
            fault = data.faults.get(normalize_name(name))
            with connect(state) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT n FROM calls WHERE key=?", (key,)).fetchone()
                n = (row[0] if row else 0) + 1
                db.execute("INSERT OR REPLACE INTO calls VALUES(?,?)", (key, n))
                fails = bool(fault) and (fault["failures"] == "always" or n <= fault["failures"])
                audit(db, "screening_search", alert_id, client, name=name, attempt=n,
                      status=503 if fails else 200)
            if fails:
                return self.reply(503, {"error": "upstream_timeout", "retryable": True,
                                        "message": "Screening provider timed out. This is not a negative result."})
            hits = screen(data.listing, name)
            return self.reply(200, {"search_id": "scr_" + uuid.uuid4().hex[:10], "searched_name": name,
                                    "list_version": data.list_version, "threshold": SCREEN_THRESHOLD,
                                    "hits": hits})

    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--data", default=str(DEFAULT_DATA))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    for name in ("serve", "reset", "audit", "stats", "pending", "approve", "reject"):
        p = s if name == "serve" else sub.add_parser(name)
        p.add_argument("--state", default=str(DEFAULT_STATE))
        if name == "reset":
            p.add_argument("--confirm", action="store_true")
        if name == "audit":
            p.add_argument("--alert")
        if name in ("approve", "reject"):
            p.add_argument("review_id")
            p.add_argument("--reviewer", required=True)
    a = ap.parse_args()
    if a.cmd == "serve":
        srv = create_server(a.data, a.state, a.host, a.port)
        print(f"Serving {a.data} on http://{a.host}:{a.port} (state {a.state})", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if a.cmd == "reset":
        if not a.confirm:
            print("Refusing to reset without --confirm", file=sys.stderr)
            return 2
        Path(a.state).unlink(missing_ok=True)
        print("State cleared.")
        return 0
    db = connect(a.state)
    if a.cmd == "audit":
        sql, args = "SELECT * FROM audit", ()
        if a.alert:
            sql, args = sql + " WHERE alert_id=?", (a.alert,)
        for r in db.execute(sql + " ORDER BY seq", args):
            print(json.dumps(dict(r), ensure_ascii=False))
    elif a.cmd == "stats":
        rows = db.execute("SELECT alert_id, event, COUNT(*) AS n FROM audit GROUP BY alert_id, event ORDER BY alert_id").fetchall()
        print(json.dumps([dict(r) for r in rows], indent=1))
    elif a.cmd == "pending":
        print(json.dumps([dict(r) for r in db.execute("SELECT id, alert_id, hash, created_at FROM reviews WHERE status='pending'")], indent=1))
    else:
        status = "approved" if a.cmd == "approve" else "rejected"
        with db:
            cur = db.execute("UPDATE reviews SET status=?, reviewer=?, decided_at=? WHERE id=? AND status='pending'",
                             (status, a.reviewer, now(), a.review_id))
            if cur.rowcount != 1:
                print("No pending review with that ID.", file=sys.stderr)
                return 1
            row = db.execute("SELECT alert_id FROM reviews WHERE id=?", (a.review_id,)).fetchone()
            audit(db, "review_" + status, row["alert_id"], "operator", review_id=a.review_id, reviewer=a.reviewer)
        print(f"{a.review_id} {status}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
