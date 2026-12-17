"""Tests of the plate-only search: python test_plate_search.py"""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

import backend.plate_reader as pr
import backend.search_stored as ss


def vec(video, t=1.0, bbox=(0, 0, 120, 80), vtype="car"):
    return {"video_name": video, "google_drive_file_id": "fid_" + video, "time": t, "bbox": list(bbox), "type": vtype}


def moment(t, *texts, box=(50, 40, 90, 60)):
    return {"time": t, "bbox": list(box), "texts": list(texts)}


SIGHTINGS = {
    "A.mp4": [[moment(10.0, "KA05MN1Z3", "KA05MN123"), moment(10.4, "KA05MN1234")], [moment(100.0, "KA05MN1234")]],
    "B.mp4": [[moment(5.0, "TN09XY9999")], [moment(50.0, "KA05MN1284", "KA05MN1284", "KA05MN128")]],
}


class PlateSearchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = patch.object(pr, "PLATE_READS_DB", os.path.join(self.tmp, "plates.db"))
        p.start()
        self.addCleanup(p.stop)

    def search(self, plate, metadata=None, qid="q", path=None, scan=None, problem=None, status="searching"):
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE queries (query_id TEXT, stored_status TEXT)")
        conn.execute("INSERT INTO queries VALUES (?, ?)", (qid, status))
        index, saved = MagicMock(), []
        index.metadata_snapshot.return_value = metadata or [vec("A.mp4"), vec("B.mp4", vtype="person")]
        self.scan = scan or MagicMock(side_effect=AssertionError("the video must not be read again"))
        with patch.object(ss, "_video_file", lambda *a: path), \
             patch.object(ss, "scan_video", self.scan), \
             patch.object(ss, "plate_reader_problem", lambda: problem), \
             patch.object(ss, "_cut_evidence", lambda *a: ("frame.jpg", "clip.mp4")), \
             patch.object(ss, "db_add_detection", lambda c, **k: saved.append(k)), \
             patch.object(ss, "db_get_recording_by_filename", lambda c, n: None), \
             patch.object(ss, "get_video_start_time", lambda *a, **k: datetime(2026, 11, 5, 12, 0, 0)):
            count = ss.search_stored_by_plate(MagicMock(), conn, qid, plate, index)
        self.assertEqual(count, len(saved))
        return saved, ss.get_search_info(qid)["note"]

    def save_all(self):
        for name, sightings in SIGHTINGS.items():
            pr.save_sightings(name, sightings)


class SavedPlatesTest(PlateSearchCase):
    def test_number_read_right_several_times_is_enough(self):
        """Real readings of AP31BH8634, a two-line plate whose small upper line was misread."""
        sighting = [moment(16.0, "80AB884", "BAX8634"), moment(16.2, "A388634", "H11A8634"), moment(16.4, "BHH8634")]
        self.assertEqual(pr.compare_with_sighting("AP31BH8634", sighting)[0], True)
        self.assertEqual(pr.compare_with_sighting("AP31BH8635", sighting)[0], False)
        self.assertEqual(pr.compare_with_sighting("AP31BH8634", sighting[1:2])[0], False)   # one moment only

    def test_finds_saved_plates_without_opening_a_video(self):
        self.save_all()
        saved, _ = self.search("ka05mn1234")
        self.assertEqual([(s["video_name"], s["timestamp_sec"], s["plate_status"]) for s in saved],
                         [("A.mp4", 10.4, "verified"), ("A.mp4", 100.0, "verified"), ("B.mp4", 50.0, "partial")])
        self.scan.assert_not_called()

    def test_other_plates_are_not_reported_but_the_closest_are_named(self):
        self.save_all()
        saved, note = self.search("ZZ99ZZ7777")
        self.assertEqual(saved, [])
        self.assertIn("Closest readings:", note)

    def test_a_piece_of_a_plate_is_not_a_match(self):
        pr.save_sightings("A.mp4", [[moment(1.0, "KA05M")], [moment(9.0, "N1234")]])
        pr.save_sightings("B.mp4", [])
        self.assertEqual(self.search("KA05MN1234")[0], [])

    def test_empty_plate_does_nothing(self):
        self.assertEqual(self.search("  ")[0], [])

    def test_the_type_comes_from_the_indexed_vehicle_or_is_general(self):
        self.save_all()
        saved, _ = self.search("KA05MN1234", [vec("A.mp4", 10.0, vtype="motorcycle"), vec("B.mp4", 5.0)])
        self.assertEqual([s["target_type"] for s in saved], ["motorcycle", "vehicle", "vehicle"])


class UnreadVideoTest(PlateSearchCase):
    def test_an_unread_video_is_read_once(self):
        scan = MagicMock(return_value=SIGHTINGS["A.mp4"])
        saved, _ = self.search("KA05MN1234", [vec("A.mp4")], path="a", scan=scan)
        self.assertEqual((len(saved), scan.call_count), (2, 1))
        saved, _ = self.search("KA05MN1234", [vec("A.mp4")])   # fails if it is read again
        self.assertEqual(len(saved), 2)

    def test_a_failed_video_is_reported_and_tried_again_later(self):
        saved, note = self.search("KA05MN1234", [vec("A.mp4")], path="a", scan=MagicMock(side_effect=RuntimeError("x")))
        self.assertEqual(saved, [])
        self.assertIn("incomplete", note)
        self.assertEqual(pr.load_sightings(["A.mp4"]), {})

    def test_a_missing_reader_is_explained(self):
        _, note = self.search("KA05MN1234", [vec("A.mp4")], problem="Run: pip install x")
        self.assertIn("pip install x", note)

    def test_a_canceled_search_saves_nothing(self):
        saved, _ = self.search("KA05MN1234", [vec("A.mp4")], path="a", status="disabled")
        self.assertEqual((saved, pr.load_sightings(["A.mp4"])), ([], {}))


class ScanTest(PlateSearchCase):
    def video(self):
        path = os.path.join(self.tmp, "v.avi")
        w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (640, 360))
        for k in range(60):
            frame = np.full((360, 640, 3), 90, dtype=np.uint8)
            if 20 <= k < 40:
                cv2.rectangle(frame, (k * 10, 150), (k * 10 + 150, 300), (255, 255, 255), -1)
            w.write(frame)
        w.release()
        return path

    def test_a_plate_is_read_while_indexing_even_without_an_indexed_vehicle(self):
        path = self.video()
        with patch.object(pr, "_load_models", lambda: None), \
             patch.object(pr, "_find_plates", lambda f, tiles: [[10, 10, 90, 40]] if f.max() > 200 else []), \
             patch.object(pr, "_read_plate", lambda f, box: ["KA05MN1234"]):
            pr.read_plates_after_indexing("v.avi", path)
        os.remove(path)   # fails on Windows if the video was left open
        sightings = pr.load_sightings(["v.avi"])["v.avi"]
        self.assertEqual(len(sightings), 1)
        self.assertLessEqual(len(sightings[0]), pr.PARKED_READS)   # it does not move, so it is not read every time
        self.assertEqual(len(self.search("KA05MN1234", [vec("v.avi", vtype="person")])[0]), 1)

    def test_a_problem_does_not_stop_indexing_and_is_not_saved(self):
        with patch.object(pr, "_load_models", lambda: None):
            pr.read_plates_after_indexing("x.avi", "missing.avi")
        self.assertEqual(pr.load_sightings(["x.avi"]), {})


class DownloadResumeTest(unittest.TestCase):
    def test_a_stalled_download_continues_where_it_stopped(self):
        import requests
        import backend.services.drive.storage as st
        data, ranges = bytes(range(256)) * 10, []

        class Response:
            def __init__(self, start):
                self.start, self.status_code, self.text = start, 206 if start else 200, ""
                self.headers = {"Content-Length": str(len(data) - start)}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def iter_content(self, chunk_size):
                yield data[self.start:self.start + 1000]
                if self.start + 1000 < len(data):
                    raise requests.exceptions.ReadTimeout("stalled")

        def get(url, headers, **kw):
            ranges.append(headers.get("Range"))
            return Response(int(headers["Range"][6:-1]) if "Range" in headers else 0)

        drive = MagicMock(DRIVE_API_BASE="https://example.invalid")
        drive._get_auth_headers.return_value = {}
        dest = os.path.join(tempfile.mkdtemp(), "v.avi")
        with patch.object(st.requests, "get", get), patch.object(st.time, "sleep", lambda s: None):
            st.DriveStorageMixin.download_file(drive, "fid", dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(ranges, [None, "bytes=1000-", "bytes=2000-"])


class VideoDownloadTest(unittest.TestCase):
    def test_a_short_network_failure_is_retried_and_a_lasting_one_gives_up(self):
        tmp, calls = tempfile.mkdtemp(), []

        def flaky(file_id, dest, timeout=60):
            calls.append(file_id)
            if file_id == "bad" or len(calls) < 3:
                raise RuntimeError("no network")
            open(dest, "w").close()

        drive = MagicMock()
        drive.download_file.side_effect = flaky
        with patch.object(ss, "gdrive_storage", drive), patch.object(ss, "TEMP_DOWNLOADS_DIR", tmp), \
             patch.object(ss.time, "sleep", lambda s: None):
            cache = {}
            self.assertTrue(os.path.exists(ss._downloaded_video("ok.avi", "good", cache)))
            calls.clear()
            self.assertIsNone(ss._downloaded_video("bad.avi", "bad", cache))
            self.assertIsNone(ss._downloaded_video("bad.avi", "bad", cache))
            self.assertEqual(len(calls), ss._DOWNLOAD_ATTEMPTS)
            ss._cleanup_cache(cache)
        self.assertEqual(os.listdir(tmp), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
