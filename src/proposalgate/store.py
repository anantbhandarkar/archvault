"""Versioned asset store on SQLite: versions, lifecycle, roles, links, tokens and an append-only audit log.

Domain-neutral. A `Domain` (see domain.py) says which asset kinds exist and how to check them.
Safety rules that hold for every domain:
- a version body never changes and no version is deleted (SQLite triggers);
- every allowed or denied action writes one row to a hash-chained, append-only audit log;
- a principal acts only inside its scopes and domains;
- only the approve scope can approve, and the author of a version cannot approve it;
- approval of a rule-checked kind is blocked by a violation with a blocking severity.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from .domain import RULE_KIND, Domain

ROLE_SCOPES = {
    "reader": frozenset({"read"}),
    "proposer": frozenset({"read", "propose"}),
    "approver": frozenset({"read", "propose", "approve"}),
}
STATES = ("draft", "in_review", "approved", "deprecated")
# (from, to) -> scope needed
TRANSITIONS = {
    ("draft", "in_review"): "propose",
    ("in_review", "approved"): "approve",
    ("in_review", "draft"): "approve",  # reject back to draft
    ("approved", "deprecated"): "approve",
}


class AccessDenied(Exception):
    pass


class LifecycleError(Exception):
    pass


class NotFound(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    scopes: frozenset[str] = field(default_factory=frozenset)
    domains: frozenset[str] = frozenset({"*"})

    @staticmethod
    def of(name: str, role: str, domains: Iterable[str] = ("*",), scopes: Iterable[str] | None = None) -> "Principal":
        if role not in ROLE_SCOPES:
            raise ValueError(f"unknown role {role!r}")
        sc = frozenset(scopes) if scopes is not None else ROLE_SCOPES[role]
        if not sc <= ROLE_SCOPES[role]:
            raise ValueError(f"scopes {set(sc)} exceed role {role}")
        doms = frozenset(domains)
        if any("," in d for d in doms):
            raise ValueError("a domain name must not contain a comma (tokens store domains as a comma list)")
        return Principal(name, role, sc, doms)

    def can_see(self, domain: str) -> bool:
        return "*" in self.domains or domain in self.domains


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def canonical(body: Any) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS artifacts (
  artifact_id TEXT NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL, domain TEXT NOT NULL,
  state TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL, created_by TEXT NOT NULL,
  created_at TEXT NOT NULL, based_on INTEGER, rationale TEXT,
  PRIMARY KEY (artifact_id, version));
CREATE TRIGGER IF NOT EXISTS artifacts_body_immutable BEFORE UPDATE OF body, sha256, kind, domain, created_by ON artifacts
BEGIN SELECT RAISE(ABORT, 'artifact versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS artifacts_no_delete BEFORE DELETE ON artifacts
BEGIN SELECT RAISE(ABORT, 'artifacts cannot be deleted; deprecate instead'); END;
CREATE TABLE IF NOT EXISTS links (
  src_id TEXT NOT NULL, src_version INTEGER NOT NULL, dst_id TEXT NOT NULL, dst_version INTEGER,
  relation TEXT NOT NULL, PRIMARY KEY (src_id, src_version, dst_id, relation));
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT, outcome TEXT NOT NULL, detail TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TABLE IF NOT EXISTS tokens (
  token_sha256 TEXT PRIMARY KEY, principal TEXT NOT NULL, role TEXT NOT NULL, scopes TEXT NOT NULL,
  domains TEXT NOT NULL, created_at TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
"""


def verify_audit_chain(db: sqlite3.Connection) -> tuple[bool, int | None]:
    """Recompute every audit hash. Returns (True, None) or (False, first bad seq)."""
    prev = "0" * 64
    for r in db.execute("SELECT * FROM audit ORDER BY seq"):
        h = _sha("|".join([prev, r["ts"], r["actor"], r["role"], r["action"], r["target"] or "", r["outcome"], r["detail"]]))
        if r["prev_hash"] != prev or r["hash"] != h:
            return False, r["seq"]
        prev = r["hash"]
    return True, None


class Store:
    def __init__(self, path: str = ":memory:", domain: Domain | None = None):
        if domain is None:
            raise ValueError("a Store needs a Domain")
        self.path = path
        self.domain = domain
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL") if path != ":memory:" else None
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(SCHEMA_SQL)

    def copy_to(self, path: str) -> "Store":
        """Consistent snapshot through the SQLite backup API (a plain file copy can miss WAL pages)."""
        dst = sqlite3.connect(path)
        with self._lock:
            self.db.backup(dst)
        dst.close()
        return self.__class__(path, domain=self.domain)

    # ---------- audit ----------
    def audit(self, actor: Principal | str, action: str, target: str | None, outcome: str, detail: dict | None = None) -> int:
        name, role = (actor.name, actor.role) if isinstance(actor, Principal) else (actor, "system")
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                row = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
                prev = row["hash"] if row else "0" * 64
                ts = _now()
                d = canonical(detail or {})
                h = _sha("|".join([prev, ts, name, role, action, target or "", outcome, d]))
                cur = self.db.execute(
                    "INSERT INTO audit (ts, actor, role, action, target, outcome, detail, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?,?)",
                    (ts, name, role, action, target, outcome, d, prev, h))
                self.db.execute("COMMIT")
                return cur.lastrowid
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def audit_rows(self, action_prefix: str = "") -> list[dict]:
        rows = self.db.execute("SELECT * FROM audit WHERE action LIKE ? ORDER BY seq", (action_prefix + "%",)).fetchall()
        return [dict(r) | {"detail": json.loads(r["detail"])} for r in rows]

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        return verify_audit_chain(self.db)

    # ---------- authz helpers ----------
    def _need(self, p: Principal, scope: str, action: str, target: str | None) -> None:
        if scope not in p.scopes:
            self.audit(p, action, target, "denied", {"reason": f"missing scope {scope}"})
            raise AccessDenied(f"{p.name} ({p.role}) lacks scope '{scope}' for {action}")

    def _row(self, artifact_id: str, version: int | None) -> sqlite3.Row:
        if version is None:
            r = self.db.execute("SELECT * FROM artifacts WHERE artifact_id=? ORDER BY version DESC LIMIT 1", (artifact_id,)).fetchone()
        else:
            r = self.db.execute("SELECT * FROM artifacts WHERE artifact_id=? AND version=?", (artifact_id, version)).fetchone()
        if r is None:
            raise NotFound(f"{artifact_id}@{version if version is not None else 'latest'} not found")
        return r

    @staticmethod
    def _out(r: sqlite3.Row) -> dict:
        return {"artifact_id": r["artifact_id"], "version": r["version"], "kind": r["kind"], "domain": r["domain"],
                "state": r["state"], "sha256": r["sha256"], "created_by": r["created_by"], "created_at": r["created_at"],
                "based_on": r["based_on"], "rationale": r["rationale"], "body": json.loads(r["body"])}

    # ---------- rules ----------
    def active_rules(self) -> list[dict]:
        """Latest approved version of every rule asset, plus each bundled rule that no approver has governed yet.

        A bundled rule drops out only when an all-domain approver approved or deprecated a version with
        the same id. Approving one unrelated rule never switches off the other bundled rules, and a
        draft with a bundled rule's id changes nothing.
        """
        rows = self.db.execute(
            "SELECT body FROM artifacts a WHERE kind=? AND state='approved' AND version = "
            "(SELECT MAX(version) FROM artifacts b WHERE b.artifact_id=a.artifact_id AND b.state='approved')",
            (RULE_KIND,)).fetchall()
        governed = {r["artifact_id"] for r in self.db.execute(
            "SELECT DISTINCT artifact_id FROM artifacts WHERE kind=? AND state IN ('approved','deprecated')", (RULE_KIND,))}
        active = [b for b in self.domain.bundled_rules() if b["unique-id"] not in governed]
        return active + [json.loads(r["body"]) for r in rows]

    # ---------- writes ----------
    def create(self, p: Principal, artifact_id: str, kind: str, domain: str, body: dict,
               links: Iterable[tuple[str, int | None, str]] = (), rationale: str = "", version: int | None = None,
               expect_latest: int | None = None) -> dict:
        """Add a version in state draft. expect_latest: fail unless the latest version is exactly this one
        (checked in the same write transaction, so two proposals cannot both land on one base)."""
        target = f"{artifact_id}@new"
        self._need(p, "propose", "artifact.create", target)
        if kind not in self.domain.kinds:
            raise ValueError(f"unknown kind {kind}")
        if not p.can_see(domain):
            self.audit(p, "artifact.create", target, "denied", {"reason": f"domain {domain} not allowed"})
            raise AccessDenied(f"{p.name} cannot write domain {domain}")
        v = self.domain.validate(kind, body, self.active_rules())
        if not v["schema_valid"]:
            self.audit(p, "artifact.create", target, "rejected", {"schema_errors": v["schema_errors"][:5]})
            raise LifecycleError(f"schema errors: {v['schema_errors'][:3]}")
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                last = self.db.execute("SELECT MAX(version) m, MAX(domain) d, MAX(kind) k FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
                if last["m"] is not None and (last["d"] != domain or last["k"] != kind):
                    raise LifecycleError("a new version must keep the kind and domain of the artifact")
                if expect_latest is not None and last["m"] != expect_latest:
                    raise LifecycleError(f"base_version {expect_latest} is stale; latest is {last['m']}")
                ver = version or (last["m"] or 0) + 1
                based_on = last["m"]
                text = canonical(body)
                self.db.execute(
                    "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (artifact_id, ver, kind, domain, "draft", text, _sha(text), p.name, _now(), based_on, rationale))
                for dst_id, dst_ver, rel in links:
                    self.db.execute("INSERT OR IGNORE INTO links VALUES (?,?,?,?,?)", (artifact_id, ver, dst_id, dst_ver, rel))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        self.audit(p, "artifact.create", f"{artifact_id}@{ver}", "ok", {"kind": kind, "domain": domain, "violations": len(v["violations"])})
        return self.get(p, artifact_id, ver, audit=False)

    def transition(self, p: Principal, artifact_id: str, version: int, to_state: str, note: str = "") -> dict:
        target = f"{artifact_id}@{version}"
        r = self._row(artifact_id, version)
        if not p.can_see(r["domain"]):
            # Same answer as a missing version: do not confirm that it exists or show its state.
            self.audit(p, f"artifact.{to_state}", target, "denied", {"reason": "domain"})
            raise NotFound(f"{target} not found")
        key = (r["state"], to_state)
        if key not in TRANSITIONS:
            self.audit(p, f"artifact.{to_state}", target, "rejected", {"reason": f"illegal transition {key}"})
            raise LifecycleError(f"illegal transition {r['state']} -> {to_state}")
        self._need(p, TRANSITIONS[key], f"artifact.{to_state}", target)
        if r["kind"] == RULE_KIND and to_state in ("approved", "deprecated") and "*" not in p.domains:
            # Approved rules apply to every domain, so only an approver over all domains can turn one on or off.
            self.audit(p, f"artifact.{to_state}", target, "denied", {"reason": "rule assets need an all-domain approver"})
            raise AccessDenied("changing which rules are active needs an approver for all domains")
        if to_state == "approved" and r["created_by"] == p.name:
            self.audit(p, "artifact.approved", target, "denied", {"reason": "four-eyes: author cannot approve"})
            raise AccessDenied("the author of a version cannot approve it")
        # The rule check and the state change run in one write transaction: a rule that lands in
        # between, or a parallel decision on the same version, cannot slip past the check.
        problem: tuple[dict, Exception] | None = None
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if to_state == "approved":
                    problem = self._approval_problem(r)
                if problem is None:
                    cur = self.db.execute("UPDATE artifacts SET state=? WHERE artifact_id=? AND version=? AND state=?",
                                          (to_state, artifact_id, version, r["state"]))
                    if cur.rowcount != 1:
                        problem = ({"reason": "state changed during the decision"},
                                   LifecycleError(f"{target} changed state during this decision; read it again"))
                self.db.execute("ROLLBACK" if problem else "COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        if problem:
            self.audit(p, f"artifact.{to_state}", target, "rejected", problem[0])
            raise problem[1]
        self.audit(p, f"artifact.{to_state}", target, "ok", {"from": r["state"], "note": note})
        return self.get(p, artifact_id, version, audit=False)

    def _approval_problem(self, r: sqlite3.Row) -> tuple[dict, Exception] | None:
        """Why this version cannot be approved now, or None. Runs inside the approval transaction."""
        if r["kind"] not in self.domain.rule_checked_kinds:
            return None
        v = self.domain.validate(r["kind"], json.loads(r["body"]), self.active_rules())
        if not v["schema_valid"]:
            # The schema can get stricter after a version was written. An invalid body skips the rules, so block it.
            return {"schema_errors": v["schema_errors"][:5]}, LifecycleError("schema errors block approval")
        blocking = self.domain.blocking(v["violations"])
        if blocking:
            return ({"blocking": [x["rule_id"] for x in blocking]},
                    LifecycleError(f"{len(blocking)} high/critical violations block approval"))
        return None

    # ---------- reads ----------
    def get(self, p: Principal, artifact_id: str, version: int | None = None, audit: bool = True) -> dict:
        target = f"{artifact_id}@{version if version is not None else 'latest'}"
        self._need(p, "read", "artifact.read", target)
        r = self._row(artifact_id, version)
        if not p.can_see(r["domain"]):
            self.audit(p, "artifact.read", target, "denied", {"reason": f"domain {r['domain']} not allowed"})
            # Same message as a missing artifact: do not confirm that it exists.
            raise NotFound(f"{target} not found")
        if audit:
            self.audit(p, "artifact.read", f"{artifact_id}@{r['version']}", "ok")
        return self._out(r)

    def versions(self, p: Principal, artifact_id: str) -> list[dict]:
        self._need(p, "read", "artifact.versions", artifact_id)
        rows = self.db.execute("SELECT * FROM artifacts WHERE artifact_id=? ORDER BY version", (artifact_id,)).fetchall()
        return [{k: v for k, v in self._out(r).items() if k != "body"} for r in rows if p.can_see(r["domain"])]

    def search(self, p: Principal, kind: str | None = None, query: str = "", states: Iterable[str] = STATES,
               limit: int = 20, where: Callable[[dict], bool] | None = None) -> list[dict]:
        """Latest version of each asset whose id or search text holds any query word.
        `where` is an optional extra filter on the body."""
        self._need(p, "read", "artifact.search", kind)
        sql = ("SELECT * FROM artifacts a WHERE version=(SELECT MAX(version) FROM artifacts b WHERE b.artifact_id=a.artifact_id) ")
        args: list[Any] = []
        if kind:
            sql += "AND kind=? "
            args.append(kind)
        rows = self.db.execute(sql + "ORDER BY artifact_id", args).fetchall()
        q = [w for w in query.lower().split() if w]
        out = []
        for r in rows:
            if r["state"] not in states or not p.can_see(r["domain"]):
                continue
            body = json.loads(r["body"])
            hay = (r["artifact_id"] + " " + self.domain.search_text(body)).lower()
            if q and not any(w in hay for w in q):
                continue
            if where is not None and not where(body):
                continue
            out.append(self._out(r))
            if len(out) >= limit:
                break
        return out

    def links_of(self, p: Principal, artifact_id: str, version: int) -> list[dict]:
        self.get(p, artifact_id, version, audit=False)
        rows = self.db.execute(
            "SELECT l.*, (SELECT domain FROM artifacts a WHERE a.artifact_id=l.dst_id LIMIT 1) AS dst_domain "
            "FROM links l WHERE src_id=? AND src_version=?", (artifact_id, version)).fetchall()
        # A link must not reveal the id of an asset in a domain the caller cannot see.
        return [{k: r[k] for k in r.keys() if k != "dst_domain"} for r in rows
                if r["dst_domain"] is None or p.can_see(r["dst_domain"])]

    def dependents_of(self, artifact_id: str) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM links WHERE dst_id=?", (artifact_id,))]

    def validate_version(self, p: Principal, artifact_id: str, version: int | None) -> dict:
        a = self.get(p, artifact_id, version, audit=False)
        res = self.domain.validate(a["kind"], a["body"], self.active_rules())
        return {"artifact_id": a["artifact_id"], "version": a["version"], **res}

    # ---------- tokens ----------
    def issue_token(self, admin: Principal | str, principal: str, role: str, scopes: Iterable[str], domains: Iterable[str]) -> str:
        pr = Principal.of(principal, role, domains, scopes)  # validates scope <= role
        raw = self.domain.token_prefix + secrets.token_urlsafe(24)
        self.db.execute("INSERT INTO tokens VALUES (?,?,?,?,?,?,0)",
                        (_sha(raw), pr.name, pr.role, ",".join(sorted(pr.scopes)), ",".join(sorted(pr.domains)), _now()))
        self.audit(admin, "token.issue", principal, "ok", {"role": role, "scopes": sorted(pr.scopes), "domains": sorted(pr.domains)})
        return raw

    def revoke_token(self, admin: Principal | str, raw: str) -> bool:
        cur = self.db.execute("UPDATE tokens SET revoked=1 WHERE token_sha256=? AND revoked=0", (_sha(raw),))
        self.audit(admin, "token.revoke", None, "ok" if cur.rowcount else "not_found", {})
        return bool(cur.rowcount)

    def resolve_token(self, raw: str | None) -> Principal | None:
        if not raw:
            return None
        r = self.db.execute("SELECT * FROM tokens WHERE token_sha256=? AND revoked=0", (_sha(raw),)).fetchone()
        if r is None:
            return None
        return Principal(r["principal"], r["role"], frozenset(r["scopes"].split(",")), frozenset(r["domains"].split(",")))
