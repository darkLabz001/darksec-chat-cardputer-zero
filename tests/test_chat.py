import importlib.util
import json
from pathlib import Path
import queue
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error

spec = importlib.util.spec_from_file_location('chat', Path(__file__).parents[1] / 'src/chat.py')
chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chat)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.network = chat.Network()
        self.app = chat.App(self.network, self.temp.name)

    def join(self):
        self.app.key('', 'zero')
        self.app.key('enter')
        self.assertEqual(self.network.commands.get_nowait(), ('identity', 'zero'))

    def test_join_saves_handle_and_cancel_keeps_identity(self):
        self.join()
        saved = Path(self.temp.name) / 'settings.json'
        self.assertEqual(json.loads(saved.read_text())['username'], 'zero')
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.app.key('tab')
        self.app.key('', 'changed')
        self.app.key('escape')
        self.assertEqual(self.app.username, 'zero')
        self.assertFalse(self.app.editing)

    def test_failed_send_restores_draft_without_retry(self):
        self.join()
        self.app.key('', 'hello')
        self.app.key('enter')
        self.assertEqual(self.network.commands.get_nowait(), ('send', 'hello'))
        self.assertTrue(self.app.pending)
        self.app.key('enter')
        self.assertTrue(self.network.commands.empty())
        self.network.events.put(('send_failed', ('hello', 'OFFLINE / RETRYING')))
        self.app.events()
        self.assertEqual(self.app.draft, 'hello')
        self.assertFalse(self.app.pending)
        self.assertIn('CHECK HISTORY', self.app.notice)
        self.assertTrue(self.network.commands.empty())

    def test_history_deduplicates_caps_and_resets(self):
        rows = [dict(id=i, username='test', message='hi', created_at='') for i in range(1, 251)]
        self.network.events.put(('messages', (True, rows[:100])))
        self.network.events.put(('messages', (False, rows)))
        self.app.events()
        self.assertEqual(len(self.app.rows), 200)
        self.assertEqual(self.app.rows[0]['id'], 51)
        self.network.events.put(('reset', None))
        self.app.events()
        self.assertEqual(self.app.rows, [])

    def test_untrusted_text_controls_removed(self):
        self.assertNotIn('\x1b', chat.clean('\x1b[31mhello\u202e'))
        self.assertEqual(chat.handle('<zero>\n'), 'zero')
        self.assertTrue(all(len(line) <= 49 for line in chat.wrap('x' * 2000)))

    def test_render_both_screens_at_native_size(self):
        self.assertEqual(self.app.render().size, (320, 170))
        self.join()
        self.app.rows = [dict(id=1, username='長い名前', message='hello\n' + 'x'*2000, created_at='')]
        self.assertEqual(self.app.render().size, (320, 170))

    def test_pixels_rgb565_and_bgr32(self):
        red = chat.Image.new('RGB', (1, 1), 'red')
        self.assertEqual(chat.pack_pixels(red, 16, [(11,5,0),(5,6,0),(0,5,0),(0,0,0)]), b'\x00\xf8')
        self.assertEqual(chat.pack_pixels(red, 32, [(16,8,0),(8,8,0),(0,8,0),(24,8,0)]), b'\x00\x00\xff\xff')

    def test_api_contract_and_https(self):
        class Response:
            headers = {'X-Chat-Visibility': 'v1'}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, n): return b'[]'
        with patch.object(chat.urllib.request, 'urlopen', return_value=Response()) as opened:
            api = chat.APIClient()
            rows, visibility = api.request('zero & friends', after=12)
            req = opened.call_args.args[0]
            self.assertTrue(req.full_url.startswith('https://darksec.uk/api/chat?'))
            self.assertIn('after=12', req.full_url)
            self.assertIn('username=zero+%26+friends', req.full_url)
            self.assertEqual(visibility, 'v1')
            api.request('zero', message='hello')
            req = opened.call_args.args[0]
            self.assertEqual(req.get_method(), 'POST')
            self.assertEqual(json.loads(req.data), dict(username='zero', message='hello', as_admin=False))

    def test_worker_recovers_visibility_change(self):
        class FakeAPI:
            def __init__(self): self.calls = []
            def request(self, username, after=0, message=None):
                self.calls.append(after)
                if len(self.calls) == 1:
                    return [dict(id=5, message='old')], 'old'
                if len(self.calls) == 2:
                    return [], 'new'
                worker.stop.set()
                return [dict(id=6, message='visible')], 'new'
        api = FakeAPI()
        worker = chat.Network(api)
        worker.commands.put(('identity', 'zero'))
        # Force a second poll without waiting for the real three-second timer.
        with patch.object(chat.time, 'monotonic', side_effect=lambda: time.time() * 100):
            # Explicit refresh keeps tests independent of polling intervals.
            worker.start()
            deadline = time.time() + 2
            while len(api.calls) < 1 and time.time() < deadline:
                time.sleep(.01)
            worker.commands.put(('refresh', None))
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(api.calls, [0, 0, 0])
        events = []
        while not worker.events.empty(): events.append(worker.events.get_nowait())
        self.assertIn(('reset', None), events)


if __name__ == '__main__':
    unittest.main()
