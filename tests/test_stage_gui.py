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
    w.MoveRight()  # from x = 1 mm
    assert xyz(s.moves()[-1])[0] == pytest.approx((CorvusStage.Corvus.posLimit - 1.0) * 1000)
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
    assert xyz(s.moves()[-1])[2] > 0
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
