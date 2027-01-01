# Thread-safe controller for the HiWonder TurboPi hardware:
# mecanum wheels (with dead-man's watchdog), pan/tilt servos, RGB LEDs, buzzer, and battery.

import ctypes
import os
import sys
import threading
import time
import yaml

sys.path.append("/home/pi/TurboPi/")

# Suppress rpi_ws281x C-level stdout noise (e.g. "64, rev:0xC03140") on import.
_devnull = os.open(os.devnull, os.O_WRONLY)
_saved_stdout = os.dup(1)
try:
    os.dup2(_devnull, 1)
    import HiwonderSDK.Board as Board
    ctypes.CDLL(None).fflush(None)
finally:
    os.dup2(_saved_stdout, 1)
    os.close(_saved_stdout)
    os.close(_devnull)

import HiwonderSDK.mecanum as mecanum

# Safe servo pulse ranges (us) so the head never hits its mechanical stops.
# Servo 1 is tilt (lower = up, higher = down); servo 2 is pan (higher = left, lower = right).
TILT_MIN, TILT_MAX = 800, 1900
PAN_MIN, PAN_MAX = 800, 2200

LED_COLORS = {
    "off":    (0, 0, 0),
    "red":    (255, 0, 0),
    "green":  (0, 255, 0),
    "blue":   (0, 0, 255),
    "yellow": (255, 180, 0),
    "cyan":   (0, 220, 255),
    "purple": (180, 0, 255),
    "white":  (255, 255, 255),
}

DRIVE_COMMANDS = ("forward", "backward", "left", "right", "spin_left", "spin_right", "stop")
HEAD_DIRECTIONS = ("up", "down", "left", "right", "center")


def clamp(value, low, high):
    return max(low, min(high, value))


def load_center_pan():
    try:
        with open("/home/pi/TurboPi/servo_config.yaml") as f:
            cfg = yaml.safe_load(f) or {}
        return int(cfg.get("servo2", 1500))
    except OSError:
        return 1500


class RobotController:
    """Serializes all HiWonder I2C/GPIO calls across HTTP and background threads."""

    def __init__(self, *, center_tilt, servo_step, servo_move_ms,
                 default_speed, max_speed, drive_timeout, beep_duration):
        self.lock = threading.Lock()
        self.chassis = mecanum.MecanumChassis()
        self.center_pan = load_center_pan()
        self.center_tilt = center_tilt
        self.servo_step = servo_step
        self.servo_move_ms = servo_move_ms
        self.default_speed = default_speed
        self.max_speed = max_speed
        self.drive_timeout = drive_timeout
        self.beep_duration = beep_duration

        self.pan = self.center_pan
        self.tilt = self.center_tilt
        self.led = "off"
        self.voltage = None
        self.battery_status = "UNKNOWN"
        self.driving = False
        self.last_drive_time = 0.0
        self._beep_timer = None

    def drive(self, cmd, speed=None):
        speed = int(clamp(self.default_speed if speed is None else speed, 15, self.max_speed))
        # Scale spin gently with the speed slider (~0.18 at speed 20 up to ~0.48 at speed 70).
        spin_rate = round(0.10 + (speed / 100.0) * 0.55, 2)
        with self.lock:
            if cmd == "forward":
                self.chassis.set_velocity(speed, 90, 0)
            elif cmd == "backward":
                self.chassis.set_velocity(speed, 270, 0)
            elif cmd == "left":
                self.chassis.set_velocity(speed, 180, 0)
            elif cmd == "right":
                self.chassis.set_velocity(speed, 0, 0)
            elif cmd == "spin_left":
                self.chassis.set_velocity(0, 0, -spin_rate)
            elif cmd == "spin_right":
                self.chassis.set_velocity(0, 0, spin_rate)
            else:
                self.chassis.set_velocity(0, 0, 0)
                self.driving = False
                return
            self.driving = True
            self.last_drive_time = time.monotonic()

    def stop_if_timed_out(self):
        with self.lock:
            if self.driving and (time.monotonic() - self.last_drive_time > self.drive_timeout):
                self.chassis.set_velocity(0, 0, 0)
                self.driving = False

    def center_head(self, move_ms=500):
        with self.lock:
            self.pan = self.center_pan
            self.tilt = self.center_tilt
            Board.setPWMServoPulse(1, self.tilt, move_ms)
            Board.setPWMServoPulse(2, self.pan, move_ms)
            return self._snapshot_locked()

    def move_head(self, direction):
        if direction == "center":
            return self.center_head(move_ms=350)
        with self.lock:
            if direction == "up":
                self.tilt = clamp(self.tilt - self.servo_step, TILT_MIN, TILT_MAX)
                Board.setPWMServoPulse(1, self.tilt, self.servo_move_ms)
            elif direction == "down":
                self.tilt = clamp(self.tilt + self.servo_step, TILT_MIN, TILT_MAX)
                Board.setPWMServoPulse(1, self.tilt, self.servo_move_ms)
            elif direction == "left":
                self.pan = clamp(self.pan + self.servo_step, PAN_MIN, PAN_MAX)
                Board.setPWMServoPulse(2, self.pan, self.servo_move_ms)
            elif direction == "right":
                self.pan = clamp(self.pan - self.servo_step, PAN_MIN, PAN_MAX)
                Board.setPWMServoPulse(2, self.pan, self.servo_move_ms)
            return self._snapshot_locked()

    def set_led(self, color):
        if color not in LED_COLORS:
            return None
        r, g, b = LED_COLORS[color]
        with self.lock:
            Board.RGB.setPixelColor(0, Board.PixelColor(r, g, b))
            Board.RGB.setPixelColor(1, Board.PixelColor(r, g, b))
            Board.RGB.show()
            self.led = color
            return self._snapshot_locked()

    def beep(self):
        with self.lock:
            if self._beep_timer is not None:
                self._beep_timer.cancel()
            Board.setBuzzer(1)
            self._beep_timer = threading.Timer(self.beep_duration, self._buzzer_off)
            self._beep_timer.daemon = True
            self._beep_timer.start()

    def _buzzer_off(self):
        with self.lock:
            Board.setBuzzer(0)
            self._beep_timer = None

    def sample_battery(self):
        samples = []
        for _ in range(3):
            with self.lock:
                mv = Board.getBattery()
            if mv is not None and 4000 <= mv <= 10000:
                samples.append(int(mv))
            time.sleep(0.08)
        if not samples:
            return
        avg_mv = sum(samples) / len(samples)
        status = "GOOD" if avg_mv >= 7800 else ("OK" if avg_mv >= 7300 else "LOW")
        with self.lock:
            self.voltage = round(avg_mv / 1000.0, 2)
            self.battery_status = status

    def snapshot(self):
        with self.lock:
            return self._snapshot_locked()

    def _snapshot_locked(self):
        return {
            "voltage": self.voltage,
            "status": self.battery_status,
            "pan": self.pan,
            "tilt": self.tilt,
            "led": self.led,
            "default_speed": self.default_speed,
            "max_speed": self.max_speed,
        }

    def cleanup(self):
        with self.lock:
            self.chassis.set_velocity(0, 0, 0)
            self.driving = False
            if self._beep_timer is not None:
                self._beep_timer.cancel()
                self._beep_timer = None
            Board.setBuzzer(0)
            Board.RGB.setPixelColor(0, Board.PixelColor(0, 0, 0))
            Board.RGB.setPixelColor(1, Board.PixelColor(0, 0, 0))
            Board.RGB.show()
            Board.setPWMServoPulse(1, self.center_tilt, 500)
            Board.setPWMServoPulse(2, self.center_pan, 500)
