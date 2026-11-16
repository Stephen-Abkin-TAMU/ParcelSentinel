import importlib.util
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('device_uploader', 'scripts/device_uploader.py')
uploader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uploader)


class UploadTests(unittest.TestCase):
    def test_retry_restart_and_acknowledgement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'events.db')
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE device_events (event_id TEXT PRIMARY KEY, data TEXT)')
                db.execute('INSERT INTO device_events VALUES (?,?)', ('event-1','{}'))
            def fail(payload):
                raise OSError('offline')
            with self.assertRaises(OSError):
                uploader.upload_once(path,'https://example.test','secret',send=fail)
            with self.assertRaises(ValueError):
                uploader.upload_once(path,'https://example.test','secret',send=lambda p: {'accepted':['wrong-id']})
            batches = []
            def success(payload):
                events = json.loads(payload)['events']; batches.append(events)
                return {'accepted':[e['event_id'] for e in events]}
            self.assertEqual(uploader.upload_once(path,'https://example.test','secret',send=success),1)
            self.assertEqual(uploader.upload_once(path,'https://example.test','secret',send=success),0)
            self.assertEqual(batches[0][0]['event_id'],'event-1')
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute('SELECT count(*) FROM device_events').fetchone()[0],1)

    def test_missing_database_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'missing.db'
            with self.assertRaises(sqlite3.Error):
                uploader.upload_once(path,'https://example.test','secret')
            self.assertFalse(path.exists())

    def test_redirects_disabled(self):
        self.assertIsNone(uploader.NoRedirect().redirect_request(None,None,None,None,None,None))
