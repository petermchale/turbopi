#!/usr/bin/python3
# Live video feed - streams the robot's USB camera to a web browser, with
# FPV mecanum driving (WASD + Q/E), pan/tilt look-around, RGB LEDs, horn, and
# live battery status.
#
# Run on the Pi with:
#   sudo python3 ~/live-video-feed/stream.py
# Then open http://<pi-ip>:8000 in a browser on your Mac.

import http.server
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

if os.geteuid() != 0:
    print("This script needs sudo (for the HiWonder board's motors, servos, LEDs, buzzer, and battery).")
    print("Run it with:  sudo python3 ~/live-video-feed/stream.py")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from camera import FrameBuffer, capture_loop
from robot import DRIVE_COMMANDS, HEAD_DIRECTIONS, RobotController

# ---- Things to change and experiment with ----------------------------------
PORT = 8000             # web server port (8080 is already used by HiWonder's app)
WIDTH, HEIGHT = 640, 480  # camera resolution (try 320, 240 for even faster Wi-Fi)
FPS = 20                # target frames per second sent to the browser
JPEG_QUALITY = 80       # 1..100: higher = sharper, lower = faster over Wi-Fi
SHOW_OVERLAY = True     # draw live time and FPS in the corner of the video
MIRROR = False          # flip left-to-right like a mirror
SERVO_STEP = 80         # how far (us) each pan/tilt click moves the head
SERVO_MOVE_MS = 120     # glide duration (ms) for each pan/tilt step
CENTER_TILT = 1200      # horizontal (level) tilt — servo_config.yaml (~1535) points down at the floor
DEFAULT_SPEED = 40      # default wheel speed (20..70, gentle for indoor floors)
MAX_SPEED = 70          # hard cap on wheel speed (0..100)
DRIVE_TIMEOUT = 0.45    # dead-man's auto-stop (seconds) if key released or Wi-Fi drops
BEEP_DURATION = 0.15    # horn beep length in seconds
BATTERY_POLL_SEC = 5.0  # how often to sample battery voltage
# ----------------------------------------------------------------------------

BOUNDARY = "frame"

with open(os.path.join(SCRIPT_DIR, "index.html"), "rb") as _f:
    HTML_PAGE = _f.read()


def battery_loop(robot, stop_event):
    while not stop_event.is_set():
        robot.sample_battery()
        stop_event.wait(BATTERY_POLL_SEC)


def drive_watchdog_loop(robot, stop_event):
    while not stop_event.is_set():
        robot.stop_if_timed_out()
        stop_event.wait(0.05)


def make_handler(buf, robot, stop_event):
    class StreamHandler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, payload, status=200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return {}

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(HTML_PAGE)))
                self.end_headers()
                self.wfile.write(HTML_PAGE)
            elif path == "/api/status":
                self._send_json(robot.snapshot())
            elif path == "/snapshot.jpg":
                frame, _ = buf.wait_for_next(-1, stop_event)
                if frame is None:
                    self.send_error(503, "Camera not ready")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(frame)
            elif path == "/stream.mjpg":
                self.send_response(200)
                self.send_header("Age", "0")
                self.send_header("Cache-Control", "no-cache, private")
                self.send_header("Pragma", "no-cache")
                self.send_header(
                    "Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}"
                )
                self.end_headers()
                last_seq = -1
                try:
                    while not stop_event.is_set():
                        frame, last_seq = buf.wait_for_next(last_seq, stop_event)
                        if frame is None:
                            break
                        header = (
                            f"--{BOUNDARY}\r\n"
                            f"Content-Type: image/jpeg\r\n"
                            f"Content-Length: {len(frame)}\r\n\r\n"
                        ).encode("ascii")
                        self.wfile.write(header)
                        self.wfile.write(frame)
                        self.wfile.write(b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            data = self._read_json()
            if path == "/api/drive":
                cmd = data.get("cmd", "stop")
                if cmd not in DRIVE_COMMANDS:
                    self._send_json({"error": "invalid cmd"}, status=400)
                    return
                try:
                    speed = int(data.get("speed", DEFAULT_SPEED))
                except (TypeError, ValueError):
                    speed = DEFAULT_SPEED
                robot.drive(cmd, speed)
                self._send_json({"ok": True})
            elif path == "/api/head":
                direction = data.get("dir", "")
                if direction not in HEAD_DIRECTIONS:
                    self._send_json({"error": "invalid dir"}, status=400)
                    return
                self._send_json(robot.move_head(direction))
            elif path == "/api/led":
                snap = robot.set_led(data.get("color", ""))
                if snap is None:
                    self._send_json({"error": "invalid color"}, status=400)
                    return
                self._send_json(snap)
            elif path == "/api/beep":
                robot.beep()
                self._send_json({"ok": True})
            else:
                self.send_error(404)

        def log_message(self, fmt, *args):
            pass

    return StreamHandler


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def get_local_ips():
    try:
        out = subprocess.check_output(["hostname", "-I"], text=True).strip()
        return [ip for ip in out.split() if "." in ip]
    except Exception:
        return [socket.gethostbyname(socket.gethostname())]


def main():
    buf = FrameBuffer()
    robot = RobotController(
        center_tilt=CENTER_TILT,
        servo_step=SERVO_STEP,
        servo_move_ms=SERVO_MOVE_MS,
        default_speed=DEFAULT_SPEED,
        max_speed=MAX_SPEED,
        drive_timeout=DRIVE_TIMEOUT,
        beep_duration=BEEP_DURATION,
    )
    stop_event = threading.Event()

    robot.drive("stop")
    robot.center_head()
    robot.set_led("off")

    cam_thread = threading.Thread(
        target=capture_loop,
        args=(buf, stop_event),
        kwargs=dict(
            width=WIDTH,
            height=HEIGHT,
            fps=FPS,
            jpeg_quality=JPEG_QUALITY,
            show_overlay=SHOW_OVERLAY,
            mirror=MIRROR,
        ),
        daemon=True,
    )
    cam_thread.start()

    threading.Thread(target=battery_loop, args=(robot, stop_event), daemon=True).start()
    threading.Thread(target=drive_watchdog_loop, args=(robot, stop_event), daemon=True).start()

    deadline = time.monotonic() + 3.0
    while buf.frame is None and not stop_event.is_set() and time.monotonic() < deadline:
        time.sleep(0.05)

    if stop_event.is_set():
        robot.cleanup()
        sys.exit(1)

    server = ReusableThreadingHTTPServer(
        ("0.0.0.0", PORT), make_handler(buf, robot, stop_event)
    )

    def handle_sigint(*_args):
        stop_event.set()
        buf.wake_all()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, handle_sigint)
    signal.signal(signal.SIGTERM, handle_sigint)

    print("Live video feed + FPV controls running! Put the robot on the floor before driving.")
    print("Open one of these in your browser:")
    for ip in get_local_ips():
        print(f"  http://{ip}:{PORT}")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    finally:
        stop_event.set()
        buf.wake_all()
        server.server_close()
        cam_thread.join(timeout=2.0)
        robot.cleanup()
        print("\nStopped")


if __name__ == "__main__":
    main()
