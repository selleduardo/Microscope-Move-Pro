#!/usr/bin/env python3
"""
Find out why the Corvus does not answer.

It lists the serial ports this PC sees, then opens the chosen port and sends
two queries, "version" and "identify", formatted like the program's commands.
It prints the raw bytes that come back. It sends no motion command. It tries
57600 baud first, the rate the program uses. Only if that gets no answer does
it try the other rates the controller can be set to. Every read gives up
after --timeout seconds, so the probe cannot hang the way the program did.

Close the microscope program before running this: only one program can own a
COM port. If the program froze, end it in Task Manager (python.exe) first,
because it may still hold the port.

Usage (from the repository root, Python of the lab PC):
    python scripts/probe_corvus.py                 # port from config.ini
    python scripts/probe_corvus.py --port COM5
    python scripts/probe_corvus.py --port COM5 --out corvus_probe.txt

What the report means:
  * "answer ... ends with CR LF" at 57600: the controller works with the
    program's settings. Run the program again.
  * An answer only at another rate: the controller is set to that rate. The
    program uses 57600 (pystages), so set the controller back to 57600 or
    tell the developer which rate answered.
  * Bytes but never CR LF: something answers but not like the program
    expects (another device, or the controller in another mode).
  * Nothing at any rate: wrong port, controller switched off, or cable. A
    port that exists while the controller is off is the controller's USB
    converter, powered by the USB cable.
"""

import argparse
import sys
import time
from pathlib import Path

import serial
from serial.tools import list_ports

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from config import CONFIG_FILE, load_config  # noqa: E402

PROGRAM_BAUD = 57600
OTHER_BAUDS = (9600, 19200, 38400, 115200)
QUERIES = ("version", "identify")
FTDI_VID = 0x0403

out_file = None


def say(text=""):
    """Print a line and write it to --out at once, so nothing is lost if the probe is stopped."""
    print(text, flush=True)
    if out_file is not None:
        with open(out_file, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def list_serial_ports():
    say("Serial ports this PC sees:")
    ports = sorted(list_ports.comports(), key=lambda p: p.device)
    for p in ports:
        ids = f"VID:PID {p.vid:04X}:{p.pid:04X}" if p.vid is not None else "no USB id"
        ftdi = "  <- FTDI (the Corvus eco USB port is one)" if p.vid == FTDI_VID else ""
        details = ", ".join(x for x in (p.description, p.manufacturer, p.serial_number and f"S/N {p.serial_number}")
                            if x and x != "n/a")
        say(f"  {p.device}: {details or 'no description'} ({ids}){ftdi}")
    if not ports:
        say("  none found")
    say()


def query(port, baud, timeout):
    """Send the queries at one baud rate. Returns True if any answer ended with CR LF."""
    say(f"{port} at {baud} baud:")
    try:
        link = serial.Serial(port, baud, timeout=timeout, write_timeout=timeout)
    except serial.SerialException as error:
        say(f"  could not open the port: {error}")
        say("  (\"Access is denied\" or \"PermissionError\" means another program has it open.)")
        return None
    answered = False
    with link:
        time.sleep(0.2)
        link.reset_input_buffer()
        for command in QUERIES:
            data = (command + " ").encode()
            t0 = time.time()
            try:
                link.write(data)
                answer = link.read_until(b"\r\n")
            except serial.SerialException as error:
                say(f"  {command!r}: serial error: {error}")
                continue
            elapsed = time.time() - t0
            if answer.endswith(b"\r\n"):
                answered = True
                say(f"  {command!r}: answer {answer!r} in {elapsed:.2f} s, ends with CR LF")
            elif answer:
                say(f"  {command!r}: only {answer!r} in {elapsed:.2f} s, no CR LF at the end")
            else:
                say(f"  {command!r}: nothing within {timeout:g} s")
    return answered


def main():
    global out_file
    parser = argparse.ArgumentParser(description="Check whether the Corvus answers on a serial port.")
    parser.add_argument("--port", default=None, help="serial port (default: [corvus] port in config.ini)")
    parser.add_argument("--timeout", type=float, default=2.0, help="seconds to wait for each answer")
    parser.add_argument("--out", type=Path, default=None, help="also write the report to this file")
    args = parser.parse_args()

    if args.out is not None:
        args.out.write_text("", encoding="utf-8")
        out_file = args.out

    port = args.port or load_config().get("corvus", "port", fallback="COM5")
    say(f"pyserial {serial.__version__}, Python {sys.version.split()[0]}, platform {sys.platform}")
    say(f"Port {port}" + ("" if args.port else f" (from {CONFIG_FILE})")
        + ". Close the microscope program before running this.")
    say()
    list_serial_ports()

    ok = query(port, PROGRAM_BAUD, args.timeout)
    say()
    if ok:
        say(f"The controller answers on {port} at {PROGRAM_BAUD} baud, as the program expects.")
    elif ok is None:
        say("The port could not be opened; fix that first (port name, other program using it).")
    else:
        found = []
        for baud in OTHER_BAUDS:
            if query(port, baud, args.timeout):
                found.append(baud)
            say()
        if found:
            say(f"Answers only at {', '.join(map(str, found))} baud. The program uses {PROGRAM_BAUD}: "
                "the controller is set to another rate.")
        else:
            say(f"No complete answer on {port} at any rate. Check that this is the Corvus port "
                "(list above), that the controller is switched on, and the cable.")
    say("Copy this report into docs/TESTES_LABORATORIO.md (Corvus) or send it to the developer.")

    if args.out is not None:
        print(f"\nReport written to {args.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
