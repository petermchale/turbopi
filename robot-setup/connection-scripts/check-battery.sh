#!/bin/bash
# Check TurboPi battery pack voltage and Raspberry Pi under-voltage flags.
#
# Usage:
#   ./robot-setup/connection-scripts/check-battery.sh          # over USB ethernet (default)
#   ./robot-setup/connection-scripts/check-battery.sh --wifi   # over the robot's Wi-Fi hotspot
#
# Exit status:
#   0 = healthy (>= 7.3 V idle and no under-voltage flags)
#   1 = low battery or under-voltage detected
#   2 = usage, connection, or sensor read error

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=shell-helpers.sh
. "$SCRIPT_DIR/shell-helpers.sh"

ROUTE="ethernet"
case "${1:-}" in
    ""|--ethernet)
        ROUTE="ethernet"
        ;;
    --wifi)
        ROUTE="wifi"
        ;;
    -h|--help)
        sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
        exit 0
        ;;
    *)
        echo "Unknown option: $1 (use --ethernet or --wifi)" >&2
        exit 2
        ;;
esac

read -r -d '' REMOTE_CMD <<'EOF' || true
sudo python3 - <<'PY'
import ctypes
import os
import subprocess
import sys
import time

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

# Discard bogus I2C warm-up readings (e.g. ~65500 mV on the first read).
samples = []
for _ in range(6):
    mv = Board.getBattery()
    if mv is not None and 4000 <= mv <= 10000:
        samples.append(int(mv))
    time.sleep(0.15)

if not samples:
    print("ERROR: Could not get a valid battery reading from Board.getBattery().")
    sys.exit(2)

avg_mv = sum(samples) / len(samples)
min_mv = min(samples)
max_mv = max(samples)
cell_v = (avg_mv / 2.0) / 1000.0

throttled_raw = subprocess.check_output(["vcgencmd", "get_throttled"], text=True).strip()
flags = int(throttled_raw.split("=")[1], 16)
uv_now = bool(flags & 0x1)
uv_past = bool(flags & 0x10000)

if avg_mv >= 7800:
    status = "GOOD"
elif avg_mv >= 7300:
    status = "OK (charge soon)"
else:
    status = "LOW (charge before running motors)"

print(f"Pack voltage : {avg_mv / 1000:.2f} V  (avg {avg_mv:.0f} mV, range {min_mv}-{max_mv} mV, ~{cell_v:.2f} V/cell)")
print(f"Status       : {status}")
print(f"Pi throttled : {throttled_raw}", end="")
if flags == 0:
    print(" (clean)")
else:
    notes = []
    if uv_now:
        notes.append("UNDER-VOLTAGE NOW")
    if uv_past:
        notes.append("under-voltage occurred since boot")
    summary = ", ".join(notes) if notes else "throttling flags set"
    print(f" ({summary})")

if avg_mv < 7300 or uv_now or uv_past:
    sys.exit(1)
PY
EOF

if [ "$ROUTE" = "wifi" ]; then
    turbopi-wifi "$REMOTE_CMD"
else
    turbopi-ethernet "$REMOTE_CMD"
fi
