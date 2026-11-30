#!/usr/bin/python3
# Drive a square - WITHOUT turning around.
#
# The TurboPi has mecanum wheels, so it can slide sideways like a crab.
# We drive forward, then slide right, then go backward, then slide left,
# and we end up back where we started, still facing the same way.

import sys
import time
import signal

# HiWonder's code lives in /home/pi/TurboPi. This line tells Python where to find it.
sys.path.append('/home/pi/TurboPi/')
import HiwonderSDK.mecanum as mecanum

chassis = mecanum.MecanumChassis()

# ---- Things to change and experiment with ----------------------------------
SPEED = 50        # how fast: 0 to 100
SIDE_TIME = 2.0   # how long to drive along each side, in seconds
START_DELAY = 5   # seconds to wait before moving - time to unplug the cable
# ----------------------------------------------------------------------------

# Directions are angles, like a compass drawn on the robot:
#   90 = forward, 0 = right, 270 = backward, 180 = left
FORWARD = 90
RIGHT = 0
BACKWARD = 270
LEFT = 180


def stop(*args):
    """Stop all four motors. Runs at the end, and also if you press Ctrl+C."""
    chassis.set_velocity(0, 0, 0)
    print('Stopped')
    sys.exit(0)


signal.signal(signal.SIGINT, stop)


def drive(direction, seconds):
    # set_velocity(speed, direction, spin)
    # spin is 0 here, so the robot does not turn while it moves.
    chassis.set_velocity(SPEED, direction, 0)
    time.sleep(seconds)


print('Starting in', START_DELAY, 'seconds - unplug the cable and put the robot down!')
time.sleep(START_DELAY)

print('Driving a square... press Ctrl+C to stop')

drive(FORWARD, SIDE_TIME)
drive(RIGHT, SIDE_TIME)
drive(BACKWARD, SIDE_TIME)
drive(LEFT, SIDE_TIME)

stop()
