import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from invoice_import import registry as reg
from test_core import A, B, C, invoice

H, J = "a"*64, "b"*64


class Registry(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "p3.sqlite"
        reg.create(self.db, "root", [A, C])
        for role in ("accountant", "manager", "assistant"):
            reg.grant(self.db, "root", A, role, role)
        reg.snapshot(self.db, "root", A, [], confirmed=True)

    def reserve(self, actor="accountant", digest=H, **changes):
        return reg.reserve(self.db, actor, A, invoice(**changes), "2026", digest)

    def test_permissions(self):
        for role in ("root", "manager", "accountant", "assistant"):
            self.assertIsNone(reg.lookup(self.db, role, A, J))
            if role in ("root", "manager"):
                reg.stats(self.db, role, A)
            else:
                with self.assertRaises(PermissionError):
                    reg.stats(self.db, role, A)
            if role != "root":
                with self.assertRaises(PermissionError):
                    reg.grant(self.db, role, A, "new", "admin")
            if role != "assistant":
                reg.snapshot(self.db, role, A, [], confirmed=True)
                self.reserve(role)
        with self.assertRaises(PermissionError):
            self.reserve("assistant")
        with self.assertRaises(PermissionError):
            reg.snapshot(self.db, "assistant", A, [])
        with self.assertRaises(PermissionError):
            reg.lookup(self.db, "unknown", A, H)
        reg.grant(self.db, "root", A, "accountant", "assistant")
        with self.assertRaises(PermissionError):
            self.reserve()

        reg.grant(self.db, "root", A, "accountant", None)
        with self.assertRaises(PermissionError):
            reg.lookup(self.db, "accountant", A, H)

    def race(self, numbers):
        gate = Barrier(2, timeout=5)

        def worker(args):
            actor, digest, number = args
            gate.wait()
            return self.reserve(actor, digest, number=number)

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(worker, zip(("manager", "accountant"), (H, J), numbers)))

    def test_concurrent_rescan(self):
        results = self.race(("fv 1", " FV  1 "))
        self.assertEqual(sorted(results), [(1, 1, False), (1, 1, True)])
        self.assertEqual(reg.lookup(self.db, "assistant", A, J), (1, 1))
        self.assertEqual(reg.stats(self.db, "manager", A), {"reserved": 1, "repeat": 1})
        with closing(sqlite3.connect(self.db)) as db:
            for table in ("documents", "parties"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone(), (1,))

    def test_concurrent_distinct_documents(self):
        results = self.race(("1", "2"))
        self.assertEqual(sorted(results), [(1, 1, True), (2, 1, True)])

    def test_scope_and_existing_ids(self):
        reg.snapshot(self.db, "accountant", A, [(B, 72)], confirmed=True)
        self.assertEqual(self.reserve()[1], 72)
        self.assertEqual(self.reserve(digest=J, seller=C)[1], 73)
        with self.assertRaises(PermissionError):
            reg.lookup(self.db, "accountant", C, H)
        reg.grant(self.db, "root", C, "accountant", "accountant")
        reg.snapshot(self.db, "root", C, [], confirmed=True)
        self.assertEqual(reg.reserve(self.db, "accountant", C, invoice(B, C), "2026", H)[1], 1)
        with self.assertRaises(ValueError):
            self.reserve(buyer=C)

    def test_sale_and_conflicts(self):
        self.reserve(seller=A, buyer=B)
        for changes in (dict(number="2"), dict(buyer=C), dict(dates={"issue": "2026-03-02"})):
            with self.assertRaises(ValueError):
                self.reserve(seller=A, **dict({"buyer": B}, **changes))
        with self.assertRaises(ValueError):
            self.reserve(seller=A, buyer=dict(role="buyer", nip=B, name="Other"), digest=J)
        self.assertEqual(self.reserve(seller=A, buyer=B, digest=J), (1, 1, False))

    def test_stale_and_conflicting_snapshot(self):
        reg.snapshot(self.db, "root", A, [(B, 20)])
        with self.assertRaises(ValueError):
            self.reserve()
        for card in ((B, 21), (C, 20)):
            with self.assertRaises(ValueError):
                reg.snapshot(self.db, "root", A, [card], confirmed=True)
        with self.assertRaises(ValueError):
            self.reserve()
        reg.snapshot(self.db, "root", A, [(B, 20)], confirmed=True)
        self.assertEqual(self.reserve()[1], 20)

    def test_rollback_and_retry(self):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON events
                          BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.reserve()
            for table in ("documents", "parties", "sources"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))
            db.execute("DROP TRIGGER fail")
        self.assertEqual(self.reserve(), (1, 1, True))
        self.assertEqual(self.reserve(), (1, 1, False))

    def test_restore(self):
        self.reserve()
        backup = self.db.with_name("backup.sqlite")
        with closing(sqlite3.connect(self.db)) as src, closing(sqlite3.connect(backup)) as dst:
            src.backup(dst)
        with self.assertRaises(FileExistsError):
            reg.restore_copy(backup, self.db)
        self.db = self.db.with_name("restored.sqlite")
        reg.restore_copy(backup, self.db)
        self.assertEqual(reg.lookup(self.db, "assistant", A, H), (1, 1))
        with self.assertRaises(ValueError):
            self.reserve()
        reg.snapshot(self.db, "root", A, [(B, 1)], confirmed=True)
        self.assertEqual(self.reserve(), (1, 1, False))
