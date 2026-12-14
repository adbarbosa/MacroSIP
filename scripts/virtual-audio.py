#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Run a Linux lab command on its own synthetic PipeWire graph."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

PW_CONFIG = """
context.spa-libs = { audiotestsrc = audiotestsrc/libspa-audiotestsrc }
context.objects = [
 { factory = adapter args = {
    factory.name = audiotestsrc node.name = macrosip-tone media.class = Audio/Source
    audio.position = [ MONO ] node.param.Props = { live = true frequency = 440.0 volume = 0.5 }
 } }
 { factory = adapter args = {
    factory.name = support.null-audio-sink node.name = macrosip-output
    media.class = Audio/Sink audio.position = [ MONO ]
 } }
]
"""
WP_CONFIG = """
wireplumber.profiles = {
 macrosip = { inherits = [ policy, mixin.systemwide-session, mixin.stateless ] }
}
"""
ALSA_CONFIG = """
defaults.namehint.showall on
ctl.hw {
 @args [ CARD ]
 @args.CARD { type string }
 type hw
 card $CARD
}
ctl.default { type pipewire server "pipewire-0" }
pcm.default {
 type pipewire
 server "pipewire-0"
 playback_node "macrosip-output"
 capture_node "macrosip-tone"
 hint { show on description "MacroSIP synthetic test" }
}
"""

@contextlib.contextmanager
def process(args, env, log):
    with open(log, 'w+b') as out:
        p = subprocess.Popen(args, env=env, stdout=out, stderr=out)
        try:
            yield p
        finally:
            p.terminate()
            try:
                p.wait(4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')

def wireplumber_args(conf):
    version = subprocess.check_output(['wireplumber', '--version'], text=True)
    if re.search(r'\b0\.4\.', version):
        # Noble's Lua configuration loads these fragments before 90-enable-all.
        write(conf / 'wireplumber/main.lua.d/89-macrosip.lua',
              'alsa_monitor.enabled = false\nv4l2_monitor.enabled = false\n'
              'libcamera_monitor.enabled = false\n')
        write(conf / 'wireplumber/bluetooth.lua.d/89-macrosip.lua',
              'bluez_monitor.enabled = false\nbluez_midi_monitor.enabled = false\n')
        return []
    write(conf / 'wireplumber/wireplumber.conf.d/90-macrosip.conf', WP_CONFIG)
    return ['-p', 'macrosip']

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--playback-only', action='store_true',
                        help='Expose an ALSA PCM with no capture direction.')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('specify -- COMMAND [ARG...]')
    with tempfile.TemporaryDirectory(prefix='macrosip-audio-') as name, contextlib.ExitStack() as stack:
        root = Path(name)
        conf = root / 'config'
        write(conf / 'pipewire/pipewire.conf.d/90-macrosip.conf', PW_CONFIG)
        policy_args = wireplumber_args(conf)
        alsa = ALSA_CONFIG
        if args.playback_only:
            alsa = alsa.replace('pcm.default', 'pcm.pwout').replace('hint { show on', 'hint { show off')
            alsa += '\npcm.default { type asym playback.pcm "pwout" hint { show on description "MacroSIP playback only" } }\n'
        write(root / 'alsa.conf', alsa)
        env = dict(os.environ, XDG_RUNTIME_DIR=name, PIPEWIRE_RUNTIME_DIR=name, PIPEWIRE_REMOTE='pipewire-0',
                   GIO_USE_VFS='local',
                   XDG_CONFIG_HOME=str(conf), XDG_STATE_HOME=str(root / 'state'),
                   ALSA_CONFIG_PATH=str(root / 'alsa.conf'), MACROSIP_SYNTHETIC_AUDIO='1')
        # Both servers use only this temporary directory. The policy-only profile has no hardware monitors.
        servers = []
        for program, argv in [('pipewire', []), ('wireplumber', policy_args)]:
            p = stack.enter_context(process([program, *argv], env, root / (program + '.log')))
            servers.append((program, p))
            if program == 'pipewire':
                for _ in range(60):
                    if (root / 'pipewire-0').exists() or p.poll() is not None:
                        break
                    time.sleep(.05)
        for _ in range(80):
            for program, p in servers:
                if p.poll() is not None:
                    raise SystemExit((root / (program + '.log')).read_text()[-2000:] or f'{program} exited')
            snapshot = subprocess.run(['pw-dump'], env=env, capture_output=True, timeout=4)
            if snapshot.returncode == 0:
                objects = json.loads(snapshot.stdout)
                props = [o.get('info', {}).get('props', o.get('props', {})) for o in objects]
                if (any(p.get('metadata.name') == 'default' for p in props)
                    and any(p.get('node.name') == 'macrosip-tone' for p in props)):
                    break
            time.sleep(.05)
        else:
            raise SystemExit('Private PipeWire policy or tone source did not start. ' + (root / 'wireplumber.log').read_text()[-1600:])
        return subprocess.run(command, env=env).returncode

if __name__ == '__main__':
    raise SystemExit(main())
