"""Ready Stock: packed boxes available for dispatch. No customer shown (decoupled).

Main view is one card per product (job) with its stock numbers. Clicking a
card opens that product's box table on its own page; Back returns to cards.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
                               QMessageBox, QAbstractItemView, QFrame, QGridLayout,
                               QScrollArea, QStackedWidget, QSizePolicy, QTabWidget,
                               QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout)
from factory import data_access as DA
from factory.db import bare_carton_no, floor_box_no, job_label
from factory.hardware import mock as HW
from factory.ui.label_preview import CartonLabelDialog, PackingSlipDialog, VerifyDialog
from factory.ui.styles import style_button


def _show_backend_error(parent, exc) -> None:
    """Surface LAN/auth failures without crashing or misleading success."""
    try:
        msg, kind = DA.describe_error(exc)
    except Exception:
        msg, kind = (str(exc) or "Request failed."), "other"
    if kind == "auth":
        QMessageBox.warning(parent, "Session expired",
                            f"{msg}")
    elif kind == "connection":
        QMessageBox.warning(parent, "Connection issue", msg)
    elif kind == "remote":
        QMessageBox.warning(parent, "Not available", msg)
    else:
        QMessageBox.warning(parent, "Stock", msg)


class JobCodeTile(QFrame):
    """Small clickable tile showing one job code's stock inside a product card."""

    clicked = Signal(int)

    def __init__(self, job_id: int, code: str, boxes: int, kg: float):
        super().__init__()
        self.job_id = job_id
        self.setProperty("card", True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(90)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(2)
        c = QLabel(code or "—")
        c.setProperty("field", "caption")
        c.setAlignment(Qt.AlignCenter)
        v.addWidget(c)
        b = QLabel(f"{boxes} box{'es' if boxes != 1 else ''}")
        b.setProperty("stat", "value")
        b.setAlignment(Qt.AlignCenter)
        v.addWidget(b)
        w = QLabel(f"{kg:.3f} kg")
        w.setProperty("hint", True)
        w.setAlignment(Qt.AlignCenter)
        v.addWidget(w)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.job_id)
        super().mousePressEvent(event)


class ProductCard(QFrame):
    """Full-width product card: header (name + total boxes, weight below)
    plus a row of job-code tiles inside."""

    def __init__(self, name: str, total_boxes: int, total_kg: float,
                 tiles: list):
        super().__init__()
        self.setProperty("card", True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        # Header row: product name (left) + total boxes (right).
        head = QHBoxLayout()
        head.setSpacing(8)
        name_lbl = QLabel(name)
        name_lbl.setWordWrap(True)
        name_lbl.setStyleSheet("font-size: 16px; font-weight: 600;")
        head.addWidget(name_lbl, 1)
        boxes_lbl = QLabel(f"{total_boxes} box{'es' if total_boxes != 1 else ''}")
        boxes_lbl.setProperty("stat", "value")
        boxes_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(boxes_lbl)
        v.addLayout(head)
        # Weight below the header.
        wt = QLabel(f"{total_kg:.3f} kg total")
        wt.setProperty("hint", True)
        v.addWidget(wt)
        # Job-code breakdown in small boxes.
        if tiles:
            row = QHBoxLayout()
            row.setSpacing(8)
            for tile in tiles:
                row.addWidget(tile, 1)
            row.addStretch(0)
            v.addLayout(row)

    def mousePressEvent(self, event):
        # The card itself is not clickable; the job-code tiles handle navigation.
        super().mousePressEvent(event)


class StockPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("readyStockPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 16, 0, 16)
        lay.setSpacing(16)
        ht = QLabel("Ready stock")
        ht.setProperty("page", "title")
        lay.addWidget(ht)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("readyStockTabs")
        lay.addWidget(self.tabs, 1)
        finished = QWidget()
        self.tabs.addTab(finished, "Finished Goods")
        lay = QVBoxLayout(finished)
        lay.setContentsMargins(0, 16, 0, 0)
        lay.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search box / job…  (Enter)")
        self.search.setMinimumHeight(40)
        self.search.returnPressed.connect(self.refresh)
        bar.addWidget(self.search, 1)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.setMinimumHeight(40)
        style_button(self.btn_refresh, "secondary")
        bar.addWidget(self.btn_refresh)
        self.btn_reprint = QPushButton("Reprint label")
        self.btn_reprint.setMinimumHeight(40)
        style_button(self.btn_reprint, "secondary")
        bar.addWidget(self.btn_reprint)
        self.btn_slip = QPushButton("Packing slip")
        self.btn_slip.setMinimumHeight(40)
        style_button(self.btn_slip, "secondary")
        bar.addWidget(self.btn_slip)
        lay.addLayout(bar)
        scan = QHBoxLayout()
        scan.setSpacing(8)
        scan_cap = QLabel("Scan QR to verify")
        scan_cap.setProperty("field", "caption")
        scan.addWidget(scan_cap)
        self.verify_scan = QLineEdit()
        self.verify_scan.setPlaceholderText("Click here, scan box… (Enter)")
        self.verify_scan.setMinimumHeight(40)
        self.verify_scan.setProperty("scan", True)
        self.verify_scan.returnPressed.connect(self.verify)
        scan.addWidget(self.verify_scan, 1)
        lay.addLayout(scan)
        self.count = QLabel("")
        self.count.setProperty("count", True)
        self.count.setWordWrap(True)
        lay.addWidget(self.count)

        # Page 0: product cards. Page 1: one product's boxes.
        self.stack = QStackedWidget()
        cards_page = QWidget()
        cards_lay = QVBoxLayout(cards_page)
        cards_lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(10)
        self.grid.setContentsMargins(0, 4, 0, 4)
        self.grid.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.grid_host)
        cards_lay.addWidget(self.scroll, 1)
        self.stack.addWidget(cards_page)

        detail_page = QWidget()
        detail_lay = QVBoxLayout(detail_page)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.btn_back = QPushButton("← Back to products")
        self.btn_back.setMinimumHeight(40)
        style_button(self.btn_back, "secondary")
        head.addWidget(self.btn_back)
        self.detail_title = QLabel("")
        self.detail_title.setProperty("field", "caption")
        head.addWidget(self.detail_title, 1)
        detail_lay.addLayout(head)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Box No", "Job", "Bundle", "Reels", "Rolls", "Wt Kg", "Packed"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFocusPolicy(Qt.NoFocus)
        detail_lay.addWidget(self.table, 1)
        self.stack.addWidget(detail_page)
        lay.addWidget(self.stack, 1)

        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_reprint.clicked.connect(self.reprint)
        self.btn_slip.clicked.connect(self.slip)
        self.btn_back.clicked.connect(self.show_cards)
        self._rows: list[dict] = []
        self._view_rows: list[dict] = []
        self._job_id: int | None = None
        self._offline = False
        self._build_inventory_tabs()
        self.tabs.currentChanged.connect(lambda index: self.refresh_inventory() if index else None)
        self.refresh()
        if DA.is_lan():
            # Remote dispatcher auto-refresh without restarting; errors
            # surface clearly with no local fallback.
            self._timer = QTimer(self)
            self._timer.timeout.connect(self.refresh)
            self._timer.start(15000)

    def _set_offline(self, offline: bool, msg: str = ""):
        self._offline = offline
        try:
            self.btn_reprint.setEnabled(not offline)
            self.btn_slip.setEnabled(not offline)
        except Exception:
            pass
        if offline and msg:
            self.count.setText(f"Connection issue — {msg}")
            self.count.setProperty("empty", True)
            try:
                s = self.count.style()
                s.unpolish(self.count)
                s.polish(self.count)
            except Exception:
                pass

    def refresh(self):
        if self.tabs.currentIndex() > 0:
            self.refresh_inventory()
        q = (self.search.text() or "").strip().upper()
        try:
            rows = DA.ready_stock()
        except Exception as e:
            self._set_offline(True, DA.describe_error(e)[0])
            return
        self._set_offline(False)
        if q:
            rows = [r for r in rows if q in r["carton_no"].upper()
                    or q == bare_carton_no(r["carton_no"])
                    or q == floor_box_no(r)
                    or q in str(r["job_no"]) or q in r["job_name"].upper()
                    or q in str(r.get("job_code") or "").upper()]
        self._rows = rows
        if self._job_id is not None:
            self._render_table(self._job_id)
        else:
            self._render_cards()
        self._update_count()

    @staticmethod
    def _inventory_table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(44)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        return table

    def _build_inventory_tabs(self):
        self.materials_table = self._inventory_table(["Material", "Current balance", "Unit"])
        self.movements_table = self._inventory_table(
            ["Date and time (UTC)", "Administrator", "Material", "Action",
             "Quantity change", "Resulting balance", "Unit"])
        for column in (0, 3, 4, 5):
            self.movements_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents)
        self._materials = []
        self._material_actions = []
        self._inventory_status = []
        for title, table in (("Raw Materials", self.materials_table),
                             ("Movement History", self.movements_table)):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 16, 0, 0)
            layout.setSpacing(12)
            toolbar = QHBoxLayout()
            toolbar.setSpacing(8)
            layout.addLayout(toolbar)
            if table is self.materials_table and not DA.is_lan() and (
                    DA.current_user() or {}).get("role") == "admin":
                actions = QHBoxLayout()
                actions.setSpacing(8)
                for action, label in (
                        ("added", "Add material"), ("edited", "Edit name"),
                        ("received", "Receive"), ("used", "Use"),
                        ("adjusted", "Correct balance"), ("archived", "Archive")):
                    button = QPushButton(label)
                    button.setMinimumHeight(40)
                    style_button(button, "primary" if action == "added" else "secondary")
                    button.clicked.connect(lambda checked=False, a=action: self._change_material(a))
                    (toolbar if action == "added" else actions).addWidget(button)
                    self._material_actions.append((action, button))
                actions.addStretch()
                layout.addLayout(actions)
            toolbar.addStretch()
            refresh = QPushButton("Refresh")
            refresh.setMinimumHeight(40)
            style_button(refresh, "secondary")
            refresh.clicked.connect(self.refresh_inventory)
            toolbar.addWidget(refresh)
            status = QLabel()
            status.setWordWrap(True)
            status.setProperty("hint", True)
            layout.addWidget(status)
            self._inventory_status.append(status)
            layout.addWidget(table, 1)
            self.tabs.addTab(page, title)
        self._inventory_available = False
        self.materials_table.itemSelectionChanged.connect(self._update_material_actions)
        self._update_material_actions()

    def _selected_material(self):
        rows = self.materials_table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self._materials):
            return self._materials[rows[0].row()]
        return None

    def _update_material_actions(self):
        material = self._selected_material()
        for action, button in self._material_actions:
            button.setEnabled(self._inventory_available and (action == "added" or material is not None))

    @staticmethod
    def _fill_inventory_table(table, rows):
        table.clearSelection()
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                table.setItem(row, col, QTableWidgetItem(str(value)))

    def refresh_inventory(self):
        selected_id = (self._selected_material() or {}).get("id")
        try:
            snapshot = DA.inventory_snapshot()
        except Exception as exc:
            self._inventory_available = False
            self._materials = []
            self._fill_inventory_table(self.materials_table, [])
            self._fill_inventory_table(self.movements_table, [])
            for label in self._inventory_status:
                label.setText(DA.describe_error(exc)[0])
                label.show()
        else:
            self._inventory_available = True
            self._materials = snapshot["materials"]
            movements = snapshot["movements"]
            self._fill_inventory_table(self.materials_table, [
                (row["name"], f'{row["quantity"]:.3f}', row["unit"]) for row in self._materials])
            self._fill_inventory_table(self.movements_table, [
                (row["at"].replace("T", " ").removesuffix("Z"), row["actor"], row["name"],
                 {"used": "Used", "adjusted": "Corrected"}.get(row["action"], row["action"].capitalize()),
                 f'{row["delta"]:+.3f}' if row["delta"] else "0.000",
                 f'{row["balance"]:.3f}', row["unit"]) for row in movements])
            for label, rows, empty in zip(self._inventory_status,
                                          (self._materials, movements),
                                          ("No raw materials.", "No recorded movements.")):
                label.setText(empty)
                label.setVisible(not rows)
            for row, material in enumerate(self._materials):
                if material["id"] == selected_id:
                    self.materials_table.selectRow(row)
                    break
        self._update_material_actions()

    def _change_material(self, action):
        material = self._selected_material()
        if not self._inventory_available or (action != "added" and material is None):
            return
        if action == "archived":
            message = f'Archive {material["name"]}?'
            if material["quantity"]:
                message += (
                    f'\nThe balance of {material["quantity"]:.3f} {material["unit"]} '
                    "will be removed and recorded in Movement History.")
            answer = QMessageBox.question(
                self, "Archive material", message,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                try:
                    DA.inventory_change(action, material_id=material["id"])
                except Exception as exc:
                    _show_backend_error(self, exc)
                else:
                    self.refresh_inventory()
            return

        dialog = QDialog(self)
        title, quantity_label = {
            "added": ("Add material", "Opening balance"),
            "edited": ("Edit name", ""),
            "received": ("Receive material", "Quantity received"),
            "used": ("Use material", "Quantity used"),
            "adjusted": ("Correct balance", "New balance"),
        }[action]
        dialog.setWindowTitle(title)
        form = QFormLayout(dialog)
        form.setContentsMargins(20, 20, 20, 20)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        name = unit = quantity = None
        if action in ("added", "edited"):
            name = QLineEdit(material["name"] if action == "edited" else "")
            form.addRow("Material name", name)
        else:
            material_label = QLabel(material["name"])
            material_label.setTextFormat(Qt.PlainText)
            form.addRow("Material", material_label)
        if action == "added":
            unit = QLineEdit()
            form.addRow("Unit", unit)
        if quantity_label:
            quantity = QDoubleSpinBox()
            quantity.setDecimals(3)
            quantity.setMaximum(999_999_999.999)
            if action in ("received", "used"):
                quantity.setMinimum(0.001)
            if action != "added":
                quantity.setSuffix(" " + material["unit"])
                balance = QLabel(f'{material["quantity"]:.3f} {material["unit"]}')
                balance.setTextFormat(Qt.PlainText)
                form.addRow("Current balance", balance)
            if action == "adjusted":
                quantity.setValue(material["quantity"])
            form.addRow(quantity_label, quantity)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        form.addRow(buttons)

        def save():
            try:
                DA.inventory_change(
                    action, material_id=material["id"] if action != "added" else None,
                    name=name.text() if name is not None else None,
                    unit=unit.text() if unit is not None else None,
                    quantity=quantity.value() if quantity is not None else None)
            except Exception as exc:
                _show_backend_error(dialog, exc)
            else:
                dialog.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == QDialog.Accepted:
            self.refresh_inventory()

    def _jobs(self) -> dict[int, list[dict]]:
        jobs: dict[int, list[dict]] = {}
        for r in self._rows:
            jobs.setdefault(int(r["job_id"]), []).append(r)
        return jobs

    def _products(self) -> dict:
        """Group ready stock by product (job_name), then by job (job_id).

        Returns {product_name: {job_id: [rows]}}.
        """
        products: dict = {}
        for r in self._rows:
            pname = r.get("job_name") or ""
            jid = int(r["job_id"])
            products.setdefault(pname, {}).setdefault(jid, []).append(r)
        return products

    def _render_cards(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        products = self._products()
        ordered = sorted(products.items(), key=lambda kv: str(kv[0]))
        for i, (pname, jobs) in enumerate(ordered):
            total_boxes = 0
            total_kg = 0.0
            tiles = []
            for jid, rows in jobs.items():
                boxes = len(rows)
                kg = sum(float(r.get("total_net") or 0) for r in rows)
                code = rows[0].get("job_code") or ""
                total_boxes += boxes
                total_kg += kg
                tile = JobCodeTile(jid, str(code), boxes, kg)
                tile.clicked.connect(self.show_product)
                tiles.append(tile)
            card = ProductCard(pname, total_boxes, total_kg, tiles)
            self.grid.addWidget(card, i, 0)
        for c in range(1):
            self.grid.setColumnStretch(c, 1)

    def _render_table(self, job_id: int):
        rows = self._jobs().get(job_id, [])
        self._view_rows = rows
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            self.table.setItem(i, 0, QTableWidgetItem(floor_box_no(r)))
            self.table.setItem(i, 1, QTableWidgetItem(job_label(r)))
            self.table.setItem(i, 2, QTableWidgetItem(str(r["bundle_no"])))
            self.table.setItem(i, 3, QTableWidgetItem(
                str(r["num_reels"]) if r["num_reels"] else "—"))
            self.table.setItem(i, 4, QTableWidgetItem(
                ",".join(map(str, r["rolls"])) if r["rolls"] else "—"))
            self.table.setItem(i, 5, QTableWidgetItem(f"{r['total_net']:.3f}"))
            self.table.setItem(i, 6, QTableWidgetItem(r["packed_at"][:16]))
        if rows:
            self.detail_title.setText(job_label(rows[0]))
        else:
            self.detail_title.setText("")
            self.show_cards()

    def show_product(self, job_id: int):
        self._job_id = int(job_id)
        self._render_table(self._job_id)
        if self._job_id is not None and self._view_rows:
            self.stack.setCurrentIndex(1)
        self._update_count()

    def show_cards(self):
        self._job_id = None
        self.stack.setCurrentIndex(0)
        self._update_count()

    def _update_count(self):
        if self._job_id is not None and self._view_rows:
            rows = self._view_rows
            tot = sum(r["total_net"] for r in rows)
            text = f"{len(rows)} boxes  |  {tot:.3f} Kg"
            empty = False
        elif self._rows:
            tot = sum(r["total_net"] for r in self._rows)
            text = (f"In stock: {len(self._rows)} boxes across "
                    f"{len(self._products())} products  |  {tot:.3f} Kg")
            empty = False
        else:
            text = "No boxes in stock — pack boxes in Packaging."
            empty = True
        self.count.setText(text)
        self.count.setProperty("empty", empty)
        try:
            s = self.count.style()
            s.unpolish(self.count)
            s.polish(self.count)
        except Exception:
            pass

    def selected(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        i = rows[0].row()
        return self._view_rows[i] if 0 <= i < len(self._view_rows) else None

    def reprint(self):
        r = self.selected()
        if not r:
            return QMessageBox.warning(self, "Stock", "Select a box row first.")
        if self._offline:
            return QMessageBox.warning(
                self, "Connection issue",
                "Not connected to the packager. Reconnect, then refresh before retrying.")
        try:
            detail = DA.carton_detail(r["id"])
        except Exception as e:
            return _show_backend_error(self, e)
        CartonLabelDialog(self, detail, HW.printer).exec()

    def slip(self):
        r = self.selected()
        if not r:
            return QMessageBox.warning(
                self, "Slip",
                "Open a product, select any of its boxes, then print its packing slip.\n"
                "Reel-only jobs have no boxes — open their packing slip "
                "from the Jobs page.")
        if self._offline:
            return QMessageBox.warning(
                self, "Connection issue",
                "Not connected to the packager. Reconnect, then refresh before retrying.")
        PackingSlipDialog(self, r["job_id"]).exec()

    def verify(self):
        """Scanner re-verification: scan any box QR (Ready or dispatched),
        see its batch + box details and dispatch status."""
        code = self.verify_scan.text()
        self.verify_scan.clear()
        if not code.strip():
            return
        try:
            found = DA.carton_verify(code)
        except Exception as e:
            self.verify_scan.setFocus()
            return _show_backend_error(self, e)
        if not found:
            self.verify_scan.setFocus()
            return QMessageBox.warning(
                self, "Verify", f"Unknown box QR: {code.strip().upper()}")
        d = found["detail"]
        for r in self._rows:
            if r["carton_no"] == d["carton_no"]:
                self.show_product(int(r["job_id"]))
                for i, vr in enumerate(self._view_rows):
                    if vr["carton_no"] == d["carton_no"]:
                        self.table.selectRow(i)
                        break
                break
        self.verify_scan.setFocus()
        VerifyDialog(self, found).exec()
