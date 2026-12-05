"""Saves one colour photo from the OAK camera as a JPEG (encoded on the camera).

Usage inside the container: python3 snapshot.py [output.jpg]
The first two seconds of frames are skipped so autofocus and exposure can settle.
"""
import sys
import time

import depthai as dai

out = sys.argv[1] if len(sys.argv) > 1 else "snapshot.jpg"

pipeline = dai.Pipeline()
cam = pipeline.create(dai.node.ColorCamera)
cam.setResolution(dai.ColorCameraProperties.SensorResolution.THE_1080_P)
enc = pipeline.create(dai.node.VideoEncoder)
enc.setDefaultProfilePreset(30, dai.VideoEncoderProperties.Profile.MJPEG)
cam.video.link(enc.input)
xout = pipeline.create(dai.node.XLinkOut)
xout.setStreamName("jpeg")
enc.bitstream.link(xout.input)

with dai.Device(pipeline) as device:
    q = device.getOutputQueue("jpeg", maxSize=2, blocking=False)
    start, packet = time.time(), None
    while time.time() - start < 2.5:
        packet = q.get()
    with open(out, "wb") as f:
        f.write(packet.getData().tobytes())
    print("saved", out)
