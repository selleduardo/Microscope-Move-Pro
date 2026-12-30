import configparser
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

import config as app_config
from fakes import FakeCapture, FakeCorvus
from hardware import CorvusStage, USBCam


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def slot_errors(monkeypatch):
    """Exceptions raised inside Qt slots/event handlers (PyQt6 routes them to sys.excepthook)."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: errors.append(v))
    return errors


@pytest.fixture
def dialogs(monkeypatch):
    """Record message boxes instead of blocking on them. Set dialogs.answer for QMessageBox.exec."""

    class Recorder(list):
        answer = QMessageBox.StandardButton.Ok

    rec = Recorder()

    def static(kind):
        def show(parent, title, text, *args, **kwargs):
            rec.append((kind, title, text))
            return QMessageBox.StandardButton.Ok
        return show

    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(static(kind)))

    def exec_(box):
        rec.append(("exec", box.windowTitle(), box.text() + "\n" + box.informativeText()))
        return rec.answer

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    return rec


@pytest.fixture
def devices(monkeypatch):
    """Fake Corvus and camera, reset for each test."""
    FakeCorvus.fail_connect = False
    FakeCorvus.no_reply = False
    FakeCorvus.caldone = 3
    FakeCorvus.cal_polls = 2
    FakeCorvus.move_polls = 3
    FakeCorvus.limits_um = [(0.0, 20000.0), (0.0, 80000.0), (0.0, 15000.0)]
    FakeCorvus.instances = []
    FakeCapture.working = True
    FakeCapture.instances = []
    monkeypatch.setattr(CorvusStage, "CorvusLink", FakeCorvus)
    monkeypatch.setattr(USBCam.cv2, "VideoCapture", FakeCapture)
    return FakeCorvus, FakeCapture


@pytest.fixture
def make_window(qapp, devices, dialogs, slot_errors, monkeypatch, tmp_path):
    """Build a MainWindow without touching the repository's config.ini/positions.txt."""
    import gui.MainWindow as mw

    def defaults():
        cfg = configparser.ConfigParser()
        cfg.read_string(app_config.DEFAULT_CONFIG_TEXT)
        return cfg

    monkeypatch.setattr(mw, "load_config", defaults)
    monkeypatch.setattr(mw, "POSITIONS_FILE", tmp_path / "positions.txt")
    windows = []

    def make():
        w = mw.MainWindow()
        w.resize(1200, 800)
        qapp.processEvents()
        windows.append(w)
        return w

    yield make
    for w in windows:
        w.close()
        w.deleteLater()
    qapp.processEvents()


@pytest.fixture
def stage():
    """The fake controller instance created by the window under test."""
    def get():
        return FakeCorvus.instances[-1]
    return get
