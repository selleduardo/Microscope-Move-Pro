import pytest

import config


def test_config_created_with_defaults(tmp_path):
    path = tmp_path / "config.ini"
    cfg = config.load_config(path)
    assert path.exists()
    assert cfg.get("corvus", "port") == "COM5"
    assert cfg.getint("camera", "index") == 1
    assert (cfg.getint("camera", "exposure"), cfg.getint("camera", "gain")) == (-4, 174)
    assert cfg.getfloat("calibration", "px_per_um_per_mag") == pytest.approx(0.5948)


def test_existing_config_keeps_values_and_fills_missing_keys(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("[corvus]\nport = COM7\n", encoding="utf-8")
    cfg = config.load_config(path)
    assert cfg.get("corvus", "port") == "COM7"
    assert cfg.getint("camera", "index") == 1
    assert path.read_text(encoding="utf-8") == "[corvus]\nport = COM7\n"


def test_scale_uses_configured_constant(make_window, qapp):
    """Achado 1: px/um = K * objective * zoom (K from config.ini), with or without camera."""
    w = make_window()
    w.lensmagSpin.setValue(20)
    w.zoomSpin.setValue(0.58)
    closed = w.microcalSpin.value()
    assert closed == pytest.approx(0.5948 * 20 * 0.58, abs=1e-4)
    w.OnStartButClicked()  # fake camera captures at 1280 px
    qapp.processEvents()
    assert w.microcalSpin.value() == pytest.approx(closed, abs=1e-4)
    w.lensmagSpin.setValue(50)
    assert w.microcalSpin.value() == pytest.approx(0.5948 * 50 * 0.58, abs=1e-4)


def test_scale_follows_capture_width(make_window, qapp):
    w = make_window()
    w.OnStartButClicked()
    qapp.processEvents()
    w.camThread.cam.frameW = 640.0
    w.CalcCalibrationScale()
    assert w.microcalSpin.value() == pytest.approx(0.5948 * w.lensmagSpin.value() * w.zoomSpin.value() / 2, abs=1e-4)


def test_scale_fields_start_at_calibrated_objective(make_window):
    """The program opens with the objective and zoom K was measured with (10x, 0.58)."""
    w = make_window()
    assert (w.lensmagSpin.value(), w.zoomSpin.value()) == (10.0, 0.58)
    assert w.microcalSpin.value() == pytest.approx(0.5948 * 10 * 0.58, abs=1e-4)
