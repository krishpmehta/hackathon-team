"""Checks that the OAK camera answers and delivers colour frames."""
import time

import depthai as dai

print("depthai", dai.__version__)
devices = dai.Device.getAllAvailableDevices()
print("found:", [d.getMxId() for d in devices])
if not devices:
    raise SystemExit("No OAK camera found on USB.")

pipeline = dai.Pipeline()
cam = pipeline.create(dai.node.ColorCamera)
cam.setPreviewSize(640, 360)
cam.setInterleaved(False)
xout = pipeline.create(dai.node.XLinkOut)
xout.setStreamName("rgb")
cam.preview.link(xout.input)

with dai.Device(pipeline) as device:
    print("connected:", device.getDeviceName(), "USB speed:", device.getUsbSpeed().name)
    print("cameras:", [c.name for c in device.getConnectedCameras()])
    q = device.getOutputQueue("rgb", maxSize=4, blocking=False)
    start, frames = time.time(), 0
    while time.time() - start < 5:
        if q.tryGet() is not None:
            frames += 1
        time.sleep(0.005)
    print(f"received {frames} colour frames in 5 s ({frames / 5:.1f} fps)")
