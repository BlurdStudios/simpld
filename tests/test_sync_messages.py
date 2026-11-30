"""Sync buttons: zero-config messaging and visible push failures."""
import os
import sys
from contextvars import ContextVar
from threading import Event, get_ident
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from factory import sync as S
from factory.ui import main_window as MW
from factory.ui import pages_misc as PM
from factory.ui import settings_dialog as SD
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton


def _unconfigured(tmp_path, monkeypatch):
    monkeypatch.delenv("SIMPLD_SYNC_URL", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_SITE_ID", raising=False)
    monkeypatch.delenv("SIMPLD_SYNC_KEY", raising=False)
    monkeypatch.setenv("SIMPLD_DB", str(tmp_path / "empty.db"))
    monkeypatch.setenv("SIMPLD_DATA_DIR", str(tmp_path / "appdata"))


def test_sidebar_sync_now_shows_setup_hint_when_unconfigured(tmp_path, monkeypatch):
    _unconfigured(tmp_path, monkeypatch)
    window = mock.Mock(_sync_busy=False)
    with mock.patch.object(MW.DA, "is_lan", return_value=False), \
         mock.patch.object(MW.QMessageBox, "information") as info, \
         mock.patch.object(S, "push_now") as push:
        MW.MainWindow._start_sync(window)
    push.assert_not_called()
    msg = info.call_args.args[2]
    assert "vendor" in msg.lower()
    assert "nothing to enter" in msg.lower()
    assert "Settings" not in msg


def test_summary_sync_now_uses_same_setup_hint(tmp_path, monkeypatch):
    _unconfigured(tmp_path, monkeypatch)
    page = mock.Mock()
    with mock.patch.object(PM.QMessageBox, "information") as info:
        PM.SummaryPage.sync_now(page)
    msg = info.call_args.args[2]
    assert msg == S.setup_hint()
    assert "Settings" not in msg


def test_sidebar_sync_runs_once_in_background_and_surfaces_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMPLD_SYNC_URL", "https://dash.example")
    monkeypatch.setenv("SIMPLD_SYNC_SITE_ID", "site")
    monkeypatch.setenv("SIMPLD_SYNC_KEY", "k")
    monkeypatch.setattr(MW.DA, "is_lan", lambda: False)
    app = QApplication.instance() or QApplication([])
    window = MW.MainWindow.__new__(MW.MainWindow)
    QMainWindow.__init__(window)
    window.pages = {}
    window._sync_busy = False
    window.btn_sync = QPushButton("Sync now", window)
    window._sync_bridge = MW._SyncBridge(window)
    window._sync_bridge.done.connect(window._on_sync)
    loop = QEventLoop()
    window._sync_bridge.done.connect(loop.quit)
    release_worker = Event()
    user = ContextVar("test_user")
    user.set("admin")
    callers = []
    res = {"ok": False, "queued": False, "detail": "HTTP 401 from dashboard push"}

    def push():
        callers.append((get_ident(), user.get()))
        release_worker.wait(2)
        return res

    with mock.patch.object(S, "push_now", side_effect=push), \
         mock.patch.object(MW.QMessageBox, "warning") as warn:
        window._start_sync()
        assert not window.btn_sync.isEnabled()
        assert window.btn_sync.text().strip() == "Syncing…"
        window._start_sync()
        release_worker.set()
        QTimer.singleShot(2000, loop.quit)
        loop.exec()
    assert len(callers) == 1
    assert callers[0][0] != get_ident()
    assert callers[0][1] == "admin"
    assert "HTTP 401" in warn.call_args.args[2]
    assert window.btn_sync.isEnabled()


def test_settings_keeps_sync_status_without_upload_button():
    app = QApplication.instance() or QApplication([])
    dialog = SD.SettingsDialog()
    assert dialog.s_status.text()
    assert all(button.text() != "Sync now" for button in dialog.findChildren(QPushButton))
