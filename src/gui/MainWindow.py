# -*- coding: utf-8 -*-

"""
Created on Wed Jan 31 17:52:19 2018

@author: pfjarschel

Edited on Fri Aug 28 2026

@author: esell

"""

import sys, time, os.path, datetime
from pathlib import Path
import numpy as np
from threading import Thread, Lock
from PyQt6 import uic
from PyQt6.QtCore import Qt, QTimer, QPoint, QRectF, QDir, QEventLoop
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QLabel, QColorDialog
from PyQt6.QtGui import QIcon, QPixmap, QImage, QColor, QCursor, QTransform, QPainter, QBrush, QPolygon, QFont, QTextOption, QAction, QKeySequence, QShortcut

from hardware import USBCam

from hardware import CorvusStage

from config import CONFIG_FILE, load_config

# Paths are resolved relative to this file so the app works regardless of
# the current working directory it's launched from.
GUI_DIR = Path(__file__).resolve().parent
BASE_DIR = GUI_DIR.parent.parent
ICONS_DIR = BASE_DIR / "resources" / "icons"
IMAGES_DIR = BASE_DIR / "resources" / "images"
POSITIONS_FILE = BASE_DIR / "positions.txt"
CALIBRATION_WIDTH = 1280  # px, capture width that config.ini's px_per_um_per_mag refers to

FormUI, WindowUI = uic.loadUiType(str(GUI_DIR / "MainWindow_UI.ui"))


class ImageAcquisition:
    def __init__(self):
        self.thread = None

        self.cam = None
        self.camOpen = False
        self.img = QImage(640, 512, QImage.Format.Format_RGB32)
        self.img.fill(Qt.GlobalColor.black)

        self.started = False
        self.read_lock = Lock()

        self.t0 = time.time()
        self.t1 = time.time()
        self.fpsframes = 10
        self.fps = 0
        self.framecount = 0

    def OpenCam(self, index, exposure, gain):
        self.cam = USBCam.USBCam(index, exposure, gain)
        self.camOpen = bool(self.cam.camOK)
        return self.camOpen

    def CloseCam(self):
        if self.cam is not None:
            self.cam.Close()
            self.cam = None
        self.camOpen = False

    def start(self):
        if self.started :
            return self
        self.started = True
        # daemon: a stuck camera read must never keep the process alive on exit
        self.thread = Thread(target=self.update, args=(), daemon=True)
        self.t0 = time.time()
        self.framecount = 0
        self.thread.start()
        return self

    def update(self) :
        while self.started :
            self.read_lock.acquire()
            
            if self.camOpen:
                self.img = self.cam.GetQImage()
                readOK = self.cam.lastReadOK
            else:
                self.img = QImage(640, 480, QImage.Format.Format_RGB32)
                self.img.fill(Qt.GlobalColor.black)
                readOK = False
            
            self.framecount += 1
            if self.framecount >= self.fpsframes:
                self.t1 = time.time()
                self.fps = self.framecount/(self.t1 - self.t0)
                self.framecount = 0
                self.t0 = time.time()

            self.read_lock.release()
            if not readOK:
                time.sleep(0.05)  # no frame available: do not spin at 100% CPU

    def get(self):
        # self.read_lock.acquire()
        # frame = self.img.copy()
        # self.read_lock.release()
        # return frame
        return self.img.copy()

    def stop(self) :
        self.started = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=2)

    def __exit__(self, exc_type, exc_value, traceback) :
        self.stop()
        self.CloseCam()


class MainWindow(FormUI, WindowUI):
    #Main stuff
    delayedInit = None

    #Camera stuff
    camOpen = False
    capTimer = None
    videoBusy = False
    img = QImage()
    camThread = None
    fps = 0

    #motors stuff
    posdb = []
    motors = None
    homing = False
    absMoveTimer = None
    getposTimer = None
    getposBusy = False
    getcontposBusy = False
    movXYTimer = None
    movZTimer = None
    getcontposTimer = None
    mouseBusy = False
    mouseGoDown = False
    mouseX0 = 0
    mouseY0 = 0
    mouseX = 0
    mouseY = 0

    #Other stuff
    drawing = False
    marking = False
    mouseDrawingDown = False
    mouseMarkingDown = False
    drawColor = QColor()

    def __init__(self):
        super(MainWindow, self).__init__()
        self.config = load_config()
        self.pendingAxes = set()
        self.posdb = []
        self.setupUi(self)
        self.LoadSavedPos()
        self.setupOtherUi()
        self.SetupActions()
        self.CalcCalibrationScale()
        self.show()
        self.setWindowIcon(QIcon(str(ICONS_DIR / "micro.ico")))

        self.InitializeDevices()

    def OnWindowResize(self, event):
        # QTimer (not threading.Timer): widgets may only be touched from the GUI thread
        QTimer.singleShot(100, self.FixOverlays)
        QTimer.singleShot(200, self.DrawFixedScale)
        if self.camOpen and not self.capTimer.isActive():
            pix = QPixmap(self.camView.width(), self.camView.height())
            pix.fill(Qt.GlobalColor.black)
            img = self.img.scaled(self.camView.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter = QPainter(pix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            pointx = int(np.round(np.fabs(self.camView.width() - img.width())/2))
            pointy = int(np.round(np.fabs(self.camView.height() - img.height())/2))
            painter.drawImage(pointx, pointy, img)
            painter.end()
            fh = 1
            fv = 1
            if self.fliphCheck.isChecked():
                fh = -1
            if self.flipvCheck.isChecked():
                fv = -1
            if(fv != 1 or fh != 1):
                pix = pix.transformed(QTransform().scale(fh, fv))
            self.camView.setPixmap(pix)
    resizeEvent = OnWindowResize

    def setupOtherUi(self):
        # PyQt6's dynamic uic loader can't resolve <pixmap>/<iconset> paths
        # that contain a subdirectory, so the default (disconnected) icons
        # are set here instead of in the .ui file.
        self.xOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        self.yOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        self.zOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        self.camOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        self.emergBut.setIcon(QIcon(str(ICONS_DIR / "redbutton_stop.png")))

        self.scaleOverlay = QLabel(self.camView)
        self.scaleOverlay.setText("")
        self.markerOverlay = QLabel(self.camView)
        self.markerOverlay.setText("")
        self.fscaleOverlay = QLabel(self.camView)
        self.fscaleOverlay.setText("")
        self.camOverlay = QLabel(self.camView)
        self.camOverlay.setText("")

        self.FixOverlays()

        self.camOverlay.mousePressEvent = self.GetMousePress
        self.camOverlay.mouseMoveEvent = self.GetMouseMove
        self.camOverlay.mouseReleaseEvent = self.GetMouseRelease
        self.camOverlay.mouseDoubleClickEvent = self.GetDoubleClick

        self.drawColor = QColor(0, 255, 0, 255)
        self.drawcolorBut.setStyleSheet(f"background-color: rgb({self.drawColor.red()}, {self.drawColor.green()}, {self.drawColor.blue()})")

        self.stageLabel = QLabel("Corvus: -")
        self.fpsLabel = QLabel("FPS: - (camera closed)")
        self.statusbar.addPermanentWidget(self.stageLabel)
        self.statusbar.addPermanentWidget(self.fpsLabel)

        self.emergBut.setToolTip("Stop all axes (Esc)")

        # The sliders work in camera units and hold the values applied every time
        # the camera opens, starting from config.ini. The camera is never asked
        # for them: through MSMF it answers with defaults, not the values in use.
        cam = USBCam.USBCam
        self.exposureSlider.setRange(cam.EXPOSURE_MIN, cam.EXPOSURE_MAX)
        self.exposureSlider.setPageStep(1)
        self.exposureSlider.setValue(self.config.getint("camera", "exposure", fallback=cam.EXPOSURE_DEFAULT))
        self.gainSlider.setRange(cam.GAIN_MIN, cam.GAIN_MAX)
        self.gainSlider.setPageStep(50)
        self.gainSlider.setValue(self.config.getint("camera", "gain", fallback=cam.GAIN_MIN))
        self.ShowCamSettings()

    def FixOverlays(self):
        self.fscaleOverlay.move(0, 0)
        self.fscaleOverlay.resize(self.camView.width(), self.camView.height())
        self.scaleOverlay.move(0, 0)
        self.scaleOverlay.resize(self.camView.width(), self.camView.height())
        self.markerOverlay.move(0, 0)
        self.markerOverlay.resize(self.camView.width(), self.camView.height())
        self.camOverlay.move(0, 0)
        self.camOverlay.resize(self.camView.width(), self.camView.height())

    def LoadSavedPos(self):
        posfilename = str(POSITIONS_FILE)
        if not os.path.isfile(posfilename):
            with open(posfilename, "w") as posfile:
                posfile.write("[0.000, 0.000, 0.000]\t0.000,0.000,0.000\n")
                posfile.write("[12.500, 12.500, 12.500]\t12.500,12.500,12.500\n")
                posfile.write("[25.000, 25.000, 25.000]\t25.000,25.000,25.000\n")
                posfile.close()

        with open(posfilename, "r") as posfile:
            lines = posfile.readlines()
            for i in range(0, len(lines)):
                line = lines[i].strip("\n")
                name = line.split("\t")[0]
                x = line.split("\t")[1].split(",")[0]
                y = line.split("\t")[1].split(",")[1]
                z = line.split("\t")[1].split(",")[2]
                self.posdb.append([name, [float(x), float(y), float(z)]])
                self.savedposCombo.addItem(name)
            posfile.close()
            self.savedposCombo.setCurrentIndex(0)


    def SetupActions(self):
        #Buttons and etc
        self.usbRadio.clicked.connect(self.ChangeCam)
        # self.paxRadio.clicked.connect(self.ChangeCam)
        # self.ingaasRadio.clicked.connect(self.ChangeCam)
        # self.ingaasHGRadio.clicked.connect(self.ChangeCam)
        self.startBut.clicked.connect(self.OnStartButClicked)
        self.stopBut.clicked.connect(self.OnStopButClicked)
        self.saveFrameBut.clicked.connect(self.SaveFrame)
        self.savefullimgBut.clicked.connect(self.SaveFullImg)
        self.exposureSlider.valueChanged.connect(self.OnExpSliderChanged)
        self.gainSlider.valueChanged.connect(self.OnGainSliderChanged)
        self.multiDial.valueChanged.connect(self.UpdateMultiSpin)
        self.multiSpin.valueChanged.connect(self.UpdateMultiDial)
        self.emergBut.clicked.connect(self.StopAllMov)
        self.upBut.clicked.connect(self.MoveUp)
        self.downBut.clicked.connect(self.MoveDown)
        self.leftBut.clicked.connect(self.MoveLeft)
        self.rightBut.clicked.connect(self.MoveRight)
        self.zdownBut.clicked.connect(self.MoveZDown)
        self.zupBut.clicked.connect(self.MoveZUp)
        self.xPosSpin.valueChanged.connect(self.OnXPosChanged)
        self.yPosSpin.valueChanged.connect(self.OnYPosChanged)
        self.zPosSpin.valueChanged.connect(self.OnZPosChanged)
        self.zSlider.sliderMoved.connect(self.OnZSliderChanged)
        self.zSlider.sliderPressed.connect(self.OnZSliderClick)
        self.zSlider.sliderReleased.connect(self.OnZSliderRelease)
        #self.saveposBut.clicked.connect(self.SavePosition)
        self.savedposCombo.lineEdit().returnPressed.connect(self.SavePosition)
        self.gotoposBut.clicked.connect(self.GoToPos)
        self.delposBut.clicked.connect(self.DelPos)
        self.npixelsSpin.valueChanged.connect(self.CalcMicrons)
        self.microcalSpin.valueChanged.connect(self.CalcMicrons)
        self.lensmagSpin.valueChanged.connect(self.CalcCalibrationScale)
        self.zoomSpin.valueChanged.connect(self.CalcCalibrationScale)
        self.drawcolorBut.clicked.connect(self.SetDrawColor)
        self.drawlinemeasBut.clicked.connect(self.DrawLineMeasurement)
        self.clearmeasBut.clicked.connect(self.ClearLineMeasurement)
        self.meassaveBut.clicked.connect(self.SaveMeas)
        self.measloadBut.clicked.connect(self.LoadMeas)
        self.placemarkerBut.clicked.connect(self.PlaceMarker)
        self.clearmarkerBut.clicked.connect(self.ClearMarker)
        self.markersaveBut.clicked.connect(self.SaveMarker)
        self.markerloadBut.clicked.connect(self.LoadMarker)
        self.fixedscaleCheck.stateChanged.connect(self.DrawFixedScale)

        #Video
        self.capTimer = QTimer()
        self.capTimer.timeout.connect(self.CaptureVideo)
        self.capTimer.setInterval(10)

        #Motors
        self.getposTimer = QTimer()
        self.getposTimer.timeout.connect(self.UpdateMotorsPos)
        self.getposTimer.setInterval(100)
        self.getcontposTimer = QTimer()
        self.getcontposTimer.timeout.connect(self.UpdateMotorsContPos)
        self.getcontposTimer.setInterval(100)
        # X and Y jog share one timer: the Corvus takes one move at a time, so
        # separate X and Y steps would block each other.
        self.movXYTimer = QTimer()
        self.movXYTimer.timeout.connect(self.MoveXYCont)
        self.movXYTimer.setInterval(500)
        self.movZTimer = QTimer()
        self.movZTimer.timeout.connect(self.MoveZCont)
        self.movZTimer.setInterval(500)
        # Spin box changes are collected and sent as one 3-axis move (the
        # double click changes X and Y, a saved position changes X, Y and Z).
        self.absMoveTimer = QTimer()
        self.absMoveTimer.setSingleShot(True)
        self.absMoveTimer.setInterval(0)
        self.absMoveTimer.timeout.connect(self.DoAbsoluteMove)

        self.stopShortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.stopShortcut.activated.connect(self.StopAllMov)

        #Menu bar
        self.actionHome = QAction("&Home stage...", self)
        self.menuFile.insertAction(self.action_Reserved, self.actionHome)
        self.actionHome.triggered.connect(self.HomeStage)
        self.action_Reserved.triggered.connect(self.ShowReserved)
        self.action_Reserved.setVisible(False)  # placeholder menu entry, nothing behind it yet
        self.actionGuide.triggered.connect(self.ShowGuide)
        self.actionAbout_Qt.triggered.connect(self.AboutQt)
        self.actionAbout_Python.triggered.connect(self.AboutPython)
        self.actionAbout.triggered.connect(self.About)
        self.actionExit.triggered.connect(self.Exit)

    def SetStageLeds(self, color):
        pix = QPixmap(str(ICONS_DIR / f"led_{color}.png"))
        for led in (self.xOK, self.yOK, self.zOK):
            led.setPixmap(pix)

    def SetPosSpins(self, x=None, y=None, z=None):
        """Show positions without emitting valueChanged: OnX/Y/ZPosChanged would
        otherwise send the stage back to an intermediate position while it moves."""
        for spin, value in ((self.xPosSpin, x), (self.yPosSpin, y), (self.zPosSpin, z)):
            if value is not None:
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)

    def ApplyStageLimits(self):
        """Let the position boxes take the travel of each axis (read from the controller)."""
        spins = (self.xPosSpin, self.yPosSpin, self.zPosSpin)
        for spin, (lower, upper) in zip(spins, self.motors.limits):
            spin.blockSignals(True)  # a clamped value must not start a move
            spin.setRange(lower, upper)
            spin.blockSignals(False)
        travel = ", ".join(f"{axis} {lower:g} to {upper:g}"
                           for axis, (lower, upper) in zip("XYZ", self.motors.limits))
        self.stageLabel.setToolTip(f"Travel (mm): {travel}")
        if self.motors.limitsError:
            QMessageBox.warning(self, "Stage travel", self.motors.limitsError)
        else:
            self.statusbar.showMessage(f"Stage travel from the controller (mm): {travel}", 15000)

    def InitializeDevices(self):
        port = self.config.get("corvus", "port", fallback="COM5")
        # The window is shown but the event loop has not started yet: draw it
        # now, so it is not left white while the controller is contacted.
        self.stageLabel.setText(f"Corvus: connecting ({port})...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            self.motors = CorvusStage.Corvus(port)
        finally:
            QApplication.restoreOverrideCursor()
        if not self.motors.connected:
            self.SetStageLeds("red")
            self.stageLabel.setText(f"Corvus: not connected ({port})")
            QMessageBox.warning(self, "Corvus not connected",
                                f"Could not connect to the Corvus controller on port {port}.\n\n"
                                f"{self.motors.error}\n\n"
                                "Check that the controller is on and the cable is connected, and that the "
                                f"port is right in:\n{CONFIG_FILE}\n\n"
                                "scripts/probe_corvus.py lists the serial ports and tests the controller.\n\n"
                                "Then restart the program. The stage controls are disabled.")
            return

        self.stageLabel.setText(f"Corvus: {port}")
        if self.motors.xOK and self.motors.yOK and self.motors.zOK:
            self.SetStageLeds("green")
            self.ApplyStageLimits()
            self.SetPosSpins(self.motors.xPOS, self.motors.yPOS, self.motors.zPOS)
        else:
            self.SetStageLeds("yellow")
            self.HomeStage()

    def HomeStage(self):
        if self.homing:
            return
        if self.motors is None or not self.motors.connected:
            QMessageBox.warning(self, "Corvus not connected",
                                "The Corvus controller is not connected; homing is not possible.")
            return

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Stage homing")
        # TODO(lab): confirm this description against the real homing moves.
        box.setText("The stage must be homed before it can be moved.")
        box.setInformativeText(
            "During homing, all three axes (X, Y and Z) move to both ends of their travel "
            "(limit switches 'cal' and 'rm').\n\n"
            "Before continuing, make sure the objective cannot touch the sample or the stage "
            "anywhere along the full travel of the three axes (move it away if needed), and "
            "do not touch the stage while it moves.\n\n"
            "This version of the program CANNOT STOP HOMING: the controller does not take "
            "commands until both moves are done, so the red button and Esc do nothing and the "
            "window does not respond meanwhile. To stop homing, switch off the Corvus "
            "(it then loses the homing).\n\n"
            "OK starts homing. Cancel keeps the stage still, and the stage controls stay disabled "
            "until you choose File > Home stage.")
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            self.SetStageLeds("yellow")
            self.statusbar.showMessage("Stage not homed: stage controls disabled.", 10000)
            return

        self.homing = True
        self.SetStageLeds("yellow")
        self.statusbar.showMessage("Homing... (the program cannot stop it: switch off the Corvus to stop)")
        try:
            ok, msg = self.motors.HomeAll(idle=QApplication.processEvents)
        finally:
            self.homing = False
            self.statusbar.clearMessage()

        if ok:
            self.SetStageLeds("green")
            self.ApplyStageLimits()
            self.SetPosSpins(self.motors.xPOS, self.motors.yPOS, self.motors.zPOS)
        else:
            self.SetStageLeds("red")
            QMessageBox.critical(self, "Homing failed",
                                 f"{msg}\n\nThe stage controls stay disabled. Check the stage, then "
                                 "choose File > Home stage to try again.")

    def OpenCamera(self):
        index = self.config.getint("camera", "index", fallback=1)
        if self.camThread.OpenCam(index, self.exposureSlider.value(), self.gainSlider.value()):
            self.camOpen = True
            self.camOK.setPixmap(QPixmap(str(ICONS_DIR / "led_green.png")))
            self.CalcCalibrationScale()
            return True

        self.camThread.CloseCam()
        self.camOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        QMessageBox.warning(self, "Camera not found",
                            f"Could not open camera index {index}.\n\n"
                            "Check the USB cable and close other programs that use the camera. "
                            f"If another camera (e.g. a built-in webcam) takes this index, change "
                            f"[camera] index in:\n{CONFIG_FILE}")
        return False

    def ChangeCam(self):
        if self.camThread is not None:
            recap = self.capTimer.isActive()
            self.CloseCamera()
            self.OnStartButClicked()
            if not recap:
                self.capTimer.stop()

    def CloseCamera(self):
        self.capTimer.stop()
        if self.camThread is not None:
            self.camThread.stop()
            self.camThread.CloseCam()
            self.camThread = None
        if self.camOpen:
            self.camOpen = False
            self.camOK.setPixmap(QPixmap(str(ICONS_DIR / "led_red.png")))
        self.fpsLabel.setText("FPS: - (camera closed)")

    def CloseDevices(self):
        self.CloseCamera()
        for timer in (self.getposTimer, self.getcontposTimer, self.movXYTimer, self.movZTimer, self.absMoveTimer):
            timer.stop()
        if self.motors is not None:
            self.motors.Close()

    def OnStartButClicked(self):
        if self.camThread is None:
            self.camThread = ImageAcquisition()
            if not self.OpenCamera():
                self.camThread = None
                return
            self.camThread.start()

        self.capTimer.start()
        QTimer.singleShot(200, self.DrawFixedScale)

    def OnStopButClicked(self):
        # Stops the camera only; the Corvus stays connected until the program closes.
        self.CloseCamera()

    def OnExpSliderChanged(self):
        self.ShowCamSettings()
        if self.camOpen:
            self.camThread.cam.SetExposure(self.exposureSlider.value())

    def OnGainSliderChanged(self):
        self.ShowCamSettings()
        if self.camOpen:
            self.camThread.cam.SetGain(self.gainSlider.value())

    def ShowCamSettings(self):
        """Show the slider values, so the useful ones can be noted and put in config.ini."""
        exp = self.exposureSlider.value()
        self.label_10.setText(f"Exposure: {exp}")
        self.exposureSlider.setToolTip(f"Exposure {exp} = 1/{2 ** -exp} s")
        self.label_11.setText(f"Gain: {self.gainSlider.value()}")

    def UpdateMultiSpin(self):
        self.multiSpin.setValue(self.multiDial.value())

    def UpdateMultiDial(self):
        self.multiDial.setValue(self.multiSpin.value())

    def CaptureVideo(self):
        if not self.videoBusy and self.camOpen:
            self.videoBusy = True
            self.img = self.camThread.get()
            pix = QPixmap(self.camView.width(), self.camView.height())
            pix.fill(Qt.GlobalColor.black)
            # Keep the frame's aspect ratio: the pixel-to-micron conversions
            # (measurement, double click, scale bar) assume a uniform scale.
            img = self.img.scaled(self.camView.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter = QPainter(pix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            pointx = int(np.round(np.fabs(self.camView.width() - img.width())/2))
            pointy = int(np.round(np.fabs(self.camView.height() - img.height())/2))
            painter.drawImage(pointx, pointy, img)
            painter.end()
            fh = 1
            fv = 1
            if self.fliphCheck.isChecked():
                fh = -1
            if self.flipvCheck.isChecked():
                fv = -1
            if(fv != 1 or fh != 1):
                pix = pix.transformed(QTransform().scale(fh, fv))
            self.camView.setPixmap(pix)
            if self.fps != self.camThread.fps:
                self.fps = self.camThread.fps
                self.fpsLabel.setText(f"FPS: {self.fps:.2f}")
            self.videoBusy = False

    def SaveFrame(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getSaveFileName(self, "Save file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            if filename[-4:] != ".png" and filename[-4:] != ".PNG":
                filename = filename + ".png"
            self.img.save(filename)
        if recap:
            self.capTimer.start()

    def SaveFullImg(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getSaveFileName(self, "Save file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            if filename[-4:] != ".png" and filename[-4:] != ".PNG":
                filename = filename + ".png"
            stackPix = QPixmap(self.camView.width(), self.camView.height())
            painter = QPainter(stackPix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            if self.camView.pixmap() is not None:
                painter.drawPixmap(0,0,self.camView.pixmap().scaled(self.camView.size(), Qt.AspectRatioMode.IgnoreAspectRatio))
            if self.scaleOverlay.pixmap() is not None:
                painter.drawPixmap(0,0,self.scaleOverlay.pixmap())
            if self.fscaleOverlay.pixmap() is not None:
                painter.drawPixmap(0,0,self.fscaleOverlay.pixmap())
            if self.markerOverlay.pixmap() is not None:
                painter.drawPixmap(0,0,self.markerOverlay.pixmap())
            painter.end()
            stackPix.toImage().scaled(self.camView.size(), Qt.AspectRatioMode.IgnoreAspectRatio).save(filename)
        if recap:
            self.capTimer.start()

    def SaveMeas(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getSaveFileName(self, "Save file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            if filename[-4:] != ".png" and filename[-4:] != ".PNG":
                filename = filename + ".png"
            self.scaleOverlay.pixmap().toImage().scaled(self.camView.size(), Qt.AspectRatioMode.IgnoreAspectRatio).save(filename)
        if recap:
            self.capTimer.start()

    def LoadMeas(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getOpenFileName(self, "Load file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            pix = QPixmap(filename)
            painter = QPainter(pix)
            if self.scaleOverlay.pixmap() is not None:
                painter.drawPixmap(0, 0, self.scaleOverlay.pixmap())
            painter.drawPixmap(0, 0, self.camOverlay.pixmap())
            self.scaleOverlay.setPixmap(pix)
            painter.end()
        if recap:
            self.capTimer.start()

    def SaveMarker(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getSaveFileName(self, "Save file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            if filename[-4:] != ".png" and filename[-4:] != ".PNG":
                filename = filename + ".png"
            self.markerOverlay.pixmap().toImage().scaled(self.camView.size(), Qt.AspectRatioMode.IgnoreAspectRatio).save(filename)
        if recap:
            self.capTimer.start()

    def LoadMarker(self):
        recap = self.capTimer.isActive()
        self.capTimer.stop()
        file = QFileDialog.getOpenFileName(self, "Load file", QDir.homePath(), "PNG images (*.png)")
        filename = file[0]
        if filename != "":
            pix = QPixmap(filename)
            painter = QPainter(pix)
            if self.markerOverlay.pixmap() is not None:
                painter.drawPixmap(0, 0, self.markerOverlay.pixmap())
            painter.drawPixmap(0, 0, self.camOverlay.pixmap())
            self.markerOverlay.setPixmap(pix)
            painter.end()
        if recap:
            self.capTimer.start()

    def UpdateMotorsPos(self):
        if not self.getposBusy:
            self.getposBusy = True
            try:
                # The Corvus reports a single "moving" state for the three axes.
                # Read the position after the state, so the last update shows
                # where the stage stopped.
                moving = self.motors.AxisMoving(1)
                self.motors.UpdatePositions()
                self.SetPosSpins(self.motors.xPOS, self.motors.yPOS, self.motors.zPOS)
                if not moving:
                    for ok, led in ((self.motors.xOK, self.xOK), (self.motors.yOK, self.yOK), (self.motors.zOK, self.zOK)):
                        if ok:
                            led.setPixmap(QPixmap(str(ICONS_DIR / "led_green.png")))
                    self.getposTimer.stop()
            finally:
                self.getposBusy = False

    def StepMove(self, axis, delta, led):
        ok, msg = self.motors.MoveRelative(axis, delta)
        if ok:
            led.setPixmap(QPixmap(str(ICONS_DIR / "led_yellow.png")))
            self.getposTimer.start()
        else:
            self.statusbar.showMessage(msg, 5000)

    def MoveUp(self):
        if self.motors.yOK:
            self.StepMove(2, self.xyStepSpin.value(), self.yOK)

    def MoveDown(self):
        if self.motors.yOK:
            self.StepMove(2, -self.xyStepSpin.value(), self.yOK)

    def MoveLeft(self):
        if self.motors.xOK:
            self.StepMove(1, -self.xyStepSpin.value(), self.xOK)

    def MoveRight(self):
        if self.motors.xOK:
            self.StepMove(1, self.xyStepSpin.value(), self.xOK)

    def MoveZUp(self):
        if self.motors.zOK:
            self.StepMove(3, self.motors.zUpSign * self.zStepSpin.value(), self.zOK)

    def MoveZDown(self):
        if self.motors.zOK:
            self.StepMove(3, -self.motors.zUpSign * self.zStepSpin.value(), self.zOK)

    def OnXPosChanged(self):
        self.RequestAbsoluteMove(1)

    def OnYPosChanged(self):
        self.RequestAbsoluteMove(2)

    def OnZPosChanged(self):
        self.RequestAbsoluteMove(3)

    def RequestAbsoluteMove(self, axis):
        self.pendingAxes.add(axis)
        self.absMoveTimer.start()

    def DoAbsoluteMove(self):
        axes, self.pendingAxes = self.pendingAxes, set()
        m = self.motors
        if m is None or not (m.xOK and m.yOK and m.zOK):
            return
        # Axes the user did not change keep their real position (it may have
        # changed with the controller's joystick since the last update).
        m.UpdatePositions()
        target = [m.xPOS, m.yPOS, m.zPOS]
        for axis, spin in ((1, self.xPosSpin), (2, self.yPosSpin), (3, self.zPosSpin)):
            if axis in axes:
                target[axis - 1] = spin.value()
        ok, msg = m.MoveAbsoluteXYZ(*target)
        if ok:
            for axis, led in ((1, self.xOK), (2, self.yOK), (3, self.zOK)):
                if axis in axes:
                    led.setPixmap(QPixmap(str(ICONS_DIR / "led_yellow.png")))
        else:
            self.statusbar.showMessage(msg, 5000)
        # Polling also puts the spin boxes back to the real position if the move was refused.
        self.getposTimer.start()

    def SavePosition(self):
        if self.savedposCombo.currentText() == "":
            self.savedposCombo.setCurrentText("[" + str(self.xPosSpin.value()) + "," +
                                       str(self.yPosSpin.value()) + "," + str(self.zPosSpin.value()) + "]")

        duplicate = True
        while duplicate:
            itemExistsIndex = self.savedposCombo.findText(self.savedposCombo.currentText())
            if itemExistsIndex != -1 and itemExistsIndex != self.savedposCombo.count() - 1:
                dupi = 0
                foundupi = 0
                while foundupi != -1:
                    dupi = dupi + 1
                    foundupi = self.savedposCombo.findText(self.savedposCombo.currentText() + " (" + str(dupi) + ")")
                self.savedposCombo.setCurrentText(self.savedposCombo.currentText() + " (" + str(dupi) + ")")
                duplicate = True
            else:
                if self.savedposCombo.currentText() == self.posdb[len(self.posdb) - 1][0]:
                    dupi = 0
                    foundupi = 0
                    while foundupi != -1:
                        dupi = dupi + 1
                        foundupi = self.savedposCombo.findText(self.savedposCombo.currentText() + " (" + str(dupi) + ")")
                    self.savedposCombo.setCurrentText(self.savedposCombo.currentText() + " (" + str(dupi) + ")")
                    duplicate = True
                else:
                    duplicate = False

        self.posdb.append([self.savedposCombo.currentText(),[self.xPosSpin.value(),
                           self.yPosSpin.value(), self.zPosSpin.value()]])
        with open(POSITIONS_FILE, "a") as posfile:
            posfile.write(self.savedposCombo.currentText() + "\t" + str(self.xPosSpin.value()) + "," +
                          str(self.yPosSpin.value()) + "," + str(self.zPosSpin.value()) + "\n")
            posfile.close()
        if len(self.posdb) > self.savedposCombo.count():
            self.savedposCombo.addItem(self.savedposCombo.currentText())
            self.savedposCombo.setCurrentIndex(self.savedposCombo.count() - 1)

    def GoToPos(self):
        i = self.savedposCombo.currentIndex()
        self.xPosSpin.setValue(self.posdb[i][1][0])
        self.yPosSpin.setValue(self.posdb[i][1][1])
        self.zPosSpin.setValue(self.posdb[i][1][2])

    def DelPos(self):
        i = self.savedposCombo.currentIndex()
        if i > 2:
            self.savedposCombo.removeItem(i)
            self.posdb.pop(i)
            self.RebuildPositionsFile()
        else:
            QMessageBox.warning(self, "Wait!", "Not permitted to delete base positions!")

    def RebuildPositionsFile(self):
        with open(POSITIONS_FILE, "w") as posfile:
            for i in range(0, len(self.posdb)):
                posfile.write(self.posdb[i][0] + "\t" + str(self.posdb[i][1][0]) + "," +
                            str(self.posdb[i][1][1]) + "," + str(self.posdb[i][1][2]) + "\n")
            posfile.close()

    def UpdateMotorsContPos(self):
        if not self.getcontposBusy:
            self.getcontposBusy = True
            try:
                moving = self.motors.AxisMoving(1)
                self.motors.UpdatePositions()
                self.SetPosSpins(self.motors.xPOS, self.motors.yPOS, self.motors.zPOS)
                color = "led_yellow.png" if moving else "led_green.png"
                for ok, led in ((self.motors.xOK, self.xOK), (self.motors.yOK, self.yOK), (self.motors.zOK, self.zOK)):
                    if ok:
                        led.setPixmap(QPixmap(str(ICONS_DIR / color)))
            finally:
                self.getcontposBusy = False

    def OnZSliderClick(self):
        if not self.motors.zOK:
            return
        self.movZTimer.start()
        self.zOK.setPixmap(QPixmap(str(ICONS_DIR / "led_yellow.png")))
        self.getcontposTimer.start()

    def OnZSliderChanged(self):
        # Slider up (positive) means Z up.
        amp = self.motors.zUpSign * self.zSlider.value() / 1000.0
        self.motors.CalculateContParams(3, amp, 0.008875*np.exp(0.04721*self.multiDial.value()))
        self.movZTimer.setInterval(int(round(self.motors.zWait*1000)))

    def OnZSliderRelease(self):
        self.zSlider.setValue(0)
        if not self.movZTimer.isActive():
            return
        self.movZTimer.stop()
        self.getcontposTimer.stop()
        self.motors.StopAll()
        self.motors.RestoreVelocity()
        self.getposTimer.start()

    def MoveXYCont(self):
        # One step at a time: MoveRelativeXYZ refuses while the previous step still runs.
        if self.motors.xOK and self.motors.yOK and (self.motors.xStep or self.motors.yStep):
            self.motors.MoveRelativeXYZ(self.motors.xStep, self.motors.yStep, 0.0)

    def MoveZCont(self):
        if self.motors.zOK and self.motors.zStep:
            self.motors.MoveRelative(3, self.motors.zStep)

    def StopAllMov(self):
        for timer in (self.movXYTimer, self.movZTimer, self.getcontposTimer, self.absMoveTimer):
            timer.stop()
        self.pendingAxes = set()
        self.mouseGoDown = False
        self.zSlider.setValue(0)
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        if self.motors is None:
            return
        ok, msg = self.motors.StopAll()
        if not ok:
            QMessageBox.critical(self, "Stop failed",
                                 f"{msg}\n\nIf the stage is still moving, use the controller's own "
                                 "stop or power switch.")
            return
        self.statusbar.showMessage("Stop command sent.", 5000)
        if not self.homing:
            self.motors.RestoreVelocity()
            self.getposTimer.start()

    def GetMousePress(self, event):
        self.FixOverlays()

        # PyQt6 does not convert float to int for QPoint/drawRect, so keep
        # mouse coordinates as integers from the start.
        self.mouseX0 = int(round(event.position().x()))
        self.mouseY0 = int(round(event.position().y()))
        self.mouseX = self.mouseX0
        self.mouseY = self.mouseY0

        if event.button() == Qt.MouseButton.LeftButton and self.drawing and self.camOpen:
            self.mouseDrawingDown = True
            self.DrawMeasOverlay()
        
        elif event.button() == Qt.MouseButton.LeftButton and self.marking and self.camOpen:
            self.mouseMarkingDown = True
            self.DrawMarkerOverlay(self.markersizeSpin.value())

        if event.button() == Qt.MouseButton.RightButton and self.motors.xOK and self.motors.yOK:
            self.mouseGoDown = True
            self.mouseX0 = int(self.camView.width() / 2)
            self.mouseY0 = int(self.camView.height() / 2)
            self.mouseX = self.mouseX0
            self.mouseY = self.mouseY0
            dx = self.mouseX - self.mouseX0
            dy = self.mouseY - self.mouseY0
            self.motors.CalculateContParams(1, 2*dx/self.camView.width(), 0.008875*np.exp(0.04721*self.multiDial.value()))
            self.motors.CalculateContParams(2, 2*dy/self.camView.height(), 0.008875*np.exp(0.04721*self.multiDial.value()))
            self.movXYTimer.setInterval(int(round(self.motors.xWait*1000)))

            self.movXYTimer.start()
            if self.motors.xOK:
                self.xOK.setPixmap(QPixmap(str(ICONS_DIR / "led_yellow.png")))
            if self.motors.yOK:
                self.yOK.setPixmap(QPixmap(str(ICONS_DIR / "led_yellow.png")))
            self.getcontposTimer.start()

            self.DrawGoOverlay()
            QCursor.setPos(self.camOverlay.mapToGlobal(QPoint(self.mouseX, self.mouseY)))
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.SizeAllCursor))

    def GetMouseMove(self, event):
        mX = int(round(event.position().x()))
        mY = int(round(event.position().y()))
        lock = False
        if mX < 0:
            mX = 0
            lock = True
        if mX > self.camView.width():
            mX = self.camView.width()
            lock = True
        if mY < 0:
            mY = 0
            lock = True
        if mY > self.camView.height():
            mY = self.camView.height()
            lock = True
        if lock:
            QCursor.setPos(self.camOverlay.mapToGlobal(QPoint(mX, mY)))

        self.mouseX = mX
        self.mouseY = mY

        if self.mouseDrawingDown and self.camOpen:
            self.DrawMeasOverlay()

        elif self.mouseMarkingDown and self.camOpen:
            self.DrawMarkerOverlay(self.markersizeSpin.value())
        
        elif self.mouseGoDown:
            self.DrawGoOverlay()
            dx = self.mouseX - self.mouseX0
            dy = -(self.mouseY - self.mouseY0)
            self.motors.CalculateContParams(1, 2*dx/self.camView.width(), 0.008875*np.exp(0.04721*self.multiDial.value()))
            self.motors.CalculateContParams(2, 2*dy/self.camView.height(), 0.008875*np.exp(0.04721*self.multiDial.value()))
            self.movXYTimer.setInterval(int(round(self.motors.xWait*1000)))

    def GetMouseRelease(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.mouseDrawingDown:
            self.mouseDrawingDown = False
            self.drawing = False
            self.drawlinemeasBut.setDown(False)
            pix = QPixmap(self.scaleOverlay.width(), self.scaleOverlay.height())
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            if self.scaleOverlay.pixmap() is not None:
                painter.drawPixmap(0, 0, self.scaleOverlay.pixmap())
            painter.drawPixmap(0, 0, self.camOverlay.pixmap())
            self.scaleOverlay.setPixmap(pix)
            painter.end()
            pix0 = QPixmap(self.scaleOverlay.width(), self.scaleOverlay.height())
            pix0.fill(Qt.GlobalColor.transparent)
            self.camOverlay.setPixmap(pix0)
        if event.button() == Qt.MouseButton.LeftButton and self.mouseMarkingDown:
            self.mouseMarkingDown = False
            self.marking = False
            self.placemarkerBut.setDown(False)
            pix = QPixmap(self.markerOverlay.width(), self.markerOverlay.height())
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            if self.markerOverlay.pixmap() is not None:
                painter.drawPixmap(0, 0, self.markerOverlay.pixmap())
            painter.drawPixmap(0, 0, self.camOverlay.pixmap())
            self.markerOverlay.setPixmap(pix)
            painter.end()
            pix0 = QPixmap(self.markerOverlay.width(), self.markerOverlay.height())
            pix0.fill(Qt.GlobalColor.transparent)
            self.camOverlay.setPixmap(pix0)
        if event.button() == Qt.MouseButton.RightButton and self.mouseGoDown:
            self.mouseGoDown = False
            self.movXYTimer.stop()
            pix = QPixmap(self.scaleOverlay.width(), self.scaleOverlay.height())
            pix.fill(Qt.GlobalColor.transparent)
            self.camOverlay.setPixmap(pix)
            while QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
            self.getcontposTimer.stop()
            self.motors.StopAll()
            self.motors.RestoreVelocity()
            self.getposTimer.start()

    def GetDoubleClick(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.camOpen:
            self.FixOverlays()
            dx = event.position().x() - self.camView.width() / 2
            dy = event.position().y() - self.camView.height() / 2
            ratioView = self.camView.width()/self.camView.height()
            ratioFrame = self.camThread.cam.frameW/self.camThread.cam.frameH
            scale = 1
            if ratioView < ratioFrame:
                scale = self.camThread.cam.frameW/self.camView.width()
            else:
                scale = self.camThread.cam.frameH/self.camView.height()
            dx = dx*scale
            dy = dy*scale
            dxm = dx/self.microcalSpin.value()
            dym = -dy/self.microcalSpin.value()
            self.xPosSpin.setValue(self.xPosSpin.value() + dxm/1000.0)
            self.yPosSpin.setValue(self.yPosSpin.value() + dym/1000.0)

    def SetDrawColor(self):
        self.drawColor = QColorDialog.getColor()
        self.drawcolorBut.setStyleSheet(f"background-color: rgb({self.drawColor.red()}, {self.drawColor.green()}, {self.drawColor.blue()})")
        self.drawcolorBut.update()

    def SetDrawPen(self, painter, thick, color, fill=False):
        pen = painter.pen()
        pen.setColor(color)
        pen.setWidthF(thick)
        painter.setPen(pen)
        if fill:
            painter.setBrush(QBrush(color, Qt.BrushStyle.SolidPattern))
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
        return painter

    def DrawGoOverlay(self):
        self.FixOverlays()

        thick = self.drawthickSpin.value()*2
        endhs = thick*3

        dx = self.mouseX - self.mouseX0
        dy = -(self.mouseY - self.mouseY0)
        if np.abs(dx) < 0.001:
            dx = 0.001
        if np.abs(dy) < 0.001:
            dy = 0.001
        slope = dx/dy
        length = np.sqrt(dx**2 + dy**2)
        cosine = dx/length
        sine = dy/length

        endx = np.sqrt(endhs**2/(slope**2 + 1))
        endy = slope*endx
        
        start1 = QPoint(int(np.round(self.mouseX0 + endx)), int(np.round(self.mouseY0 + endy)))
        start2 = QPoint(int(np.round(self.mouseX0 - endx)), int(np.round(self.mouseY0 - endy)))

        arrowx = self.mouseX - endhs*2*cosine
        arrowy = self.mouseY + endhs*2*sine
        arrow1 = QPoint(int(np.round(arrowx + endx)), int(np.round(arrowy + endy)))
        arrow2 = QPoint(int(np.round(arrowx - endx)), int(np.round(arrowy - endy)))
        arrow3 = QPoint(self.mouseX, self.mouseY)

        pix = QPixmap(self.scaleOverlay.width(), self.scaleOverlay.height())
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter = self.SetDrawPen(painter, thick, self.drawColor, True)
        painter.setFont(QFont("Sans", pointSize=int(np.round(11*(thick**(1/3))))))
        painter.drawLine(start1, start2)
        painter.drawLine(QPoint(self.mouseX0, self.mouseY0), QPoint(int(np.round(arrowx)), int(np.round(arrowy))))
        painter.drawPolygon(QPolygon([arrow1, arrow2, arrow3]))
        painter.end()
        self.camOverlay.setPixmap(pix)

    def DrawMeasOverlay(self):
        self.FixOverlays()

        thick = self.drawthickSpin.value()
        endhs = thick*3

        dx = self.mouseX - self.mouseX0
        dy = -(self.mouseY - self.mouseY0)
        if np.abs(dx) < 0.001:
            dx = 0.001
        if np.abs(dy) < 0.001:
            dy = 0.001
        slope = dx/dy

        endx = np.sqrt(endhs**2/(slope**2 + 1))
        endy = slope*endx
        
        start1 = QPoint(int(np.round(self.mouseX0 + endx)), int(np.round(self.mouseY0 + endy)))
        start2 = QPoint(int(np.round(self.mouseX0 - endx)), int(np.round(self.mouseY0 - endy)))
        end1 = QPoint(int(np.round(self.mouseX + endx)), int(np.round(self.mouseY + endy)))
        end2 = QPoint(int(np.round(self.mouseX - endx)), int(np.round(self.mouseY - endy)))

        ratioView = self.camView.width()/self.camView.height()
        ratioFrame = self.camThread.cam.frameW/self.camThread.cam.frameH
        scale = 1
        if ratioView < ratioFrame:
            scale = self.camThread.cam.frameW/self.camView.width()
        else:
            scale = self.camThread.cam.frameH/self.camView.height()
        dx = dx*scale
        dy = dy*scale

        dist = np.sqrt(dx**2 + dy**2)
        self.npixelsSpin.setValue(int(dist))
        meastring = "{:.2f}".format(self.micronSpin.value()) + " " + u"\u03BC" + "m"

        midx = self.mouseX0 + (self.mouseX - self.mouseX0)/2
        midy = self.mouseY0 + (self.mouseY - self.mouseY0)/2
        textx = int(np.round(-len(meastring)*4*(thick**(1/3))))
        texty = int(np.round(-2*thick - 8))
        textangle = 90 + 180*np.arctan(slope)/np.pi
        if textangle > 90:
            textangle += 180

        pix = QPixmap(self.scaleOverlay.width(), self.scaleOverlay.height())
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter = self.SetDrawPen(painter, thick, self.drawColor, False)
        painter.setFont(QFont("Sans", pointSize=int(np.round(11*(thick**(1/3))))))
        painter.drawLine(start1, start2)
        painter.drawLine(QPoint(self.mouseX0, self.mouseY0), QPoint(self.mouseX, self.mouseY))
        painter.drawLine(end1, end2)
        painter.translate(midx, midy)
        painter.rotate(textangle)
        painter.drawText(QPoint(textx, texty), meastring)
        painter.end()
        self.camOverlay.setPixmap(pix)

    def DrawLineMeasurement(self):
        self.drawing = True
        self.drawlinemeasBut.setDown(True)

    def ClearLineMeasurement(self):
        pix = QPixmap(self.markerOverlay.width(), self.markerOverlay.height())
        pix.fill(Qt.GlobalColor.transparent)
        self.scaleOverlay.setPixmap(pix)

    def DrawMarkerOverlay(self, size):
        text = self.markerEdit.text()

        markertype = 0
        if self.markcircleRadio.isChecked():
            markertype = 0
        elif self.marktriRadio.isChecked():
            markertype = 1
        elif self.marksquareRadio.isChecked():
            markertype = 2
        elif self.markstarRadio.isChecked():
            markertype = 3
        elif self.marktextRadio.isChecked():
            markertype = 4

        pix = QPixmap(self.markerOverlay.width(), self.markerOverlay.height())
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter = self.SetDrawPen(painter, self.drawthickSpin.value(), self.drawColor, False)
        painter.setFont(QFont("Sans", pointSize=size))

        if markertype == 0:
            painter.drawEllipse(QPoint(self.mouseX, self.mouseY), int(size/2), int(size/2))
        elif markertype == 1:
            p1 = QPoint(int(self.mouseX - size/2), int(self.mouseY + size/2))
            p2 = QPoint(int(self.mouseX + size/2), int(self.mouseY + size/2))
            p3 = QPoint(int(self.mouseX), int(self.mouseY - size/2))
            painter.drawLine(p1, p2)
            painter.drawLine(p2, p3)
            painter.drawLine(p3, p1)
        elif markertype == 2:
            painter.drawRect(self.mouseX, self.mouseY, size, size)
        elif markertype == 3:
            r0 = size/2
            alpha = 2.0*np.pi/10.0
            omega = alpha*11
            r1 = r0*(11 % 2 + 1)/2
            p0 = QPoint(int(np.round(r1 * np.sin(omega) + self.mouseX)), int(np.round(r1 * np.cos(omega) + self.mouseY)))
            for i in reversed(range(1, 11)):
                r1 = r0*(i % 2 + 1)/2
                omega = alpha * i
                p1 = QPoint(int(np.round(r1 * np.sin(omega) + self.mouseX)), int(np.round(r1 * np.cos(omega) + self.mouseY)))
                painter.drawLine(p0, p1)
                p0 = p1

        elif markertype == 4:
            painter.drawText(QPoint(self.mouseX, self.mouseY), text)
        
        painter.end()

        self.camOverlay.setPixmap(pix)

    def PlaceMarker(self):
        self.marking = True
        self.placemarkerBut.setDown(True)

    def ClearMarker(self):
        pix = QPixmap(self.markerOverlay.width(), self.markerOverlay.height())
        pix.fill(Qt.GlobalColor.transparent)
        self.markerOverlay.setPixmap(pix)

    def DrawFixedScale(self):
        self.FixOverlays()

        if self.fixedscaleCheck.isChecked() and self.camOpen:
            scaleColor = QColor(220, 220, 220, 255)
            linewidth = 2
            basesize = int(np.round(self.camView.width()/2))
            midtickh1 = 10
            midtickh2 = 6
            ratioView = self.camView.width()/self.camView.height()
            ratioFrame = self.camThread.cam.frameW/self.camThread.cam.frameH
            scale = 1
            if ratioView < ratioFrame:
                scale = self.camThread.cam.frameW/self.camView.width()
            else:
                scale = self.camThread.cam.frameH/self.camView.height()
            micronScale = basesize*scale/self.microcalSpin.value()
            if micronScale <= 10:
                micronScale = int(np.round(micronScale))
            elif micronScale < 100:
                micronScale = 10*int(np.round(micronScale/10))
            else:
                micronScale = 100*int(np.round(micronScale/100))
            roundsize = int(np.round(micronScale*self.microcalSpin.value()/scale))
            posI = int(np.round((self.camView.width()/2 - roundsize/2)))
            posF = int(np.round((self.camView.width()/2 + roundsize/2)))
            bottom = self.camView.height() - midtickh1*2
            posmidtick = int(np.round(self.camView.width()/2)) - (int(np.round(linewidth/2)))
            posquartertick1 = posmidtick + int(np.round(roundsize/4)) - (int(np.round(linewidth/2)))
            posquartertick2 = posmidtick - int(np.round(roundsize/4)) - (int(np.round(linewidth/2)))
            labelHeight = int(np.round(midtickh1*6.5))

            pix = QPixmap(self.fscaleOverlay.width(), self.fscaleOverlay.height())
            pix.fill(Qt.GlobalColor.transparent)
            now = datetime.datetime.now()
            painter = QPainter(pix)
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
            self.SetDrawPen(painter, linewidth, QColor(0, 0, 0, 160), True)
            painter.drawRect(0, self.camView.height() - labelHeight, self.camView.width(), labelHeight)
            self.SetDrawPen(painter, linewidth, scaleColor, False)
            painter.drawLine(QPoint(posI, bottom), QPoint(posF, bottom))
            painter.drawLine(QPoint(posI, bottom - midtickh1), QPoint(posI, bottom + midtickh1))
            painter.drawLine(QPoint(posF, bottom - midtickh1), QPoint(posF, bottom + midtickh1))
            painter.drawLine(QPoint(posmidtick, bottom - midtickh1), QPoint(posmidtick, bottom + midtickh1))
            painter.drawLine(QPoint(posquartertick1, bottom - midtickh2), QPoint(posquartertick1, bottom + midtickh2))
            painter.drawLine(QPoint(posquartertick2, bottom - midtickh2), QPoint(posquartertick2, bottom + midtickh2))
            painter.setFont(QFont("Sans", pointSize=int(1.5*midtickh1)))
            rect = QRectF(0, bottom - 4*midtickh1, self.camView.width(), midtickh1*3)
            rect2 = QRectF(0, bottom - 1*midtickh1, self.camView.width(), midtickh1*3)
            painter.drawText(rect, str(micronScale) + " " + u"\u03BC" + "m", QTextOption(Qt.AlignmentFlag.AlignHCenter))
            painter.drawText(rect2, "CTI", QTextOption(Qt.AlignmentFlag.AlignLeft))
            painter.drawText(rect2, str(now.year) + "-" + str(now.month) + "-" + str(now.day) + " ", QTextOption(Qt.AlignmentFlag.AlignRight))
            painter.end()
            self.fscaleOverlay.setPixmap(pix)
        else:
            pix = QPixmap(self.fscaleOverlay.width(), self.fscaleOverlay.height())
            pix.fill(Qt.GlobalColor.transparent)
            self.fscaleOverlay.setPixmap(pix)

    def CalcCalibrationScale(self):
        """
        Pixels per micron = K * objective * zoom, scaled by the capture width
        (K is given for 1280 px). K comes from config.ini [calibration]; see
        README, "Scale calibration".
        """
        k = self.config.getfloat("calibration", "px_per_um_per_mag", fallback=0.5948)
        width = CALIBRATION_WIDTH
        if self.camOpen and self.camThread is not None and self.camThread.cam.frameW > 0:
            width = self.camThread.cam.frameW
        pxPerUm = k*self.lensmagSpin.value()*self.zoomSpin.value()*width/CALIBRATION_WIDTH
        self.microcalSpin.setValue(pxPerUm)
        self.DrawFixedScale()

    def CalcMicrons(self):
        microns = self.npixelsSpin.value()/self.microcalSpin.value()
        self.micronSpin.setValue(microns)

    def ShowReserved(self):
        aboutText = "<p>In the future, there is going to be more functions in this menu, maybe even a neat toolbar!</p>" \
                    "<p>It is on my To-Do list, honest!</p>"

        about = QMessageBox()
        about.setWindowTitle("Reserved")
        about.setText("<b>Reserved Menu</b>")
        about.setInformativeText(aboutText)
        about.setStandardButtons(QMessageBox.StandardButton.Ok)
        about.setDefaultButton(QMessageBox.StandardButton.Ok)
        about.setIconPixmap(QPixmap(str(IMAGES_DIR / "hourglass.png")).scaledToHeight(64, Qt.TransformationMode.SmoothTransformation))
        about.show()
        about.exec()

    def ShowGuide(self):
        aboutText = ("<p><b>Stop:</b> red button or <b>Esc</b> stops all axes.</p>"
                     "<p><b>Move:</b> arrow buttons (one step), X/Y/Z boxes + Enter (go to position), "
                     "double click on the image (centre that point), right-button drag on the image "
                     "or the Z slider (continuous; further = faster; release to stop).</p>"
                     "<p><b>Measure:</b> Measurement &gt; Draw, then drag with the left button. "
                     "The scale depends on Lens Magnification, Zoom and the calibration in config.ini.</p>"
                     "<p><b>Markers:</b> choose a shape, Place, then click on the image.</p>"
                     "<p><b>Homing:</b> File &gt; Home stage. All axes travel to both limit switches. "
                     "The program cannot stop homing; to stop it, switch off the Corvus.</p>"
                     f"<p>Settings: {CONFIG_FILE}<br>Full guide: README.md in the program folder.</p>")

        about = QMessageBox()
        about.setWindowTitle("Quick Guide")
        about.setText("<b>Quick Guide</b>")
        about.setInformativeText(aboutText)
        about.setStandardButtons(QMessageBox.StandardButton.Ok)
        about.setDefaultButton(QMessageBox.StandardButton.Ok)
        about.setIconPixmap(QPixmap(str(IMAGES_DIR / "guide.png")).scaledToHeight(64, Qt.TransformationMode.SmoothTransformation))
        about.show()
        about.exec()

    def AboutQt(self):
        QMessageBox.aboutQt(self, "About Qt")

    def AboutPython(self):
        aboutText = f"<p>This software is using Python version {sys.version}.</p>" \
        #             "<p>It uses the following modules:<br>"

        # include_na = True
        # moduleslist = []
        # for module in sys.modules:
        #     fullnm = str(sys.modules[module])
        #     if not "." in module and not module.startswith("_") and not "(built-in)" in fullnm:
        #         try:
        #             if ilmd_available:
        #                 moduleslist.append(f"{module}\t{importlib.metadata.version(module)}, ")
        #         except:
        #             try:
        #                 moduleslist.append(f"{module}\t{sys.modules[module].__version__}, ")
        #             except:
        #                 try:
        #                     if type(sys.modules[module].version) is str:
        #                         moduleslist.append(f"{module}\t{sys.modules[module].version}, ")
        #                     else:
        #                         moduleslist.append(f"{module}\t{sys.modules[module].version()}, ")
        #                 except:
        #                     try:
        #                         moduleslist.append(f"{module}\t{sys.modules[module].VERSION}, ")
        #                     except:
        #                         if include_na:
        #                             moduleslist.append(f"{module}, ")

        # moduleslist.sort(key=str.lower)
        # for text in moduleslist:
        #     aboutText += text
        # aboutText = aboutText[:-2] + ".</p>"

        about = QMessageBox()
        about.setWindowTitle("About Python")
        about.setText("<b>About Python</b>")
        about.setInformativeText(aboutText)
        about.setStandardButtons(QMessageBox.StandardButton.Ok)
        about.setDefaultButton(QMessageBox.StandardButton.Ok)
        # pyicon = np.random.randint(1, 3)
        about.setIconPixmap(QPixmap(str(IMAGES_DIR / "python.png")).scaled(64,64, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
        about.show()
        about.exec()

    def About(self):
        aboutText = "<p><b>Microscope Move PRO v.0.9</b></p>" \
                    "<p>This software is made with Python and PyQt.</p>" \
                    "<p>Copyright &copy; 2020</p>" \
                    "<p>By Paulo Jarschel, edited by Eduardo Sell Gonçalves.</p>" \
                    "<p>No rights reserved.</p>" \

        QMessageBox.about(self, "About", aboutText)

    def Exit(self):
        self.close()

    def closeEvent(self, event):
        if self.homing:
            self.statusbar.showMessage("Homing in progress: wait until it ends before closing.", 5000)
            event.ignore()
            return
        self.CloseDevices()
        event.accept()