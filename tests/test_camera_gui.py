"""Camera, overlays and measurement in the GUI, against the fake camera."""

import threading

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest


def live_threads():
    return [t for t in threading.enumerate() if t is not threading.main_thread()]


def start(w, qapp):
    w.OnStartButClicked()
    qapp.processEvents()
    assert w.camOpen


def drag(widget, button, a, b):
    QTest.mousePress(widget, button, pos=a)
    QTest.mouseMove(widget, b)
    QTest.mouseRelease(widget, button, pos=b)


def test_line_measurement(make_window, qapp, slot_errors):
    """Achado 2 / N2: left-button measurement never ran, then failed on float QPoint."""
    w = make_window()
    start(w, qapp)
    w.DrawLineMeasurement()
    drag(w.camOverlay, Qt.MouseButton.LeftButton, QPoint(100, 100), QPoint(220, 160))
    assert w.npixelsSpin.value() > 0
    assert w.micronSpin.value() == pytest.approx(w.npixelsSpin.value() / w.microcalSpin.value(), rel=1e-3)
    assert not w.drawing
    assert not slot_errors


@pytest.mark.parametrize("radio", ["markcircleRadio", "marktriRadio", "marksquareRadio",
                                   "markstarRadio", "marktextRadio"])
def test_markers(make_window, qapp, slot_errors, radio):
    w = make_window()
    start(w, qapp)
    getattr(w, radio).setChecked(True)
    w.markerEdit.setText("A1")
    w.PlaceMarker()
    drag(w.camOverlay, Qt.MouseButton.LeftButton, QPoint(150, 150), QPoint(160, 155))
    assert not w.marking
    assert w.markerOverlay.pixmap() is not None
    assert not slot_errors


def test_fixed_scale_and_resize(make_window, qapp, slot_errors):
    w = make_window()
    start(w, qapp)
    w.fixedscaleCheck.setChecked(True)
    w.capTimer.stop()
    w.resize(900, 700)  # resize with the camera open and capture stopped (Qt.KeepAspectRatio)
    QTest.qWait(300)
    assert not slot_errors


def test_capture_keeps_aspect_ratio(make_window, qapp):
    """Achado 8: the 4:3 frame must not be stretched to the view."""
    w = make_window()
    start(w, qapp)
    w.camThread.img = w.camThread.cam.GetQImage()
    w.CaptureVideo()
    img = w.camView.pixmap().toImage()
    vw, vh = w.camView.width(), w.camView.height()
    # the frame is 1280x960 (4:3): one pair of borders must stay black
    if vw / vh > 4 / 3:
        assert img.pixelColor(1, vh // 2).value() == 0
    else:
        assert img.pixelColor(vw // 2, 1).value() == 0


def test_start_twice_uses_one_thread(make_window, qapp):
    """N5: a second Start created a second acquisition thread."""
    w = make_window()
    before = len(live_threads())
    start(w, qapp)
    thread = w.camThread
    w.OnStartButClicked()
    assert w.camThread is thread
    assert len(live_threads()) == before + 1
    w.OnStopButClicked()
    assert w.camThread is None
    assert len(live_threads()) == before


def test_stop_capture_keeps_stage_connected(make_window, stage, qapp):
    """Achado 4: Stop Capture closed the Corvus serial port and Start did not reopen it."""
    w = make_window()
    s = stage()
    start(w, qapp)
    w.OnStopButClicked()
    w.OnStartButClicked()
    w.OnStopButClicked()
    assert s.serial.is_open
    w.MoveRight()
    assert s.moves()


def test_missing_camera(make_window, devices, dialogs, qapp):
    """N5: with no camera, the thread kept running (100% CPU) and the process did not exit."""
    _, FakeCapture = devices
    FakeCapture.working = False
    w = make_window()
    before = len(live_threads())
    w.OnStartButClicked()
    assert any(d[0] == "warning" and d[1] == "Camera not found" for d in dialogs)
    assert w.camThread is None and not w.camOpen
    assert len(live_threads()) == before
    w.OnStopButClicked()


def test_close_releases_camera_and_stage(make_window, stage, qapp):
    w = make_window()
    s = stage()
    start(w, qapp)
    cap = w.camThread.cam.cam
    w.close()
    assert cap.released
    assert not s.serial.is_open
    assert all(t.daemon for t in live_threads())


def cam_settings(cap):
    import cv2
    return cap.props.get(cv2.CAP_PROP_EXPOSURE), cap.props.get(cv2.CAP_PROP_GAIN)


def test_exposure_and_gain_same_on_every_start(make_window, devices, qapp):
    """Exposure was -4 after the first Start and -6 after the next ones, with the slider
    unchanged; gain was set to 150, below the camera's minimum of 174."""
    _, FakeCapture = devices
    w = make_window()
    assert (w.exposureSlider.value(), w.gainSlider.value()) == (-4, 174)
    start(w, qapp)
    assert cam_settings(FakeCapture.instances[-1]) == (-4, 174)
    w.OnStopButClicked()
    start(w, qapp)
    assert cam_settings(FakeCapture.instances[-1]) == (-4, 174)

    w.exposureSlider.setValue(-6)
    w.gainSlider.setValue(300)
    assert cam_settings(FakeCapture.instances[-1]) == (-6, 300)
    w.OnStopButClicked()
    start(w, qapp)
    assert cam_settings(FakeCapture.instances[-1]) == (-6, 300)
    assert (w.exposureSlider.value(), w.gainSlider.value()) == (-6, 300)
    assert w.label_10.text() == "Exposure: -6"
    assert w.exposureSlider.toolTip() == "Exposure -6 = 1/64 s"
    assert w.label_11.text() == "Gain: 300"


def test_gain_and_exposure_stay_in_camera_range(make_window, devices, qapp):
    _, FakeCapture = devices
    w = make_window()
    start(w, qapp)
    w.gainSlider.setValue(0)
    w.exposureSlider.setValue(5)
    assert cam_settings(FakeCapture.instances[-1]) == (-3, 174)
    assert w.gainSlider.value() == 174 and w.exposureSlider.value() == -3
    cam = w.camThread.cam
    assert cam.SetGain(5000) == 1023 and cam.SetExposure(-20) == -13
    assert cam_settings(FakeCapture.instances[-1]) == (-13, 1023)
