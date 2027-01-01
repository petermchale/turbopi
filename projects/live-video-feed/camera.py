# Camera capture loop and thread-safe JPEG frame buffer.

import datetime
import threading
import time
import cv2


class FrameBuffer:
    """Thread-safe container holding the latest pre-encoded JPEG frame."""

    def __init__(self):
        self.frame = None
        self.seq = 0
        self.condition = threading.Condition()

    def update(self, jpeg_bytes):
        with self.condition:
            self.frame = jpeg_bytes
            self.seq += 1
            self.condition.notify_all()

    def wait_for_next(self, last_seq, stop_event):
        with self.condition:
            while self.seq == last_seq and not stop_event.is_set():
                self.condition.wait(timeout=0.5)
            if stop_event.is_set():
                return None, last_seq
            return self.frame, self.seq

    def wake_all(self):
        with self.condition:
            self.condition.notify_all()


def open_camera(width, height):
    """Open the USB camera with V4L2 and minimal buffering, or return None."""
    for target in ((0, cv2.CAP_V4L2), (0,), (-1,)):
        cam = cv2.VideoCapture(*target)
        if cam.isOpened():
            cam.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cam.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            cam.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # always grab the newest frame
            return cam
        cam.release()
    return None


def capture_loop(buf, stop_event, *, width, height, fps, jpeg_quality, show_overlay, mirror):
    """Read frames continuously, encode each once to JPEG, and publish to buf."""
    cap = open_camera(width, height)
    if cap is None:
        print("Could not open the camera. Is another program using /dev/video0?")
        stop_event.set()
        buf.wake_all()
        return

    encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality]
    min_interval = 1.0 / max(fps, 1)
    failed_reads = 0
    fps_smooth = float(fps)
    last_frame_time = time.monotonic()

    try:
        while not stop_event.is_set():
            t0 = time.monotonic()
            ok, frame = cap.read()
            if not ok or frame is None:
                failed_reads += 1
                if failed_reads >= 10:
                    print("Camera disconnected — waiting to reconnect...")
                    cap.release()
                    cap = None
                    while cap is None and not stop_event.is_set():
                        time.sleep(0.5)
                        cap = open_camera(width, height)
                    if cap is not None:
                        print("Camera reconnected!")
                        failed_reads = 0
                        last_frame_time = time.monotonic()
                else:
                    time.sleep(0.02)
                continue

            failed_reads = 0

            if mirror:
                frame = cv2.flip(frame, 1)

            now = time.monotonic()
            dt = max(now - last_frame_time, 1e-3)
            last_frame_time = now
            fps_smooth = 0.85 * fps_smooth + 0.15 * (1.0 / dt)

            if show_overlay:
                stamp = datetime.datetime.now().strftime("%H:%M:%S")
                label = f"{stamp}  {fps_smooth:4.1f} fps"
                cv2.putText(
                    frame, label, (10, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 3, cv2.LINE_AA
                )
                cv2.putText(
                    frame, label, (10, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 1, cv2.LINE_AA
                )

            ok, encoded = cv2.imencode(".jpg", frame, encode_params)
            if ok:
                buf.update(encoded.tobytes())

            elapsed = time.monotonic() - t0
            if elapsed < min_interval:
                stop_event.wait(min_interval - elapsed)
    finally:
        if cap is not None:
            cap.release()
