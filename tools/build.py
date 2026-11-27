#!/usr/bin/env python3
"""Build a pure Python arm64 APPLaunch .deb without root or cross-compilation."""
import json
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
meta = json.loads((root / 'app-builder.json').read_text())
build = root / 'build'
stage = build / 'stage'
if stage.exists():
    shutil.rmtree(stage)


def copy(source, destination, executable=False):
    target = stage / destination
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / source, target)
    target.chmod(0o755 if executable else 0o644)


copy('src/chat.py', 'usr/share/APPLaunch/apps/darksec-chat/chat.py')
copy('packaging/darksec-chat', 'usr/share/APPLaunch/bin/darksec-chat', True)
copy('packaging/darksec-chat.desktop', 'usr/share/APPLaunch/applications/darksec-chat.desktop')
copy('packaging/darksec-chat.png', 'usr/share/APPLaunch/share/images/darksec-chat.png')
copy('LICENSE', 'usr/share/doc/darksec-chat/copyright')
copy('README.md', 'usr/share/doc/darksec-chat/README.md')
(stage / 'DEBIAN').mkdir()
(stage / 'DEBIAN/control').write_text(f'''Package: darksec-chat
Version: {meta['version']}
Architecture: arm64
Maintainer: DarkSec <darkLabz001@users.noreply.github.com>
Section: net
Priority: optional
Depends: python3 (>= 3.9), python3-pil, python3-evdev, fonts-dejavu-core, ca-certificates
Homepage: https://darksec.uk/chat
Description: Public DarkSec chat for M5Stack Cardputer Zero
 Native 320x170 framebuffer client with keyboard input, live message history,
 public handles and HTTPS. Runs as the launcher user, with no root service.
''')
output = build / f"darksec-chat_{meta['version']}_arm64.deb"
subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(stage), str(output)], check=True)
print(output)
