"""Plan 009 Phase 3: factory sync (outbound-only). Temp DB, mocked HTTP."""
import json
import os
from pathlib import Path
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from factory import db as _db
from factory import data_access as DA
from factory import auth as _auth
from factory import sync as S


def _seed(path):
    _db.DB_PATH = path
    _db.init_db(path)
    _auth.set_session(None)
    c = _db.get_conn(path)
    c.execute("INSERT INTO users(username, pass_hash, role, created_at)"
              " VALUES('admin','x','admin','2026-10-26 10:00:00')")
    c.commit()
    c.close()
    # fake an admin session for services RBAC
    import secrets
    tok = secrets.token_urlsafe(16)
    _auth._SESSIONS[tok] = {"db": _auth._canonical_db_path(path),
                            "user_id": 1, "username": "admin",
                            "pass_hash": "x", "created": 1e9}
    _auth.set_session(tok)
    DA.configure_local()
    from factory import services as svc
    p = svc.create_product("SYNC-PROD", 100)
    import factory.services as _s
    job = {"id": 1}
    # create job via services directly (bypasses DA product flow quirks)
    j = svc.create_job_for_product(p["id"], core_wt=0.5)
    r = svc.create_reel(j["id"], gross=10.0, core=0.5)
    b = svc.pack_weight_carton(j["id"], gross_weight=20.0)
    o = svc.create_dispatch_order("Buyer1", j["id"], required_pieces=50)
    return j


def test_adapt_shapes(tmp_path, monkeypatch):
    p = str(tmp_path / "s.db")
    monkeypatch.setenv("SIMPLD_DB", p)
    _seed(p)
    push = S.build_push()
    assert push["reporter"]["packager_fp"]
    assert push["reporter"]["station_id"]
    dr = push["day_report"]
    assert dr["day"] and isinstance(dr["reel_rows"], list)
    assert set(dr["totals"]) == {"reel_count", "reel_net_kg",
                                 "box_count", "box_gross_kg"}
    assert isinstance(dr["by_job"], dict)
    assert push["orders"] and push["orders"][0]["buyer"] == "BUYER1"
    sc = push["stock_counts"]
    ready = DA.ready_stock()
    assert sc["packed_cartons"] == len(ready)
    assert sc["ready_stock_kg"] == round(sum(row["total_net"] for row in ready), 3) > 0
    assert sc["products"] == [{
        "name": ready[0]["job_name"], "boxes": len(ready), "weight_kg": sc["ready_stock_kg"],
    }]


def test_push_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "_licence", lambda: None)
    monkeypatch.delenv("SIMPLD_SYNC_URL", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_SITE_ID", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_KEY", raising=False)
    assert S.configured() is False
    res = S.push_now()
    assert res["ok"] is False and res["queued"] is False


def test_push_queues_offline(tmp_path, monkeypatch):
    p = str(tmp_path / "s2.db")
    monkeypatch.setenv("SIMPLD_DB", p)
    _seed(p)
    monkeypatch.setenv("SIMPLD_SYNC_URL", "https://127.0.0.1:9")
    monkeypatch.setenv("SIMPLD_SYNC_SITE_ID", "test-site")
    monkeypatch.setenv("SIMPLD_SYNC_KEY", "k")
    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path / "appdata"))
    res = S.push_now()
    assert res["ok"] is False and res["queued"] is True


def test_full_sync_uploads_all_days_and_requires_acknowledgement(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMPLD_DB", str(tmp_path / "materials.db"))
    _seed(str(tmp_path / "materials.db"))
    monkeypatch.setenv("SIMPLD_SYNC_SITE_ID", "test-site")
    monkeypatch.setenv("SIMPLD_SYNC_KEY", "k")
    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path / "appdata"))
    DA.inventory_change("added", name="BOPP", unit="kg", quantity=3.5)
    with _db.get_conn() as conn:
        conn.execute("UPDATE reels SET created_at = '2026-11-17 12:00:00'")
        conn.execute("UPDATE cartons SET packed_at = '2026-11-18 12:00:00'")

    def test_response(path, payload, _timeout):
        assert path == "/api/push-orders"
        assert payload["inventory"] == DA.inventory_snapshot()
        reports = payload["day_reports"]
        assert [report["day"] for report in reports] == ["2026-11-17", "2026-11-18"]
        assert reports[0]["totals"]["reel_count"] == 1
        assert reports[1]["totals"]["box_count"] == 1
        return {"inventory_saved": True}

    monkeypatch.setattr(S, "_post_json", test_response)
    assert S.push_now()["ok"] is False
    queued = json.loads(Path(S._queue_path()).read_text(encoding="utf-8"))
    assert "inventory" not in queued[-1]
    monkeypatch.setattr(S, "_post_json", lambda *_: {
        "inventory_saved": True, "production_days_saved": 2,
    })
    assert S.push_now()["ok"] is True

    def unexpected(*_):
        pytest.fail("An unchanged sync should not make an upload request")

    monkeypatch.setattr(S, "_post_json", unexpected)
    assert S.push_now()["detail"] == "up to date"
    with _db.get_conn() as conn:
        conn.execute("UPDATE reels SET net = net + 1")

    attempts = []

    def retry(path, payload, _timeout):
        assert path == "/api/push-orders"
        attempts.append([report["day"] for report in payload["day_reports"]])
        return {"inventory_saved": True, "production_days_saved": len(attempts) - 1}

    monkeypatch.setattr(S, "_post_json", retry)
    assert not S.push_now()["ok"]
    assert S.push_now()["ok"]
    assert attempts == [["2026-11-17"], ["2026-11-17"]]


def test_setup_hint_points_to_vendor_not_missing_fields(tmp_path, monkeypatch):
    # Zero-config sync has no URL/site/key inputs: the hint must never send
    # the operator to Settings to enter them.
    monkeypatch.delenv("SIMPLD_SYNC_URL", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_SITE_ID", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_KEY", raising=False)
    monkeypatch.setenv("SIMPLD_DB", str(tmp_path / "empty.db"))
    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path / "appdata"))
    hint = S.setup_hint()
    assert "vendor" in hint.lower()
    assert "nothing to enter" in hint.lower()
    assert "Settings" not in hint
    assert "site ID and key" not in hint


def test_setup_hint_includes_site_for_support(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMPLD_SYNC_URL", "https://dash.example")
    monkeypatch.setenv("SIMPLD_SYNC_SITE_ID", "vasavi-f1")
    monkeypatch.setenv("SIMPLD_SYNC_KEY", "k")
    assert "vasavi-f1" in S.setup_hint()


def test_sync_identifies_itself_and_reports_missing_exchange(tmp_path, monkeypatch):
    import pytest
    from urllib.error import HTTPError
    from factory.version import VERSION

    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(S, "_cfg", lambda: ("https://dash.example", "site", ""))
    monkeypatch.setattr(S, "_licence", lambda: {"site_id": "site", "serial": "test"})

    def urlopen(request, *, timeout):
        assert request.get_header("User-agent") == f"Simpld/{VERSION}"
        raise HTTPError(request.full_url, 405, "Method Not Allowed", {}, None)

    monkeypatch.setattr(S.urllib.request, "urlopen", urlopen)
    with pytest.raises(OSError, match="does not support automatic licence sync yet"):
        S.push_token()


def test_licence_token_reused_and_refreshed_after_heartbeat_401(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from urllib.error import HTTPError

    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(S, "_cfg", lambda: ("https://dash.example", "site", ""))
    licence = {"serial": "serial", "site_id": "site", "sig": "test-sig"}
    monkeypatch.setattr(S, "_licence", lambda: licence)
    assert S.configured()
    calls = []

    def request(url, payload, headers, timeout):
        calls.append((url, payload, headers))
        if url.endswith("/push-token"):
            assert payload == {"site_id": "site", "licence": licence}
            expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            return json.dumps({"ok": True, "token": f"pt1.test-{len(calls)}",
                               "expires_at": expires}).encode()
        if url.endswith("/licence-heartbeat") and headers["Authorization"] == "Bearer pt1.test-1":
            raise HTTPError(url, 401, "never show test-secret", {}, None)
        return b'{"ok":true}'

    monkeypatch.setattr(S, "_request", request)
    S._post("/api/push-day", {"site_id": "site"})
    S._post("/api/push-orders", {"site_id": "site"})
    assert S.licence_heartbeat()["ok"]
    assert [url.rsplit("/", 1)[-1] for url, _, _ in calls] == [
        "push-token", "push-day", "push-orders", "licence-heartbeat",
        "push-token", "licence-heartbeat",
    ]
    assert calls[-1][2]["Authorization"] == "Bearer pt1.test-5"
    assert S.push_token() == "pt1.test-5"
    licence["serial"] = "replacement"
    assert S.push_token() == "pt1.test-7"


def test_blocked_licence_is_refused_and_legacy_key_skips_exchange(monkeypatch):
    import pytest
    from urllib.error import HTTPError
    from factory import license as LIC

    monkeypatch.setattr(LIC, "license_status", lambda: {
        "state": "blocked", "lic": {"site_id": "site", "serial": "serial"},
    })
    monkeypatch.setattr(S, "_cfg", lambda: ("https://dash.example", "site", ""))
    assert not S.configured()
    with pytest.raises(OSError, match="valid Simpld licence"):
        S.push_token()
    monkeypatch.setattr(LIC, "license_status", lambda: {
        "state": "ok", "lic": {"site_id": "other-site", "serial": "serial"},
    })
    assert not S.configured()

    monkeypatch.setattr(S, "_cfg", lambda: ("https://dash.example", "site", "legacy-secret"))
    calls = []

    def request(url, payload, headers, timeout):
        calls.append((url, headers))
        raise HTTPError(url, 401, "never show legacy-secret", {}, None)

    monkeypatch.setattr(S, "_request", request)
    assert S.configured()
    with pytest.raises(OSError, match="^HTTP 401 from dashboard$"):
        S._post("/api/push-day", {"site_id": "site"})
    assert calls == [("https://dash.example/api/push-day", {"Authorization": "Bearer legacy-secret"})]


def test_trial_packager_receives_pro_without_a_sync_key(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from factory import license as LIC, services

    for suffix in ("URL", "SITE_ID", "KEY"):
        monkeypatch.delenv("SIMPLD_SYNC_" + suffix, raising=False)
    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(services, "get_setting", lambda name, default: default)
    trial = {"site_id": "site", "serial": "trial-serial", "edition": "trial"}
    pro = {**trial, "serial": "pro-serial", "edition": "pro"}
    installed = trial

    def save(licence):
        nonlocal installed
        installed = licence

    monkeypatch.setattr(LIC, "license_status", lambda: {"state": "ok", "lic": installed})
    monkeypatch.setattr(LIC, "load_license", lambda: installed)
    monkeypatch.setattr(LIC, "verify_license", lambda licence: (licence == pro, ""))
    monkeypatch.setattr(LIC, "save_license_file", save)
    calls = []

    def request(url, payload, headers, timeout):
        assert url.startswith(S.DEFAULT_SYNC_URL + "/api/")
        assert payload["site_id"] == "site"
        if url.endswith("/auth/push-token"):
            assert payload["licence"] == installed
            calls.append(("exchange", installed["serial"]))
            return json.dumps({
                "ok": True,
                "token": "pt1." + installed["serial"],
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            }).encode()
        assert url.endswith("/licence-heartbeat")
        assert headers["Authorization"] == "Bearer pt1." + installed["serial"]
        assert payload["licence"]["edition"] == installed["edition"]
        calls.append(("heartbeat", payload.get("ack_serial")))
        if "ack_serial" in payload:
            return b'{"ok":true}'
        return json.dumps({"offer": {"serial": pro["serial"], "licence": pro}}).encode()

    monkeypatch.setattr(S, "_request", request)
    assert S.licence_heartbeat() == {"ok": True, "installed": "pro-serial", "detail": "ok"}
    assert installed == pro
    assert calls == [
        ("exchange", "trial-serial"),
        ("heartbeat", None),
        ("exchange", "pro-serial"),
        ("heartbeat", "pro-serial"),
    ]
