import os
import pickle
import shutil
import tempfile
import unittest

import faiss
import numpy as np

from backend.index_manager import IndexManager


def unit_vectors(n, seed=0):
    v = np.random.default_rng(seed).standard_normal((n, 512)).astype("float32")
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def is_flat32(index):
    """Searches run on a float32 copy in memory: this faiss build searches float16 about 7 times slower."""
    return type(index) is faiss.IndexFlatIP


def is_fp16(index):
    return (isinstance(index, faiss.IndexScalarQuantizer)
            and index.sq.qtype == faiss.ScalarQuantizer.QT_fp16
            and index.metric_type == faiss.METRIC_INNER_PRODUCT)


class Fp16IndexTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def meta(self, n, video="a.mp4"):
        return [{"video_name": video, "type": "car", "time": float(i)} for i in range(n)]

    def write_old_float32_index(self, vectors):
        old = faiss.IndexFlatIP(512)
        old.add(vectors)
        faiss.write_index(old, os.path.join(self.dir, "targets.index"))
        with open(os.path.join(self.dir, "metadata.pkl"), "wb") as f:
            pickle.dump(self.meta(len(vectors)), f)

    def backups(self):
        return [d for d in os.listdir(self.dir) if d.startswith("backup_before_fp16")]

    def test_a_new_index_is_stored_as_float16(self):
        m = IndexManager(index_dir=self.dir)
        m.add_vectors(list(unit_vectors(10)), self.meta(10))
        self.assertTrue(is_flat32(m.index))
        self.assertTrue(is_fp16(faiss.read_index(os.path.join(self.dir, "targets.index"))))

    def test_an_old_float32_index_is_converted_once_with_a_backup(self):
        v = unit_vectors(200)
        self.write_old_float32_index(v)
        m = IndexManager(index_dir=self.dir)
        self.assertTrue(is_flat32(m.index))
        self.assertEqual(m.total(), 200)
        self.assertEqual(len(m.metadata_snapshot()), 200)
        self.assertEqual(len(self.backups()), 1)
        backup = os.path.join(self.dir, self.backups()[0])
        self.assertIsInstance(faiss.read_index(os.path.join(backup, "targets.index")), faiss.IndexFlatIP)
        self.assertTrue(os.path.exists(os.path.join(backup, "metadata.pkl")))
        self.assertTrue(is_fp16(faiss.read_index(os.path.join(self.dir, "targets.index"))))
        again = IndexManager(index_dir=self.dir)
        self.assertEqual(len(self.backups()), 1)
        self.assertTrue(is_flat32(again.index))
        self.assertEqual(again.total(), 200)

    def test_search_results_match_float32(self):
        v = unit_vectors(500)
        self.write_old_float32_index(v)
        flat = faiss.IndexFlatIP(512)
        flat.add(v)
        m = IndexManager(index_dir=self.dir)
        q = unit_vectors(20, seed=1)
        d16, i16 = m.search(q, 5)
        d32, i32 = flat.search(q, 5)
        np.testing.assert_array_equal(i16[:, 0], i32[:, 0])
        np.testing.assert_allclose(d16, d32, atol=2e-3)

    def test_removing_vectors_keeps_index_and_metadata_in_step(self):
        m = IndexManager(index_dir=self.dir)
        v = unit_vectors(30)
        m.add_vectors(list(v[:10]), self.meta(10, "a.mp4"))
        m.add_vectors(list(v[10:20]), self.meta(10, "b.mp4"))
        m.replace_video_vectors("a.mp4", {"car"}, list(v[20:25]), self.meta(5, "a.mp4"))
        self.assertEqual(m.total(), 15)
        m.forget_video("b.mp4")
        self.assertEqual(m.purge_forgotten(), 10)
        self.assertEqual(m.total(), 5)
        _, ids = m.search(v[22:23], 1)
        self.assertEqual(m.metadata_snapshot()[ids[0][0]]["video_name"], "a.mp4")
        self.assertTrue(is_flat32(m.index))
        self.assertTrue(is_fp16(faiss.read_index(os.path.join(self.dir, "targets.index"))))
        reloaded = IndexManager(index_dir=self.dir)
        _, ids = reloaded.search(v[22:23], 1)
        self.assertEqual(reloaded.metadata_snapshot()[ids[0][0]]["video_name"], "a.mp4")


if __name__ == "__main__":
    unittest.main()
