#!/usr/bin/env python3
"""DarkSec Chat: small-screen native client. No web engine or elevated service."""
import argparse
import ctypes
import fcntl
import json
import mmap
import os
from pathlib import Path
import queue
import select
import signal
import struct
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw, ImageFont

API = 'https://darksec.uk/api/chat'
ROOT = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'darksec-chat'
GREEN, WHITE, MUTED, BG = '#70ffb0', '#e2eee8', '#7b9b8b', '#080e0c'


def clean(text):
    return ''.join(c for c in str(text) if not unicodedata.category(c).startswith('C') or c == '\n')


def handle(text):
    return clean(text).replace('<', '').replace('>', '').replace('\n', '').strip()[:30]


class APIClient:
    def __init__(self, endpoint=API):
        self.endpoint = endpoint

    def request(self, username, after=0, message=None):
        data = None
        url = self.endpoint
        if message is None:
            url += '?' + urllib.parse.urlencode({'after': after, 'username': username})
        else:
            data = json.dumps({'username': username, 'message': message, 'as_admin': False}).encode()
        req = urllib.request.Request(url, data=data, headers={
            'User-Agent': 'DarkSecChat-CardputerZero/1.0.0',
            'Accept': 'application/json', 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=15) as response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError('Response too large')
            result = json.loads(raw) if raw else None
            if message is None and not isinstance(result, list):
                raise ValueError('Unexpected chat response')
            return result, response.headers.get('X-Chat-Visibility')


class Network(threading.Thread):
    def __init__(self, api=None):
        super().__init__(daemon=True)
        self.api = api or APIClient()
        self.commands, self.events = queue.Queue(), queue.Queue()
        self.stop = threading.Event()

    def run(self):
        username, after, visibility = '', 0, None
        next_poll = 0
        while not self.stop.is_set():
            try:
                command, value = self.commands.get(timeout=0.1)
            except queue.Empty:
                command, value = None, None
            if command == 'identity':
                username, after, next_poll = value, 0, 0
            elif command == 'refresh':
                after, next_poll = 0, 0
            elif command == 'send':
                try:
                    self.api.request(username, message=value)
                    self.events.put(('sent', value))
                except Exception as exc:
                    # Never auto-retry a POST: a lost response can still mean delivery.
                    self.events.put(('send_failed', (value, error_text(exc))))
                next_poll = 0
            if not username or time.monotonic() < next_poll:
                continue
            reset = after == 0
            try:
                rows, current = self.api.request(username, after=after)
                if visibility is not None and current is not None and current != visibility:
                    after, visibility = 0, current
                    self.events.put(('reset', None))
                    continue
                visibility = current
                valid = [r for r in rows if isinstance(r, dict) and
                         isinstance(r.get('id'), int) and isinstance(r.get('message'), str)]
                valid.sort(key=lambda r: r['id'])
                self.events.put(('messages', (reset, valid)))
                after = max([after] + [r['id'] for r in valid])
                self.events.put(('status', 'ONLINE'))
                next_poll = time.monotonic() + (0.2 if len(rows) >= 100 and not reset else 3)
            except Exception as exc:
                self.events.put(('status', error_text(exc)))
                next_poll = time.monotonic() + 8


def error_text(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return {403: 'ACCESS DENIED', 429: 'RATE LIMITED', 401: 'SIGN-IN REQUIRED'}.get(exc.code, f'HTTP {exc.code}')
    return 'OFFLINE / RETRYING'


def font(size, bold=False):
    name = 'DejaVuSansMono' + ('-Bold' if bold else '') + '.ttf'
    return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/' + name, size)


def wrap(text, width=49):
    lines = []
    for paragraph in clean(text).split('\n'):
        while len(paragraph) > width:
            cut = paragraph.rfind(' ', 0, width + 1)
            if cut < width // 2:
                cut = width
            lines.append(paragraph[:cut])
            paragraph = paragraph[cut:].lstrip()
        lines.append(paragraph)
    return lines


class App:
    def __init__(self, network=None, config=ROOT):
        self.network = network
        self.config = Path(config)
        try:
            self.username = handle(json.loads((self.config / 'settings.json').read_text())['username'])
        except (OSError, ValueError, KeyError, TypeError):
            self.username = ''
        self.editing = not bool(self.username)
        self.draft, self.name_draft = '', self.username
        self.rows, self.scroll = [], 0
        self.status, self.notice = 'CONNECTING', ''
        self.pending, self.last_send, self.running = False, -10, True
        self.small, self.bold = font(10), font(11, True)
        if network and self.username:
            network.commands.put(('identity', self.username))

    def events(self):
        if not self.network:
            return
        while True:
            try:
                kind, value = self.network.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'messages':
                reset, rows = value
                old_lines = len(self.history())
                combined = {} if reset else {r['id']: r for r in self.rows}
                combined.update({r['id']: r for r in rows})
                self.rows = sorted(combined.values(), key=lambda r: r['id'])[-200:]
                if reset:
                    self.scroll = 0
                elif self.scroll:
                    self.scroll = max(0, self.scroll + len(self.history()) - old_lines)
            elif kind == 'reset':
                self.rows, self.scroll = [], 0
            elif kind == 'status':
                self.status = value
            elif kind == 'sent':
                self.pending, self.notice = False, 'SENT'
            elif kind == 'send_failed':
                self.pending = False
                self.draft, reason = value
                self.notice = 'CHECK HISTORY BEFORE RESENDING'
                self.status = reason

    def key(self, key, text=''):
        if key == 'escape':
            if self.editing and self.username:
                self.editing = False
            else:
                self.running = False
        elif key == 'tab' and not self.pending:
            self.editing = not self.editing if self.username else True
            self.name_draft = self.username
        elif key in ('up', 'pageup'):
            self.scroll = min(max(0, len(self.history()) - 7), self.scroll + (6 if key == 'pageup' else 1))
        elif key in ('down', 'pagedown'):
            self.scroll = max(0, self.scroll - (6 if key == 'pagedown' else 1))
        elif key == 'refresh' and self.network:
            self.network.commands.put(('refresh', None))
        elif key == 'enter':
            if self.editing:
                name = handle(self.name_draft)
                if not name:
                    return
                try:
                    self.config.mkdir(parents=True, exist_ok=True, mode=0o700)
                    tmp = self.config / 'settings.tmp'
                    tmp.write_text(json.dumps({'username': name}))
                    tmp.chmod(0o600)
                    tmp.replace(self.config / 'settings.json')
                except OSError:
                    self.notice = 'HANDLE NOT SAVED'
                self.username, self.editing = name, False
                self.rows, self.scroll = [], 0
                if self.network:
                    self.network.commands.put(('identity', name))
            elif not self.pending and self.draft.strip() and self.network:
                if time.monotonic() - self.last_send < 2:
                    self.notice = 'WAIT TWO SECONDS'
                    return
                self.last_send = time.monotonic()
                self.network.commands.put(('send', self.draft.strip()))
                self.draft, self.pending, self.notice = '', True, 'SENDING...'
        elif not self.pending:
            attr = 'name_draft' if self.editing else 'draft'
            value = getattr(self, attr)
            if key == 'backspace':
                value = value[:-1]
            elif text:
                value += clean(text).replace('\n', '')
            setattr(self, attr, value[:30 if self.editing else 2000])

    def history(self):
        lines = []
        for row in self.rows:
            own = row.get('username') == self.username
            title = clean(row.get('username', 'anon')).replace('\n', ' ')[:30]
            if row.get('is_admin'):
                title += ' *'
            stamp = str(row.get('created_at', ''))[11:16]
            lines.append((f'{stamp}  {title}', GREEN if own else '#69c6ff'))
            lines.extend((line, WHITE) for line in wrap(row['message']))
        return lines

    def render(self):
        image = Image.new('RGB', (320, 170), BG)
        d = ImageDraw.Draw(image)
        d.rectangle((0, 0, 319, 19), fill='#12251c')
        d.text((7, 2), 'DARKSEC / CHAT', font=self.bold, fill=GREEN)
        status = self.status if self.status == 'ONLINE' else 'OFFLINE' if 'OFFLINE' in self.status else self.status
        d.text((313 - d.textlength(status, font=self.small), 3), status, font=self.small, fill=MUTED)
        if self.editing:
            d.text((10, 33), 'JOIN DARKSEC.UK/CHAT', font=self.bold, fill=WHITE)
            d.text((10, 56), 'Choose your public handle:', font=self.small, fill=MUTED)
            d.rectangle((8, 77, 311, 98), outline=GREEN)
            d.text((14, 81), self.name_draft + '_', font=self.small, fill=WHITE)
            d.text((10, 108), 'Messages are public. No account needed.', font=self.small, fill=MUTED)
            d.text((10, 123), 'Enter join   Esc back / exit', font=self.small, fill=GREEN)
        else:
            lines = self.history()
            self.scroll = min(self.scroll, max(0, len(lines) - 7))
            end = len(lines) - self.scroll
            for i, (line, color) in enumerate(lines[max(0, end - 7):end]):
                d.text((7, 23 + i * 13), line[:50], font=self.small, fill=color)
            if not lines:
                d.text((7, 45), 'Waiting for the room...' if self.status != 'ONLINE' else 'Room is quiet. Say hello.', font=self.small, fill=MUTED)
            label = f'@{self.username}'
            if self.scroll:
                label += ' / SCROLLED'
            elif self.notice:
                label += ' / ' + self.notice
            d.text((7, 116), label[:50], font=self.small, fill=MUTED)
            d.rectangle((5, 133, 314, 151), outline='#335b46')
            d.text((10, 135), '> ' + (self.draft[-46:] if not self.pending else 'sending...') + '_', font=self.small, fill=GREEN)
            d.text((7, 155), 'ENTER send  TAB handle  UP/DN scroll  ESC exit', font=self.small, fill=MUTED)
        return image


class FixedInfo(ctypes.Structure):
    _fields_ = [('id', ctypes.c_char * 16), ('smem_start', ctypes.c_ulong),
                ('smem_len', ctypes.c_uint32), ('type', ctypes.c_uint32),
                ('type_aux', ctypes.c_uint32), ('visual', ctypes.c_uint32),
                ('xpanstep', ctypes.c_uint16), ('ypanstep', ctypes.c_uint16),
                ('ywrapstep', ctypes.c_uint16), ('line_length', ctypes.c_uint32),
                ('mmio_start', ctypes.c_ulong), ('mmio_len', ctypes.c_uint32),
                ('accel', ctypes.c_uint32), ('capabilities', ctypes.c_uint16),
                ('reserved', ctypes.c_uint16 * 2)]


def pack_pixels(image, bpp, channels):
    """Pack Linux fb bitfields; supports RGB/BGR 565 and 24/32-bit displays."""
    if bpp not in (16, 24, 32):
        raise ValueError(f'Unsupported framebuffer depth: {bpp}')
    out = bytearray()
    for pixel in image.convert('RGB').getdata():
        value = 0
        for component, (offset, length, msb) in zip((*pixel, 255), channels):
            if msb:
                raise ValueError('Reversed framebuffer bitfields are unsupported')
            if length:
                value |= (component * ((1 << length) - 1) // 255) << offset
        out.extend(value.to_bytes(bpp // 8, 'little'))
    return out


class Framebuffer:
    def __init__(self):
        self.fd = os.open(os.environ.get('APPLAUNCH_LINUX_FBDEV_DEVICE', '/dev/fb0'), os.O_RDWR)
        try:
            var = bytearray(160)
            fcntl.ioctl(self.fd, 0x4600, var)
            self.width, self.height, _, _, self.xoff, self.yoff, self.bpp = struct.unpack_from('7I', var)
            self.channels = [struct.unpack_from('3I', var, 32 + i * 12) for i in range(4)]
            fix = bytearray(ctypes.sizeof(FixedInfo))
            fcntl.ioctl(self.fd, 0x4602, fix)
            info = FixedInfo.from_buffer_copy(fix)
            self.stride = info.line_length
            self.mm = mmap.mmap(self.fd, info.smem_len, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        except Exception:
            os.close(self.fd)
            raise

    def show(self, image):
        raw = pack_pixels(image.resize((self.width, self.height)), self.bpp, self.channels)
        row_size = self.width * self.bpp // 8
        for y in range(self.height):
            offset = (y + self.yoff) * self.stride + self.xoff * self.bpp // 8
            self.mm[offset:offset + row_size] = raw[y * row_size:(y + 1) * row_size]

    def close(self):
        self.mm.close()
        os.close(self.fd)


class Keyboard:
    def __init__(self):
        import evdev
        self.evdev, self.devices, self.shift, self.ctrl, self.caps = evdev, [], set(), set(), False
        for path in evdev.list_devices():
            dev = evdev.InputDevice(path)
            if evdev.ecodes.KEY_A in dev.capabilities().get(evdev.ecodes.EV_KEY, []):
                self.devices.append(dev)
            else:
                dev.close()
        if not self.devices:
            raise RuntimeError('No accessible keyboard. The launcher user needs input-group access.')
        for dev in self.devices:
            dev.grab()

    def poll(self):
        e = self.evdev.ecodes
        ready, _, _ = select.select(self.devices, [], [], 0)
        result = []
        specials = {'ESC': 'escape', 'ENTER': 'enter', 'BACKSPACE': 'backspace', 'TAB': 'tab',
                    'UP': 'up', 'DOWN': 'down', 'PAGEUP': 'pageup', 'PAGEDOWN': 'pagedown'}
        plain = "1234567890-=[];'`,./\\"
        shifted = '!@#$%^&*()_+{}:"~<>?|'
        symbols = dict(zip(['1','2','3','4','5','6','7','8','9','0','MINUS','EQUAL','LEFTBRACE',
                            'RIGHTBRACE','SEMICOLON','APOSTROPHE','GRAVE','COMMA','DOT','SLASH','BACKSLASH'], zip(plain, shifted)))
        for dev in ready:
            for event in dev.read():
                if event.type != e.EV_KEY:
                    continue
                code = e.KEY.get(event.code, '')
                if isinstance(code, list):
                    code = code[0]
                code = code.removeprefix('KEY_')
                if code in ('LEFTSHIFT', 'RIGHTSHIFT', 'LEFTCTRL', 'RIGHTCTRL'):
                    group = self.shift if 'SHIFT' in code else self.ctrl
                    group.add(event.code) if event.value else group.discard(event.code)
                    continue
                if not event.value:
                    continue
                if code == 'CAPSLOCK' and event.value == 1:
                    self.caps = not self.caps
                elif self.ctrl and code in ('C', 'Q'):
                    result.append(('escape', ''))
                elif self.ctrl and code == 'R':
                    result.append(('refresh', ''))
                elif code in specials:
                    result.append((specials[code], ''))
                elif not self.ctrl:
                    text = ''
                    if len(code) == 1 and code.isalpha():
                        text = code if bool(self.shift) != self.caps else code.lower()
                    elif code in symbols:
                        text = symbols[code][bool(self.shift)]
                    elif code == 'SPACE':
                        text = ' '
                    if text:
                        result.append(('', text))
        return result

    def close(self):
        for dev in self.devices:
            dev.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--preview', action='store_true', help='Desktop window; uses the live room')
    parser.add_argument('--screenshot', type=Path, help='Render demo data without network access')
    args = parser.parse_args()
    if args.screenshot:
        app = App(config=Path('/nonexistent/darksec-demo'))
        app.username, app.editing, app.status = 'cardputer', False, 'DEMO'
        app.rows = [dict(id=1, username='darksec', message='Welcome to DarkSec. Same room, pocket screen.', created_at='2026-11-27 14:02:00'),
                    dict(id=2, username='cardputer', message='Connected from Cardputer Zero.', created_at='2026-11-27 14:03:00')]
        app.draft = 'Hello from the Zero'
        app.render().save(args.screenshot)
        return
    network = Network()
    app = App(network)
    signal.signal(signal.SIGTERM, lambda *_: setattr(app, 'running', False))
    signal.signal(signal.SIGINT, lambda *_: setattr(app, 'running', False))
    display = keyboard = None
    try:
        if args.preview:
            import pygame
            pygame.init()
            screen = pygame.display.set_mode((960, 510))
            pygame.display.set_caption('DarkSec Chat — Cardputer Zero')
            pygame.key.start_text_input()
        else:
            display, keyboard = Framebuffer(), Keyboard()
        network.start()
        previous = None
        while app.running:
            app.events()
            if args.preview:
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        app.running = False
                    elif event.type == pygame.TEXTINPUT:
                        app.key('', event.text)
                    elif event.type == pygame.KEYDOWN:
                        names = {pygame.K_RETURN: 'enter', pygame.K_ESCAPE: 'escape', pygame.K_BACKSPACE: 'backspace',
                                 pygame.K_TAB: 'tab', pygame.K_UP: 'up', pygame.K_DOWN: 'down',
                                 pygame.K_PAGEUP: 'pageup', pygame.K_PAGEDOWN: 'pagedown'}
                        app.key(names.get(event.key, ''))
            else:
                for key, text in keyboard.poll():
                    app.key(key, text)
            frame = app.render()
            raw = frame.tobytes()
            if raw != previous:
                if args.preview:
                    surface = pygame.image.fromstring(raw, frame.size, 'RGB')
                    screen.blit(pygame.transform.scale(surface, screen.get_size()), (0, 0))
                    pygame.display.flip()
                else:
                    display.show(frame)
                previous = raw
            time.sleep(0.05)
    finally:
        network.stop.set()
        if keyboard:
            keyboard.close()
        if display:
            display.close()
        if args.preview:
            pygame.quit()


if __name__ == '__main__':
    main()
