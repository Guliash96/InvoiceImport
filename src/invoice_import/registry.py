"""SQLite prototype for trusted, authenticated actor IDs and synthetic data."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from .checks import inspect_invoice
from .domain import nip, require

SCHEMA = """
CREATE TABLE firms(firm TEXT PRIMARY KEY, ready INTEGER NOT NULL DEFAULT 0);
CREATE TABLE access(
    firm TEXT REFERENCES firms, actor TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','manager','accountant','assistant')),
    PRIMARY KEY(firm,actor)
);
CREATE TABLE parties(
    firm TEXT REFERENCES firms, tax TEXT NOT NULL, fk INTEGER NOT NULL CHECK(fk>0),
    PRIMARY KEY(firm,tax), UNIQUE(firm,fk)
);
CREATE TABLE documents(
    id INTEGER PRIMARY KEY, firm TEXT NOT NULL, seller TEXT NOT NULL,
    year TEXT NOT NULL, number TEXT NOT NULL, fk INTEGER NOT NULL, fingerprint TEXT NOT NULL,
    UNIQUE(firm,seller,year,number), UNIQUE(firm,id),
    FOREIGN KEY(firm,fk) REFERENCES parties(firm,fk)
);
CREATE TABLE sources(
    firm TEXT NOT NULL, digest TEXT NOT NULL, document INTEGER NOT NULL,
    PRIMARY KEY(firm,digest), FOREIGN KEY(firm,document) REFERENCES documents(firm,id)
);
CREATE TABLE events(
    id INTEGER PRIMARY KEY, firm TEXT REFERENCES firms, actor TEXT NOT NULL,
    action TEXT NOT NULL, document INTEGER, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(firm,document) REFERENCES documents(firm,id)
);
"""

RIGHTS = {
    "admin": {"read", "reserve", "stats", "grant", "snapshot"},
    "manager": {"read", "reserve", "stats", "snapshot"},
    "accountant": {"read", "reserve", "snapshot"},
    "assistant": {"read"},
}


def create(path, admin, firms):
    """Bootstrap a new test database only. Never overwrite an existing file."""
    require(admin and firms, "Потрібні адміністратор і фірми")
    keys = [nip(f) for f in firms]
    Path(path).touch(exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("PRAGMA foreign_keys=ON; BEGIN;" + SCHEMA)
        for firm in keys:
            db.execute("INSERT INTO firms(firm) VALUES(?)", (firm,))
            db.execute("INSERT INTO access VALUES(?,?,'admin')", (firm, admin))
            _log(db, firm, admin, "created")


def _log(db, firm, actor, action, document=None):
    db.execute("INSERT INTO events(firm,actor,action,document) VALUES(?,?,?,?)",
               (firm, actor, action, document))


@contextmanager
def _transaction(path, actor, firm, action):
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN" if action in ("read", "stats") else "BEGIN IMMEDIATE")
        row = db.execute("SELECT role FROM access WHERE firm=? AND actor=?", (firm, actor)).fetchone()
        if not row or action not in RIGHTS[row[0]]:
            raise PermissionError("Немає доступу до цієї дії у фірмі")
        yield db


def grant(path, actor, firm, user, role):
    with _transaction(path, actor, firm, "grant") as db:
        require(user and user != actor and (role is None or role in RIGHTS), "Перевірте користувача й роль")
        if role is None:
            db.execute("DELETE FROM access WHERE firm=? AND actor=?", (firm, user))
            _log(db, firm, actor, f"revoke:{user}")
            return
        db.execute("""INSERT INTO access VALUES(?,?,?)
                      ON CONFLICT(firm,actor) DO UPDATE SET role=excluded.role""",
                   (firm, user, role))
        _log(db, firm, actor, f"grant:{user}:{role}")


def snapshot(path, actor, firm, cards, *, confirmed=False):
    """Merge a trusted directory and explicitly confirm or block the FK data."""
    with _transaction(path, actor, firm, "snapshot") as db:
        db.execute("UPDATE firms SET ready=0 WHERE firm=?", (firm,))
        _log(db, firm, actor, "snapshot_pending")
        db.execute("SAVEPOINT cards")
        try:
            _merge_cards(db, firm, cards)
        except (ValueError, TypeError, OverflowError) as exc:
            db.execute("ROLLBACK TO cards")
            _log(db, firm, actor, "snapshot_conflict")
            failure = exc
        else:
            ready = int(confirmed is True)
            db.execute("UPDATE firms SET ready=? WHERE firm=?", (ready, firm))
            _log(db, firm, actor, "confirmed" if ready else "blocked")
            failure = None
    if failure:
        raise failure


def _merge_cards(db, firm, cards):
    for tax, fk in cards:
        tax = nip(tax)
        require(type(fk) is int and 0 < fk < 2**63 and tax != firm, "Некоректна картка")
        found = db.execute("SELECT tax,fk FROM parties WHERE firm=? AND (tax=? OR fk=?)",
                           (firm, tax, fk)).fetchall()
        require(not found or found == [(tax, fk)], "Конфлікт картки FK")
        if not found:
            db.execute("INSERT INTO parties VALUES(?,?,?)", (firm, tax, fk))


def reserve(path, actor, firm, doc, year, digest):
    """Return (document ID, counterparty ID, created) for one logical document."""
    with _transaction(path, actor, firm, "reserve") as db:
        require(db.execute("SELECT ready FROM firms WHERE firm=?", (firm,)).fetchone()[0],
                "Потрібна звірка з FK")
        require(re.fullmatch("[0-9a-f]{64}", digest), "Потрібен хеш документа")
        direction, issues = inspect_invoice({"nip": firm}, doc, year)
        require(not issues, "Документ потребує перевірки")
        seller, buyer = nip(doc["seller"]["nip"]), nip(doc["buyer"]["nip"])
        tax = seller if direction == "purchase" else buyer
        number = " ".join(doc["number"].upper().split())
        key = (firm, seller, year, number)
        fields = {k: doc.get(k) for k in ("dates", "currency", "net", "vat", "gross",
                                         "payable", "items", "vatGroups")}
        if doc["kind"] == "advance":
            fields["kind"] = "advance"
        for role in ("seller", "buyer"):
            fields[role] = {k: doc[role].get(k) for k in
                            ("name", "street", "house", "unit", "city", "postalCode")}
        raw = json.dumps([buyer, fields], sort_keys=True, allow_nan=False).encode()
        fingerprint = sha256(raw).hexdigest()
        prior = db.execute("""SELECT id,fk,fingerprint FROM documents
                              WHERE firm=? AND seller=? AND year=? AND number=?""", key).fetchone()
        source = db.execute("SELECT document FROM sources WHERE firm=? AND digest=?",
                            (firm, digest)).fetchone()
        require(not source or (prior and source[0] == prior[0]), "Конфлікт джерела")
        if prior:
            document, fk, previous = prior
            require(previous == fingerprint, "Розбіжність даних повторної фактури")
        else:
            card = db.execute("SELECT fk FROM parties WHERE firm=? AND tax=?", (firm, tax)).fetchone()
            if card:
                fk = card[0]
            else:
                fk = db.execute("SELECT COALESCE(MAX(fk),0)+1 FROM parties WHERE firm=?",
                                (firm,)).fetchone()[0]
                db.execute("INSERT INTO parties VALUES(?,?,?)", (firm, tax, fk))
            document = db.execute("""INSERT INTO documents(firm,seller,year,number,fk,fingerprint)
                                     VALUES(?,?,?,?,?,?)""", (*key, fk, fingerprint)).lastrowid
        if not source:
            db.execute("INSERT INTO sources VALUES(?,?,?)", (firm, digest, document))
        _log(db, firm, actor, "repeat" if prior else "reserved", document)
        return document, fk, prior is None


def lookup(path, actor, firm, digest):
    with _transaction(path, actor, firm, "read") as db:
        return db.execute("""SELECT document,fk FROM sources JOIN documents
                             ON sources.firm=documents.firm AND document=documents.id
                             WHERE sources.firm=? AND digest=?""", (firm, digest)).fetchone()


def stats(path, actor, firm):
    with _transaction(path, actor, firm, "stats") as db:
        return dict(db.execute("SELECT action,count(*) FROM events WHERE firm=? AND document IS NOT NULL GROUP BY action",
                               (firm,)))


def restore_copy(backup, target):
    """Offline operator action. Restore a standalone snapshot into a new, blocked DB."""
    source = Path(backup).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source, uri=True)) as src:
        require(src.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                and not src.execute("PRAGMA foreign_key_check").fetchall(), "Пошкоджена копія")
        with closing(sqlite3.connect(":memory:")) as dst:
            src.backup(dst)
            dst.execute("UPDATE firms SET ready=0")
            dst.execute("""INSERT INTO events(firm,actor,action)
                           SELECT firm,'system','restored_blocked' FROM firms""")
            dst.commit()
            Path(target).touch(exist_ok=False)
            with closing(sqlite3.connect(target)) as restored:
                dst.backup(restored)
