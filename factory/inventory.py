"""Packager-side raw material balances and immutable movement records."""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from .auth import require_permission
from .db import get_conn

_SCALE = 1000
_MAX_BALANCE = 999_999_999_999


def snapshot(path: str | None = None) -> dict:
    require_permission("stock.read", path)
    with closing(get_conn(path)) as conn, conn:
        conn.execute("BEGIN")
        materials = conn.execute(
            "SELECT id, name, unit, balance_milli / 1000.0 AS quantity "
            "FROM raw_materials WHERE archived = 0 ORDER BY name, id"
        ).fetchall()
        movements = conn.execute(
            "SELECT id, material_id, name, unit, action, actor, at, "
            "delta_milli / 1000.0 AS delta, balance_milli / 1000.0 AS balance "
            "FROM raw_material_movements ORDER BY id DESC"
        ).fetchall()
    return {"materials": [dict(row) for row in materials],
            "movements": [dict(row) for row in movements]}


def _text(value: str | None, label: str, limit: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    return text


def _milli(value: float | None) -> int:
    try:
        quantity = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Enter a valid quantity.") from None
    if not quantity.is_finite() or not 0 <= quantity <= Decimal("999999999.999"):
        raise ValueError("Quantity must be between 0 and 999999999.999.")
    scaled = quantity * _SCALE
    if scaled != scaled.to_integral_value():
        raise ValueError("Quantity can have at most three decimal places.")
    return int(scaled)


def change(action: str, *, material_id: int | None = None,
           name: str | None = None, unit: str | None = None,
           quantity: float | None = None, path: str | None = None) -> None:
    actor = require_permission("inventory.manage", path)["username"]
    if action not in ("added", "edited", "received", "used", "adjusted", "archived"):
        raise ValueError("Unknown inventory action.")
    amount = _milli(quantity) if action in ("added", "received", "used", "adjusted") else 0
    if action in ("received", "used") and amount == 0:
        raise ValueError("Enter a quantity greater than zero.")
    with closing(get_conn(path)) as conn, conn:
        # Serialize read-modify-write operations so parallel receipts cannot lose stock.
        conn.execute("BEGIN IMMEDIATE")
        if action == "added":
            name = _available_name(conn, name)
            unit = _text(unit, "Unit", 24)
            balance = amount
            previous = 0
            material_id = conn.execute(
                "INSERT INTO raw_materials (name, unit, balance_milli) VALUES (?, ?, ?)",
                (name, unit, balance),
            ).lastrowid
        else:
            if type(material_id) is not int or not 0 < material_id <= 2**53 - 1:
                raise ValueError("Select a raw material.")
            row = conn.execute(
                "SELECT name, unit, balance_milli FROM raw_materials WHERE id = ? AND archived = 0",
                (material_id,),
            ).fetchone()
            if row is None:
                raise ValueError("This raw material is no longer active.")
            name = (_available_name(conn, name, material_id) if action == "edited"
                    else row["name"])
            unit = row["unit"]
            previous = row["balance_milli"]
            balance = {
                "edited": previous, "received": previous + amount,
                "used": previous - amount, "adjusted": amount, "archived": 0,
            }[action]
            if balance < 0:
                raise ValueError("Quantity used exceeds available stock.")
            if balance > _MAX_BALANCE:
                raise ValueError("The resulting stock balance is out of range.")
            if (action == "edited" and name == row["name"]) or (
                action == "adjusted" and balance == previous
            ):
                return
            conn.execute(
                "UPDATE raw_materials SET name = ?, balance_milli = ?, archived = ? WHERE id = ?",
                (name, balance, action == "archived", material_id),
            )
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT INTO raw_material_movements "
            "(material_id, name, unit, action, delta_milli, balance_milli, actor, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (material_id, name, unit, action, balance - previous, balance, actor, at),
        )


def _available_name(conn, value: str | None, material_id: int = 0) -> str:
    name = _text(value, "Name", 100)
    if conn.execute(
        "SELECT 1 FROM raw_materials WHERE name = ? AND archived = 0 AND id <> ?",
        (name, material_id),
    ).fetchone():
        raise ValueError("An active raw material already uses that name.")
    return name
