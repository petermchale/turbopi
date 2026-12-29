#!/usr/bin/python3
# Follow the ball - the robot's camera head tracks a brightly coloured object.
#
# Hold a red (or green, or blue) ball or toy in front of the camera and move
# it around. The pan and tilt servos turn the camera head to keep the object
# in the middle of its view, and the board's RGB LEDs light up when it sees it.

import sys
import time
import signal
import cv2
import numpy as np
import yaml

# HiWonder's code lives in /home/pi/TurboPi. This line tells Python where to find it.
sys.path.append('/home/pi/TurboPi/')
import HiwonderSDK.Board as Board
import HiwonderSDK.mecanum as mecanum

# ---- Things to change and experiment with ----------------------------------
TARGET_COLOR = 'red'    # 'red', 'green', or 'blue' (from lab_config.yaml)
TRACK_SPEED = 3.0       # tracking responsiveness (1.5 = gentle, 3.0 = balanced, 4.5 = snappy)
MAX_SPEED = 750         # max servo speed (us/sec) so fast moves stay smooth
DEAD_ZONE = 28          # pixels from center to ignore (stops the head from hunting)
MIN_AREA = 500          # smallest coloured blob to care about (ignores tiny specks)
POS_SMOOTHING = 0.65    # 0..1: smooths camera pixel noise (higher = faster reaction)
VEL_SMOOTHING = 0.55    # 0..1: smooths servo acceleration (lower = softer bracket motion)
SERVO_INTERVAL = 0.04   # send servo updates at 25 Hz (avoids I2C/servo chatter)
SERVO_MOVE_MS = 55      # servo glide time (ms), slightly longer than SERVO_INTERVAL
MIN_SERVO_STEP = 4      # ignore tiny <4 us nudges that rattle the gears
BEEP_ON_SPOT = False    # beep once when the robot first spots the object
BEEP_DURATION = 0.1     # beep length in seconds
BEEP_COOLDOWN = 1.0     # minimum seconds between beeps (avoids rapid beeping on flicker)
FOLLOW_WITH_WHEELS = True  # turn the chassis when the head pans far left/right (put on floor!)
WHEEL_DEAD_ZONE = 180   # pan offset (us) from center before the wheels start turning
TURN_GAIN = 0.0006      # chassis spin speed per us of pan offset
MAX_TURN_SPEED = 0.22   # max chassis spin rate (gentle enough to stay controlled)
TURN_SIGN = -1          # flip to 1 if the robot turns away from the object instead of toward it
# ----------------------------------------------------------------------------

WIDTH, HEIGHT = 640, 480
PROC_W, PROC_H = 160, 120   # downscale for fast detection (~16x fewer pixels)
SCALE_X = WIDTH / PROC_W
SCALE_Y = HEIGHT / PROC_H
PROC_MIN_AREA = MIN_AREA / (SCALE_X * SCALE_Y)
MORPH_KERNEL = np.ones((3, 3), np.uint8)

# Safe servo pulse ranges (in microseconds) so the head never hits its stops.
# Servo 1 is tilt (up/down), servo 2 is pan (left/right).
TILT_MIN, TILT_MAX = 800, 1900
PAN_MIN, PAN_MAX = 800, 2200

RGB_COLORS = {
    'red':   (255, 0, 0),
    'green': (0, 255, 0),
    'blue':  (0, 0, 255),
}

# Load the robot's own calibrated servo centers and LAB colour ranges.
with open('/home/pi/TurboPi/servo_config.yaml') as f:
    servo_cfg = yaml.safe_load(f)
with open('/home/pi/TurboPi/lab_config.yaml') as f:
    lab_cfg = yaml.safe_load(f)

if TARGET_COLOR not in lab_cfg:
    print(f"Unknown TARGET_COLOR '{TARGET_COLOR}'. Choices: {list(lab_cfg.keys())}")
    sys.exit(1)

CENTER_TILT = int(servo_cfg.get('servo1', 1500))
CENTER_PAN = int(servo_cfg.get('servo2', 1500))
COLOR_MIN = np.array(lab_cfg[TARGET_COLOR]['min'])
COLOR_MAX = np.array(lab_cfg[TARGET_COLOR]['max'])

tilt = float(CENTER_TILT)
pan = float(CENTER_PAN)
last_sent_tilt = CENTER_TILT
last_sent_pan = CENTER_PAN
chassis = mecanum.MecanumChassis()
last_spin = 0.0
cap = None


def set_wheels(spin):
    """Spin the chassis in place (0 stops all motors), avoiding redundant I2C writes."""
    global last_spin
    spin = 0.0 if abs(spin) < 0.02 else round(spin, 2)
    if spin == last_spin:
        return
    if spin == 0.0:
        chassis.set_velocity(0, 0, 0)
    else:
        chassis.set_velocity(0, 90, spin)
    last_spin = spin


def set_leds(r, g, b):
    Board.RGB.setPixelColor(0, Board.PixelColor(r, g, b))
    Board.RGB.setPixelColor(1, Board.PixelColor(r, g, b))
    Board.RGB.show()


def center_head():
    Board.setPWMServoPulse(1, CENTER_TILT, 500)
    Board.setPWMServoPulse(2, CENTER_PAN, 500)


def stop(*args):
    """Stop motors, turn off buzzer/LEDs, re-center the camera head, and close the camera."""
    chassis.set_velocity(0, 0, 0)
    Board.setBuzzer(0)
    set_leds(0, 0, 0)
    center_head()
    if cap is not None:
        cap.release()
    print('\nStopped')
    sys.exit(0)


signal.signal(signal.SIGINT, stop)


def find_color_blob(frame):
    """Return (x, y, radius) in WIDTHxHEIGHT coords of the biggest matching blob, or None."""
    # Downscale first so OpenCV runs ~16x faster and keeps up with the camera's 30 FPS.
    small = cv2.resize(frame, (PROC_W, PROC_H), interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(small, (3, 3), 0)
    lab = cv2.cvtColor(blurred, cv2.COLOR_BGR2LAB)

    # Build a black-and-white mask where matching pixels are white.
    mask = cv2.inRange(lab, COLOR_MIN, COLOR_MAX)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, MORPH_KERNEL)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, MORPH_KERNEL)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    biggest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(biggest) < PROC_MIN_AREA:
        return None

    (x, y), radius = cv2.minEnclosingCircle(biggest)
    return x * SCALE_X, y * SCALE_Y, int(radius * SCALE_X)


def clamp(value, low, high):
    return max(low, min(high, value))


def open_camera():
    """Open the USB camera and apply settings, or return None if unavailable."""
    for target in ((0, cv2.CAP_V4L2), (0,), (-1,)):
        cam = cv2.VideoCapture(*target)
        if cam.isOpened():
            cam.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
            cam.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)
            cam.set(cv2.CAP_PROP_SATURATION, 40)
            cam.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # always read the newest frame, not a stale queue
            return cam
        cam.release()
    return None


# Open the USB camera.
cap = open_camera()
if cap is None:
    print('Could not open the camera. Is another program using /dev/video0?')
    sys.exit(1)

center_head()
time.sleep(0.5)

print(f'Looking for {TARGET_COLOR}... hold something {TARGET_COLOR} in front of the camera.')
if FOLLOW_WITH_WHEELS:
    print('Wheel following is ON — make sure the robot is on the floor!')
print('Press Ctrl+C to stop.')

last_print = 0.0
last_time = time.time()
last_servo_time = 0.0
last_beep_time = 0.0
buzzer_off_time = None
seeing = False
failed_reads = 0
smooth_x = None
smooth_y = None
vel_pan = 0.0
vel_tilt = 0.0

while True:
    now = time.time()
    if buzzer_off_time is not None and now >= buzzer_off_time:
        Board.setBuzzer(0)
        buzzer_off_time = None

    ok, frame = cap.read()
    if not ok or frame is None:
        failed_reads += 1
        if failed_reads >= 10:
            set_wheels(0.0)
            if seeing:
                set_leds(0, 0, 0)
                seeing = False
            smooth_x = smooth_y = None
            vel_pan = vel_tilt = 0.0
            print('Camera disconnected — waiting to reconnect...')
            cap.release()
            cap = None
            while cap is None:
                time.sleep(0.5)
                cap = open_camera()
            print('Camera reconnected!')
            failed_reads = 0
            last_time = time.time()
        else:
            time.sleep(0.02)
        continue

    failed_reads = 0

    now = time.time()
    dt = min(now - last_time, 0.1)
    last_time = now

    blob = find_color_blob(frame)

    if blob is not None:
        raw_x, raw_y, radius = blob

        if not seeing:
            r, g, b = RGB_COLORS.get(TARGET_COLOR, (255, 255, 255))
            set_leds(r, g, b)
            if BEEP_ON_SPOT and (now - last_beep_time >= BEEP_COOLDOWN):
                Board.setBuzzer(1)
                buzzer_off_time = now + BEEP_DURATION
                last_beep_time = now
            seeing = True
            smooth_x, smooth_y = raw_x, raw_y
        else:
            smooth_x = POS_SMOOTHING * raw_x + (1.0 - POS_SMOOTHING) * smooth_x
            smooth_y = POS_SMOOTHING * raw_y + (1.0 - POS_SMOOTHING) * smooth_y

        # How far off-center is the object, in pixels?
        err_x = (WIDTH / 2) - smooth_x
        err_y = (HEIGHT / 2) - smooth_y

        # Desired angular speed (us/sec): zero inside the dead zone, proportional outside.
        desired_vel_pan = clamp(err_x * TRACK_SPEED, -MAX_SPEED, MAX_SPEED) if abs(err_x) > DEAD_ZONE else 0.0
        desired_vel_tilt = clamp(-err_y * TRACK_SPEED, -MAX_SPEED, MAX_SPEED) if abs(err_y) > DEAD_ZONE else 0.0

        # Smoothly ramp velocity so the bracket accelerates and decelerates without shaking.
        vel_pan = VEL_SMOOTHING * desired_vel_pan + (1.0 - VEL_SMOOTHING) * vel_pan
        vel_tilt = VEL_SMOOTHING * desired_vel_tilt + (1.0 - VEL_SMOOTHING) * vel_tilt

        pan = clamp(pan + vel_pan * dt, PAN_MIN, PAN_MAX)
        tilt = clamp(tilt + vel_tilt * dt, TILT_MIN, TILT_MAX)

        # Send servo updates at a steady 20 Hz, only when moved by at least MIN_SERVO_STEP.
        if now - last_servo_time >= SERVO_INTERVAL:
            target_tilt = int(round(tilt))
            target_pan = int(round(pan))
            if abs(target_tilt - last_sent_tilt) >= MIN_SERVO_STEP:
                Board.setPWMServoPulse(1, target_tilt, SERVO_MOVE_MS)
                last_sent_tilt = target_tilt
            if abs(target_pan - last_sent_pan) >= MIN_SERVO_STEP:
                Board.setPWMServoPulse(2, target_pan, SERVO_MOVE_MS)
                last_sent_pan = target_pan
            last_servo_time = now

        # Turn the chassis to face the object whenever the head pans far off-center.
        if FOLLOW_WITH_WHEELS:
            pan_offset = pan - CENTER_PAN
            if abs(pan_offset) > WHEEL_DEAD_ZONE:
                spin = clamp(TURN_SIGN * pan_offset * TURN_GAIN, -MAX_TURN_SPEED, MAX_TURN_SPEED)
                set_wheels(spin)
            else:
                set_wheels(0.0)

        if now - last_print > 0.4:
            print(f'Seeing {TARGET_COLOR} at ({int(smooth_x):3d}, {int(smooth_y):3d})  size={radius:3d}  pan={last_sent_pan} tilt={last_sent_tilt} spin={last_spin:+.2f}')
            last_print = now
    else:
        vel_pan = 0.0
        vel_tilt = 0.0
        set_wheels(0.0)
        if seeing:
            set_leds(0, 0, 0)
            seeing = False
            smooth_x = smooth_y = None
            print(f'Lost {TARGET_COLOR} — looking...')
            last_print = now
