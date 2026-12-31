#!/usr/bin/python3
# Follow the ball - the robot's camera head tracks a brightly coloured object.
#
# Hold a red (or green, or blue) ball or toy in front of the camera and move
# it around. The pan and tilt servos turn the camera head to keep the object
# in the middle of its view, and the board's RGB LEDs light up when it sees it.

import ctypes
import math
import os
import sys
import time
import signal
import cv2
import numpy as np
import yaml

# HiWonder's code lives in /home/pi/TurboPi. This line tells Python where to find it.
sys.path.append('/home/pi/TurboPi/')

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

# ---- Things to change and experiment with ----------------------------------
TARGET_COLOR = 'red'    # 'red', 'green', or 'blue' (from lab_config.yaml)
TRACK_SPEED = 4.5       # tracking responsiveness (1.5 = gentle, 3.0 = balanced, 4.5 = snappy)
MAX_SPEED = 1150        # max servo speed (us/sec) so fast moves stay smooth
DEAD_ZONE = 28          # pixels from center to ignore (stops the head from hunting)
MIN_AREA = 500          # smallest coloured blob to care about (ignores tiny specks)
POS_SMOOTHING = 0.65    # 0..1: smooths camera pixel noise (higher = faster reaction)
VEL_SMOOTHING = 0.70    # 0..1: smooths servo acceleration (lower = softer bracket motion)
SERVO_INTERVAL = 0.04   # send servo updates at 25 Hz (avoids I2C/servo chatter)
SERVO_MOVE_MS = 55      # servo glide time (ms), slightly longer than SERVO_INTERVAL
MIN_SERVO_STEP = 4      # ignore tiny <4 us nudges that rattle the gears
BEEP_ON_SPOT = False    # beep once when the robot first spots the object
BEEP_DURATION = 0.1     # beep length in seconds
BEEP_COOLDOWN = 1.0     # minimum seconds between beeps (avoids rapid beeping on flicker)
FOLLOW_WITH_WHEELS = True  # glide the chassis on its mecanum wheels (put on floor! False = tabletop head-only)
WHEEL_DEAD_ZONE = 150   # pan offset (us) from center before the wheels start gliding sideways
STRAFE_GAIN = 0.08      # sideways glide speed per us of pan offset
MAX_STRAFE_SPEED = 40   # max sideways speed (0..100, gentle enough to stay controlled)
STRAFE_SIGN = -1        # flip to 1 if the robot glides away from the object instead of toward it
CHASE_BALL = True       # drive forward when far away and back up when too close (requires FOLLOW_WITH_WHEELS)
CHASE_FORWARD_RADIUS = 95   # drive forward when ball radius is smaller than this (far away)
CHASE_BACKWARD_RADIUS = 130 # back up when ball radius is larger than this (very close)
CHASE_GAIN = 1.0        # forward/back speed per pixel outside the comfort zone
MAX_CHASE_SPEED = 35    # max forward/back speed (0..100, gentle for indoor floor)
SEARCH_ON_LOST = True   # sweep the head left and right as soon as the ball is lost
SEARCH_DELAY = 0.15     # short pause (seconds) before scanning so single-frame flickers don't trigger it
SEARCH_SPEED = 900      # fast head sweep speed while searching (us/sec)
SEARCH_PAN_MIN = 1000   # left/right sweep limits (us), inside PAN_MIN..PAN_MAX
SEARCH_PAN_MAX = 2000
SEARCH_SPIN_SPEED = 0.22  # chassis spin speed while searching (requires FOLLOW_WITH_WHEELS; 0 = head-only)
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
last_speed = 0
last_dir = 0
last_spin = 0.0
cap = None


def set_wheels(vx=0.0, vy=0.0, spin=0.0):
    """Glide the chassis (+vx=right, +vy=forward) and/or spin in place, avoiding redundant I2C writes."""
    global last_speed, last_dir, last_spin
    speed = math.hypot(vx, vy)
    speed = 0 if speed < 8 else int(round(min(speed, max(MAX_STRAFE_SPEED, MAX_CHASE_SPEED))))
    direction = 90 if speed == 0 else int(round(math.degrees(math.atan2(vy, vx)) % 360))
    spin = 0.0 if abs(spin) < 0.02 else round(spin, 2)
    angle_diff = abs(direction - last_dir)
    angle_diff = min(angle_diff, 360 - angle_diff)
    if speed == last_speed and spin == last_spin and (speed == 0 or angle_diff < 3):
        return
    if speed == 0 and spin == 0.0:
        chassis.set_velocity(0, 0, 0)
    else:
        chassis.set_velocity(speed, direction, spin)
    last_speed = speed
    last_dir = direction
    last_spin = spin


def update_servos(now):
    """Send servo updates at a steady rate, only when moved by at least MIN_SERVO_STEP."""
    global last_servo_time, last_sent_tilt, last_sent_pan
    if now - last_servo_time < SERVO_INTERVAL:
        return
    target_tilt = int(round(tilt))
    target_pan = int(round(pan))
    if abs(target_tilt - last_sent_tilt) >= MIN_SERVO_STEP:
        Board.setPWMServoPulse(1, target_tilt, SERVO_MOVE_MS)
        last_sent_tilt = target_tilt
    if abs(target_pan - last_sent_pan) >= MIN_SERVO_STEP:
        Board.setPWMServoPulse(2, target_pan, SERVO_MOVE_MS)
        last_sent_pan = target_pan
    last_servo_time = now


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
last_seen_time = last_time
last_servo_time = 0.0
last_beep_time = 0.0
buzzer_off_time = None
seeing = False
searching = False
search_dir = 1
search_spin = 0.0
failed_reads = 0
smooth_x = None
smooth_y = None
smooth_radius = None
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
            set_wheels(0, 0.0)
            if seeing:
                set_leds(0, 0, 0)
                seeing = False
            searching = False
            smooth_x = smooth_y = smooth_radius = None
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
            last_seen_time = last_time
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
        last_seen_time = now
        searching = False

        if not seeing:
            r, g, b = RGB_COLORS.get(TARGET_COLOR, (255, 255, 255))
            set_leds(r, g, b)
            if BEEP_ON_SPOT and (now - last_beep_time >= BEEP_COOLDOWN):
                Board.setBuzzer(1)
                buzzer_off_time = now + BEEP_DURATION
                last_beep_time = now
            seeing = True
            smooth_x, smooth_y, smooth_radius = raw_x, raw_y, float(radius)
        else:
            smooth_x = POS_SMOOTHING * raw_x + (1.0 - POS_SMOOTHING) * smooth_x
            smooth_y = POS_SMOOTHING * raw_y + (1.0 - POS_SMOOTHING) * smooth_y
            smooth_radius = POS_SMOOTHING * radius + (1.0 - POS_SMOOTHING) * smooth_radius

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

        update_servos(now)

        # Glide the chassis sideways on its mecanum wheels (no turning) and optionally chase forward/back.
        if FOLLOW_WITH_WHEELS:
            pan_offset = pan - CENTER_PAN
            if abs(pan_offset) > WHEEL_DEAD_ZONE:
                vx = clamp(STRAFE_SIGN * pan_offset * STRAFE_GAIN, -MAX_STRAFE_SPEED, MAX_STRAFE_SPEED)
            else:
                vx = 0.0

            vy = 0.0
            if CHASE_BALL:
                if smooth_radius < CHASE_FORWARD_RADIUS:
                    vy = clamp((CHASE_FORWARD_RADIUS - smooth_radius) * CHASE_GAIN, 0, MAX_CHASE_SPEED)
                elif smooth_radius > CHASE_BACKWARD_RADIUS:
                    vy = -clamp((smooth_radius - CHASE_BACKWARD_RADIUS) * CHASE_GAIN, 0, MAX_CHASE_SPEED)

            set_wheels(vx, vy)

        if now - last_print > 0.4:
            print(f'Seeing {TARGET_COLOR} at ({int(smooth_x):3d}, {int(smooth_y):3d})  size={int(smooth_radius):3d}  pan={last_sent_pan} tilt={last_sent_tilt} spd={last_speed:2d} dir={last_dir:3d}°')
            last_print = now
    else:
        vel_pan = 0.0
        vel_tilt = 0.0
        if seeing:
            set_leds(0, 0, 0)
            seeing = False
            smooth_x = smooth_y = smooth_radius = None
            print(f'Lost {TARGET_COLOR} — looking...')
            last_print = now

        # As soon as SEARCH_DELAY elapses, scan the head fast and spin the chassis to refind the ball.
        if SEARCH_ON_LOST and (now - last_seen_time >= SEARCH_DELAY):
            if not searching:
                searching = True
                search_dir = -1 if pan > CENTER_PAN else 1
                # Spin toward the side where the ball was last seen.
                search_spin = -SEARCH_SPIN_SPEED if pan > CENTER_PAN else SEARCH_SPIN_SPEED
                print(f'Searching for {TARGET_COLOR}...')

            if FOLLOW_WITH_WHEELS and SEARCH_SPIN_SPEED > 0:
                set_wheels(0, 0, search_spin)
            else:
                set_wheels(0, 0, 0)

            # Bring tilt back toward level while sweeping horizontally.
            tilt_err = CENTER_TILT - tilt
            max_tilt_step = SEARCH_SPEED * dt
            if abs(tilt_err) <= max_tilt_step:
                tilt = float(CENTER_TILT)
            else:
                tilt += max_tilt_step if tilt_err > 0 else -max_tilt_step

            pan += search_dir * SEARCH_SPEED * dt
            if pan >= SEARCH_PAN_MAX:
                pan = float(SEARCH_PAN_MAX)
                search_dir = -1
            elif pan <= SEARCH_PAN_MIN:
                pan = float(SEARCH_PAN_MIN)
                search_dir = 1

            update_servos(now)
        else:
            set_wheels(0, 0, 0)
