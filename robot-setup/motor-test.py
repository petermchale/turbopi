#!/usr/bin/python3
# Spin each of the four motors on its own, one after another.
#
# Use this when a wheel isn't turning. Lift the robot so all four wheels are
# off the ground (stand it on a box or a mug), then run:
#
#     sudo python3 motor-test.py
#
# Watch which wheel turns when each motor number is printed. Ctrl+C stops it.
#
# Correct wiring (from the diagram in HiwonderSDK/mecanum.py), seen from above:
#
#           FRONT
#      1 ┌─────────┐ 2
#        │         │
#      3 └─────────┘ 4
#           BACK
#
# If any wheel answers to the wrong number, swap the plugs on the board (power
# off first). Forward and backward will still look fine with plugs swapped -
# only sideways and diagonal moves go wrong - so this is easy to miss.

import sys
import time
import signal

sys.path.append('/home/pi/TurboPi/')
import HiwonderSDK.Board as Board

SPEED = 50     # -100 to 100
SECONDS = 2


def stop_all(*args):
    for motor in (1, 2, 3, 4):
        Board.setMotor(motor, 0)
    print('All motors stopped')
    sys.exit(0)


signal.signal(signal.SIGINT, stop_all)

for motor in (1, 2, 3, 4):
    print('Motor', motor, 'forward ...')
    Board.setMotor(motor, SPEED)
    time.sleep(SECONDS)
    Board.setMotor(motor, 0)

    print('Motor', motor, 'backward ...')
    Board.setMotor(motor, -SPEED)
    time.sleep(SECONDS)
    Board.setMotor(motor, 0)

    time.sleep(1)

stop_all()
