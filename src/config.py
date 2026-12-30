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
# OpenCV camera index. On the lab PC the microscope camera (DFK 23U445) is 1,
# because a webcam takes 0. If the camera is not found or the wrong one
# opens, try the other index.
index = 1
# Exposure and gain applied every time the camera opens. The sliders change
# them until the program closes; write the values you want to keep here.
# exposure: 2^value seconds, -13 to -3 (-4 = 1/16 s).
exposure = -4
# gain: camera units, 174 (minimum, least noise) to 1023.
gain = 174

[calibration]
# Scale: pixels per micrometre = px_per_um_per_mag * objective * zoom, for
# images captured at 1280 px width.
# 0.5948 was measured on 30/12/2026 with a 0.1 mm stage micrometer: 300 um
# = 1035 px with the 10x objective at zoom 0.58. Not yet checked with other
# objectives or zoom values (see README, "Scale calibration").
px_per_um_per_mag = 0.5948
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
