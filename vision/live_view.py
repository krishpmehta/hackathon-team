"""Live view of the OAK camera: colour picture and depth side by side.

Usage: python live_view.py        Press q or Esc in the window to quit.
Needs depthai<3, numpy and opencv-python, and a screen (laptop, or the Pi desktop).
"""
import cv2
import depthai as dai
import numpy as np

W, H = 640, 400

pipeline = dai.Pipeline()

cam = pipeline.create(dai.node.ColorCamera)
cam.setBoardSocket(dai.CameraBoardSocket.CAM_A)
cam.setPreviewSize(W, H)
cam.setInterleaved(False)
cam.setColorOrder(dai.ColorCameraProperties.ColorOrder.BGR)
cam.setFps(30)

left = pipeline.create(dai.node.MonoCamera)
right = pipeline.create(dai.node.MonoCamera)
for mono, socket in ((left, dai.CameraBoardSocket.CAM_B), (right, dai.CameraBoardSocket.CAM_C)):
    mono.setBoardSocket(socket)
    mono.setResolution(dai.MonoCameraProperties.SensorResolution.THE_400_P)
    mono.setFps(30)

stereo = pipeline.create(dai.node.StereoDepth)
stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)
stereo.setOutputSize(W, H)
left.out.link(stereo.left)
right.out.link(stereo.right)

for name, output in (("rgb", cam.preview), ("depth", stereo.depth)):
    xout = pipeline.create(dai.node.XLinkOut)
    xout.setStreamName(name)
    output.link(xout.input)

with dai.Device(pipeline) as device:
    print("Connected:", device.getDeviceName(), "USB", device.getUsbSpeed().name)
    q_rgb = device.getOutputQueue("rgb", maxSize=4, blocking=False)
    q_depth = device.getOutputQueue("depth", maxSize=4, blocking=False)
    rgb = np.zeros((H, W, 3), np.uint8)
    depth_img = np.zeros((H, W, 3), np.uint8)
    centre_mm = 0
    while True:
        m = q_rgb.tryGet()
        if m is not None:
            rgb = m.getCvFrame()
        d = q_depth.tryGet()
        if d is not None:
            depth = d.getFrame()  # uint16, millimetres, 0 = unknown
            centre_mm = int(depth[H // 2, W // 2])
            near_far = np.clip(depth, 300, 4000)
            scaled = (255 - (near_far - 300) * 255 // 3700).astype(np.uint8)
            scaled[depth == 0] = 0
            depth_img = cv2.applyColorMap(scaled, cv2.COLORMAP_TURBO)
            depth_img[depth == 0] = 0
        view = np.hstack([rgb, depth_img])
        cv2.drawMarker(view, (W + W // 2, H // 2), (255, 255, 255), cv2.MARKER_CROSS, 20, 2)
        label = f"centre: {centre_mm / 1000:.2f} m" if centre_mm else "centre: no depth"
        cv2.putText(view, label, (W + 10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.putText(view, "colour", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imshow("OAK-D Lite live  (q to quit)", view)
        if cv2.waitKey(1) in (ord("q"), 27):
            break
cv2.destroyAllWindows()
