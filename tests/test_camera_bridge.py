import importlib.util
import unittest
from email.message import EmailMessage
from unittest.mock import patch
from types import SimpleNamespace
import sqlite3

spec = importlib.util.spec_from_file_location('camera_bridge', 'scripts/camera_bridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def camera_mail(sender='csce483gate@gmail.com', subject='Person Detected from Front Door at 2026/10/23 17:26:17'):
    message = EmailMessage()
    message['From'] = sender
    message['Subject'] = subject
    message.set_content('Camera alert')
    message.add_attachment(b'\x00\x00\x00\x18ftypmp42', maintype='video', subtype='mp4', filename='event.mp4')
    return message.as_bytes()


class BridgeTests(unittest.TestCase):
    def test_email_validation_and_timezone(self):
        metadata, video = bridge.parse_camera_email(camera_mail(), 'csce483gate@gmail.com', 'America/Chicago')
        self.assertEqual(metadata['timestamp'], '2026-10-23T17:26:17-05:00')
        self.assertEqual(metadata['camera'], 'Front Door')
        self.assertIn(b'ftyp', video)
        for raw in [camera_mail(sender='stranger@example.com'), camera_mail(subject='Camera test')]:
            with self.assertRaises(ValueError):
                bridge.parse_camera_email(raw, 'csce483gate@gmail.com', 'America/Chicago')

    def test_poll_uses_examine_and_peek_with_no_mailbox_mutations(self):
        commands = []
        class Inbox:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def login(self, *a): pass
            def select(self, folder, readonly=False):
                commands.append(('select', folder, readonly)); return 'OK', [b'1']
            def uid(self, command, *args):
                commands.append((command, *args))
                if command == 'search': return 'OK', [b'5']
                if args[-1] == '(RFC822.SIZE)': return 'OK', [b'1 (RFC822.SIZE 1000)']
                if args[-1] == '(BODY.PEEK[])': return 'OK', [(b'body', camera_mail())]
                raise AssertionError('Unexpected mailbox operation')
        args = SimpleNamespace(email='csce483gate@gmail.com', timezone='America/Chicago', since='23-Oct-2026', dry_run=True)
        with sqlite3.connect(':memory:') as state:
            state.execute('CREATE TABLE processed (fingerprint TEXT PRIMARY KEY, accepted INTEGER)')
            with patch.object(bridge.imaplib, 'IMAP4_SSL', Inbox), patch.object(bridge, 'process', return_value={'id': 'test', 'reportStatus': 'dry_run'}):
                self.assertFalse(bridge.poll_inbox(args, 'test', '', state))
        self.assertIn(('select', 'INBOX', True), commands)
        self.assertTrue(any(c[-1] == '(BODY.PEEK[])' for c in commands))
        self.assertTrue(all(c[0] in ('select', 'search', 'fetch') for c in commands))

    def test_import_continues_past_five_and_past_unfinished_reports(self):
        raw = {str(n).encode(): camera_mail(subject=f'Person Detected from Front Door at 2026/10/23 17:26:{n:02}') for n in range(1, 9)}
        operations=[]
        class Inbox:
            def __init__(self,*a,**kw):pass
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def login(self,*a):pass
            def select(self,folder,readonly=False):
                self_readonly=readonly
                assert self_readonly
                return 'OK',[b'8']
            def response(self,*a):return 'UIDVALIDITY',[b'123']
            def uid(self,command,*args):
                operations.append((command,*args))
                if command=='search':return 'OK',[b'1 2 3 4 5 6 7 8']
                if args[-1]=='(RFC822.SIZE)':return 'OK',[b'1 (RFC822.SIZE 1000)']
                if args[-1]=='(BODY.PEEK[])':return 'OK',[(b'body',raw[args[0]])]
                raise AssertionError('Mailbox mutation')
        args=SimpleNamespace(email='csce483gate@gmail.com',timezone='America/Chicago',since='23-Oct-2026',dry_run=False)
        with sqlite3.connect(':memory:') as state:
            state.execute('CREATE TABLE processed (fingerprint TEXT PRIMARY KEY, accepted INTEGER)')
            with patch.object(bridge.imaplib,'IMAP4_SSL',Inbox), patch.object(bridge,'process',return_value={'id':'test','reportStatus':'queued'}) as process:
                self.assertTrue(bridge.poll_inbox(args,'test','test',state))
                self.assertEqual(process.call_count,8)
                self.assertTrue(bridge.poll_inbox(args,'test','test',state))
                self.assertEqual(process.call_count,8)
        self.assertTrue(all(op[0] in ('search','fetch') for op in operations))

    def test_reanalysis_sends_to_repair_endpoint_with_upright_samples(self):
        args=SimpleNamespace(rotation=0,dry_run=False,url='https://camera.example',reanalyze_existing=True)
        with patch.object(bridge,'sample_video',return_value=(25,[0,5,10,15,20,24.8],b'jpeg')) as sample, patch.object(bridge,'request_json',return_value={'id':'test','reportStatus':'ready'}) as request:
            bridge.process({'camera':'Front Door', 'timestamp':'2026-10-23T17:26:17-05:00'},b'video',args,'test-key')
            sample.assert_called_once_with(b'video',0)
            self.assertEqual(request.call_args.args[2],'reports/reanalyze')
            self.assertIn(b'"rotationDegrees": 0',request.call_args.args[3])

    def test_watch_saves_clip_before_waking_report_worker(self):
        wake = bridge.threading.Event()
        args = SimpleNamespace(rotation=0, dry_run=False, url='https://camera.example',
                               watch=True, report_wake=wake)

        def queued(*_, **options):
            self.assertEqual(options, {'background_report': True})
            self.assertFalse(wake.is_set())
            return {'id': 'test', 'reportStatus': 'queued'}

        with patch.object(bridge, 'sample_video', return_value=(25, [0, 5], b'jpeg')), \
                patch.object(bridge, 'request_json', side_effect=queued):
            bridge.process({'camera': 'Front Door', 'timestamp': '2026-10-23T17:26:17-05:00'},
                           b'video', args, 'test-key')
        self.assertTrue(wake.is_set())

    def test_no_credential_redirect(self):
        self.assertIsNone(bridge.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.example'))


if __name__ == '__main__': unittest.main()
