import unittest
import os
import sys
import sqlite3
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend.database import init_db, db_add_query, db_set_query_mode, db_set_live_status, db_set_stored_status
from backend.app import create_app

class DummyRecorder:
    def is_recording(self):
        return False
    def current_recording_path(self):
        return None
    def close(self):
        pass

class DummyIndexManager:
    def total(self):
        return 0
    def type_counts(self):
        return {}
    def metadata_snapshot(self):
        return []

class DummyMatcher:
    def __init__(self, conn):
        self.conn = conn
        self.active_queries = {}
        self.best_scores = {}
        self.last_saved = {}
        self.lock = MagicMock()
        self.lock.__enter__ = MagicMock(return_value=True)
        self.lock.__exit__ = MagicMock(return_value=None)
        self.recorder = DummyRecorder()
        self.index_manager = DummyIndexManager()
        self.camera_error = None

    def is_running(self):
        return True

    def add_query(self, query_id, targets):
        qid_str = str(query_id).strip()
        self.active_queries[qid_str] = {"targets": targets}
        db_set_live_status(self.conn, qid_str, "monitoring")

    def remove_query(self, query_id, status="stopped"):
        qid_str = str(query_id).strip()
        self.active_queries.pop(qid_str, None)
        self.best_scores.pop(qid_str, None)
        self.last_saved.pop(qid_str, None)
        if status:
            db_set_live_status(self.conn, qid_str, status)

    def active_query_ids(self):
        return list(self.active_queries.keys())

    def get_best_scores(self, query_id):
        qid_str = str(query_id).strip()
        return dict(self.best_scores.get(qid_str, {}))


class TestModeSwitching(unittest.TestCase):
    def setUp(self):
        self.test_db_path = "test_detections.db"
        if os.path.exists(self.test_db_path):
            os.remove(self.test_db_path)
        
        # Connect to test database
        self.conn = sqlite3.connect(self.test_db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS queries (
                query_id TEXT PRIMARY KEY,
                image_path TEXT,
                uploaded_at TEXT,
                stored_status TEXT,
                live_status TEXT,
                target_summary TEXT,
                query_name TEXT DEFAULT '',
                query_plate_text TEXT DEFAULT '',
                drive_folder_id TEXT DEFAULT '',
                mode TEXT DEFAULT 'both'
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS detections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_id TEXT,
                target_type TEXT,
                source TEXT,
                video_name TEXT,
                video_path TEXT,
                detection_date TEXT,
                detection_time TEXT,
                timestamp_sec REAL,
                similarity_score REAL,
                frame_path TEXT,
                clip_path TEXT,
                bbox TEXT,
                created_at TEXT,
                plate_text TEXT DEFAULT '',
                plate_status TEXT DEFAULT 'not_applicable'
            )
        """)
        self.conn.commit()

        self.matcher = DummyMatcher(self.conn)
        self.engine = MagicMock()
        self.engine.extract_targets = MagicMock(return_value=[{"type": "person", "emb": [0.1], "thresh": 0.5}])
        self.engine.face_threshold = 0.5
        self.engine.vehicle_threshold = 0.48

        self.app = create_app(self.engine, self.conn, self.matcher)
        self.client = self.app.test_client()

        from unittest.mock import patch
        self.patcher = patch('backend.api.search_routes._run_stored_search_and_finalize')
        self.mock_stored_search = self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.conn.close()
        if os.path.exists(self.test_db_path):
            os.remove(self.test_db_path)

    def test_switch_from_live_to_stored(self):
        # 1. Start query in live mode
        query_id = "test_q1"
        db_add_query(self.conn, query_id, "", mode="live", stored_status="disabled", live_status="monitoring")
        self.matcher.add_query(query_id, [{"type": "person"}])
        self.matcher.best_scores[query_id] = {"person": 0.75}

        self.assertIn(query_id, self.matcher.active_query_ids())
        self.assertEqual(self.matcher.get_best_scores(query_id), {"person": 0.75})

        # 2. Switch mode to stored
        resp = self.client.post(f"/api/query/{query_id}/mode", json={"mode": "stored"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "stored")
        self.assertEqual(data["live_status"], "disabled")

        # 3. Verify matcher state: completely removed from live
        self.assertNotIn(query_id, self.matcher.active_query_ids())
        self.assertEqual(self.matcher.get_best_scores(query_id), {})

        # 4. Verify SQLite state
        row = self.conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
        self.assertEqual(row["mode"], "stored")
        self.assertEqual(row["live_status"], "disabled")

        # 5. Verify /api/results/<query_id> returns mode=stored and empty live_best_scores
        results_resp = self.client.get(f"/api/results/{query_id}")
        self.assertEqual(results_resp.status_code, 200)
        results_data = results_resp.get_json()
        self.assertEqual(results_data["mode"], "stored")
        self.assertEqual(results_data["live_status"], "disabled")
        self.assertEqual(results_data["live_best_scores"], {})

    def test_switch_from_stored_to_live(self):
        # 1. Start query in stored mode
        query_id = "test_q2"
        db_add_query(self.conn, query_id, "", mode="stored", stored_status="searching", live_status="disabled")
        self.assertNotIn(query_id, self.matcher.active_query_ids())

        # 2. Switch mode to live
        resp = self.client.post(f"/api/query/{query_id}/mode", json={"mode": "live"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "live")
        self.assertEqual(data["stored_status"], "disabled")

        # 3. Verify SQLite state
        row = self.conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
        self.assertEqual(row["mode"], "live")
        self.assertEqual(row["stored_status"], "disabled")

        # 4. Verify /api/results/<query_id>
        results_resp = self.client.get(f"/api/results/{query_id}")
        self.assertEqual(results_resp.status_code, 200)
        results_data = results_resp.get_json()
        self.assertEqual(results_data["mode"], "live")
        self.assertEqual(results_data["stored_status"], "disabled")

    def test_api_queries_returns_mode(self):
        query_id = "test_q3"
        db_add_query(self.conn, query_id, "", mode="stored", stored_status="matched", live_status="disabled")
        resp = self.client.get("/api/queries")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        matching = [q for q in data if q["query_id"] == query_id]
        self.assertTrue(len(matching) > 0)
        self.assertEqual(matching[0]["mode"], "stored")

    def test_switch_to_both(self):
        query_id = "test_q4"
        db_add_query(self.conn, query_id, "", mode="stored", stored_status="no_match", live_status="disabled")
        resp = self.client.post(f"/api/query/{query_id}/mode", json={"mode": "both"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "both")
        
        row = self.conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
        self.assertEqual(row["mode"], "both")

if __name__ == "__main__":
    unittest.main()
