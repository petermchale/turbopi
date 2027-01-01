# Live video feed

## What does it do?

Streams live video from the robot's USB camera to any web browser on your Mac
(or phone/tablet on the robot's Wi-Fi hotspot), turning the robot into a
first-person-view (FPV) rover with:

- **FPV mecanum driving** — hold-to-drive buttons or `WASD` (forward, back,
  sideways glide), `Q` / `E` (spin in place), `Space` (stop), a **speed
  slider**, and an automatic **dead-man's stop** if you let go or lose Wi-Fi
- **Pan / tilt look-around controls** (click, press-and-hold, or use the
  keyboard arrow keys, plus `C` to re-center horizontally)
- **RGB LED colour buttons** and a **Horn / Beep** button (`B`)
- **Live battery voltage badge** in the header (green / amber / red)
- **Live clock/FPS overlay** and a **Save Snapshot** button to download a
  still photo

## How do you run it?

1. Put the robot on the **floor** before using the drive controls!
2. Copy the project folder onto the robot (run this on the Mac, from the repo
   root — re-source `shell-helpers.sh` once if you haven't yet so `turbopi-scp`
   supports folders):

   ```bash
   turbopi-scp projects/live-video-feed
   ```

3. Log in to the robot with `turbopi-ethernet`, then start the server:

   ```bash
   sudo python3 ~/live-video-feed/stream.py
   ```

4. Open the URL it prints in your browser — over USB ethernet that is:

   ```
   http://192.168.2.2:8000
   ```

   *(If the robot fell back to its rescue IP, use `http://192.168.2.50:8000`.)*
5. **Ctrl+C** stops all motors, turns off the buzzer and LEDs, re-centers the
   camera head, stops the server, and releases the camera cleanly.

### Over Wi-Fi, with no cable (best for driving around!)

1. Join the robot's Wi-Fi hotspot (`HW-` name in `local-config.sh`, password
   `hiwonder`).
2. Copy the folder if you changed it:

   ```bash
   turbopi-scp --wifi projects/live-video-feed
   ```

3. Log in with `turbopi-wifi`, run `sudo python3 ~/live-video-feed/stream.py`,
   and open `http://192.168.149.1:8000` in your browser.

## What does it need?

- Nothing extra: OpenCV (`cv2`), PyYAML, HiWonder's SDK, and Python's built-in
  `http.server` are all pre-installed on the robot.
- Uses `/home/pi/TurboPi/servo_config.yaml` for the calibrated pan center
  (`CENTER_TILT` defaults to `1200` so the camera starts level/horizontal
  instead of looking down at the floor).
- Must be run with **`sudo`** because `HiwonderSDK.Board` initializes the
  WS2811 RGB LEDs via `/dev/mem`.

## Files

- `stream.py` — top-level config (`PORT`, `DEFAULT_SPEED`, `CENTER_TILT`, etc.) and HTTP server
- `camera.py` — V4L2 camera capture loop, auto-reconnect, overlay, and JPEG frame buffer
- `robot.py` — thread-safe controller for mecanum wheels (with dead-man's watchdog), pan/tilt servos, RGB LEDs, buzzer, and battery
- `index.html` — the browser UI (video stream, drive pad, look-around D-pad, LED swatches, horn, snapshot)

## How it works

1. A background thread opens `/dev/video0` with `cv2.CAP_V4L2` and
   `CAP_PROP_BUFFERSIZE = 1` (so frames don't pile up in a laggy queue),
   optionally draws the timestamp and FPS overlay, and encodes each frame to
   JPEG **once** into a shared `FrameBuffer`.
2. A second background thread samples `Board.getBattery()` every 5 seconds
   (discarding bogus `~65500 mV` I²C warm-up glitches) so the page can show a
   live battery badge without blocking video frames.
3. A third background thread acts as a **dead-man's watchdog**: while you hold
   a drive button or key, the browser sends a heartbeat every 180 ms; if you
   release the key, switch windows, or lose Wi-Fi for more than `0.45` s, the
   Pi automatically calls `set_velocity(0, 0, 0)`.
4. Python's `ThreadingHTTPServer` serves the page, `/stream.mjpg`,
   `/snapshot.jpg`, and small JSON endpoints (`/api/status`, `/api/drive`,
   `/api/head`, `/api/led`, `/api/beep`) serialized through a single
   `threading.Lock` so concurrent requests never collide on the I²C bus.
5. If the USB camera briefly disconnects, the capture thread automatically
   closes and reopens `/dev/video0` until it comes back.

## Challenges, easiest first

1. Try changing `MIRROR = True`, `SHOW_OVERLAY = False`, or `DEFAULT_SPEED` at
   the top of `stream.py`.
2. Lower `JPEG_QUALITY` (e.g. `40`) or `WIDTH, HEIGHT` (`320, 240`) and see
   how much faster the stream feels over Wi-Fi while driving.
3. Add a **grayscale** or **edge-detection (`cv2.Canny`)** filter toggle to
   the web page so you can switch camera effects live from the browser.
4. Add an **ultrasonic distance readout** ("obstacle radar") to the header and
   auto-brake if you're about to drive into a wall.

## What did we learn?

- **Port `8080` is already taken on the Pi** by HiWonder's background
  `MjpgServer`, so we serve on port `8000` instead to avoid an "Address
  already in use" error.
- **Encoding JPEG once in a background thread** keeps CPU usage low even if
  you open the stream in multiple browser tabs at once.
- **The USB camera has a manual-focus lens** (no autofocus). If the feed
  looks blurry, gently twist the small black threaded ring around the front
  of the lens while watching the live stream until both foreground and
  background snap into focus — this improves `follow-the-ball` too.
- **Guard I²C calls with a lock** when mixing a multi-threaded HTTP server
  with background battery polling and motor commands so they don't step on
  each other.
- **Always use a dead-man's timeout for remote driving:** the HiWonder
  expansion board latches the last motor velocity in hardware, so without a
  watchdog timer, losing Wi-Fi mid-drive would keep the robot rolling.
- **Pan-servo vibration at center is usually mechanical resonance:** the tilt
  bracket + camera add rotational inertia on top of the pan servo, so any play
  in the pan horn/bracket screws can cause self-sustaining oscillation (you can
  test by gently "plucking" the tilt bracket). Tightening the pan mount screws
  and giving the USB cable a relaxed loop quiets it down.
