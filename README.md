# Microscope-Move-Pro

Python application to control a microscope through a Corvus eco XYZ
motorized stage controller and show its image from a standard USB (UVC)
camera read through OpenCV. It measures distances on the image, places markers,
draws a scale bar, saves images and stores stage positions.

> **Status:** the program runs, but the parts that depend on the hardware have
> not all been validated yet. See [Known limitations](#known-limitations) and
> the lab test checklist in `docs/TESTES_LABORATORIO.md`. In particular, the
> **image scale (µm/pixel)** was measured with the 10× objective at zoom 0.58
> only; other objectives and zoom values are not yet checked.

## Requirements

- Windows 10/11 (the lab PC); Linux also works for development.
- Python 3.11 or newer.
- Corvus controller connected by USB (or RS-232). The Corvus eco USB port is an
  FTDI USB-to-serial converter. Windows needs the FTDI **VCP** (virtual COM
  port) driver; it usually installs automatically, otherwise get it from
  ftdichip.com. The link runs at 57600 baud (set by `pystages`).
- A USB camera that Windows sees as a regular webcam (UVC).
- Python packages: `requirements.txt` (PyQt6, numpy, opencv-python, pystages).

## Installation (Windows lab PC)

1. Install Python from python.org and tick "Add python.exe to PATH".
2. Get the code (git clone, or copy the folder) and open a terminal in it.
3. Create a virtual environment and install the dependencies:

   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Find the Corvus COM port: Device Manager → "Ports (COM & LPT)" →
   "USB Serial Port (COMx)". Unplug and plug the cable to see which one it is.
5. Run the program once (see below). It creates `config.ini` in the program
   folder; put the COM port there and restart.

## Configuration: `config.ini`

Created with defaults on the first run, next to `README.md`. It is local to
each PC and is not stored in git.

| Section / key | Default | Meaning |
|---|---|---|
| `[corvus] port` | `COM5` | Serial port of the controller (`/dev/ttyUSB0` on Linux). |
| `[camera] index` | `1` | OpenCV camera index. On the lab PC the microscope camera is 1 because a webcam takes 0. If the wrong camera opens or none does, try the other index. |
| `[camera] exposure` | `-4` | Exposure applied every time the camera opens: 2^value seconds, -13 to -3 (-4 = 1/16 s). |
| `[camera] gain` | `174` | Gain applied every time the camera opens, in camera units: 174 (minimum, least noise) to 1023. |
| `[calibration] px_per_um_per_mag` | `0.5948` | Scale constant K, see [Scale calibration](#scale-calibration). Measured at 10×, zoom 0.58. |

The travel of each axis is read from the controller (`getlimit`) once the
stage is homed: homing sets it at the limit switches. The status bar shows it
at start-up, and the tooltip of "Corvus: COMx" keeps it. If it cannot be read,
the program says so and limits every axis to 0 to 25 mm (`fallbackLimit`).

Jog speeds are constants at the top of `src/hardware/CorvusStage.py`
(`maxXYVel` = 0.4 mm/s, `maxZVel` = 0.16 mm/s, `homingTimeout` = 300 s). They
still have to be checked against the real stage.

## Running

```
.venv\Scripts\activate
python src\main.py
```

It can be started from any folder: icons, `config.ini` and `positions.txt`
are found relative to the program folder.

## Using the program

### Start-up and homing

At start the program connects to the Corvus. If it cannot, it says which port
it tried and why. The stage controls then stay disabled (red LEDs) until the
program is restarted with the right port. If the port opens but nothing
answers, the program gives up after 3 s (`replyTimeout` in
`src/hardware/CorvusStage.py`) and says so.

If the controller does not report the axes as homed, a dialog asks to home the
stage. **Homing moves all three axes (X, Y and Z) to both ends of their
travel** (limit switches `cal` and `rm`). Before pressing OK, make sure the
objective cannot touch the sample or the stage anywhere along that travel.
Cancel leaves the stage still and the controls disabled (yellow LEDs). Use
**File → Home stage…** to home later. LEDs: green = ready, yellow =
moving/not homed, red = not connected or homing failed.

**The program cannot stop homing.** The controller does not take commands
while `cal` and `rm` run (Venus-1 manual), so the red button and Esc do
nothing and the window does not respond until homing ends. To stop it, switch
off the Corvus. The controller then loses the homing. Making homing stoppable
is left for a later stage of the project (decision of 30/12/2026).

### Camera

**Start Capture** opens the camera and shows the live image. **Stop Capture**
closes the camera; the stage stays connected. The Exposure and Gain sliders
start at the `config.ini` values and are applied every time the camera opens;
their values are shown above them. To keep a value after the program closes,
write it in `config.ini`. Flip H / Flip V mirror the displayed image only.

### Moving the stage

- **Arrow buttons** (`Y ↑`, `← X`, `X →`, `Y ↓`, `Z Up`, `Z Down`): one step of
  the size in the step boxes next to them (mm). On the lab stage the
  controller's +Z moves down, so `Z Up` lowers the Z position number
  (`zUpSign` in `src/hardware/CorvusStage.py`).
- **X/Y/Z Pos. (mm)** boxes: type a position and press Enter to go there.
- **Double click** on the image: moves the stage so that the clicked point goes
  to the centre of the image (uses the calibration scale).
- **Right button drag** on the image: continuous movement (jog). The cursor
  jumps to the centre; the further you drag, the faster it moves. Release to
  stop.
- **Z slider**: continuous Z movement, up when pushed up; the further from the
  middle, the faster. Release to stop.
- **Velocity Multiplier** dial: scales the jog speed (exponential, about 1% to
  100% of the maximum jog speed).
- **Saved positions**: type a name in the box and press Enter to store the
  current position; **Go To** and **Delete** act on the selected one. The
  first three (0, 12.5 and 25 mm) cannot be deleted. Positions are stored in
  `positions.txt`.

Only one movement runs at a time: a command given while the stage is still
moving is ignored, and the status bar says so.

### Stopping

The **red button** or the **Esc** key stops all axes immediately. It sends
Ctrl-C to the controller, which bypasses the controller's command queue, and
then `abort`. It is a software stop: keep the controller's own stop/power switch
within reach. It does not work during homing (see
[Start-up and homing](#start-up-and-homing)).

### Measuring and marking

- **Lens Magnification** and **Zoom** set the scale
  (**Calibration Scale**, pixels/µm), see below. They start at 10× and 0.58,
  the values K was measured with; set them to the objective and zoom in use.
- **Measurement → Draw**, then drag with the left button on the image: draws
  the line and shows its length in pixels and µm. **Clear** erases it;
  **Save/Load** store the drawing as a transparent PNG.
- **Markers**: choose the shape (or Text), size and **Place**, then click on
  the image.
- **Show fixed scale in image**: draws a scale bar with the date.
- **Save Image → Clean** saves the camera frame at the camera resolution,
  without drawings. **All** saves what is on screen (image, scale bar,
  measurements and markers) at the size of the view.

### Errors

If an action fails unexpectedly, the program shows the error and keeps running.
The details go to `errors.log` in the program folder. Please send that file
with any problem report.

## Scale calibration

The scale is `pixels/µm = K × objective magnification × zoom`, for images
captured 1280 px wide (it is adjusted automatically for other widths).
K = 0.5948 was measured on 30/12/2026 with a 0.1 mm stage micrometer: 3
intervals (300 µm) were 1035 px with the 10× objective at zoom 0.58. Measured
again with that K, the same 300 µm read 299.15 µm (−0.3 %). Other objectives
and zoom values are not yet checked. The value used before (0.1498, from the
old camera) was about 4 times too small. To calibrate again:

1. Put a stage micrometer (calibration slide) under the objective and focus.
2. Set **Lens Magnification** and **Zoom** to the real values.
3. Use **Measurement → Draw** along a known length L (µm) of the slide, as long
   as possible, and read the **Pixels** value N.
4. K = N / (L × magnification × zoom). Write it in `config.ini`
   (`px_per_um_per_mag`) and restart.
5. Check with another objective/zoom: measure a known length and compare. If
   the error is above what you accept, note it per objective.

Without a calibration slide, the stage can be the reference. Move X by a known
distance (for example 0.1 mm with the arrow button) and measure how many
pixels a feature of the sample moved. That checks the scale and the direction
of the axes on the image together. Record the values used in
`docs/TESTES_LABORATORIO.md`.

## Tests

Automated tests use a simulated Corvus and camera, so they need no hardware.
They check the program logic, not the devices:

```
pip install -r requirements-dev.txt
python -m pytest tests
```

`scripts/testCorvus.py` only opens the connection to a real controller.
`scripts/probe_corvus.py` lists the serial ports and checks whether the
controller answers on one, at 57600 baud and then at the other rates (queries
only, no motion). Run it with the program closed.

## Known limitations

- Scale calibration (K) was measured only with the 10× objective at zoom 0.58
  (see above).
- Homing cannot be stopped from the program; switch off the Corvus to stop it.
  Fixing this is left for a later stage (see
  [Start-up and homing](#start-up-and-homing)).
- Jog speeds and homing timeout are not yet checked on the real stage. Reading
  the travel from the controller is not yet confirmed on it either.
- Moves are sent without waiting and one at a time, and the stop uses Ctrl-C.
  This follows the Corvus manual but still has to be confirmed on the
  controller (see the lab checklist).
- Double click assumes the camera axes are aligned with the stage axes and the
  image is not flipped.
- Exposure is in the unit of OpenCV's Windows backends (2^value s) and the gain
  range is the DFK 23U445's (174 to 1023). On Linux (V4L2) exposure uses
  another unit, so the configured value does not apply there.
- **All** (Save Image) is saved at screen size, not camera resolution.

## Troubleshooting

| Problem | What to check |
|---|---|
| "Corvus not connected" | Controller on, cable plugged, port in `config.ini` matches Device Manager, no other program (e.g. a terminal) using the port. |
| "Corvus not connected", "COMx opened, but nothing on it answered" | Run `python scripts/probe_corvus.py`: it shows whether that port is the controller's (FTDI) and at which baud rate it answers, if any. |
| "Camera not found" | Cable, other programs using the camera, `[camera] index` in `config.ini`. |
| Stage does not move, LEDs yellow | Stage not homed: File → Home stage. |
| "Stage is still moving; command ignored" | Wait until the LEDs are green. |
| Wrong µm values | Lens Magnification/Zoom set correctly? K calibrated? |

## Structure

```
src/
  main.py            # entry point (+ error handler)
  config.py          # config.ini handling
  gui/               # MainWindow.py + MainWindow_UI.ui
  hardware/          # CorvusStage.py (pystages wrapper), USBCam.py (OpenCV)
resources/
  icons/             # UI icons (LEDs, window icon, buttons)
  images/            # About-dialog images
scripts/
  testCorvus.py      # manual connection test for a real Corvus
  probe_corvus.py    # serial ports and Corvus answer check (with timeouts)
tests/               # automated tests (fake Corvus and camera)
docs/
  TESTES_LABORATORIO.md  # lab test checklist (hardware validation)
legacy/              # superseded modules (Newport motors, PAXCam, IngaasCam, old MainWindow) kept for reference
config.ini           # local settings, created on first run (git-ignored)
positions.txt        # saved stage positions, created on first run (git-ignored)
errors.log           # error details, if any (git-ignored)
```

## Authorship

Original program by Paulo Jarschel (2020). Adapted to the Corvus stage and USB
camera by Eduardo Sell Gonçalves (2026). The license has not been defined yet.
