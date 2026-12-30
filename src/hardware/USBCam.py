#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import cv2
import numpy as np
from PyQt6.QtGui import QImage


class USBCam:
    """
    Generic UVC camera opened via cv2.VideoCapture, same method used in the
    "Refs/Moving stages" notebooks (Chip mapper, Image Stitcher). Unlike
    PAXCam, capture resolution is not forced: this camera did not accept the
    2448x2048 request PAXCam.py makes (that's for a different camera), so we
    let the driver report/keep its own default (~1280x960 in the notebooks).

    Exposure and gain are the values the program applied, never values read
    back from the camera: through MSMF (OpenCV's default backend on Windows)
    get() returns the control's default, not the value in use.
    """

    # Exposure in the unit of OpenCV's Windows backends (MSMF, DSHOW): 2^value
    # seconds, so -4 = 1/16 s. -13 to -3 is the range used in the notebooks.
    # On Linux (V4L2) the unit is different and these values do not apply.
    EXPOSURE_MIN = -13
    EXPOSURE_MAX = -3
    EXPOSURE_DEFAULT = -4
    # Gain in the camera's own units: 174 (its minimum and default) to 1023 for
    # the DFK 23U445.
    GAIN_MIN = 174
    GAIN_MAX = 1023

    fps = 0
    whiteBalance = 4000 #Kelvin, value validated in the notebooks
    cam = None
    camOK = False
    lastReadOK = False
    maxW = 1280
    maxH = 960
    frameW = maxW
    frameH = maxH

    def __init__(self, usbID=0, exposure=EXPOSURE_DEFAULT, gain=GAIN_MIN):
        self.cam = cv2.VideoCapture(usbID)
        self.SetExposure(exposure)
        self.SetGain(gain)
        self.cam.set(cv2.CAP_PROP_WB_TEMPERATURE, self.whiteBalance)
        self.TestCam()
        self.GetCaptureDimensions()
        self.GetWhiteBalance()

    def __del__(self):
        self.Close()

    def Close(self):
        if self.cam is not None:
            self.cam.release()

    def TestCam(self):
        fOK, _ = self.cam.read()
        self.camOK = fOK
        return fOK

    def GetFrameMatrix(self, scale=1):
        fOK, frame = self.cam.read()
        self.lastReadOK = bool(fOK)
        if not fOK:
            # black 8-bit BGR frame, the same layout GetQImage expects from the camera
            frame = np.zeros([max(1, int(np.round(self.frameH*scale))), max(1, int(np.round(self.frameW*scale))), 3], dtype=np.uint8)
        return frame

    def GetQImage(self, scale=1):
        frame = self.GetFrameMatrix(scale)
        w = len(frame[0])
        h = len(frame)
        img = QImage(frame.data, w, h, QImage.Format.Format_RGB888)

        return img.rgbSwapped()

    def SetCaptureDimensions(self, w, h):
        self.cam.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        self.cam.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        self.frameH = h
        self.frameW = w
        self.maxW = w
        self.maxH = h

    def SetExposure(self, value):
        """Apply an exposure (2^value s), limited to EXPOSURE_MIN..EXPOSURE_MAX; returns it."""
        self.exposure = min(max(int(value), self.EXPOSURE_MIN), self.EXPOSURE_MAX)
        self.cam.set(cv2.CAP_PROP_EXPOSURE, self.exposure)
        return self.exposure

    def SetGain(self, value):
        """Apply a gain in camera units, limited to GAIN_MIN..GAIN_MAX; returns it."""
        self.gain = min(max(int(value), self.GAIN_MIN), self.GAIN_MAX)
        self.cam.set(cv2.CAP_PROP_GAIN, self.gain)
        return self.gain

    def SetWhiteBalance(self, kelvin):
        self.cam.set(cv2.CAP_PROP_WB_TEMPERATURE, kelvin)
        self.whiteBalance = kelvin

    def GetWhiteBalance(self):
        self.whiteBalance = self.cam.get(cv2.CAP_PROP_WB_TEMPERATURE)
        return self.whiteBalance

    def GetCaptureDimensions(self):
        w = self.cam.get(cv2.CAP_PROP_FRAME_WIDTH)
        h = self.cam.get(cv2.CAP_PROP_FRAME_HEIGHT)
        self.frameW = w
        self.frameH = h
        self.maxW = w
        self.maxH = h
        return [w, h]
