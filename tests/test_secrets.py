"""Bank logins at rest: the real Windows DPAPI, invented values, scratch folders (conftest)."""

import json
import threading

import httpx
import pytest

from finigan import dpapi, vault
from finigan.api.app import create_app
from finigan.banks import BankError, NeedsReconnect, sync
from finigan.store import Store, now
from tests.conftest import AUTH, TOKEN, FakeProbe
from tests.test_banks import akahu_transport, monzo_transport

AKAHU = {"app_token": "app_token_123", "user_token": "user_token_456"}
MONZO = {"client_id": "oauth2client_1", "client_secret": "mnzconf.secret"}


def items():
    return json.loads(vault.path().read_text("utf-8"))["items"]


def row(store, cid):
    return store.one("SELECT * FROM connections WHERE id = ?", (cid,))


def damage(ref):
    d = json.loads(vault.path().read_text("utf-8"))
    d["items"][ref] = "AAAA" + d["items"][ref][4:]
    vault.path().write_text(json.dumps(d), "utf-8")
    return d["items"][ref]


def on_disk(store):
    """Every byte of the database and its write-ahead log."""
    from pathlib import Path

    return b"".join(p.read_bytes() for p in (Path(store.path), Path(store.path + "-wal")) if p.exists())


@pytest.mark.parametrize("value", ["", "tok", "£ ünï 🔑", "x" * 8192])
def test_round_trip(value):
    blob = dpapi.protect(value)
    assert dpapi.unprotect(blob) == value
    assert not value or value not in blob
    vault.put("ref", value)
    assert vault.get("ref") == value


def test_unreadable_is_none():
    good = dpapi.protect("hello")
    for bad in ("", "not base64!", "AAAA", "AAAA" + good[4:], good[: len(good) // 2]):
        assert dpapi.unprotect(bad) is None
    assert vault.get("never-saved") is None


def test_long_secret_through_a_connection(store):
    cid = sync.create(store, "akahu", "Akahu", {**AKAHU, "user_token": "u" * 8192})
    assert sync._secrets(store, cid)["user_token"] == "u" * 8192


def test_nothing_in_the_database_and_no_notice(store):
    cid = sync.create(store, "akahu", "Akahu", AKAHU)
    sync.migrate_plaintext(store)
    assert row(store, cid)["secrets"] == "{}" and len(row(store, cid)["secret_ref"]) == 32
    assert b"user_token_456" not in on_disk(store)
    assert b"user_token_456" not in vault.path().read_bytes()
    assert not sync.old_backups_notice(store)


def test_damaged_blob_needs_reconnect_and_is_kept(store):
    cid = sync.create(store, "akahu", "Akahu", AKAHU)
    other = sync.create(store, "monzo", "Monzo", MONZO)
    ref = row(store, cid)["secret_ref"]
    bad = damage(ref)
    pub = {c["id"]: c for c in sync.public(store)}
    assert pub[cid]["needs_reconnect"] and not pub[cid]["logged_in"] and not any(pub[cid]["configured"].values())
    assert not pub[other]["needs_reconnect"]
    with pytest.raises(NeedsReconnect):
        sync.sync(store, cid, http=httpx.Client(transport=akahu_transport([])))
    assert row(store, cid)["status"] == "new"  # not stored: it clears if the login becomes readable
    sync.update_secrets(store, cid, {"app_token": "", "user_token": ""})  # e.g. only renaming
    with pytest.raises(NeedsReconnect):  # half a login must not replace the stored one
        sync.update_secrets(store, cid, {"app_token": "app_token_123"})
    sync._save_changes(store, cid, {}, {"access_token": "late"})  # nor a late token refresh
    sync.update_secrets(store, other, {"client_secret": "another"})  # saving others keeps it byte for byte
    assert items()[ref] == bad
    sync.update_secrets(store, cid, AKAHU)  # the user enters both again
    assert sync._secrets(store, cid) == AKAHU and row(store, cid)["secret_ref"] == ref


def test_missing_file_needs_reconnect(store):
    """A database copied from another PC: it has the ref but this PC has no secret for it."""
    cid = sync.create(store, "monzo", "Monzo", MONZO)
    vault.path().unlink()
    assert sync.public(store)[0]["needs_reconnect"]
    with pytest.raises(NeedsReconnect):
        sync.MonzoLogin(store, lambda c: None).start(cid)


def test_damaged_file_is_set_aside_not_lost(store):
    cid = sync.create(store, "akahu", "Akahu", AKAHU)
    vault.path().write_bytes(b"{ broken")
    assert sync.public(store)[0]["needs_reconnect"]
    assert vault.path().read_bytes() == b"{ broken"  # reading changes nothing
    sync.update_secrets(store, cid, AKAHU)
    assert sync._secrets(store, cid) == AKAHU
    aside = list(vault.path().parent.glob("secrets.dpapi.json.damaged-*"))
    assert [p.read_bytes() for p in aside] == [b"{ broken"]


def test_failed_write_leaves_old_file_and_no_connection(store, monkeypatch):
    sync.create(store, "akahu", "Akahu", AKAHU)
    before = vault.path().read_bytes()

    def fail(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(vault.os, "replace", fail)
    with pytest.raises(BankError):
        sync.create(store, "monzo", "Monzo", MONZO)
    assert vault.path().read_bytes() == before and len(sync.public(store)) == 1
    assert not list(vault.path().parent.glob("*.tmp"))


def test_concurrent_writes_all_survive():
    threads = [threading.Thread(target=vault.put, args=(f"r{i}", str(i))) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {vault.get(f"r{i}") for i in range(12)} == {str(i) for i in range(12)}


def test_delete_removes_the_entry(store):
    a = sync.create(store, "akahu", "Akahu", AKAHU)
    b = sync.create(store, "monzo", "Monzo", MONZO)
    ref_a, ref_b = row(store, a)["secret_ref"], row(store, b)["secret_ref"]
    assert ref_a != ref_b
    sync.delete(store, a)
    assert list(items()) == [ref_b] and row(store, a) is None


def test_monzo_refreshed_login_is_saved_encrypted(store):
    state: dict = {"approved": True}
    http = httpx.Client(transport=monzo_transport(state))
    cid = sync.create(store, "monzo", "Monzo", MONZO)
    old = {**MONZO, "access_token": "old-access", "refresh_token": "old-refresh", "expires_at": 0}
    sync._save_secrets(store, cid, old)
    sync.sync(store, cid, http=http)
    assert state["token_calls"] == ["refresh_token"]
    s = sync._secrets(store, cid)
    assert s["access_token"] == "at1" and s["refresh_token"] == "rt" and s["client_secret"] == "mnzconf.secret"
    assert row(store, cid)["secrets"] == "{}" and b"old-refresh" not in on_disk(store)


def test_monzo_refresh_is_saved_even_if_the_sync_then_fails(store):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "new-at", "refresh_token": "new-rt"})
        return httpx.Response(500)

    cid = sync.create(store, "monzo", "Monzo", {**MONZO, "access_token": "a", "refresh_token": "r"})
    with pytest.raises(BankError):
        sync.sync(store, cid, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert sync._secrets(store, cid)["refresh_token"] == "new-rt"


# -- moving plain text out of an older database ----------------------------------------------------
OLD = {"monzo": {**MONZO, "access_token": "OLDACCESS" * 40, "refresh_token": "OLDREFRESH" * 40},
       "akahu": {"app_token": "OLDAPPTOKEN-abc", "user_token": "OLDUSERTOKEN-" + "z" * 8192}}
NEEDLES = [b"mnzconf.secret", b"OLDACCESS", b"OLDREFRESH", b"OLDAPPTOKEN", b"OLDUSERTOKEN", b"zzzzzzzzzzzzzzzz"]


def old_database(tmp_path):
    """A database as the previous version left it: no secret_ref column, plain JSON, and earlier
    values still lying in the write-ahead log and freed pages."""
    import sqlite3

    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("CREATE TABLE connections (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, name TEXT NOT NULL, "
               "secrets TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'new', last_sync TEXT, "
               "last_error TEXT, created_at TEXT NOT NULL)")
    for provider, s in OLD.items():
        db.execute("INSERT INTO connections(provider, name, secrets, created_at) VALUES (?,?,?,?)",
                   (provider, provider, json.dumps(s), now()))
        db.commit()
        db.execute("UPDATE connections SET secrets = ?", (json.dumps(s),))
        db.commit()
    db.execute("UPDATE connections SET secrets = ? WHERE provider = ?", (json.dumps(OLD["monzo"]), "monzo"))
    db.execute("UPDATE connections SET secrets = ? WHERE provider = ?", (json.dumps(OLD["akahu"]), "akahu"))
    db.commit()
    wal = path.with_name(path.name + "-wal").read_bytes()
    assert all(n in wal for n in NEEDLES)  # the test would mean nothing otherwise
    return path, db


def test_migration_removes_the_old_bytes(tmp_path):
    path, old = old_database(tmp_path)
    store = Store(path)  # `old` stays open, so the log isn't tidied away by closing
    try:
        sync.migrate_plaintext(store)
        data = on_disk(store)
        assert not [n for n in NEEDLES if n in data]
        assert {r["secrets"] for r in store.q("SELECT secrets FROM connections")} == {"{}"}
        for c in sync.public(store):
            assert not c["needs_reconnect"] and all(c["configured"].values()) and c["logged_in"]
            assert sync._secrets(store, c["id"]) == OLD[c["provider"]]
        assert sync.old_backups_notice(store) and not sync._flagged(store, sync.PURGE)
        sync.dismiss_old_backups_notice(store)
        sync.migrate_plaintext(store)  # nothing left: the notice doesn't come back
        assert not sync.old_backups_notice(store)
    finally:
        store.close()
        old.close()


def test_migration_purge_is_retried_while_another_program_reads(tmp_path):
    path, old = old_database(tmp_path)
    store = Store(path)
    store.db.execute("PRAGMA busy_timeout = 100")
    old.execute("BEGIN")
    old.execute("SELECT * FROM connections").fetchall()  # holds the old pages
    try:
        sync.migrate_plaintext(store)
        assert sync._flagged(store, sync.PURGE)
        old.rollback()
        sync.migrate_plaintext(store)
        assert not sync._flagged(store, sync.PURGE)
        assert not [n for n in NEEDLES if n in on_disk(store)]
    finally:
        store.close()
        old.close()


def test_migration_that_cannot_save_keeps_the_only_copy(tmp_path, monkeypatch):
    path, old = old_database(tmp_path)
    old.close()
    store = Store(path)

    def fail(*_a):
        raise OSError("no")

    with monkeypatch.context() as m:
        m.setattr(vault, "put", fail)
        sync.migrate_plaintext(store)  # no crash
    assert "OLDREFRESH" in store.one("SELECT secrets FROM connections WHERE provider = 'monzo'")["secrets"]
    assert all(c["needs_reconnect"] for c in sync.public(store))  # plain text is never used
    sync.migrate_plaintext(store)  # next start
    assert not any(c["needs_reconnect"] for c in sync.public(store))
    store.close()


def test_migration_ignores_junk_and_empty_values(store):
    for text in ("not json", "[1]", '{"app_token": ""}'):
        store.x("INSERT INTO connections(provider, name, secrets, created_at) VALUES ('akahu', 'a', ?, ?)",
                (text, now()))
    sync.migrate_plaintext(store)
    assert [c["needs_reconnect"] for c in sync.public(store)] == [True, True, False]
    assert not sync.old_backups_notice(store)


# -- through the API ----------------------------------------------------------------------------
def test_api_never_returns_secrets(store):
    from fastapi.testclient import TestClient

    store.x("INSERT INTO connections(provider, name, secrets, created_at) VALUES ('monzo', 'M', ?, ?)",
            (json.dumps(OLD["monzo"]), now()))
    app = create_app(store, token=TOKEN, probe=FakeProbe())  # starting migrates
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/api/status", headers=AUTH).json()["old_backups_notice"] is True
        cid = c.post("/api/connections", headers=AUTH,
                     json={"provider": "akahu", "name": "A", "values": AKAHU}).json()["id"]
        bad = c.post("/api/connections", headers=AUTH,
                     json={"provider": "akahu", "name": "A", "values": {"user_token": "has space-SENT"}})
        assert bad.status_code == 422 and "SENT" not in bad.text
        bad = c.put(f"/api/connections/{cid}", headers=AUTH, json={"values": {"user_token": "SENT"}, "extra": 1})
        assert bad.status_code == 422 and "SENT" not in bad.text
        seen = c.get("/api/connections", headers=AUTH).text + c.get("/api/status", headers=AUTH).text
        for secret in ("OLDACCESS", "OLDREFRESH", "mnzconf.secret", "app_token_123", "user_token_456",
                       "secret_ref", *items()):
            assert secret not in seen
        damage(row(store, cid)["secret_ref"])
        lst = c.get("/api/connections", headers=AUTH).json()["connections"]
        assert [x["needs_reconnect"] for x in lst] == [False, True]
        r = c.put(f"/api/connections/{cid}", headers=AUTH, json={"name": "B", "values": {"app_token": "x"}})
        assert r.status_code == 409 and row(store, cid)["name"] == "A"
        assert c.delete("/api/notices/old-backups", headers=AUTH).status_code == 200
        assert c.get("/api/status", headers=AUTH).json()["old_backups_notice"] is False
        assert c.delete(f"/api/connections/{cid}", headers=AUTH).status_code == 200
        assert len(items()) == 1
