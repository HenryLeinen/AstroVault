import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from astrovault import assistant
from astrovault.catalog import Catalog
from astrovault.thumbnails import Thumbnailer
from test_catalog import fits


class FakeOllama:
    """Replays scripted chat replies and records the requests the assistant sends."""
    def __init__(self, replies, installed=None):
        self.replies, self.requests = list(replies), []
        owner, installed = self, installed or [assistant.MODEL or assistant.PREFERRED[0]]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                body = json.dumps({'models': [{'name': name} for name in installed]}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
            def do_POST(self):
                owner.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                reply = owner.replies.pop(0)
                lines = [{'message': {'role': 'assistant', 'thinking': 'hm'}}, {'message': reply}, {'done': True}]
                body = b''.join(json.dumps(l).encode() + b'\n' for l in lines)
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()


def call(name, **args):
    return {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': name, 'arguments': args}}]}


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.cat = Catalog(self.root / 'db'); self.cat.add_root(self.root)
        for i, stars in enumerate([400, 410, 405, 395, 402, 398, 120]):
            fits(self.root / f'm31_{i}.fits', HFR=2 + i / 100, STARS=stars, FILTER='L')
        fits(self.root / 'ha.fits', FILTER='Ha', OBJECT='NGC 7000', EXPTIME=600, **{'DATE-OBS': '2025-08-01T22:00:00'})
        fits(self.root / 'dark.fits', IMAGETYP='DARK', OBJECT=None)
        self.cat.scan()
        self.ai = assistant.Assistant(self.cat, Thumbnailer(self.root / 'thumbs'))
        self.ids = {Path(f['path']).name: f['id'] for f in self.cat.frames()}
    def tearDown(self): self.temp.cleanup()

    def test_tools_answer_from_the_catalog(self):
        overview, _ = self.ai.run_tool('archive_overview', {})
        self.assertEqual(overview['frames_by_kind']['LIGHT'], 8); self.assertEqual(overview['frames_by_kind']['DARK'], 1)
        self.assertEqual(overview['raw_light_hours'], round((7 * 300 + 600) / 3600, 2))
        targets, _ = self.ai.run_tool('list_targets', {'name_contains': 'm31'})
        self.assertEqual([t['name'] for t in targets['targets']], ['M 31'])
        found, _ = self.ai.run_tool('find_frames', {'target': 'M 31', 'sort': '-stars', 'limit': 2})
        self.assertEqual(found['count'], 7); self.assertEqual([f['stars'] for f in found['example_frames']], [410, 405])
        self.assertEqual(self.ai.run_tool('find_frames', {'kind': 'DARK'})[0]['count'], 1)
        self.assertEqual(self.ai.run_tool('find_frames', {'night_from': '2025-08', 'night_to': '2025-08'})[0]['count'], 1)
        self.assertEqual(self.ai.run_tool('find_frames', {'night': '2025-08-01'})[0]['count'], 1)
        with self.assertRaises(ValueError): self.ai.run_tool('find_frames', {'nite': '2025-08-01'})
        sessions, _ = self.ai.run_tool('list_sessions', {'target': 'NGC 7000'})
        self.assertEqual(sessions['matching_sessions'], 1)
        night = next(f['night'] for f in self.cat.frames() if f['target'] == 'M 31')
        assessed, _ = self.ai.run_tool('assess_session', {'target': 'M 31', 'night': night})
        self.assertEqual(assessed['proposed_exclusions'], 1); self.assertIn('stars 120', assessed['frames'][0]['reasons'][0])
        details, _ = self.ai.run_tool('frame_details', {'frame_id': self.ids['ha.fits']})
        self.assertEqual((details['filter'], details['header']['FILTER']), ('Ha', 'Ha'))
        for name, args in [('frame_details', {'frame_id': 'x'}), ('frame_details', {'frame_id': 999999}), ('nope', {}), ('assess_session', {'target': 'M 31'})]:
            with self.assertRaises(ValueError): self.ai.run_tool(name, args)

    def test_session_contents_lists_calibration_per_filter_and_exposure(self):
        for i in range(2):
            fits(self.root / f'flat_{i}.fits', IMAGETYP='FLAT', OBJECT=None, FILTER='L', EXPTIME=2)
        self.cat.scan()
        night = next(f['night'] for f in self.cat.frames() if f['target'] == 'M 31')
        result, _ = self.ai.run_tool('session_contents', {'target': 'M 31', 'night': night})
        details = result['details'][0]
        self.assertEqual((result['sessions'], details['lights']), (1, 7))
        flat = next(c for c in details['calibration'] if c['kind'] == 'FLAT')
        self.assertEqual((flat['for'], flat['status']), ('L', 'matched'))
        self.assertEqual([(u['stage'], u['frames_in_set']) for u in flat['used']], [('RAW', 2)])
        self.assertIn('documented', result['status_meaning'])
        self.assertEqual(self.ai.run_tool('session_contents', {'target': 'M 31', 'night': '1999-01-01'})[0]['sessions'], 0)

    def test_empty_reply_is_retried_once_with_a_request_to_answer(self):
        fake = FakeOllama([{'role': 'assistant', 'content': ''}, {'role': 'assistant', 'content': 'Direct answer.'}])
        try: events = self.ask(fake, 'Hard question?')
        finally: fake.close()
        self.assertEqual(events[-1]['text'], 'Direct answer.')
        self.assertEqual(fake.requests[1]['messages'][-1]['content'], assistant.NUDGE)
        self.assertEqual(fake.requests[0]['options']['num_predict'], assistant.MAX_OUTPUT)
        fake = FakeOllama([{'role': 'assistant', 'content': ''}, {'role': 'assistant', 'content': ''}])
        try: events = self.ask(fake, 'Impossible?')
        finally: fake.close()
        self.assertIn('did not reach an answer', events[-1]['text'])
        self.assertEqual(len(fake.requests), 2)

    def test_look_at_frame_refuses_files_outside_roots(self):
        self.cat.unregister_roots(all_roots=True)
        with self.assertRaises(ValueError): self.ai.run_tool('look_at_frame', {'frame_id': self.ids['ha.fits']})

    def ask(self, fake, question, conversation=None, context=None, image=b'jpeg'):
        events = []
        with mock.patch.object(assistant, 'OLLAMA_URL', fake.url), mock.patch.object(self.ai, 'look_at_frame', return_value=({'frame': {}}, image)):
            self.ai.chat({'question': question, 'conversation_id': conversation, 'context': context}, events.append)
        return events

    def test_chat_runs_tools_attaches_images_and_streams_events(self):
        fake = FakeOllama([call('find_frames', target='M 31'), call('look_at_frame', frame_id=self.ids['m31_0.fits']),
                           {'role': 'assistant', 'content': '<think>x</think>You have **7** lights.'}])
        try:
            with mock.patch.object(assistant, 'OLLAMA_URL', fake.url):
                self.assertTrue(self.ai.status()['available'])
            events = self.ask(fake, 'How many?', context={'frame_id': self.ids['ha.fits']})
        finally: fake.close()
        self.assertEqual(events[0]['type'], 'conversation')
        self.assertEqual([e['name'] for e in events if e['type'] == 'tool'], ['find_frames', 'look_at_frame'])
        self.assertEqual((events[-1]['text'], events[-1]['frames']), ('You have **7** lights.', [self.ids['m31_0.fits']]))
        self.assertIn('image', [e['type'] for e in events])
        first, last = fake.requests[0], fake.requests[-1]
        self.assertIn('NGC 7000', first['messages'][1]['content'])  # the selected image is part of the question
        self.assertEqual({t['function']['name'] for t in first['tools']}, {t['name'] for t in assistant.TOOLS})
        self.assertEqual(last['messages'][-1]['images'], ['anBlZw=='])
        self.assertIn('"count": 7', next(m['content'] for m in last['messages'] if m['role'] == 'tool'))

    def test_follow_up_questions_see_earlier_lookups_and_survive_reload(self):
        fake = FakeOllama([call('find_frames', target='M 31'), {'role': 'assistant', 'content': 'You have 7 lights.'},
                           {'role': 'assistant', 'content': 'The best one is #1.'}])
        try:
            first = self.ask(fake, 'How many M 31 lights?')
            conversation = first[0]['id']
            reloaded = assistant.Assistant(Catalog(self.cat.db), self.ai.thumbnailer)
            with mock.patch.object(assistant, 'OLLAMA_URL', fake.url):
                events = []; reloaded.chat({'question': 'Which of those is best?', 'conversation_id': conversation}, events.append)
        finally: fake.close()
        sent = fake.requests[-1]['messages']
        self.assertEqual([m['role'] for m in sent], ['system', 'user', 'assistant', 'tool', 'assistant', 'user'])
        self.assertIn('"count": 7', sent[3]['content'])
        self.assertEqual(sent[-1]['content'], 'Which of those is best?')
        shown = self.ai.conversation(conversation)
        self.assertEqual([(m['role'], m['content']) for m in shown['messages']],
                         [('user', 'How many M 31 lights?'), ('assistant', 'You have 7 lights.'), ('user', 'Which of those is best?'), ('assistant', 'The best one is #1.')])
        self.assertEqual(shown['messages'][1]['steps'], [{'name': 'find_frames', 'args': {'target': 'M 31'}}])
        self.assertEqual([c['id'] for c in self.ai.conversations()], [conversation])
        self.ai.delete(conversation)
        self.assertEqual(self.ai.conversations(), [])
        with self.assertRaises(ValueError): self.ai.conversation(conversation)

    def test_failed_turns_are_not_saved(self):
        fake = FakeOllama([{'role': 'assistant', 'content': 'First answer.'}])
        try:
            conversation = self.ask(fake, 'First?')[0]['id']
            with mock.patch.object(assistant, 'OLLAMA_URL', 'http://127.0.0.1:9'), self.assertRaises(ValueError):
                self.ai.chat({'question': 'Second?', 'conversation_id': conversation}, lambda e: None)
        finally: fake.close()
        self.assertEqual(len(self.ai.conversation(conversation)['messages']), 2)

    def test_memory_budget_shortens_old_lookups_then_drops_old_turns_and_images(self):
        big = json.dumps({'rows': ['x' * 50] * 40})
        stored = []
        for turn in range(1, 6):
            stored += [{'role': 'user', 'content': f'question {turn}', 'display': f'question {turn}', 'turn': turn},
                       {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'find_frames', 'arguments': {}}}], 'turn': turn},
                       {'role': 'tool', 'content': big, 'tool_name': 'find_frames', 'turn': turn},
                       {'role': 'user', 'content': '[Preview]', 'image': turn, 'turn': turn},
                       {'role': 'assistant', 'content': f'answer {turn}', 'final': True, 'turn': turn}]
        stored.append({'role': 'user', 'content': 'question 6', 'turn': 6})
        with mock.patch.object(self.ai, 'look_at_frame', return_value=({}, b'jpeg')):
            roomy, note = self.ai._prompt(stored, 6, {})
            self.assertEqual(note, '')
            self.assertTrue(all(len(m['content']) == len(big) for m in roomy if m['role'] == 'tool'))
            self.assertEqual([m['content'] for m in roomy if m.get('images')], ['[Preview]', '[Preview]'])  # only the two latest image turns
            self.assertIn('no longer attached', next(m['content'] for m in roomy if m.get('content', '').startswith('[Earlier')))
            with mock.patch.object(assistant, 'CONTEXT', assistant.RESERVED_TOKENS + 3500):
                tight, note = self.ai._prompt(stored, 6, {})
            self.assertIn('older lookup shortened', ''.join(m['content'] for m in tight if m['role'] == 'tool'))
            with mock.patch.object(assistant, 'CONTEXT', assistant.RESERVED_TOKENS + 1200):
                tiny, note = self.ai._prompt(stored, 6, {})
        self.assertIn('left out', note)
        self.assertEqual(tiny[-1]['content'], 'question 6')
        self.assertNotIn('question 1', [m['content'] for m in tiny])
        roles = [m['role'] for m in tiny]
        self.assertEqual(roles[0], 'user')  # whole turns are dropped, so tool results never lose their calls

    def test_invalid_questions_and_conversations_are_refused(self):
        for data in [{}, {'question': ''}, {'question': 5}, {'question': 'x' * 9000}, {'question': 'hi', 'conversation_id': '../x'},
                     {'question': 'hi', 'conversation_id': 'f' * 32}]:
            with self.assertRaises(ValueError): self.ai.chat(data, lambda e: None)
        with self.assertRaises(ValueError): self.ai.delete('f' * 32)

    def test_status_reports_missing_server_and_model(self):
        with mock.patch.object(assistant, 'OLLAMA_URL', 'http://127.0.0.1:9'):
            self.assertFalse(self.ai.status()['available'])
        fake = FakeOllama([])
        try:
            with mock.patch.object(assistant, 'OLLAMA_URL', fake.url), mock.patch.object(assistant, 'MODEL', 'other:1b'):
                self.assertIn('ollama pull other:1b', self.ai.status()['error'])
        finally: fake.close()

    def test_installed_preferred_model_is_used_unless_one_is_configured(self):
        for installed, configured, expected in [(['qwen3-vl:8b-instruct', 'qwen3.5:9b'], None, 'qwen3.5:9b'),
                                                (['qwen3-vl:8b', 'qwen3-vl:8b-instruct'], None, 'qwen3-vl:8b-instruct'),
                                                (['qwen3-vl:8b'], None, 'qwen3-vl:8b'),
                                                (['qwen3-vl:8b', 'qwen3-vl:8b-instruct'], 'qwen3-vl:8b', 'qwen3-vl:8b')]:
            fake = FakeOllama([{'role': 'assistant', 'content': 'ok'}], installed)
            try:
                with mock.patch.object(assistant, 'OLLAMA_URL', fake.url), mock.patch.object(assistant, 'MODEL', configured):
                    self.assertEqual(self.ai.status()['model'], expected)
                    self.ai.chat({'question': 'hi'}, lambda e: None)
            finally: fake.close()
            self.assertEqual(fake.requests[0]['model'], expected)
        fake = FakeOllama([], ['llava:7b'])
        try:
            with mock.patch.object(assistant, 'OLLAMA_URL', fake.url), mock.patch.object(assistant, 'MODEL', None):
                self.assertIn('ollama pull qwen3.5:9b', self.ai.status()['error'])
                with self.assertRaises(ValueError): self.ai.chat({'question': 'hi'}, lambda e: None)
        finally: fake.close()

    def test_two_targets_in_one_night_count_as_one_observing_night(self):
        fits(self.root / 'second.fits', FILTER='Ha', OBJECT='M 27', **{'DATE-OBS': '2025-08-01T23:30:00'})
        self.cat.scan()
        result, _ = self.ai.run_tool('list_sessions', {'night_from': '2025-08', 'night_to': '2025-08', 'limit': 1})
        self.assertEqual((result['matching_sessions'], result['observing_nights'], len(result['sessions'])), (2, 1, 1))

    def test_reasoning_is_only_requested_when_configured(self):
        for think in (None, True, False):
            fake = FakeOllama([{'role': 'assistant', 'content': 'ok'}])
            try:
                with mock.patch.object(assistant, 'OLLAMA_URL', fake.url), mock.patch.object(assistant, 'THINK', think):
                    self.ai.chat({'question': 'hi'}, lambda e: None)
            finally: fake.close()
            self.assertEqual(fake.requests[0].get('think'), think)

    def test_http_stream_and_single_turn_lock(self):
        from astrovault.__main__ import make_handler
        fake = FakeOllama([{'role': 'assistant', 'content': 'Hello'}])
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.cat)); thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with mock.patch.object(assistant, 'OLLAMA_URL', fake.url):
                c = HTTPConnection('127.0.0.1', server.server_port)
                c.request('POST', '/api/assistant', json.dumps({'question': 'Hi'}), {'Content-Type': 'application/json'})
                r = c.getresponse(); lines = [json.loads(l) for l in r.read().splitlines()]; c.close()
                self.assertEqual(r.getheader('Content-Type'), 'application/x-ndjson; charset=utf-8')
                self.assertEqual(lines[-1]['text'], 'Hello')
                def get(path):
                    c = HTTPConnection('127.0.0.1', server.server_port); c.request('GET', path); body = json.loads(c.getresponse().read()); c.close(); return body
                self.assertEqual(get('/api/assistant-conversations')['conversations'][0]['id'], lines[0]['id'])
                self.assertEqual(len(get('/api/assistant-conversation?id=' + lines[0]['id'])['messages']), 2)
                c = HTTPConnection('127.0.0.1', server.server_port)
                c.request('POST', '/api/assistant-delete', json.dumps({'id': lines[0]['id']}), {'Content-Type': 'application/json'})
                self.assertEqual(c.getresponse().status, 200); c.close()
                self.assertEqual(get('/api/assistant-conversations')['conversations'], [])
                c = HTTPConnection('127.0.0.1', server.server_port)
                c.request('POST', '/api/assistant', json.dumps({'question': ''}), {'Content-Type': 'application/json'})
                lines = [json.loads(l) for l in c.getresponse().read().splitlines()]; c.close()
                self.assertEqual(lines[-1]['type'], 'error')
                c = HTTPConnection('127.0.0.1', server.server_port); c.request('GET', '/api/assistant-status')
                self.assertEqual(json.loads(c.getresponse().read())['busy'], False); c.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(); fake.close()


if __name__ == '__main__':
    unittest.main()
