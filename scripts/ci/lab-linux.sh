#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Exercise the exact packaged CLI with a loopback PBX and private virtual audio.
set -euo pipefail
cd "$(dirname "$0")/../.."
cli="${1:-target/release/macrosip-cli}"
pipewire --version
wireplumber --version
python3 lab/test_calls.py --cli "$cli"

audio=(dbus-run-session -- python3 scripts/virtual-audio.py)
"${audio[@]}" -- python3 scripts/test-early-media.py --cli "$cli"
"${audio[@]}" --playback-only -- python3 scripts/test-early-media.py --no-capture --cli "$cli"
"${audio[@]}" -- python3 scripts/test-terminal.py --cli "$cli"
"${audio[@]}" -- python3 lab/test_calls.py --cli "$cli" --phase cycles --virtual-audio
