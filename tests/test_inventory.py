import sqlite3

import pytest

from factory import auth, inventory, db
from tests._auth_helper import fresh_db


def test_inventory_lifecycle_records_each_balance_and_keeps_history():
    path = fresh_db()
    inventory.change("added", name="BOPP", unit="kg", quantity=0.1, path=path)
    row, = inventory.snapshot(path)["materials"]
    mid = row["id"]
    inventory.change("received", material_id=mid, quantity=0.2, path=path)
    inventory.change("used", material_id=mid, quantity=0.101, path=path)
    inventory.change("edited", material_id=mid, name="BOPP film", path=path)
    inventory.change("adjusted", material_id=mid, quantity=0.25, path=path)
    assert inventory.snapshot(path)["materials"] == [
        {"id": mid, "name": "BOPP film", "unit": "kg", "quantity": 0.25}
    ]
    inventory.change("archived", material_id=mid, path=path)
    snapshot = inventory.snapshot(path)
    assert snapshot["materials"] == []
    assert [(row["action"], row["delta"], row["balance"])
            for row in snapshot["movements"]] == [
        ("archived", -0.25, 0),
        ("adjusted", 0.051, 0.25),
        ("edited", 0, 0.199),
        ("used", -0.101, 0.199),
        ("received", 0.2, 0.3),
        ("added", 0.1, 0.1),
    ]
    assert {row["actor"] for row in snapshot["movements"]} == {"admin"}
    assert all(row["at"].endswith("Z") for row in snapshot["movements"])
    inventory.change("added", name="BOPP film", unit="kg", quantity=0, path=path)
    assert inventory.snapshot(path)["materials"][0]["id"] != mid


def test_rejected_inventory_change_leaves_balance_and_history_intact():
    path = fresh_db()
    inventory.change("added", name="Paint", unit="L", quantity=2, path=path)
    initial = inventory.snapshot(path)
    mid = initial["materials"][0]["id"]
    with pytest.raises(ValueError, match="already uses"):
        inventory.change("added", name=" paint ", unit="L", quantity=1, path=path)
    for value in (float("inf"), float("nan"), 0.0001, -1):
        with pytest.raises(ValueError):
            inventory.change("adjusted", material_id=mid, quantity=value, path=path)
    with pytest.raises(ValueError, match="exceeds available stock"):
        inventory.change("used", material_id=mid, quantity=2.001, path=path)

    conn = db.get_conn(path)
    try:
        conn.execute("CREATE TRIGGER reject_history BEFORE INSERT ON raw_material_movements "
                     "BEGIN SELECT RAISE(ABORT, 'test history error'); END")
    finally:
        conn.close()
    with pytest.raises(sqlite3.IntegrityError, match="test history error"):
        inventory.change("received", material_id=mid, quantity=1, path=path)
    assert inventory.snapshot(path) == initial


@pytest.mark.parametrize(("username", "password"),
                         [("packager", "pack123"), ("dispatcher", "dispatch123")])
def test_raw_material_writes_are_admin_only(username, password):
    path = fresh_db()
    inventory.change("added", name="Paint", unit="L", quantity=2, path=path)
    assert auth.authenticate(username, password, path)
    assert inventory.snapshot(path)["materials"][0]["name"] == "Paint"
    with pytest.raises(PermissionError):
        inventory.change("archived", material_id=1, path=path)
    assert inventory.snapshot(path)["materials"][0]["quantity"] == 2
