#!/usr/bin/env python3
"""Render the app's own UI and simple code-drawn chat icon."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[1]
subprocess.run([sys.executable, str(root / 'src/chat.py'), '--screenshot', str(root / 'screenshots/chat.png')], check=True)
spec = importlib.util.spec_from_file_location('chat', root / 'src/chat.py')
chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chat)
app = chat.App(config=Path('/nonexistent/darksec-demo'))
app.name_draft, app.status = 'cardputer', 'DEMO'
app.render().save(root / 'screenshots/join.png')
icon = Image.new('RGB', (256, 256), '#080e0c')
d = ImageDraw.Draw(icon)
d.rounded_rectangle((24, 32, 232, 192), radius=28, fill='#12251c', outline='#70ffb0', width=8)
d.polygon([(62, 188), (62, 226), (108, 188)], fill='#70ffb0')
face = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf', 73)
d.text((58, 57), '>_', font=face, fill='#70ffb0')
icon.save(root / 'packaging/darksec-chat.png')
