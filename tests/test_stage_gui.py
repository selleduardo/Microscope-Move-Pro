"""Stage control through the GUI, against the fake Corvus (no hardware)."""

import pytest
from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox

from gui.MainWindow import ICONS_DIR
from hardware import CorvusStage


def led_is(label, color):
    return label.pixmap().toImage() == QPixmap(str(ICONS_DIR / f"led_{color}.png")).toImage()


def poll_until_stopped(w, qapp):
    for _ in range(20):
        w.UpdateMotorsPos()
        qapp.processEvents()
        if not w.getposTimer.isActive():
            return
    raise AssertionError("stage never reported stopped")


def xyz(command):
    return [float(v) for v in command.split()[:3]]


def test_step_move_and_led(make_window, stage, qapp):
    w = make_window()
    s = stage()
    w.xyStepSpin.setValue(0.5)
    w.MoveRight()
    assert s.moves()[-1].endswith("rmove")
    assert xyz(s.moves()[-1]) == [500.0, 0.0, 0.0]
    # achado 6: MoveRight must light the X LED, not Z
    assert led_is(w.xOK, "yellow")
    assert led_is(w.zOK, "green")
    poll_until_stopped(w, qapp)
    assert w.xPosSpin.value() == pytest.approx(1.5)
    assert led_is(w.xOK, "green")


def test_polling_during_move_sends_no_moves(make_window, stage, qapp):
    """N4: showing the position while moving must not command a new move."""
    w = make_window()
    s = stage()
    w.MoveUp()
    assert len(s.moves()) == 1
    poll_until_stopped(w, qapp)
    qapp.processEvents()
    assert len(s.moves()) == 1


def test_second_move_refused_while_moving(make_window, stage):
    w = make_window()
    s = stage()
    w.MoveRight()
    w.MoveRight()
    assert len(s.moves()) == 1
    assert "moving" in w.statusbar.currentMessage()


def test_relative_move_clamped_to_travel(make_window, stage, qapp):
    w = make_window()
    s = stage()
    w.xyStepSpin.setValue(25)
    w.MoveRight()  # from x = 1 mm; the fake's X travel is 0 to 20 mm
    assert xyz(s.moves()[-1])[0] == pytest.approx((20.0 - 1.0) * 1000)
    poll_until_stopped(w, qapp)
    w.MoveLeft()
    poll_until_stopped(w, qapp)
    assert s.pos[0] == pytest.approx(0.0)
    n = len(s.moves())
    w.MoveLeft()
    assert len(s.moves()) == n
    assert "limit" in w.statusbar.currentMessage()


def test_double_click_sends_one_xy_move(make_window, stage, qapp):
    """N9: X and Y from a double click go in one command; Y must not undo X."""
    w = make_window()
    w.OnStartButClicked()
    qapp.processEvents()
    s = stage()
    n = len(s.moves())
    cx, cy = w.camView.width() // 2, w.camView.height() // 2
    QTest.mouseDClick(w.camOverlay, Qt.MouseButton.LeftButton, pos=QPoint(cx + 100, cy - 80))
    qapp.processEvents()
    moves = s.moves()[n:]
    assert len(moves) == 1
    x, y, z = xyz(moves[0])
    assert x > 1000.0 and y > 2000.0 and z == 3000.0


def test_go_to_saved_position_is_one_move(make_window, stage, qapp):
    w = make_window()
    s = stage()
    n = len(s.moves())
    w.savedposCombo.setCurrentIndex(1)  # default "[12.500, 12.500, 12.500]"
    w.GoToPos()
    qapp.processEvents()
    assert [xyz(m) for m in s.moves()[n:]] == [[12500.0, 12500.0, 12500.0]]


def test_spin_edit_keeps_other_axes_at_real_position(make_window, stage, qapp):
    """Axes the user did not edit keep the controller's position (e.g. after joystick use)."""
    w = make_window()
    s = stage()
    s.pos = [4000.0, 5000.0, 6000.0]  # moved with the joystick; spin boxes are stale
    w.zPosSpin.setValue(7.0)
    qapp.processEvents()
    assert xyz(s.moves()[-1]) == [4000.0, 5000.0, 7000.0]


def test_right_drag_jog(make_window, stage, qapp, slot_errors):
    w = make_window()
    w.OnStartButClicked()
    qapp.processEvents()
    s = stage()
    cx, cy = w.camView.width() // 2, w.camView.height() // 2
    QTest.mousePress(w.camOverlay, Qt.MouseButton.RightButton, pos=QPoint(cx, cy))
    assert w.movXYTimer.isActive()
    QTest.mouseMove(w.camOverlay, QPoint(cx + 200, cy - 100))
    w.MoveXYCont()
    dx, dy, dz = xyz(s.moves()[-1])
    assert dx > 0 and dy > 0 and dz == 0.0
    QTest.mouseRelease(w.camOverlay, Qt.MouseButton.RightButton, pos=QPoint(cx + 200, cy - 100))
    assert not w.movXYTimer.isActive()
    assert b"\x03" in s.serial.written
    assert s.vel == 500.0  # start-up velocity restored after the jog
    assert not slot_errors


def test_z_slider_jog(make_window, stage, qapp, slot_errors):
    """N1: dragging the Z slider raised TypeError (float interval) and aborted the app."""
    w = make_window()
    s = stage()
    w.zSlider.sliderPressed.emit()
    w.zSlider.setValue(500)
    w.zSlider.sliderMoved.emit(500)
    assert w.movZTimer.interval() == 100
    w.MoveZCont()
    assert xyz(s.moves()[-1])[2] < 0  # slider up = Z up = -Z on the controller
    w.zSlider.sliderReleased.emit()
    assert not w.movZTimer.isActive()
    assert w.zSlider.value() == 0
    assert b"\x03" in s.serial.written
    assert s.vel == 500.0
    assert not slot_errors


def test_emergency_stops_timers_and_sends_ctrl_c(make_window, stage, qapp):
    w = make_window()
    s = stage()
    for timer in (w.movXYTimer, w.movZTimer, w.getcontposTimer):
        timer.start()
    w.emergBut.click()
    assert s.serial.written[-1] == b"\x03"
    assert "abort" in s.sent
    assert not any(t.isActive() for t in (w.movXYTimer, w.movZTimer, w.getcontposTimer))


def test_escape_shortcut_is_emergency_stop(make_window, stage, qapp):
    w = make_window()
    s = stage()
    w.activateWindow()
    QTest.qWaitForWindowActive(w)
    QTest.keyClick(w, Qt.Key.Key_Escape)
    assert b"\x03" in s.serial.written


def test_corvus_missing(make_window, devices, dialogs, qapp):
    FakeCorvus, _ = devices
    FakeCorvus.fail_connect = True
    w = make_window()
    warning = [d for d in dialogs if d[0] == "warning"]
    assert warning and warning[0][1] == "Corvus not connected" and "COM5" in warning[0][2]
    assert led_is(w.xOK, "red")
    w.MoveRight()
    w.zPosSpin.setValue(5)
    qapp.processEvents()
    w.emergBut.click()
    assert any(d[0] == "critical" and d[1] == "Stop failed" for d in dialogs)


def test_homing_cancel_keeps_stage_still(make_window, devices, dialogs, stage):
    FakeCorvus, _ = devices
    FakeCorvus.caldone = 0
    dialogs.answer = QMessageBox.StandardButton.Cancel
    w = make_window()
    s = stage()
    asked = [d for d in dialogs if d[0] == "exec"]
    assert asked and "both ends" in asked[0][2]
    assert "cal" not in s.sent
    assert not w.motors.xOK
    w.MoveRight()
    assert s.moves() == []


def test_homing_ok(make_window, devices, dialogs, stage):
    FakeCorvus, _ = devices
    FakeCorvus.caldone = 0
    w = make_window()
    s = stage()
    assert s.sent.index("cal") < s.sent.index("rm")
    assert w.motors.xOK and w.motors.yOK and w.motors.zOK
    assert led_is(w.zOK, "green")


def test_homing_timeout_reports_failure(make_window, devices, dialogs, monkeypatch):
    FakeCorvus, _ = devices
    FakeCorvus.caldone = 0
    FakeCorvus.cal_polls = None  # never finishes
    monkeypatch.setattr(CorvusStage.Corvus, "homingTimeout", 0.3)
    w = make_window()
    assert any(d[0] == "critical" and d[1] == "Homing failed" for d in dialogs)
    assert not w.motors.xOK
    assert led_is(w.xOK, "red")


def test_homing_interrupted_by_stop(make_window, devices, dialogs, stage):
    FakeCorvus, _ = devices
    FakeCorvus.caldone = 0
    dialogs.answer = QMessageBox.StandardButton.Cancel
    w = make_window()
    FakeCorvus.cal_polls = None
    dialogs.answer = QMessageBox.StandardButton.Ok
    QTimer.singleShot(200, w.emergBut.click)
    w.HomeStage()
    s = stage()
    assert b"\x03" in s.serial.written
    failed = [d for d in dialogs if d[0] == "critical" and d[1] == "Homing failed"]
    assert failed and "interrupted" in failed[0][2]
    assert not w.motors.xOK


def test_travel_read_from_controller(make_window, stage, dialogs, qapp):
    """Each axis takes the travel the controller reports, not a fixed 25 mm."""
    w = make_window()
    s = stage()
    assert "getlimit" in s.sent
    assert [(sp.minimum(), sp.maximum()) for sp in (w.xPosSpin, w.yPosSpin, w.zPosSpin)] == \
        [(0.0, 20.0), (0.0, 80.0), (0.0, 15.0)]
    assert "Y 0 to 80" in w.stageLabel.toolTip()
    assert not [d for d in dialogs if d[1] == "Stage travel"]
    w.yPosSpin.setValue(60.0)  # beyond the old 25 mm clamp
    qapp.processEvents()
    assert xyz(s.moves()[-1]) == [1000.0, 60000.0, 3000.0]
    poll_until_stopped(w, qapp)
    s.pos = [1000.0, 60000.0, 3000.0]
    ok, _ = w.motors.MoveAbsoluteXYZ(30.0, 100.0, -5.0)
    assert ok and xyz(s.moves()[-1]) == [20000.0, 80000.0, 0.0]


@pytest.mark.parametrize("limits", [
    None,                                                   # no answer
    [(0.0, 20000.0), (0.0, 80000.0), (-16383000.0, 16383000.0)],  # Z without limits
    [(0.0, 20000.0), (5000.0, 5000.0), (0.0, 15000.0)],     # empty range
])
def test_travel_unreadable_falls_back_to_25_mm(make_window, devices, dialogs, limits):
    FakeCorvus, _ = devices
    FakeCorvus.limits_um = limits
    w = make_window()
    warning = [d for d in dialogs if d[1] == "Stage travel"]
    assert warning and "25 mm" in warning[0][2]
    assert [sp.maximum() for sp in (w.xPosSpin, w.yPosSpin, w.zPosSpin)] == [25.0] * 3
    assert w.motors.limits == [(0.0, 25.0)] * 3


def test_homing_reads_travel(make_window, devices, dialogs, stage, qapp):
    FakeCorvus, _ = devices
    FakeCorvus.caldone = 0
    w = make_window()  # the homing dialog answers OK
    assert led_is(w.xOK, "green")
    assert stage().sent.count("getlimit") == 1  # only after homing, not before
    assert w.yPosSpin.maximum() == 80.0


def test_z_buttons_follow_z_up_sign(make_window, stage, qapp):
    """On the lab stage the controller's +Z goes down: Z Up must send -Z."""
    w = make_window()
    s = stage()
    w.zStepSpin.setValue(0.5)
    w.MoveZUp()
    assert xyz(s.moves()[-1]) == [0.0, 0.0, -500.0]
    poll_until_stopped(w, qapp)
    w.MoveZDown()
    assert xyz(s.moves()[-1]) == [0.0, 0.0, 500.0]
