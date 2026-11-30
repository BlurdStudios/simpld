"""Outbound-only dashboard sync (Plan 009 Phase 3, factory side).

The factory never serves inbound traffic. This module POSTs cached payloads
to the vendor-hosted dashboard (see SYNC_CONTRACT.md + dashboard/):

    POST <SYNC_URL>/api/push-day    {site_id, day_report}
    POST <SYNC_URL>/api/push-orders {site_id, orders, stock_counts}

Config (read per call so key rotation needs no restart):
    SIMPLD_SYNC_URL      override; default is the vendor dashboard (fixed)
    SIMPLD_SYNC_SITE_ID  override; default is the installed licence's site_id
    SIMPLD_SYNC_KEY      optional legacy API key (never logged)

Behavior: exchange the installed licence for a short-lived token. Airplane mode /
no internet: queue payloads to <app_data>/sync_queue.json, log only, floor
unaffected. The manual Sync now button pushes production data. Licence
heartbeat and trial requests share the same authentication.

Stdlib only (urllib). No Qt. LAN-safe: reads go through data_access only.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import urllib.request
import urllib.error
from urllib.parse import urlsplit
from datetime import datetime, timezone

from .version import VERSION

TIMEOUT = 15.0

# The vendor dashboard is fixed (like the update mirror) — the operator is
# never asked for it. Env/settings remain as overrides for staging/testing.
DEFAULT_SYNC_URL = "https://simpld-dashboard.blurdagency.workers.dev"


def _licence() -> dict | None:
    try:
        from . import license as lic
        status = lic.license_status()
        if status.get("state") in ("ok", "expiring", "grace"):
            return status.get("lic")
    except Exception:
        pass
    return None


def _cfg() -> tuple[str, str, str]:
    """Environment wins over saved settings and zero-config defaults."""
    url = (os.environ.get("SIMPLD_SYNC_URL") or "").strip()
    site = (os.environ.get("SIMPLD_SYNC_SITE_ID") or "").strip()
    key = (os.environ.get("SIMPLD_SYNC_KEY") or "").strip()
    try:
        from . import services as _svc
        url = url or (_svc.get_setting("sync.url", "") or "").strip()
        site = site or (_svc.get_setting("sync.site_id", "") or "").strip()
        key = key or (_svc.get_setting("sync.key", "") or "").strip()
    except Exception:
        pass
    url = (url or DEFAULT_SYNC_URL).rstrip("/")
    if not site:
        site = str((_licence() or {}).get("site_id") or "").strip()
        if not site and key:
            # A legacy key still works for a locally blocked licence.
            from . import license as lic
            try:
                site = str((lic.license_status().get("lic") or {}).get("site_id") or "").strip()
            except Exception:
                pass
    return url, site, key


def configured() -> bool:
    url, site, key = _cfg()
    return bool(url and site and (key or (_licence() or {}).get("site_id") == site))


def setup_hint() -> str:
    _, site, _ = _cfg()
    where = f" (site: {site})" if site else ""
    return ("Dashboard sync needs a valid Simpld licence on this PC" + where
            + ". Contact your vendor for a licence. There is nothing to enter "
            "for sync. The factory keeps working fully offline.")


def _app_dir() -> str:
    try:
        from .db import app_data_dir
        return app_data_dir()
    except Exception:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, "data")


def _state_path() -> str:
    return os.path.join(_app_dir(), "sync_state.json")


def _queue_path() -> str:
    return os.path.join(_app_dir(), "sync_queue.json")


def last_sync() -> dict:
    """Last-sync label data: {at, ok, detail}. Empty when never synced."""
    try:
        with open(_state_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(ok: bool, detail: str = "", checkpoint: dict | None = None) -> None:
    state = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "ok": ok, "detail": detail[:200],
             "checkpoint": checkpoint if checkpoint is not None else last_sync().get("checkpoint")}
    tmp = None
    try:
        os.makedirs(_app_dir(), exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=_app_dir(), delete=False) as f:
            tmp = f.name
            json.dump(state, f)
        os.replace(tmp, _state_path())
        tmp = None
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def adapt_day_report(rep: dict) -> dict:
    """Map services.day_report() (rich) to dashboard DayReport (contract)."""
    reels = []
    for r in rep.get("reel_rows") or []:
        reels.append({
            "roll_code": str(r.get("roll_code") or ""),
            "roll_label": str(r.get("roll_label") or ""),
            "job_id": str(r.get("job_no") or ""),
            "net_kg": round(float(r.get("net") or 0), 3),
        })
    boxes = []
    for b in rep.get("box_rows") or []:
        rolls = str(b.get("rolls") or "")
        linked = [x.strip() for x in rolls.split(",") if x.strip()]
        boxes.append({
            "carton_no": str(b.get("carton_no") or ""),
            "bundle_no": (str(b.get("bundle_no"))
                          if b.get("bundle_no") is not None else None),
            "job_id": str(b.get("job_no") or ""),
            "num_reels": int(b.get("num_reels") or 0),
            "total_gross_kg": round(float(b.get("gross") or 0), 3),
            "linked_rolls": linked,
        })
    t = rep.get("totals") or {}
    by_job: dict = {}
    for j in rep.get("by_job") or []:
        by_job[str(j.get("job_no"))] = {
            "reels": int(j.get("reels") or 0),
            "reel_net_kg": round(float(j.get("reel_net") or 0), 3),
            "boxes": int(j.get("boxes") or 0),
            "box_gross_kg": round(float(j.get("box_gross") or 0), 3),
        }
    return {
        "day": str(rep.get("day") or ""),
        "reel_rows": reels,
        "box_rows": boxes,
        "totals": {
            "reel_count": int(t.get("reels") or 0),
            "reel_net_kg": round(float(t.get("reel_net") or 0), 3),
            "box_count": int(t.get("boxes") or 0),
            "box_gross_kg": round(float(t.get("box_gross") or 0), 3),
        },
        "by_job": by_job,
    }


def build_push(day: str | None = None) -> dict:
    """Assemble both push payloads via the DA facade (LAN-safe)."""
    from . import data_access as DA
    from .db import today_iso
    day = day or today_iso()
    rep = DA.day_report(day)
    orders_raw = DA.list_orders()
    orders = []
    for o in orders_raw:
        if o.get("required_pieces") is not None:
            target = int(o.get("required_pieces") or 0)
            loaded = int(o.get("loaded_pieces") or 0)
        else:
            target = int(o.get("required_bundles") or 0)
            loaded = int(o.get("loaded") or 0)
        orders.append({
            "order_id": str(o.get("order_no") or o.get("id")),
            "buyer": str(o.get("customer") or ""),
            "target_qty": target,
            "loaded_qty": loaded,
            "status": str(o.get("status") or ""),
        })
    ready = DA.ready_stock()
    products = {}
    ready_weight = 0.0
    for box in ready:
        name = box.get("job_name") or "Unnamed product"
        product = products.setdefault(name, {"name": name, "boxes": 0, "weight_kg": 0.0})
        weight = float(box.get("total_net") or 0)
        product["boxes"] += 1
        product["weight_kg"] += weight
        ready_weight += weight
    for product in products.values():
        product["weight_kg"] = round(product["weight_kg"], 3)
    dispatched = sum(int(o.get("loaded") or 0) for o in orders_raw)
    raw_rolls = 0
    try:
        for j in DA.list_jobs(status="open"):
            try:
                raw_rolls += len(DA.loose_reels(int(j.get("id"))))
            except Exception:
                pass
    except Exception:
        pass
    _, site, _ = _cfg()
    try:
        from . import license as _LIC
        reporter = {"station_id": _LIC.station_id(),
                    "packager_fp": _LIC.machine_fingerprint()}
    except Exception:
        reporter = {}
    # Licence snapshot for vendor tracking (trial countdowns, renewals,
    # upgrades). Optional: old factories omit it and the server tolerates
    # its absence. Never blocks the push when licensing itself errors.
    try:
        from . import license as _LIC2
        from .version import VERSION as _APP_VER
        _st = _LIC2.license_status()
        _lic = _st.get("lic") or {}
        licence = {
            "edition": str(_lic.get("edition") or ""),
            "expires": str(_lic.get("expires") or _st.get("expires") or ""),
            "state": str(_st.get("state") or ""),
            "days_left": _LIC2.license_days_left(_lic if _lic else None),
            "packager_fp": str(_lic.get("packager_fp") or reporter.get("packager_fp") or ""),
            "app_version": str(_APP_VER or ""),
        }
        if not licence["edition"] and licence["state"] in ("none", "invalid"):
            licence = {"edition": "", "expires": "", "state": licence["state"],
                       "days_left": None, "packager_fp": licence["packager_fp"],
                       "app_version": licence["app_version"]}
    except Exception:
        licence = {}
    return {
        "site_id": site,
        "reporter": reporter,
        "licence": licence,
        "day_report": adapt_day_report(rep),
        "orders": orders,
        "inventory": DA.inventory_snapshot(),
        "stock_counts": {"raw_rolls": raw_rolls,
                         "packed_cartons": len(ready),
                         "ready_stock_kg": round(ready_weight, 3),
                         "products": [products[name] for name in sorted(products)],
                         "dispatched_cartons": dispatched},
    }


def _post(path: str, payload: dict, timeout: float = TIMEOUT) -> None:
    _post_json(path, payload, timeout, parse_json=False)


def _queue(payload: dict) -> None:
    try:
        os.makedirs(_app_dir(), exist_ok=True)
        q: list = []
        try:
            with open(_queue_path(), "r", encoding="utf-8") as f:
                q = json.load(f)
            if not isinstance(q, list):
                q = []
        except (OSError, ValueError):
            q = []
        q.append({"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                  "payload": payload})
        with open(_queue_path(), "w", encoding="utf-8") as f:
            json.dump(q[-20:], f)  # bounded: keep the last 20 pushes
    except OSError:
        pass


def push_now(timeout: float = TIMEOUT) -> dict:
    """Upload production history and current stock in one dashboard request.

    Returns {ok, queued, detail}. ok=False with sync disabled is normal
    (factory works fully offline).
    """
    if not configured():
        return {"ok": False, "queued": False,
                "detail": setup_hint()}
    try:
        from . import data_access as DA, db, services
        if DA.is_lan():
            raise ValueError("Sync from the packager PC.")
        push = build_push()
        reports = {day: adapt_day_report(DA.day_report(day)) for day in services.production_days()}
    except Exception as exc:
        return {"ok": False, "queued": False,
                "detail": f"build failed: {exc}"}
    orders_payload = {"site_id": push["site_id"],
                      "reporter": push.get("reporter") or {},
                      "licence": push.get("licence") or {},
                      "orders": push["orders"],
                      "inventory": push["inventory"],
                      "stock_counts": push["stock_counts"]}
    url, site, _ = _cfg()
    scope = _digest([url, site, os.path.realpath(db.DB_PATH)])
    previous = last_sync().get("checkpoint")
    if not isinstance(previous, dict) or previous.get("scope") != scope:
        previous = {}
    old_days = previous.get("days")
    if not isinstance(old_days, dict):
        old_days = {}
    day_hashes = {day: _digest(report) for day, report in reports.items()}
    checkpoint = {"scope": scope, "days": day_hashes, "snapshot": _digest(orders_payload)}
    changed = [report for day, report in reports.items() if old_days.get(day) != day_hashes[day]]
    for deleted in sorted(old_days.keys() - reports.keys()):
        changed.append(adapt_day_report({"day": deleted}))
    if not changed and checkpoint == previous:
        _save_state(True, "up to date", checkpoint)
        return {"ok": True, "queued": False, "detail": "up to date"}
    orders_payload["day_reports"] = changed
    try:
        reply = _post_json("/api/push-orders", orders_payload, timeout)
        if reply.get("inventory_saved") is not True:
            raise OSError("The dashboard did not confirm the inventory upload.")
        confirmed = reply.get("production_days_saved")
        if type(confirmed) is not int or confirmed != len(changed):
            raise OSError("The dashboard did not confirm the production history upload.")
    except Exception as exc:
        # Inventory is rebuilt from SQLite on each retry. Do not copy the
        # whole movement history into every offline queue entry.
        _queue({k: v for k, v in push.items() if k not in ("inventory", "day_report")})
        _save_state(False, str(exc))
        return {"ok": False, "queued": True, "detail": str(exc)}
    _save_state(True, "pushed", checkpoint)
    return {"ok": True, "queued": False, "detail": "pushed"}


# ---- licence heartbeat, one-time offer install, trial requests -------------

def _request(url: str, payload: dict, headers: dict, timeout: float) -> bytes:
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "User-Agent": f"Simpld/{VERSION}"})
        for name, value in headers.items():
            req.add_unredirected_header(name, value)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(256 * 1024)
    except urllib.error.HTTPError:
        raise
    except (OSError, ValueError) as exc:
        raise OSError(f"dashboard unreachable ({exc.__class__.__name__})") from None


def _json_reply(body: bytes) -> dict:
    try:
        reply = json.loads(body)
    except ValueError:
        raise OSError("dashboard returned a non-JSON reply") from None
    if not isinstance(reply, dict):
        raise OSError("dashboard returned an invalid reply")
    return reply


def _fresh_token(data: dict) -> str:
    token = data.get("token")
    expires_at = data.get("expires_at")
    if not isinstance(token, str) or not token.startswith("pt1.") or not isinstance(expires_at, str):
        return ""
    try:
        expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if expires.tzinfo and expires.astimezone(timezone.utc).timestamp() > time.time() + 5:
            return token
    except (ValueError, OverflowError, OSError):
        pass
    return ""


def push_token(force: bool = False, *, timeout: float = TIMEOUT,
               config: tuple[str, str, str] | None = None) -> str:
    url, site, _ = config or _cfg()
    licence = _licence()
    if not licence or licence.get("site_id") != site or not licence.get("serial"):
        raise OSError(setup_hint())
    try:
        secure = urlsplit(url).scheme == "https"
    except ValueError:
        secure = False
    if not secure:
        raise OSError("dashboard licence exchange requires HTTPS")
    binding = {"url": url, "site_id": site, "serial": licence["serial"]}
    path = os.path.join(_app_dir(), "sync_token.json")
    if not force:
        try:
            with open(path, encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and all(cached.get(name) == value for name, value in binding.items()):
                token = _fresh_token(cached)
                if token:
                    return token
        except (OSError, ValueError):
            pass
    try:
        reply = _json_reply(_request(url + "/api/auth/push-token",
                                     {"site_id": site, "licence": licence}, {}, timeout))
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (404, 405):
            raise OSError("This dashboard does not support automatic licence sync yet.") from None
        if exc.code == 503:
            raise OSError("The dashboard's licence exchange is temporarily unavailable.") from None
        raise OSError(f"HTTP {exc.code} from dashboard licence exchange") from None
    token = _fresh_token(reply)
    if not token or reply.get("ok") is not True:
        raise OSError("dashboard returned an invalid push token")
    temp_path = None
    try:
        os.makedirs(_app_dir(), exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=_app_dir(), encoding="utf-8", delete=False) as f:
            temp_path = f.name
            json.dump({**binding, "token": token, "expires_at": reply["expires_at"]}, f)
        os.replace(temp_path, path)
        temp_path = None
    except OSError:
        pass
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
    return token


def _auth_headers(config: tuple[str, str, str], timeout: float, force: bool = False) -> dict:
    key = config[2] or push_token(force, timeout=timeout, config=config)
    return {"Authorization": f"Bearer {key}"}


def _post_json(path: str, payload: dict, timeout: float = TIMEOUT, *,
               parse_json: bool = True) -> dict:
    config = _cfg()
    url, _, legacy_key = config
    headers = _auth_headers(config, timeout)
    for attempt in range(2):
        try:
            body = _request(url + path, payload, headers, timeout)
            return _json_reply(body) if parse_json else {}
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code != 401 or legacy_key or attempt:
                raise OSError(f"HTTP {exc.code} from dashboard") from None
            headers = _auth_headers(config, timeout, force=True)
    raise AssertionError("invalid dashboard retry state")


def _licence_snapshot() -> dict:
    try:
        from . import license as _LIC
        from .version import VERSION as _APP_VER
        st = _LIC.license_status()
        lic = st.get("lic") or {}
        return {
            "edition": str(lic.get("edition") or ""),
            "expires": str(lic.get("expires") or st.get("expires") or ""),
            "state": str(st.get("state") or ""),
            "days_left": _LIC.license_days_left(lic if lic else None),
            "packager_fp": str(lic.get("packager_fp") or _LIC.machine_fingerprint_safe() or ""),
            "app_version": str(_APP_VER or ""),
        }
    except Exception:
        return {}


def _install_offer(offer: dict) -> str:
    """Verify and save a delivered licence. Returns the serial now installed.

    The licence is only saved after verify_license() passes (signature and
    board binding). An offer whose serial is already installed is a no-op, so
    a re-delivered offer (ack lost) is harmless.
    """
    from . import license as _LIC
    lic = offer.get("licence")
    serial = str(offer.get("serial") or "")
    if not isinstance(lic, dict) or not serial or lic.get("serial") != serial:
        raise ValueError("offer is malformed")
    current = _LIC.load_license()
    if current and current.get("serial") == serial:
        return serial
    ok, reason = _LIC.verify_license(lic)
    if not ok:
        raise ValueError(f"offer rejected: {reason}")
    _LIC.save_license_file(lic)
    return serial


def licence_heartbeat() -> dict:
    """One heartbeat: report state, install any delivered licence, ack it.

    Returns {ok, installed: serial|None, detail}. Never raises. Offline or
    unconfigured sync is reported as ok=False with a short detail.
    """
    if not configured():
        return {"ok": False, "installed": None, "detail": "sync not set up"}
    _url, site, _key = _cfg()
    ack = ""
    installed = None
    try:
        reply = _post_json("/api/licence-heartbeat", {
            "site_id": site, "licence": _licence_snapshot(),
        })
        offer = reply.get("offer")
        if isinstance(offer, dict):
            installed = _install_offer(offer)
            ack = installed
        if ack:
            _post_json("/api/licence-heartbeat", {
                "site_id": site, "licence": _licence_snapshot(), "ack_serial": ack,
            })
        return {"ok": True, "installed": installed, "detail": "ok"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "installed": installed, "detail": str(exc)}


def request_trial(days: int, reason: str = "") -> dict:
    """Ask the vendor for a trial extension. Returns {ok, status, detail}."""
    if not configured():
        return {"ok": False, "status": "", "detail": "sync not set up"}
    _url, site, _key = _cfg()
    try:
        reply = _post_json("/api/trial-request", {
            "site_id": site, "days": int(days), "reason": str(reason or "")[:500],
        })
        return {"ok": True, "status": str(reply.get("status") or "pending"),
                "detail": "request sent"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "status": "", "detail": str(exc)}
