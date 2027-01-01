# shellcheck shell=bash
# Shell helpers for connecting to the HiWonder TurboPi.
#
# Source this file from ~/.bash_profile (bash) or ~/.zshrc (zsh):
#   source /path/to/turbopi/robot-setup/connection-scripts/shell-helpers.sh
#
# Reads machine-specific values (PI_MAC, PI_IP_ETH, PI_IP_WIFI, PI_KEY) from
# local-config.sh at the repo root (gitignored; see local-config.example.sh).
#
# Commands provided:
#   turbopi-ethernet              -> interactive shell over USB ethernet
#   turbopi-ethernet 'df -h /'    -> run one command over USB ethernet
#   turbopi-scp [--wifi] <file> [dest] -> copy a file to the Pi (USB ethernet or --wifi)
#   turbopi-wifi                  -> interactive shell over the robot's hotspot
#   turbopi-wifi 'df -h /'        -> run one command over the robot's hotspot
#   turbopi-battery [--wifi]      -> check battery pack voltage and under-voltage flags

if [ -n "${BASH_SOURCE[0]:-}" ]; then
    _TURBOPI_HELPERS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
elif [ -n "${ZSH_VERSION:-}" ]; then
    # shellcheck disable=SC2296
    _TURBOPI_HELPERS_DIR="$(cd "$(dirname "${(%):-%x}")" && pwd)"
else
    _TURBOPI_HELPERS_DIR="$(pwd)"
fi
_TURBOPI_REPO_ROOT="$(cd "$_TURBOPI_HELPERS_DIR/../.." && pwd)"

_turbopi_load_config() {
    local conf="$_TURBOPI_REPO_ROOT/local-config.sh"
    if [ ! -f "$conf" ]; then
        echo "No local-config.sh found at $conf" >&2
        echo "Copy local-config.example.sh to local-config.sh and fill in your robot's values." >&2
        return 1
    fi
    # shellcheck disable=SC1090
    . "$conf"
}

# macOS Internet Sharing puts 192.168.2.1 on a bridge whose forwarding entry
# for the Pi goes stale after a minute or two idle, causing "No route to host".
# Flushing the ARP entry clears it so macOS re-resolves over the bridge.
# Never use `arp -s` here: without an explicit bridge scope it pins a static
# route on en0 (Wi-Fi) and breaks ethernet connectivity. Not needed on Linux.
_turbopi_flush_arp() {
    if [ "$(uname -s)" = "Darwin" ]; then
        sudo -p "[MAC password, for the ARP refresh - not the robot's] " \
            sh -c '
                for ip in "$@"; do
                    arp -d "$ip" >/dev/null 2>&1 || true
                    for iface in $(arp -an | awk -v ip="($ip)" '\''$2 == ip { for (i=1; i<=NF; i++) if ($i == "on") print $(i+1) }'\''); do
                        arp -d "$ip" ifscope "$iface" >/dev/null 2>&1 || true
                    done
                done
            ' _ "$@" || return 1
    fi
}

# Resolve which ethernet IP the Pi is currently answering on:
# normal DHCP ($PI_IP_ETH, 192.168.2.2) first, or the dhcpcd fallback profile
# ($PI_IP_RESCUE, default 192.168.2.50) if macOS DHCP was slow at boot.
_turbopi_resolve_eth_host() {
    local rescue="${PI_IP_RESCUE:-192.168.2.50}"
    if ping -c 1 -W 1000 "$PI_IP_ETH" >/dev/null 2>&1; then
        printf '%s\n' "$PI_IP_ETH"
        return 0
    fi
    if [ "$rescue" != "$PI_IP_ETH" ] && ping -c 1 -W 1000 "$rescue" >/dev/null 2>&1; then
        echo "[turbopi: using rescue IP $rescue]" >&2
        printf '%s\n' "$rescue"
        return 0
    fi
    _turbopi_flush_arp "$PI_IP_ETH" "$rescue" || return 1
    if ping -c 1 -W 1000 "$PI_IP_ETH" >/dev/null 2>&1; then
        printf '%s\n' "$PI_IP_ETH"
        return 0
    fi
    if [ "$rescue" != "$PI_IP_ETH" ] && ping -c 1 -W 1000 "$rescue" >/dev/null 2>&1; then
        echo "[turbopi: using rescue IP $rescue]" >&2
        printf '%s\n' "$rescue"
        return 0
    fi
    printf '%s\n' "$PI_IP_ETH"
}

# Wired route: USB ethernet + macOS Internet Sharing. Robot at $PI_IP_ETH
# (with automatic fallback to $PI_IP_RESCUE if dhcpcd fell back at boot).
# The robot HAS internet on this route (NAT through the Mac).
turbopi-ethernet() {
    local host
    _turbopi_load_config || return 1
    host="$(_turbopi_resolve_eth_host)" || return 1
    ssh -i "$PI_KEY" -o IdentitiesOnly=yes -o ConnectTimeout=5 "pi@$host" "$@"
}

# Copy a local file onto the robot over USB ethernet (default, with ARP refresh)
# or over the robot's Wi-Fi hotspot (--wifi, no ARP refresh).
# Destination defaults to the robot's home directory (~).
# Usage: turbopi-scp [--wifi] projects/follow-the-ball/follow.py [remote-name]
turbopi-scp() {
    local host
    local use_wifi=0
    if [ "${1:-}" = "--wifi" ]; then
        use_wifi=1
        shift
    fi
    if [ $# -lt 1 ]; then
        echo "Usage: turbopi-scp [--wifi] <local-file> [remote-path]" >&2
        return 1
    fi
    _turbopi_load_config || return 1
    if [ "$use_wifi" -eq 1 ]; then
        host="$PI_IP_WIFI"
    else
        host="$(_turbopi_resolve_eth_host)" || return 1
    fi
    scp -r -i "$PI_KEY" -o IdentitiesOnly=yes -o ConnectTimeout=5 "$1" "pi@$host:${2:-~}"
}

# Wireless route: join the robot's own hotspot ($AP_SSID, pw: hiwonder) first.
# No bridge, so no ARP refresh and no Mac password. No internet while joined.
turbopi-wifi() {
    _turbopi_load_config || return 1
    ssh -i "$PI_KEY" -o IdentitiesOnly=yes -o ConnectTimeout=5 "pi@$PI_IP_WIFI" "$@"
}

# Check battery pack voltage (Board.getBattery) and Pi under-voltage flags.
# Usage: turbopi-battery [--wifi]
turbopi-battery() {
    "$_TURBOPI_HELPERS_DIR/check-battery.sh" "$@"
}
