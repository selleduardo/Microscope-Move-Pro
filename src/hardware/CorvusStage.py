import time

import pystages
import serial
from pystages.exceptions import ConnectionFailure, ProtocolError
from pystages.stage import Stage

AXES = {1: 0, "x": 0, 2: 1, "y": 1, 3: 2, "z": 2}

# Ctrl-C (ASCII 3). Unlike the "abort" command, it does not go through the
# controller's command FIFO, so it cannot be delayed by a blocking command
# (Venus-1 manual, "Ctrl-C" and "abort").
CTRL_C = b"\x03"

BAUD = 57600  # same as pystages

# "getlimit" reports +/-16383 mm for an axis with no limits (not homed since
# power-on, or after "reset"): Venus-1 manual, setlimit/getlimit.
NO_LIMIT_UM = 16383000.0


class NoReply(Exception):
    """The controller did not answer a query within the serial timeout."""


class CorvusLink(pystages.corvus.Corvus):
    """
    pystages' Corvus, with timeouts on the serial port.

    pystages opens the port with no timeout, so if something on the port does
    not answer (wrong baud rate, wrong port, controller switched off while its
    USB converter is still powered) the first query waits forever: on Windows
    the window stays white and "Not responding". Here a query that gets no
    complete answer within `timeout` seconds raises NoReply instead.
    """

    def __init__(self, dev, timeout):
        Stage.__init__(self, num_axis=3)
        try:
            self.serial = serial.Serial(dev, BAUD, timeout=timeout, write_timeout=timeout)
        except serial.SerialException as e:
            raise ConnectionFailure() from e
        try:
            # Same start-up as pystages.corvus.Corvus.__init__, which cannot be
            # called without its timeout-less open.
            self.send("3 setdim")
            self.send("1 -1 setunit")  # micrometres on all axes
            answer = self.send_receive("-1 getunit")
            units = answer.split()
            try:
                units_ok = bool(units) and all(int(u) == 1 for u in units)
            except ValueError:
                units_ok = False
            if not units_ok:
                raise ProtocolError("-1 getunit", answer, "1 on every axis")
            self.enable_joystick()
        except Exception:
            self.serial.close()
            raise

    def send_receive(self, command):
        # Throw away anything left over, such as the late answer to a query
        # that timed out, so it is not taken as the answer to this one.
        self.serial.reset_input_buffer()
        return super().send_receive(command)

    def get_limits(self):
        """
        Travel limits of the three axes, in micrometres: [(lower, upper)] * 3.
        cal and rm set them at the limit switches. "getlimit" answers one line
        per axis ("lower upper") for setdim 3.
        """
        self.serial.reset_input_buffer()
        self.send("3 setdim")
        self.send("getlimit")
        limits = []
        for _ in range(3):
            line = self.receive()
            values = line.split()
            if len(values) != 2:
                raise ProtocolError("getlimit", line, "lower upper")
            limits.append((float(values[0]), float(values[1])))
        return limits

    def receive(self):
        response = self.serial.read_until(b"\r\n")
        if not response.endswith(b"\r\n"):
            raise NoReply(f"no answer from the controller within {self.serial.timeout:g} s"
                          + (f" (received only {response!r})" if response else ""))
        return response[:-2].decode(errors="replace")


class Corvus:
    """
    Wrapper around pystages.corvus.Corvus exposing the same interface as
    NewportMotors, so MainWindow can drive either backend with minimal changes.

    The Corvus controller talks to X/Y/Z over a single serial connection (unlike
    the old per-axis Newport controllers), so per-axis status here just mirrors
    the single connection/motion state.

    Motion commands are sent without waiting (the GUI stays responsive and the
    emergency stop can be pressed), and a new move is refused while the stage
    is still moving, so the controller never holds a queued move that would
    run after an emergency stop. Methods that command motion return
    (ok, message).
    """

    stage = None

    fallbackLimit = 25  # mm, travel used on every axis if the controller's limits cannot be read
    maxXYVel = 0.4  # mm/s, jog speed scale for X/Y
    maxZVel = 0.16  # mm/s, jog speed scale for Z
    # Sign of the controller's Z for "up". On the lab microscope +Z moves the
    # stage down (30/12/2026), so Z Up and the Z slider pushed up send -Z.
    zUpSign = -1
    jogInterval = 0.1  # s, fixed tick used for continuous jog (matches UI poll rate)
    homingTimeout = 300  # s, maximum time for cal + rm on all axes - adjust in the lab
    replyTimeout = 3  # s, longest wait for the answer to a query before giving up

    def __init__(self, port_name="COM5"):
        self.port = port_name
        self.error = ""
        self.xOK = self.yOK = self.zOK = False
        self.xhoming = self.yhoming = self.zhoming = False
        self.xPOS = self.yPOS = self.zPOS = 0.0
        self.xStep = self.yStep = self.zStep = 0.0
        self.xWait = self.yWait = self.zWait = self.jogInterval
        self.defaultVelocity = None
        self.stopRequested = False
        # Travel of X, Y and Z in mm, read from the controller once homed.
        self.limits = [(0.0, float(self.fallbackLimit))] * 3
        self.limitsError = ""

        try:
            self.stage = CorvusLink(port_name, self.replyTimeout)
        except NoReply as e:
            self.error = (f"{port_name} opened, but nothing on it answered like a Corvus ({e}). "
                          f"Is this the Corvus port, is the controller switched on, and is it set "
                          f"to {BAUD} baud?")
            print(f"Error connecting to Corvus stage controller: {self.error}")
            return
        except ProtocolError as e:
            self.error = (f"{port_name} answered, but not like a Corvus in micrometre units: "
                          f"'{e.query}' returned {e.response!r}.")
            print(f"Error connecting to Corvus stage controller: {self.error}")
            return
        except ConnectionFailure as e:
            cause = e.__cause__ if e.__cause__ is not None else e
            self.error = f"Could not open {port_name}: {cause}"
            print(f"Error connecting to Corvus stage controller: {self.error}")
            return
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            print(f"Error connecting to Corvus stage controller: {self.error}")
            self.stage = None
            return

        try:
            self.defaultVelocity = self.stage.velocity
        except Exception:
            self.defaultVelocity = None

        # Axes are usable only if the controller confirms that both limit-switch
        # moves (cal and rm) were done. If the query fails, ask for homing.
        homed = True
        try:
            for axis in (1, 2, 3):
                if int(self.stage.send_receive(f"{axis} getcaldone")) != 3:
                    homed = False
        except Exception as e:
            self.error = f"Could not read the calibration state: {e}"
            homed = False

        if homed:
            self.xOK = self.yOK = self.zOK = True
            self.ReadLimits()
            self.UpdatePositions()
        else:
            self.xhoming = self.yhoming = self.zhoming = True

    @property
    def connected(self):
        if self.stage is None:
            return False
        try:
            return bool(self.stage.serial.is_open)
        except Exception:
            return False

    def _Fail(self, message):
        self.error = message
        return False, message

    def Close(self):
        if self.stage is not None:
            try:
                self.stage.serial.close()
            except Exception:
                pass

    def HomeAll(self, idle=None):
        """
        Run the limit-switch moves (cal, then rm) on all axes and wait until the
        controller reports both done. idle() is called while waiting (the GUI
        passes processEvents so the emergency stop keeps working).
        Returns (ok, message); the axes are only marked OK on success.
        """
        if not self.connected:
            return self._Fail("Corvus is not connected.")
        self.xOK = self.yOK = self.zOK = False
        self.xhoming = self.yhoming = self.zhoming = True
        self.stopRequested = False
        # cal and rm block the controller's command interpreter (Venus-1
        # manual, cal and rm), so "getcaldone" is only answered once both are
        # over: wait for it up to the homing timeout, not replyTimeout.
        queryTimeout = self.stage.serial.timeout
        self.stage.serial.timeout = self.homingTimeout
        try:
            self.stage.send("cal")
            self.stage.send("rm")
            t0 = time.time()
            for axis in (1, 2, 3):
                while int(self.stage.send_receive(f"{axis} getcaldone")) != 3:
                    if self.stopRequested:
                        return self._Fail("Homing interrupted by the stop button. "
                                          "Home the stage again before moving it.")
                    if time.time() - t0 > self.homingTimeout:
                        return self._Fail(f"Homing did not finish within {self.homingTimeout} s.")
                    if idle is not None:
                        idle()
                    time.sleep(0.1)
        except Exception as e:
            return self._Fail(f"Homing failed: {e}")
        finally:
            self.stage.serial.timeout = queryTimeout
            self.xhoming = self.yhoming = self.zhoming = False

        self.xOK = self.yOK = self.zOK = True
        self.ReadLimits()
        self.UpdatePositions()
        return True, ""

    def ReadLimits(self):
        """
        Read the travel of each axis from the controller (set by cal and rm at
        the limit switches) into self.limits, in mm. If it cannot be read, use
        0 to fallbackLimit on every axis and say why in self.limitsError.
        Returns True if the controller's limits are in use.
        """
        self.limitsError = ""
        try:
            limits = self.stage.get_limits()
            for axis, (lower, upper) in zip("XYZ", limits):
                if max(abs(lower), abs(upper)) >= NO_LIMIT_UM:
                    raise ValueError(f"{axis} has no limits ({lower:g} to {upper:g} um): not homed?")
                if lower >= upper:
                    raise ValueError(f"{axis} lower limit {lower:g} um is not below the upper one {upper:g} um")
        except Exception as e:
            self.limits = [(0.0, float(self.fallbackLimit))] * 3
            self.limitsError = (f"Could not read the travel limits from the controller ({e}). "
                                f"Moves are limited to 0 to {self.fallbackLimit} mm on every axis.")
            return False
        self.limits = [(lower / 1000.0, upper / 1000.0) for lower, upper in limits]
        return True

    def _Clamp(self, axis_index, pos_mm):
        lower, upper = self.limits[axis_index]
        return min(max(pos_mm, lower), upper)

    def MoveAbsoluteXYZ(self, x, y, z):
        """Move all three axes to (x, y, z) mm with a single command."""
        if not self.connected:
            return self._Fail("Corvus is not connected.")
        try:
            if self.stage.is_moving:
                return self._Fail("Stage is still moving; command ignored.")
            target = [self._Clamp(i, v) * 1000.0 for i, v in enumerate((x, y, z))]
            self.stage.send("3 setdim")
            self.stage.send("{0} {1} {2} move".format(*target))
        except Exception as e:
            return self._Fail(f"Move failed: {e}")
        return True, ""

    def MoveAbsolute(self, axis, pos):
        if not self.connected:
            return self._Fail("Corvus is not connected.")
        try:
            p = self.stage.position
        except Exception as e:
            return self._Fail(f"Could not read the position: {e}")
        target = [p.x / 1000.0, p.y / 1000.0, p.z / 1000.0]
        target[AXES[axis]] = pos
        return self.MoveAbsoluteXYZ(*target)

    def MoveRelativeXYZ(self, dx, dy, dz):
        """Move all three axes by (dx, dy, dz) mm with a single command."""
        if not self.connected:
            return self._Fail("Corvus is not connected.")
        try:
            if self.stage.is_moving:
                return self._Fail("Stage is still moving; command ignored.")
            p = self.stage.position
            current = [p.x / 1000.0, p.y / 1000.0, p.z / 1000.0]
            # Keep the target inside the travel limits.
            step = [self._Clamp(i, c + d) - c for i, (c, d) in enumerate(zip(current, (dx, dy, dz)))]
            if all(s == 0.0 for s in step):
                return self._Fail("Travel limit reached.")
            # Same commands as pystages' move_relative, without its blocking wait.
            self.stage.send("3 setdim")
            self.stage.send("{0} {1} {2} rmove".format(*(s * 1000.0 for s in step)))
        except Exception as e:
            return self._Fail(f"Move failed: {e}")
        return True, ""

    def MoveRelative(self, axis, delta):
        d = [0.0, 0.0, 0.0]
        d[AXES[axis]] = delta
        return self.MoveRelativeXYZ(*d)

    def CalculateContParams(self, axis, amp, velmult):
        if not self.connected:
            return
        sign = 1.0 if amp >= 0 else -1.0
        maxvel = self.maxXYVel if axis in (1, 2, "x", "y") else self.maxZVel
        vel_mm_s = min(abs(amp) * maxvel * velmult, maxvel)
        vel_mm_s = max(vel_mm_s, 0.001)

        try:
            self.stage.velocity = vel_mm_s * 1000.0
        except Exception:
            pass

        step_mm = sign * vel_mm_s * self.jogInterval
        if axis == 1 or axis == "x":
            self.xStep = step_mm
        elif axis == 2 or axis == "y":
            self.yStep = step_mm
        elif axis == 3 or axis == "z":
            self.zStep = step_mm

    def RestoreVelocity(self):
        """Jogging changes the controller velocity; put back the start-up value."""
        if not self.connected or self.defaultVelocity is None:
            return
        try:
            self.stage.velocity = self.defaultVelocity
        except Exception:
            pass

    def Stop(self, axis):
        return self.StopAll()

    def StopAll(self):
        """
        Stop all axes: Ctrl-C (bypasses the command FIFO) followed by "abort".
        Note (manual): Ctrl-C during homing (cal/rm) takes the current positions
        as the axis limits, so the stage must be homed again afterwards.
        Returns (ok, message).
        """
        self.stopRequested = True
        if not self.connected:
            return self._Fail("Corvus is not connected; no stop command was sent.")
        try:
            self.stage.serial.write(CTRL_C)
            self.stage.send("abort")
        except Exception as e:
            return self._Fail(f"Stop command failed: {e}")
        return True, ""

    def GetPos(self, axis):
        if axis == 1 or axis == "x":
            return self.xPOS
        if axis == 2 or axis == "y":
            return self.yPOS
        if axis == 3 or axis == "z":
            return self.zPOS

    def UpdatePositions(self):
        if not self.connected:
            return
        try:
            p = self.stage.position
        except Exception:
            return
        self.xPOS = p.x / 1000.0
        self.yPOS = p.y / 1000.0
        self.zPOS = p.z / 1000.0

    def AxisMoving(self, axis):
        if not self.connected:
            return False
        try:
            return self.stage.is_moving
        except Exception:
            return False
