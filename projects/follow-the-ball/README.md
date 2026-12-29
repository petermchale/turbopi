# Follow the ball

## What does it do?

The robot watches through its camera for a brightly coloured object (red by
default). When it spots one, it lights up its RGB LEDs in that colour and
turns its camera head (pan and tilt servos) to follow the object as you move
it around. The wheels stay still, so you can run this right on a table.

## How do you run it?

1. Put the robot on a table or the floor where the camera has a clear view,
   and grab something brightly **red** (a ball, a Lego brick, a red cup).
2. Copy the program onto the robot (run this on the Mac, from the repo root):

   ```bash
   turbopi-scp projects/follow-the-ball/follow.py
   ```

   (`turbopi-scp` comes from
   [`robot-setup/connection-scripts/shell-helpers.sh`](../../robot-setup/connection-scripts/shell-helpers.sh)
   and refreshes the Mac's ARP table automatically.)
3. Log in to the robot with `turbopi-ethernet`, then:

   ```bash
   sudo python3 follow.py
   ```

4. Hold the red object in front of the camera and move it slowly left, right,
   up, and down.
5. **Ctrl+C** turns off the LEDs, re-centers the camera head, and exits.

### Over Wi-Fi, with no cable

1. Join the robot's Wi-Fi hotspot (`HW-` name in `local-config.sh`, password
   `hiwonder`).
2. Copy the file if you changed it:

   ```bash
   scp -i ~/.ssh/turbopi_ed25519 projects/follow-the-ball/follow.py pi@192.168.149.1:~/follow.py
   ```

3. Log in with `turbopi-wifi`, then run `sudo python3 follow.py`.

## What does it need?

- Nothing extra: OpenCV (`cv2`), NumPy, PyYAML, and HiWonder's SDK are all
  pre-installed on the robot.
- Uses the robot's own calibration files:
  - `/home/pi/TurboPi/servo_config.yaml` (center positions for pan and tilt)
  - `/home/pi/TurboPi/lab_config.yaml` (red, green, and blue colour ranges)
- Good indoor lighting helps a lot — dim rooms or strong glare make colours
  harder to recognise.

## How it works

1. The camera takes a 640×480 picture, downscales it to **160×120** for fast
   processing, converts it to **LAB colour space** (which separates brightness
   from colour, so shadows bother it less than RGB), and finds every pixel
   matching `TARGET_COLOR`.
2. It picks the biggest matching blob and finds its center `(cx, cy)`.
3. It measures how far `(cx, cy)` is from the middle of the picture `(320, 240)`
   and nudges the two head servos a small step toward it:
   - **Servo 2** pans left and right (clamped to `800–2200` µs).
   - **Servo 1** tilts up and down (clamped to `800–1900` µs).

## Challenges, easiest first

1. Change `TARGET_COLOR` to `'green'` or `'blue'` and test with a matching toy.
2. Experiment with `TRACK_SPEED`. What happens if you make it too big (like
   `6.0`)? What happens if you make it very small (like `0.8`)?
3. Make the robot **beep once** (`Board.setBuzzer(1); time.sleep(0.1); Board.setBuzzer(0)`)
   the first moment it spots the ball.
4. Make the head **search** by slowly sweeping left and right when it hasn't
   seen the ball for 3 seconds.
5. **Follow with the wheels too:** when the head pans far to the left or right,
   turn the robot's chassis with `mecanum.MecanumChassis().set_velocity(...)`
   to face the ball (put it on the floor first!).

## What did we learn?

- **HiWonder's background `TurboPi.py` service does not lock `/dev/video0`
  while idle**, so you can open the camera directly without stopping it (as
  long as the phone app isn't actively streaming).
- **Tilt (servo 1) moves in the opposite direction to image Y**, and has
  tighter mechanical limits (`800–1900`) than pan (`800–2200`), because the
  camera mount can hit the chassis if tilted too far.
- **It must be run with `sudo`** for the same reason as `drive-a-square`:
  `HiwonderSDK.Board` initializes the WS2811 RGB LEDs via `/dev/mem`. Running
  without `sudo` crashes immediately with `Can't open /dev/mem: Permission denied`.
- **The USB camera can briefly disconnect when the head moves** if its cable is
  tugged or slightly loose (`dmesg` shows `USB disconnect` and `Cannot enable.
  Maybe the USB cable is bad?`, while `vcgencmd get_throttled` stays `0x0`
  confirming power is fine). Opening with `cv2.CAP_V4L2` and auto-reconnecting
  after consecutive failed reads lets the script recover cleanly.
- **Full 640×480 OpenCV processing makes tracking both laggy and jittery:**
  at ~8–10 FPS, V4L2's multi-frame buffer delivers stale frames and 20 ms servo
  commands slam-and-stop every ~100 ms, shaking the camera bracket. Downscaling
  to 160×120, setting `CAP_PROP_BUFFERSIZE = 1`, smoothing both position and
  servo velocity (`dt`-scaled), and sending updates at 25 Hz with a 55 ms glide
  time and 4 µs minimum step fixed both lag and jitter.
- **HiWonder's `1200` tilt floor only reaches roughly horizontal on our robot**
  (calibrated `servo1: 1535`), because `ColorTracking.py` is tuned for a ball
  on the floor. Stepping `servo1` down manually confirmed `800` tilts cleanly
  upward without hitting the mount or straining the cable.

## Where this came from

HiWonder's built-in demo at `/home/pi/TurboPi/Functions/ColorTracking.py`
(simplified from a multi-threaded PID + chassis tracker into a single-file
head-tracking script).
