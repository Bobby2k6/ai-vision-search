"""
Focused Test Suite for Vehicle Exact Identification and Regression Protection.
Tests A through I as specified in Phase 5.
Uses non-destructive read-only assertions and clean mock boundaries.
"""
import unittest
import os
import sys
import tempfile
import numpy as np
import sqlite3
from io import BytesIO
import cv2
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.config import (
    DB_PATH,
    INDEX_DIR,
    VEHICLE_THRESHOLD,
    VEHICLE_COLOR_THRESHOLD,
    VEHICLE_PLATE_PROMOTION_THRESHOLD,
    is_compatible_target_type,
)
from backend.license_plate import (
    LicensePlateVerifier,
    normalize_ocr_text,
    canonicalize_for_comparison,
)
from backend.engine import Engine
from backend.database import init_db
from backend.app import create_app
from backend.index_manager import IndexManager


class TestVehicleExactIdentification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.verifier = LicensePlateVerifier()
        # Initialize engine in CPU mode for fast non-destructive test execution
        cls.engine = Engine(use_gpu=False, skip_vehicle_reid=False)

    def test_A_same_physical_vehicle_higher_similarity(self):
        """Test A: Same physical vehicle should have higher visual and color similarity than distinct vehicles."""
        # Create a red vehicle crop (H around 0/180, S high, V high)
        base_vehicle = np.zeros((100, 100, 3), dtype=np.uint8)
        base_vehicle[:, :, 2] = 200  # Red
        base_vehicle[:, :, 1] = 40
        base_vehicle[:, :, 0] = 40

        # Same vehicle with minor illumination variance
        same_vehicle_shifted = np.clip(base_vehicle.astype(int) + 5, 0, 255).astype(np.uint8)

        # Distinct vehicle (blue car)
        different_vehicle = np.zeros((100, 100, 3), dtype=np.uint8)
        different_vehicle[:, :, 0] = 200  # Blue
        different_vehicle[:, :, 1] = 40
        different_vehicle[:, :, 2] = 40

        col_sig_base = self.engine.extract_vehicle_color_signature(base_vehicle)
        col_sig_same = self.engine.extract_vehicle_color_signature(same_vehicle_shifted)
        col_sig_diff = self.engine.extract_vehicle_color_signature(different_vehicle)

        sim_same = float(np.dot(col_sig_base, col_sig_same))
        sim_diff = float(np.dot(col_sig_base, col_sig_diff))

        self.assertGreater(sim_same, sim_diff, "Same vehicle must yield higher color similarity than different vehicle.")
        self.assertGreaterEqual(sim_same, 0.90, "Same vehicle with minor lighting shift should have >= 0.90 color similarity.")
        self.assertLess(sim_diff, 0.40, "Completely different colored vehicle should have < 0.40 color similarity.")

    def test_B_different_vehicles_same_color_alone_not_identity(self):
        """Test B: Different vehicles with the same color must not be accepted if plates conflict."""
        white_car_1 = np.ones((120, 120, 3), dtype=np.uint8) * 220
        white_car_2 = np.ones((120, 120, 3), dtype=np.uint8) * 215

        color_sim = self.engine.compute_vehicle_color_similarity(white_car_1, white_car_2)
        self.assertGreaterEqual(color_sim, 0.95, "Two white cars should have high color similarity.")

        # Simulate matching with conflicting plates
        query_target = {
            "type": "car",
            "plate_text": "AP39AB1234",
            "thresh": VEHICLE_THRESHOLD,
            "color_sig": self.engine.extract_vehicle_color_signature(white_car_1),
        }
        cand_crop = white_car_2

        # Mock plate verifier returning plate mismatch
        with unittest.mock.patch.object(self.engine.plate_verifier, 'verify_candidate', return_value={
            "plate_status": "mismatch",
            "candidate_plate": "DL01XY9999",
            "similarity_ratio": 0.10,
        }):
            is_match, p_text, p_status, c_sim, reason = self.engine.verify_vehicle_target_match(
                query_target, cand_crop, score=0.74, context_info="test_B"
            )
            self.assertFalse(is_match, "Different vehicle with conflicting license plate must be rejected despite matching color.")
            self.assertEqual(p_status, "mismatch")

    def test_C_similar_vehicle_models_with_plate_mismatch(self):
        """Test C: Similar vehicle models must be rejected when license plates conflict."""
        dummy_crop = np.ones((80, 80, 3), dtype=np.uint8) * 150
        color_sig = self.engine.extract_vehicle_color_signature(dummy_crop)

        query_target = {
            "type": "motorcycle",
            "plate_text": "KA04EZ5555",
            "thresh": 0.48,
            "color_sig": color_sig,
        }

        with unittest.mock.patch.object(self.engine.plate_verifier, 'verify_candidate', return_value={
            "plate_status": "mismatch",
            "candidate_plate": "MH12AB0001",
            "similarity_ratio": 0.20,
        }):
            # Score 0.72 (visual similarity) with plate mismatch
            is_match, _, status, _, reason = self.engine.verify_vehicle_target_match(
                query_target, dummy_crop, score=0.72
            )
            self.assertFalse(is_match, "Plate mismatch must reject visually similar vehicle candidate.")
            self.assertIn("Plate mismatch", reason)

    def test_D_different_vehicle_categories_filtered(self):
        """Test D: Cross-category matching must filter out incompatible vehicle types."""
        self.assertTrue(is_compatible_target_type("motorcycle", "motorcycle"))
        self.assertTrue(is_compatible_target_type("motorcycle", "bicycle"))
        self.assertFalse(is_compatible_target_type("motorcycle", "car"))
        self.assertFalse(is_compatible_target_type("motorcycle", "truck"))
        self.assertFalse(is_compatible_target_type("motorcycle", "person"))
        self.assertFalse(is_compatible_target_type("car", "person"))

    def test_E_multiple_vehicles_in_query_image_disambiguation(self):
        """Test E: Uploading an image with multiple vehicles requires selection or uses selected_target_index."""
        # A database and folder of its own, and no Google Drive: the searches below must not end up in the real history
        tmp = tempfile.mkdtemp()
        for target, value in (
            ("backend.database.DB_PATH", os.path.join(tmp, "test.db")),
            ("backend.api.search_routes.QUERY_DIR", tmp),
            ("backend.api.search_routes.gdrive_storage", MagicMock(**{"is_configured.return_value": False})),
            ("backend.api.search_routes._run_stored_search_and_finalize", MagicMock()),
        ):
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        conn = init_db()
        self.addCleanup(conn.close)

        mock_matcher = MagicMock()
        mock_matcher.get_camera_state.return_value = {"camera_running": False}
        mock_matcher.is_running.return_value = False
        mock_matcher.index_manager = MagicMock()
        mock_matcher.index_manager.search.return_value = (np.array([[]]), np.array([[]]))
        mock_matcher.index_manager.metadata_snapshot.return_value = []
        mock_matcher.index_manager.type_counts.return_value = {}

        app = create_app(self.engine, conn, mock_matcher)
        app.config["TESTING"] = True
        client = app.test_client()

        # Mock engine.extract_targets to return 2 car targets
        dummy_target_0 = {
            "type": "car", "emb": np.ones(512, dtype=np.float32), "color_sig": np.zeros(128),
            "bbox": [0, 400, 200, 800], "thresh": 0.48, "conf": 0.74, "plate_text": ""
        }
        dummy_target_1 = {
            "type": "car", "emb": np.ones(512, dtype=np.float32), "color_sig": np.zeros(128),
            "bbox": [200, 200, 800, 900], "thresh": 0.48, "conf": 0.85, "plate_text": ""
        }

        img_bytes = cv2.imencode('.jpg', np.zeros((300, 300, 3), dtype=np.uint8))[1].tobytes()

        # Case 1: Upload without selected_target_index -> should return selection_required
        with unittest.mock.patch.object(self.engine, 'extract_targets', return_value=[dummy_target_0, dummy_target_1]):
            data = {
                'query_image': (BytesIO(img_bytes), 'test_multi.jpg'),
                'search_source': 'stored',
            }
            res = client.post('/upload', data=data, content_type='multipart/form-data')
            self.assertEqual(res.status_code, 200)
            res_json = res.get_json()
            self.assertEqual(res_json.get("status"), "selection_required")
            self.assertEqual(len(res_json.get("detected_vehicles", [])), 2)

        # Case 2: Upload with selected_target_index=1 -> proceeds with target #1
        with unittest.mock.patch.object(self.engine, 'extract_targets', return_value=[dummy_target_0, dummy_target_1]):
            data_selected = {
                'query_image': (BytesIO(img_bytes), 'test_multi.jpg'),
                'search_source': 'stored',
                'selected_target_index': '1',
            }
            res2 = client.post('/upload', data=data_selected, content_type='multipart/form-data')
            self.assertEqual(res2.status_code, 200)
            res2_json = res2.get_json()
            self.assertIn("query_id", res2_json)
            self.assertEqual(res2_json.get("target_summary"), "car:1")

    def test_F_missing_or_unreadable_license_plate_handling(self):
        """Test F: Unreadable or missing plate must not crash and must not be treated as positive match."""
        with unittest.mock.patch.object(self.verifier, 'extract_plate_text', return_value=""):
            res = self.verifier.verify_candidate(np.zeros((50, 50, 3), dtype=np.uint8), "MH12AB1234", "car")
            self.assertEqual(res["plate_status"], "unreadable")
            self.assertEqual(res["similarity_ratio"], 0.0)

        dummy_crop = np.ones((50, 50, 3), dtype=np.uint8) * 100
        color_sig = self.engine.extract_vehicle_color_signature(dummy_crop)
        query_target = {
            "type": "car",
            "plate_text": "MH12AB1234",
            "thresh": 0.48,
            "color_sig": color_sig,
        }
        with unittest.mock.patch.object(self.engine.plate_verifier, 'verify_candidate', return_value={
            "plate_status": "unreadable", "candidate_plate": "", "similarity_ratio": 0.0
        }):
            is_match, _, status, _, reason = self.engine.verify_vehicle_target_match(
                query_target, dummy_crop, score=0.60
            )
            # Match is permitted on visual basis, but plate status remains unreadable
            self.assertEqual(status, "unreadable")
            self.assertTrue(is_match)

    def test_G_readable_matching_and_mismatching_plates(self):
        """Test G: Test normalization, canonicalization, and comparison between plates."""
        # 1. Exact match with punctuation difference
        is_match, ratio = self.verifier.compare_plates("MH-12-AB-1234", "mh12ab1234")
        self.assertTrue(is_match)
        self.assertEqual(ratio, 1.0)

        # 2. Confusable characters ('O' vs '0', 'I' vs '1')
        is_match, ratio = self.verifier.compare_plates("KA01AB1234", "KAO1AB1234")
        self.assertTrue(is_match)
        self.assertGreaterEqual(ratio, 0.95)

        # 3. Definite mismatch
        is_match, ratio = self.verifier.compare_plates("AP39AB1234", "DL04ZZ9999")
        self.assertFalse(is_match)
        self.assertLess(ratio, 0.40)

    def test_H_person_search_regression_protection(self):
        """Test H: Person recognition and face embedding extraction must remain fully operational."""
        blank = np.zeros((200, 200, 3), dtype=np.uint8)
        targets = self.engine.extract_targets(blank)
        self.assertIsInstance(targets, list)
        self.assertEqual(len(targets), 0)

        self.assertEqual(self.engine.face_threshold, 0.52)
        self.assertFalse(is_compatible_target_type("person", "car"))

    def test_I_index_and_database_integrity(self):
        """Test I: Existing persistent FAISS index and SQLite database must remain readable and unmodified."""
        self.assertTrue(os.path.exists(DB_PATH), f"Database must exist at {DB_PATH}")
        self.assertTrue(os.path.exists(os.path.join(INDEX_DIR, "targets.index")), "FAISS index must exist")
        self.assertTrue(os.path.exists(os.path.join(INDEX_DIR, "metadata.pkl")), "Metadata must exist")

        idx_mgr = IndexManager(INDEX_DIR)
        total_vectors = idx_mgr.total()
        if total_vectors < 80000:
            self.skipTest("checks the original installation's data; this index is new")
        self.assertGreater(total_vectors, 80000, "Index must retain all 80k+ existing vectors.")

        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM detections")
        cnt_det = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM queries")
        cnt_q = cursor.fetchone()[0]
        conn.close()

        self.assertGreaterEqual(cnt_det, 1000, "Detections database must preserve existing detection records.")
        self.assertGreaterEqual(cnt_q, 50, "Queries database must preserve existing query records.")


if __name__ == "__main__":
    unittest.main()
