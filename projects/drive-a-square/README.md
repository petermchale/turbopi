# Drive a square

## What does it do?

The robot drives around a square and ends up back where it started, **without
ever turning around**. Its mecanum wheels let it slide sideways like a crab, so
it goes forward, slides right, backs up, then slides left.

## How do you run it?

1. Put the robot on the floor with about a metre of clear space on every side.
   Keep it away from table edges.
2. Copy the program onto the robot (run this on the Mac, from the repo root):

   ```bash
   scp projects/drive-a-square/square.py turbopi:~/square.py
   ```

   If that can't connect, run `turbopi-ethernet` once first to clear the
   Mac's connection glitch, then try again.
3. Log in to the robot with `turbopi-ethernet`, then:

   ```bash
   sudo python3 square.py
   ```

4. **Ctrl+C** stops the motors at any time.

### Over Wi-Fi, with no cable (the easiest way)

The robot runs its own Wi-Fi hotspot, so it can drive freely while you stay
logged in, and Ctrl+C still works.

1. Unplug the ethernet cable.
2. On the Mac, join the robot's Wi-Fi network (the `HW-` name in
   `local-config.sh`; the password is `hiwonder`).
3. If you changed `square.py`, copy it across (from the repo root):

   ```bash
   scp -i ~/.ssh/turbopi_ed25519 projects/drive-a-square/square.py pi@192.168.149.1:~/square.py
   ```

4. Log in with `turbopi-wifi` (no password needed), then:

   ```bash
   sudo python3 square.py
   ```

   The program waits 5 seconds (`START_DELAY`) before moving, which is time
   to put the robot down.
5. When you're done, switch the Mac back to your home Wi-Fi.

**While the Mac is on the robot's hotspot it has no internet**, and the robot
has none either. That's fine for running programs; switch back to home Wi-Fi to
look things up or install anything.

### Unplugging the cable after starting

If you'd rather stay on the ethernet route, the 5-second delay also gives you
time to unplug the cable once the program has started. Unplugging ends your
login, which would normally stop the program too, so start it with `nohup` to
keep it running:

```bash
sudo nohup python3 square.py &
```

There's no Ctrl+C in this mode: to stop it early, pick the robot up, or
switch off the power on the board.

## What does it need?

Nothing extra: the robot's own HiWonder code (`/home/pi/TurboPi/HiwonderSDK`)
and charged batteries. Low batteries make the motors weak and the square
lopsided.

## The one command that matters

```python
chassis.set_velocity(speed, direction, spin)
```

| Part | Range | Meaning |
|---|---|---|
| `speed` | -100 to 100 | How fast. Negative goes the opposite way. |
| `direction` | 0 to 360 | Which way to go: 90 forward, 0 right, 270 back, 180 left |
| `spin` | -2.0 to 2.0 | Turning on the spot. Positive is clockwise. 0 means no turning. |

`chassis.set_velocity(0, 0, 0)` stops everything.

## Challenges, easiest first

1. Change `SPEED` and `SIDE_TIME`. Can you make a bigger square? A faster one?
2. Make a **rectangle**: long sides forward and backward, short sides sideways.
3. Use a `for` loop to drive the square **three times**.
4. Drive **diagonally** using `direction = 45`. Can you make a diamond?
5. Make the robot **spin** on the spot with `set_velocity(0, 90, 0.5)`.
6. Make a **triangle**. Which three directions do you need?

## What did we learn?

- **It must be run with `sudo`.** Plain `python3 square.py` crashes before
  the robot moves, with `Can't open /dev/mem: Permission denied` and
  `ws2811_init failed`. HiWonder's code also sets up the coloured LEDs when it
  loads, and that needs administrator rights, even though this program never
  uses the lights.
- `64, rev:0xC03140` is printed on every run. It is HiWonder's code reporting
  the Pi's board revision, not an error.

- **First run (2026-11-29): it moved, but no clear square.** With 1-second
  sides each side was only a few centimetres, too short to see. The robot also
  *turned* about 25–30° even though spin was 0. Suspects: the ethernet cable
  dragging on one corner, and the wheels' rollers slipping unevenly on smooth
  tile (sideways moves suffer most). Real robots don't do exactly what the
  code says. Changes for run 2: sides lengthened to 2 seconds, and a 5-second
  `START_DELAY` so the cable can be unplugged before it moves.
- **The real cause of the turning: the rear-left motor's plug was loose**, so
  that wheel never turned and the other three twisted the robot round. Pushing
  the plug back in fixed it. If the robot drives crooked, check that all four
  wheels turn (`robot-setup/motor-test.py`) before blaming the floor.
- **Then it only drove two sides: motors 2 and 4 were plugged into each
  other's sockets.** The program ran all four moves (`nohup.out` ended in
  `Stopped`), but the sideways ones did nothing. Mecanum wheels slide sideways
  by turning *diagonal* pairs together (front-left with back-right), and with
  2 and 4 swapped the wrong wheels were paired. Forward and backward still
  worked, because all four wheels turn the same way for those. The correct
  wiring is 1 front-left, 2 front-right, 3 back-left, 4 back-right, as the
  diagram in `~/TurboPi/HiwonderSDK/mecanum.py` shows.
- **After swapping plugs 2 and 4 back, it drove a full square** (2026-11-29).
  Three runs, three different lessons: the code was right from the start,
  and both faults were in the wiring.

_Add more here after trying it — especially what didn't work._

## Where this came from

HiWonder's tutorial: *TurboPi RPi 4B Version → 5. Mecanum Wheel Car Basic
Lesson*, lessons 3–6 (Going Forward, Turn, Move in four directions, Oblique
Movement). Their own demo is on the robot at
`~/TurboPi/MecanumControl/Car_Forward_Demo.py`.
