#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
device="${1:-sin@192.168.1.244}"
package=build/darksec-chat_1.0.0_arm64.deb
test -f "$package" || python3 tools/build.py
scp -F /dev/null "$package" "$device:/tmp/darksec-chat_1.0.0_arm64.deb"
ssh -F /dev/null -t "$device" 'set -e; test "$(uname -m)" = aarch64; sudo apt install -y /tmp/darksec-chat_1.0.0_arm64.deb; if ! test -w /dev/fb0 || ! id -nG | tr " " "\n" | grep -qx input; then sudo usermod -aG video,input "$(id -un)"; echo "Group access updated. Reboot the Zero before opening the app."; fi; echo "Installed. Open DarkSec Chat in the launcher."'
