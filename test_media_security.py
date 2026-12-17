"""
Media routes serve result files only: frames, clips and query photos by bare name from their own folders.
Secret files next to the program (token.json, .env, credentials.json, databases) must never be served.

Uses temporary folders only; the real data folders are never touched.
Run: python -m unittest test_media_security -v
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from flask import Flask

import backend.api.media_routes as media_routes


class MediaSecurityTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="media_sec_")
        self.dirs = {}
        for name in ("queries", "frames", "clips", "dataset", "recordings"):
            self.dirs[name] = os.path.join(self.root, name)
            os.makedirs(self.dirs[name])

        # Files a search result really uses
        self._write("queries", "query_1.jpg", b"\xff\xd8" + b"q" * 500)
        self._write("frames", "frame_7.jpg", b"\xff\xd8" + b"f" * 500)
        self._write("clips", "clip_7.mp4", b"\x00" * 4096)
        self._write("recordings", "REC_20261113_141910.mp4", b"\x00" * 4096)

        # Secrets in the program folder (the server's working folder)
        for secret in ("token.json", ".env", "credentials.json", "detections.db"):
            with open(os.path.join(self.root, secret), "w") as f:
                f.write("SECRET")

        patches = {
            "QUERY_DIR": self.dirs["queries"], "FRAMES_DIR": self.dirs["frames"],
            "CLIPS_DIR": self.dirs["clips"], "DATASET_DIR": self.dirs["dataset"],
            "LIVE_RECORDINGS_DIR": self.dirs["recordings"],
        }
        self.patchers = [mock.patch.object(media_routes, k, v) for k, v in patches.items()]
        # The frame/clip fallbacks would read the real database; keep them out of this test.
        self.patchers.append(mock.patch.object(media_routes, "_create_fallback_evidence_frame", return_value=False))
        for p in self.patchers:
            p.start()

        self.old_cwd = os.getcwd()
        os.chdir(self.root)
        app = Flask(__name__)
        app.register_blueprint(media_routes.media_bp)
        self.client = app.test_client()

    def tearDown(self):
        os.chdir(self.old_cwd)
        for p in self.patchers:
            p.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, folder, name, data):
        with open(os.path.join(self.dirs[folder], name), "wb") as f:
            f.write(data)

    def _get(self, url):
        r = self.client.get(url)
        body = r.get_data()
        r.close()
        return r.status_code, body

    # --- Results keep working (same URLs the page builds) -------------------------------------
    def test_result_files_are_served(self):
        self.assertEqual(self._get("/media/query/query_1.jpg")[0], 200)
        self.assertEqual(self._get("/media/frame/frame_7.jpg")[0], 200)
        self.assertEqual(self._get("/media/clip/clip_7.mp4")[0], 200)
        rec = os.path.join(self.dirs["recordings"], "REC_20261113_141910.mp4")
        self.assertEqual(self._get(f"/media/stored?path={rec}")[0], 200)

    def test_clip_supports_range_requests_for_video_players(self):
        r = self.client.get("/media/clip/clip_7.mp4", headers={"Range": "bytes=0-99"})
        self.assertEqual(r.status_code, 206)
        r.close()

    def test_old_full_path_urls_still_find_results(self):
        # A full path is reduced to its bare name and looked up in the media folder.
        frame = os.path.join(self.dirs["frames"], "frame_7.jpg")
        self.assertEqual(self._get(f"/media/frame/{frame}")[0], 200)

    # --- Secrets are never served -------------------------------------------------------------
    def test_secrets_by_bare_name_are_refused(self):
        for route in ("query", "frame", "clip"):
            for secret in ("token.json", ".env", "credentials.json", "detections.db"):
                status, body = self._get(f"/media/{route}/{secret}")
                self.assertEqual(status, 404, f"/media/{route}/{secret}")
                self.assertNotIn(b"SECRET", body)

    def test_secrets_by_full_or_relative_path_are_refused(self):
        token = os.path.join(self.root, "token.json")
        for url in (f"/media/query/{token}", f"/media/frame/{token}", f"/media/clip/{token}",
                    "/media/query/../token.json", "/media/query/..%2Ftoken.json",
                    "/media/query/..%5Ctoken.json"):
            status, body = self._get(url)
            self.assertNotEqual(status, 200, url)
            self.assertNotIn(b"SECRET", body)

    def test_secret_renamed_with_image_extension_outside_folder_is_refused(self):
        with open(os.path.join(self.root, "stolen.jpg"), "w") as f:
            f.write("SECRET")
        status, body = self._get(f"/media/query/{os.path.join(self.root, 'stolen.jpg')}")
        self.assertEqual(status, 404)
        self.assertNotIn(b"SECRET", body)

    def test_stored_refuses_files_outside_video_folders(self):
        for path in (os.path.join(self.root, "token.json"),
                     os.path.join(self.dirs["recordings"], "..", "token.json"),
                     self.dirs["recordings"] + "_evil" + os.sep + "x.mp4"):
            status, body = self._get(f"/media/stored?path={path}")
            self.assertEqual(status, 403, path)
            self.assertNotIn(b"SECRET", body)

    def test_unknown_frame_name_creates_no_file(self):
        self._get("/media/frame/token.json")
        self.assertFalse(os.path.exists(os.path.join(self.dirs["frames"], "token.json")))


if __name__ == "__main__":
    unittest.main()
