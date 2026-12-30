"""
Stand-ins for the Corvus controller (pystages) and the USB camera (OpenCV),
so the GUI can be exercised without hardware. They model only what the
program relies on; they do not prove anything about the real devices.
"""

import numpy as np
import serial
from pystages.exceptions import ConnectionFailure

from hardware.CorvusStage import NoReply


class FakeVector:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class FakeSerial:
    def __init__(self, stage):
        self.stage = stage
        self.is_open = True
        self.timeout = 3
        self.written = []

    def write(self, data):
        self.written.append(data)
        if data == b"\x03":
            self.stage._stop()

    def close(self):
        self.is_open = False


class FakeCorvus:
    """
    Positions in micrometres, like pystages. A move started by "move"/"rmove"
    stays "moving" for `move_polls` status queries; while moving, the reported
    position is still the start position (worst case for code that reads the
    position in the middle of a move).
    """

    fail_connect = False
    no_reply = False     # the port opens but nothing answers (wrong baud rate, wrong port)
    caldone = 3          # value of "getcaldone" at connection
    cal_polls = 2        # getcaldone queries before homing reports done (None: never)
    move_polls = 3
    # "getlimit" in micrometres, per axis; None: the query fails.
    limits_um = [(0.0, 20000.0), (0.0, 80000.0), (0.0, 15000.0)]
    instances = []

    def __init__(self, dev=None, timeout=None):
        if FakeCorvus.fail_connect:
            try:
                raise serial.SerialException(f"could not open port '{dev}'")
            except serial.SerialException as e:
                raise ConnectionFailure() from e
        if FakeCorvus.no_reply:
            raise NoReply(f"no answer from the controller within {timeout:g} s")
        self.dev = dev
        self.serial = FakeSerial(self)
        self.sent = []
        self.pos = [1000.0, 2000.0, 3000.0]
        self.target = None
        self.polls_left = 0
        self.vel = 500.0
        self.caldone_state = FakeCorvus.caldone
        self.cal_polls_left = None
        FakeCorvus.instances.append(self)

    # --- command channel
    def send(self, command):
        self.sent.append(command)
        parts = command.split()
        if parts[-1] == "move":
            self._start([float(v) for v in parts[:3]])
        elif parts[-1] == "rmove":
            self._start([p + float(d) for p, d in zip(self.pos, parts[:3])])
        elif command == "abort":
            self._stop()
        elif parts[-1] == "sv":
            self.vel = float(parts[0])
        elif command == "cal":
            self.caldone_state = 0
            self.cal_polls_left = FakeCorvus.cal_polls

    def send_receive(self, command):
        self.sent.append(command)
        if command.endswith("getcaldone"):
            if self.cal_polls_left is not None:
                if self.cal_polls_left <= 0:
                    self.caldone_state = 3
                else:
                    self.cal_polls_left -= 1
            return str(self.caldone_state)
        if command == "st":
            return "1" if self._poll_moving() else "0"
        if command == "p":
            return " ".join(str(v) for v in self.pos)
        if command == "gv":
            return str(self.vel)
        raise AssertionError(f"unexpected query {command!r}")

    def get_limits(self):
        self.sent.append("getlimit")
        if FakeCorvus.limits_um is None:
            raise NoReply("no answer from the controller within 3 s")
        return list(FakeCorvus.limits_um)

    # --- pystages properties used by CorvusStage
    @property
    def is_moving(self):
        return self.send_receive("st") == "1"

    @property
    def position(self):
        x, y, z = (float(v) for v in self.send_receive("p").split())
        return FakeVector(x, y, z)

    @property
    def velocity(self):
        return float(self.send_receive("gv"))

    @velocity.setter
    def velocity(self, value):
        self.send(f"{value} sv")

    # --- simulation
    def _start(self, target):
        self.target = target
        self.polls_left = FakeCorvus.move_polls

    def _poll_moving(self):
        if self.target is None:
            return False
        if self.polls_left > 0:
            self.polls_left -= 1
            return True
        self.pos = list(self.target)
        self.target = None
        return False

    def _stop(self):
        self.target = None
        self.polls_left = 0

    def finish_move(self):
        while self._poll_moving():
            pass

    def moves(self):
        return [c for c in self.sent if c.endswith(" move") or c.endswith(" rmove")]


class FakeCapture:
    """cv2.VideoCapture stand-in. working=False behaves like a missing camera."""

    working = True
    instances = []

    def __init__(self, index):
        self.index = index
        self.released = False
        self.props = {}
        FakeCapture.instances.append(self)

    def read(self):
        if not FakeCapture.working or self.released:
            return False, None
        return True, np.full((960, 1280, 3), 80, dtype=np.uint8)

    def get(self, prop):
        import cv2
        if not FakeCapture.working:
            return 0.0
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            return 1280.0
        if prop == cv2.CAP_PROP_FRAME_HEIGHT:
            return 960.0
        return self.props.get(prop, 0.0)

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def release(self):
        self.released = True
