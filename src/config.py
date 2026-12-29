"""
Local settings that change from one PC/microscope to another (serial port,
camera index, scale calibration). Stored in config.ini at the repository root,
created with the defaults below on first run and ignored by git.
"""

import configparser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = BASE_DIR / "config.ini"

DEFAULT_CONFIG_TEXT = """\
# Microscope-Move-Pro local settings. Edit and restart the program.

[corvus]
# Serial port of the Corvus controller (Windows Device Manager, "Ports (COM & LPT)").
# On Linux, something like /dev/ttyUSB0.
port = COM5

[camera]
# OpenCV camera index: 0 is the first camera Windows lists. If a built-in
# webcam takes index 0, try 1.
index = 0

[calibration]
# Scale: pixels per micrometre = px_per_um_per_mag * objective * zoom, for
# images captured at 1280 px width.
# 0.1498 is a PROVISIONAL value inherited from the old PAXCam formula
# (1280 * 1.52 / 12986). Replace it with the value measured with a stage
# micrometer (see README, "Scale calibration").
px_per_um_per_mag = 0.1498
"""


def load_config(path=CONFIG_FILE):
    """Read config.ini, creating it with the defaults if it does not exist.
    Keys missing from an existing file fall back to the defaults."""
    path = Path(path)
    if not path.exists():
        path.write_text(DEFAULT_CONFIG_TEXT, encoding="utf-8")
    config = configparser.ConfigParser()
    config.read_string(DEFAULT_CONFIG_TEXT)
    config.read(path, encoding="utf-8")
    return config
