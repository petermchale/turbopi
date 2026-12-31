# Follow the ball

## What does it do?

The robot watches through its camera for a brightly coloured object (red by
default). When it spots one, it lights up its RGB LEDs in that colour,
optionally beeps (`BEEP_ON_SPOT`, off by default), and turns its camera head
(pan and tilt servos) to follow the object as you move it around. When the
head pans far left or right, the mecanum wheels glide the chassis sideways
(without turning) to line up with the object, and with `CHASE_BALL = True`
the robot also drives forward when the object is far away and backs up when
it gets too close (`FOLLOW_WITH_WHEELS = False` disables all wheel motion for
tabletop mode). As soon as it loses sight of the object, the head scans left
and right quickly while the robot spins in place to find it again.

## How do you run it?

1. Put the robot on the **floor** where the camera has a clear view (or set
   `FOLLOW_WITH_WHEELS = False` in `follow.py` to run on a table), and grab
   something brightly **red** (a ball, a Lego brick, a red cup).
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
5. **Ctrl+C** stops the motors, turns off the buzzer and LEDs, re-centers the
   camera head, and exits.

### Over Wi-Fi, with no cable

1. Join the robot's Wi-Fi hotspot (`HW-` name in `local-config.sh`, password
   `hiwonder`).
2. Copy the file if you changed it:

   ```bash
   turbopi-scp --wifi projects/follow-the-ball/follow.py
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
   and smoothly steers the two head servos toward it:
   - **Servo 2** pans left and right (clamped to `800–2200` µs).
   - **Servo 1** tilts up and down (clamped to `800–1900` µs).
   - *(Why µs for angles? Hobby PWM servos encode angle as electrical pulse
     duration: `500` µs ≈ 0°, `1500` µs ≈ 90° center, `2500` µs ≈ 180°, so
     roughly `11` µs ≈ 1°.)*
4. If `FOLLOW_WITH_WHEELS` is `True` and the head pans more than
   `WHEEL_DEAD_ZONE` µs off-center, `mecanum.MecanumChassis().set_velocity(...)`
   glides the chassis sideways (`0°` right / `180°` left) without rotating to
   line the body up with the object. When `CHASE_BALL` is also `True`, it
   combines that sideways glide with forward (`90°`) or backward (`270°`)
   motion based on the blob's smoothed `radius` (`CHASE_FORWARD_RADIUS` /
   `CHASE_BACKWARD_RADIUS`), gliding smoothly in any direction. If
   `BEEP_ON_SPOT` is `True`, a short non-blocking beep sounds the first time
   the object is spotted (with a cooldown so brief flickers don't spam-beep).
5. As soon as no matching blob is seen for `SEARCH_DELAY` seconds (`0.15` s) and
   `SEARCH_ON_LOST` is `True`, the head levels its tilt and scans quickly left
   and right between `SEARCH_PAN_MIN` and `SEARCH_PAN_MAX` (`SEARCH_SPEED = 900`
   µs/s) while the chassis rotates in place (`SEARCH_SPIN_SPEED = 0.22`, when
   `FOLLOW_WITH_WHEELS` is `True`) toward the side where the object was last
   seen until it spots it again.

## Challenges, easiest first

1. Change `TARGET_COLOR` to `'green'` or `'blue'` and test with a matching toy.
2. Experiment with `TRACK_SPEED`. What happens if you make it too big (like
   `6.0`)? What happens if you make it very small (like `0.8`)?
3. ~~Make the robot **beep once** the first moment it spots the ball.~~
   *(Implemented — set `BEEP_ON_SPOT = True` in `follow.py` to enable.)*
4. ~~Make the head **search** by slowly sweeping left and right when it hasn't
   seen the ball for 3 seconds.~~
   *(Implemented — controlled by `SEARCH_ON_LOST`, `SEARCH_DELAY`,
   `SEARCH_SPEED`, `SEARCH_PAN_MIN`, and `SEARCH_PAN_MAX`.)*
5. ~~**Follow with the wheels too:** move the robot's chassis to follow the ball.~~
   *(Implemented — glides sideways on the mecanum wheels without rotating,
   controlled by `FOLLOW_WITH_WHEELS`, `WHEEL_DEAD_ZONE`, `STRAFE_GAIN`,
   `MAX_STRAFE_SPEED`, and `STRAFE_SIGN`.)*
6. ~~**Chase the ball:** use the blob's `radius` to drive forward when the ball
   is far away (small radius) and back up when it gets too close (large radius).~~
   *(Implemented — controlled by `CHASE_BALL`, `CHASE_FORWARD_RADIUS`,
   `CHASE_BACKWARD_RADIUS`, `CHASE_GAIN`, and `MAX_CHASE_SPEED`.)*

## What did we learn?

- **HiWonder's background `TurboPi.py` service does not lock `/dev/video0`
  while idle**, so you can open the camera directly without stopping it (as
  long as the WonderPi phone app isn't actively streaming).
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
- **A persistent beep that keeps going after killing the script is the
  low-battery alarm**, not stuck Python code: at `7099 mV` idle (`Board.getBattery()`),
  spinning the wheel motors dips the 18650 cells under ~7.0 V, triggering the
  HiWonder board's low-voltage warning and making the motors weak/uneven.

## Where this came from

HiWonder's built-in demo at `/home/pi/TurboPi/Functions/ColorTracking.py`
(simplified from a multi-threaded PID + chassis tracker into a single-file
head-tracking script).
