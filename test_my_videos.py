"""Tests of "My Videos" (footage uploaded from this computer): python test_my_videos.py"""
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

import backend.manual_uploads as mu
import backend.plate_reader as pr
import backend.search_stored as ss
from backend.app import create_app
from backend.index_manager import IndexManager

SIGHTING = [[{"time": 2.0, "bbox": [1, 1, 9, 5], "texts": ["KA05MN1234"]}]]


def emb(*head):
    v = np.zeros(512, dtype="float32")
    v[:len(head)] = head
    return v / np.linalg.norm(v)


def emb_like(shape, colour):
    """A vehicle whose shape (first 384 numbers) and colour (the other 128) are this similar to emb_like(1, 1)."""
    v = np.zeros(512, dtype="float32")
    v[0], v[1] = np.sqrt(0.7) * shape, np.sqrt(0.7 * (1 - shape ** 2))
    v[384], v[385] = np.sqrt(0.3) * colour, np.sqrt(0.3 * (1 - colour ** 2))
    return v


def video_bytes(seconds=3):
    path = os.path.join(tempfile.mkdtemp(), "v.avi")
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for i in range(seconds * 10):
        out.write(np.full((48, 64, 3), i * 5, np.uint8))
    out.release()
    with open(path, "rb") as f:
        return f.read()


class MyVideosCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.folder = os.path.join(self.tmp, "videos")
        self.scan = MagicMock(return_value=SIGHTING)
        for target, name, value in [
            (pr, "PLATE_READS_DB", os.path.join(self.tmp, "plates.db")),
            (mu, "MANUAL_UPLOADS_DIR", self.folder),
            (mu, "scan_video", self.scan),
            (mu, "plate_reader_problem", lambda: None),
        ]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE queries (query_id TEXT, stored_status TEXT, mode TEXT, image_path TEXT, "
                          "target_summary TEXT)")
        self.index = IndexManager(os.path.join(self.tmp, "index"))
        self.engine = MagicMock()
        self.engine.extract_targets.return_value = [{"emb": emb_like(1, 1), "bbox": [0, 0, 60, 48],
                                                      "type": "car"}]
        self.manager = mu.ManualUploads(self.engine, self.conn, self.index)

    def add(self, name="clip.avi", data=None):
        data = video_bytes() if data is None else data
        return self.manager.save(name, io.BytesIO(data), len(data))

    def work(self):
        self.manager.work_once()    # the first look only notes the file sizes
        while self.manager.work_once():
            pass

    def statuses(self):
        return {v["name"]: v["status"] for v in self.manager.list()}


class IndexingTest(MyVideosCase):
    def test_upload_is_indexed_and_becomes_ready(self):
        name = self.add()
        self.assertEqual(self.statuses(), {name: "queued"})
        self.work()
        self.assertEqual(self.statuses(), {name: "ready"})
        self.assertEqual([(m["video_name"], m["time"]) for m in self.index.metadata],
                         [("manual_uploads/clip.avi", t) for t in (0.0, 1.0, 2.0)])
        self.assertEqual(self.manager.ready_videos([name]), ["manual_uploads/clip.avi"])

    def test_a_file_copied_into_the_folder_is_indexed_once_it_stops_growing(self):
        data, path = video_bytes(), os.path.join(self.folder, "Copied by hand.avi")
        for size in (1000, 2000, len(data)):
            with open(path, "wb") as f:
                f.write(data[:size])
            self.assertFalse(self.manager.work_once())
        self.assertTrue(self.manager.work_once())
        self.assertEqual(self.statuses(), {"Copied by hand.avi": "ready"})

    def test_same_name_keeps_both(self):
        self.assertEqual([self.add(), self.add(), self.add("CLIP.avi")], ["clip.avi", "clip (2).avi", "CLIP (3).avi"])

    def test_unsafe_names(self):
        self.assertEqual(self.add("..\\..\\a/b/wh?at.avi"), "wh_at.avi")
        self.assertEqual(self.add("con.avi"), "_con.avi")
        for bad in ("notes.txt", "", ".avi", "x.mp4.exe"):
            with self.assertRaises(mu.UploadError):
                self.add(bad)
        self.assertEqual(os.listdir(self.tmp).count("wh_at.avi"), 0)

    def test_interrupted_upload_leaves_nothing(self):
        with self.assertRaises(mu.UploadError):
            self.manager.save("a.avi", io.BytesIO(b"123"), 10)
        self.assertEqual(os.listdir(self.folder), [])

    def test_unreadable_video_fails_and_can_be_retried(self):
        self.add("bad.avi", b"this is not a video" * 100)
        self.work()
        self.assertEqual(self.statuses(), {"bad.avi": "failed"})
        with self.assertRaises(mu.UploadError):
            self.manager.ready_videos(["bad.avi"])
        self.manager.retry("bad.avi")
        self.assertEqual(self.statuses(), {"bad.avi": "queued"})

    def test_plate_problem_does_not_block_photo_search(self):
        self.scan.side_effect = RuntimeError("no model")
        self.add()
        self.work()
        video = self.manager.list()[0]
        self.assertEqual(video["status"], "ready")
        self.assertIn("no model", video["note"])

    def test_interrupted_indexing_starts_again_after_a_restart(self):
        self.add()
        self.manager._set("clip.avi", status="indexing")
        manager = mu.ManualUploads(self.engine, self.conn, self.index)
        manager.prepare()
        self.assertEqual(manager.list()[0]["status"], "queued")

    def test_delete_removes_file_vectors_and_plates_but_keeps_positions(self):
        self.add("a.avi")
        self.add("b.avi")
        self.work()
        self.manager.delete("a.avi")
        self.assertEqual(self.statuses(), {"b.avi": "ready"})
        self.manager.work_once()
        self.assertEqual(os.listdir(self.folder), ["b.avi"])
        self.assertEqual([m["video_name"] for m in self.index.metadata], [""] * 3 + ["manual_uploads/b.avi"] * 3)
        self.assertEqual(self.index.type_counts(), {"car": 3})
        self.assertEqual(list(pr.load_sightings(["manual_uploads/a.avi", "manual_uploads/b.avi"])),
                         ["manual_uploads/b.avi"])
        self.manager.prepare()
        self.assertEqual((self.index.total(), len(self.index.metadata)), (3, 3))

    def test_delete_while_indexing(self):
        self.add()

        def deleted_meanwhile(*a, **k):
            self.manager.delete("clip.avi")
            return []
        self.engine.extract_targets.side_effect = deleted_meanwhile
        self.work()
        self.manager.work_once()
        self.assertEqual((self.manager.list(), os.listdir(self.folder)), ([], []))


class SearchTest(MyVideosCase):
    """A CCTV video and an uploaded one, with the same file name and the same contents."""

    def setUp(self):
        super().setUp()
        self.add("clip.avi")
        self.work()
        self.index.add_vectors([emb(1)], [{"video_name": "clip.avi", "video_path": "", "google_drive_file_id": "id",
                                           "time": 1.0, "bbox": [0, 0, 9, 9], "type": "car"}])
        pr.save_sightings("clip.avi", SIGHTING)
        self.conn.execute("INSERT INTO queries (query_id, stored_status) VALUES ('q', 'searching')")
        self.saved = []
        drive = MagicMock()
        drive.is_configured.return_value = False
        for name, value in [("gdrive_storage", drive), ("_cut_evidence", lambda *a: ("f.jpg", "c.mp4")),
                            ("db_add_detection", lambda c, **k: self.saved.append(k)),
                            ("db_get_recording_by_filename", lambda c, n: None),
                            ("save_matched_frame", self.record("frame")),
                            ("save_clip_from_stored_video", self.record("clip"))]:
            p = patch.object(ss, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.engine.verify_vehicle_target_match.return_value = (True, "", "unreadable", 1.0, "")
        self.engine.vehicle_threshold = 0.5
        self.engine.vehicle_dino_min = 0.8
        self.engine.enable_lpr = False

    def record(self, kind):
        self.calls = {}

        def call(*a, **k):
            self.calls[kind] = k
            return kind
        return call

    def found(self):
        return [d["video_name"] for d in self.saved]

    def test_plate_search_stays_in_its_source(self):
        ss.search_stored_by_plate(self.engine, self.conn, "q", "KA05MN1234", self.index)
        self.assertEqual(self.found(), ["clip.avi"])
        self.saved.clear()
        ss.search_stored_by_plate(self.engine, self.conn, "q", "KA05MN1234", self.index,
                                  manual_videos=["manual_uploads/clip.avi"])
        self.assertEqual(self.found(), ["manual_uploads/clip.avi"])
        self.assertEqual((self.saved[0]["detection_date"], self.saved[0]["timestamp_sec"]), (None, 2.0))

    def test_plate_search_in_a_video_without_faces_or_vehicles(self):
        pr.save_sightings("manual_uploads/empty.avi", SIGHTING)
        ss.search_stored_by_plate(self.engine, self.conn, "q", "KA05MN1234", self.index,
                                  manual_videos=["manual_uploads/empty.avi"])
        self.assertEqual(self.found(), ["manual_uploads/empty.avi"])

    def test_photo_search_in_my_videos(self):
        target = {"type": "car", "emb": emb_like(1, 1), "thresh": 0.5}
        ss.search_stored_videos(self.engine, self.conn, "q", [target], self.index,
                                manual_videos=["manual_uploads/clip.avi"])
        self.assertEqual(self.found(), ["manual_uploads/clip.avi"])
        self.assertIsNotNone(self.calls["frame"]["video_time"])
        self.assertTrue(self.calls["clip"]["show_video_time"])

    def photo_search(self, vectors, photo, plate=""):
        """Searches for a photo in shop.avi, which contains the vehicles [(time, box, vector)]. Returns the note."""
        name = "manual_uploads/shop.avi"
        path = self.manager.save("shop.avi", io.BytesIO(video_bytes()), len(video_bytes()))
        self.assertEqual(path, "shop.avi")
        self.index.add_vectors([v for _, _, v in vectors],
                               [{"video_name": name, "video_path": "", "time": t, "bbox": b, "type": "motorcycle"}
                                for t, b, _ in vectors])
        target = {"type": "motorcycle", "emb": photo, "thresh": 0.48, "plate_text": plate}
        ss.search_stored_videos(self.engine, self.conn, "q", [target], self.index, manual_videos=[name])
        return ss._search_info["q"]["note"]

    def test_the_plate_in_the_photo_finds_a_vehicle_seen_from_another_side(self):
        pr.save_sightings("manual_uploads/shop.avi", SIGHTING)
        vectors = [(2.0, [0, 0, 60, 60], emb_like(0.5, 0.2))]
        note = self.photo_search(vectors, emb_like(1, 1), "KA05MN1234")
        self.assertEqual([(d["plate_text"], d["plate_status"], d["timestamp_sec"]) for d in self.saved],
                         [("KA05MN1234", "verified", 2.0)])
        self.assertIn("was found", note)

    def test_only_unusually_similar_looks_raise_the_confidence(self):
        self.assertAlmostEqual(ss._plate_confidence(0.7, 0.41, 0.48), 0.7)
        self.assertGreater(ss._plate_confidence(0.7, 0.9, 0.48), 0.9)

    def test_every_vehicle_of_a_video_that_looks_the_same_is_checked(self):
        same = emb_like(0.95, 0.9)
        self.photo_search([(0.0, [0, 0, 60, 60], same), (1.0, [0, 0, 60, 60], same), (9.0, [300, 0, 360, 60], same)],
                          emb_like(1, 1))
        self.assertEqual([d["timestamp_sec"] for d in self.saved], [0.0, 9.0])

    def test_a_vehicle_with_another_plate_is_not_a_match(self):
        other = [[{"time": 2.0, "bbox": [20, 40, 40, 50], "texts": ["KA05MN1234", "KA05MN1234"]}]]
        pr.save_sightings("manual_uploads/shop.avi", other)
        self.photo_search([(2.0, [0, 0, 60, 60], emb_like(1, 1))], emb_like(1, 1), "AP39AB1234")
        self.assertEqual(self.saved, [])

    def test_without_a_match_the_most_similar_vehicles_are_shown(self):
        note = self.photo_search([(0.0, [0, 0, 60, 60], emb_like(0.62, 0.0)),   # not exactly on the 0.30 limit: the index stores float16
                                  (9.0, [300, 0, 360, 60], emb_like(0.55, 0.4))], emb_like(1, 1))
        self.assertEqual(self.saved, [])
        self.assertEqual([e["timestamp_sec"] for e in ss._near_misses["q"]], [9.0, 0.0])
        self.assertIn("No number plate could be read", note)

    def test_drive_search_leaves_uploads_out(self):
        metadata = self.index.metadata_snapshot()
        cctv = {len(metadata) - 1}
        self.assertEqual(ss._compute_allowed(self.conn, metadata, None), cctv)
        any_hour = {"days": None, "hour_from": None, "hour_to": None}
        with patch.object(ss, "_video_datetime", lambda *a: ss.datetime(2026, 1, 1)):
            self.assertEqual(ss._compute_allowed(self.conn, metadata, any_hour), cctv)

    def test_date_is_shown_when_the_file_name_has_one(self):
        when = ss.datetime(2026, 8, 26, 11, 15, 25)
        self.assertEqual(ss._event_labels("manual_uploads/VID_20260826_111523.mp4", when), ("2026-08-26", "11:15:25"))
        self.assertEqual(ss._event_labels("manual_uploads/shop.mp4", when), (None, None))


class RoutesTest(MyVideosCase):
    def setUp(self):
        super().setUp()
        self.client = create_app(self.engine, self.conn, MagicMock(), self.manager).test_client()

    def test_upload_list_delete(self):
        res = self.client.post("/api/manual-videos?name=My%20clip.avi", data=video_bytes(),
                               content_type="application/octet-stream")
        self.assertEqual(res.get_json(), {"ok": True, "name": "My clip.avi"})
        self.assertEqual([v["name"] for v in self.client.get("/api/manual-videos").get_json()["videos"]], ["My clip.avi"])
        self.assertTrue(self.client.post("/api/manual-videos/delete", json={"name": "My clip.avi"}).get_json()["ok"])
        self.assertEqual(self.client.get("/api/manual-videos").get_json()["videos"], [])
        self.assertEqual(self.client.post("/api/manual-videos/delete", json={"name": "../x.avi"}).status_code, 400)
        self.assertEqual(self.client.post("/api/manual-videos?name=a.txt", data=b"1").status_code, 400)

    def test_search_needs_a_ready_video(self):
        self.add()
        for names in ([], ["clip.avi"], ["other.avi"]):
            res = self.client.post("/upload", data={"search_source": "manual", "plate_only": "1",
                                                    "query_plate_text": "KA05MN1234", "manual_videos": json.dumps(names)})
            self.assertEqual(res.status_code, 400, names)

    def test_a_my_videos_search_cannot_be_switched(self):
        self.conn.execute("INSERT INTO queries VALUES ('m', 'no_match', 'manual', '', '')")
        self.assertEqual(self.client.post("/api/query/m/mode", json={"mode": "both"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
