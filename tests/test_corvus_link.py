"""
The serial link to the Corvus (CorvusLink), against a simulated port that
speaks bytes. These tests check that a controller that does not answer gives
an error instead of blocking the program; they say nothing about how the real
controller answers.
"""

import pytest

from hardware import CorvusStage

GOOD_ANSWERS = {
    "-1 getunit": b"1 1 1\r\n",
    "gv": b"100.0\r\n",
    "p": b"1000.0 2000.0 3000.0\r\n",
    "st": b"0\r\n",
    "1 getcaldone": b"3\r\n",
    "2 getcaldone": b"3\r\n",
    "3 getcaldone": b"3\r\n",
    # Venus-1 manual: one "lower upper" line per axis, in the user unit (um here).
    "getlimit": b"0.000000 75000.000000\r\n0.000000 50000.000000\r\n0.000000 12000.000000\r\n",
}


class FakePort:
    """serial.Serial stand-in. Queries found in `answers` get that reply; anything else gets none."""

    answers = GOOD_ANSWERS
    instances = []

    def __init__(self, dev, baud, timeout=None, write_timeout=None):
        self.dev, self.baud, self.timeout = dev, baud, timeout
        self.is_open = True
        self.buffer = b""
        self.written = []
        self.read_timeouts = []
        FakePort.instances.append(self)

    def write(self, data):
        self.written.append(data)
        reply = FakePort.answers.get(data.decode().strip())
        if reply is not None:
            self.buffer += reply

    def read_until(self, expected=b"\n"):
        # Without the terminator, pyserial returns what arrived once the timeout runs out.
        self.read_timeouts.append(self.timeout)
        end = self.buffer.find(expected)
        cut = len(self.buffer) if end < 0 else end + len(expected)
        data, self.buffer = self.buffer[:cut], self.buffer[cut:]
        return data

    def reset_input_buffer(self):
        self.buffer = b""

    def close(self):
        self.is_open = False


@pytest.fixture
def port(monkeypatch):
    FakePort.answers = dict(GOOD_ANSWERS)
    FakePort.instances = []
    monkeypatch.setattr(CorvusStage.serial, "Serial", FakePort)
    return FakePort


def test_corvus_that_answers_connects(port):
    c = CorvusStage.Corvus("COM5")
    assert c.connected and c.error == ""
    assert c.xOK and c.yOK and c.zOK
    assert (c.xPOS, c.yPOS, c.zPOS) == (1.0, 2.0, 3.0)
    p = port.instances[-1]
    assert p.baud == 57600 and p.timeout == CorvusStage.Corvus.replyTimeout
    # Same start-up commands as pystages: 3 axes, micrometres, joystick on.
    assert p.written[:4] == [b"3 setdim ", b"1 -1 setunit ", b"-1 getunit ", b"1 j "]


def test_travel_limits_read_per_axis(port):
    c = CorvusStage.Corvus("COM5")
    assert c.limits == [(0.0, 75.0), (0.0, 50.0), (0.0, 12.0)] and c.limitsError == ""
    assert b"getlimit " in port.instances[-1].written


def test_incomplete_limits_fall_back(port):
    port.answers = dict(GOOD_ANSWERS, getlimit=b"0.000000 75000.000000\r\n")
    c = CorvusStage.Corvus("COM5")
    assert c.connected and c.xOK
    assert c.limits == [(0.0, 25.0)] * 3
    assert "no answer" in c.limitsError


def test_silent_port_gives_error_instead_of_hanging(port):
    port.answers = {}
    c = CorvusStage.Corvus("COM5")
    assert not c.connected
    assert "COM5 opened" in c.error and "57600 baud" in c.error
    assert not port.instances[-1].is_open


def test_answer_without_line_end_is_no_answer(port):
    port.answers = {"-1 getunit": b"\x80\x00\xff"}
    c = CorvusStage.Corvus("COM5")
    assert not c.connected
    assert "received only" in c.error


def test_wrong_units_refused(port):
    port.answers = dict(GOOD_ANSWERS, **{"-1 getunit": b"2 2 2\r\n"})
    c = CorvusStage.Corvus("COM5")
    assert not c.connected
    assert "getunit" in c.error and "2 2 2" in c.error
    assert not port.instances[-1].is_open


def test_late_answer_not_taken_for_the_next_one(port):
    c = CorvusStage.Corvus("COM5")
    p = port.instances[-1]
    p.buffer = b"3\r\n"  # answer to an earlier query that timed out, arriving late
    c.UpdatePositions()
    assert (c.xPOS, c.yPOS, c.zPOS) == (1.0, 2.0, 3.0)


def test_homing_waits_up_to_homing_timeout(port):
    port.answers = dict(GOOD_ANSWERS, **{"1 getcaldone": b"0\r\n"})
    c = CorvusStage.Corvus("COM5")
    assert not c.xOK
    port.answers["1 getcaldone"] = b"3\r\n"
    p = port.instances[-1]
    p.read_timeouts.clear()
    ok, msg = c.HomeAll()
    assert ok, msg
    homing_reads = p.read_timeouts[:3]  # the three getcaldone queries
    assert homing_reads == [CorvusStage.Corvus.homingTimeout] * 3
    assert p.timeout == CorvusStage.Corvus.replyTimeout


def test_window_warns_when_corvus_does_not_answer(make_window, devices, dialogs):
    FakeCorvus, _ = devices
    FakeCorvus.no_reply = True
    w = make_window()
    warning = [d for d in dialogs if d[0] == "warning"]
    assert warning and warning[0][1] == "Corvus not connected"
    assert "COM5 opened" in warning[0][2] and "probe_corvus.py" in warning[0][2]
    assert w.stageLabel.text() == "Corvus: not connected (COM5)"
