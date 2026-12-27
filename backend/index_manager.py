"""
Thread-safe FAISS Index Manager for Jetson Nano AI Vision Search.
"""
import os
import pickle
import threading
from collections import defaultdict
import numpy as np
from .config import INDEX_DIR


import json

CURRENT_INDEX_VERSION = {
    "version": "2.0-dino70_hsv30",
    "dim": 512,
    "metric": "inner_product",
    "vehicle_reid": {
        "dino_model": "dinov2_vits14",
        "dino_weight": 0.70,
        "color_weight": 0.30,
        "color_bins": 128
    },
    "person_model": "buffalo_l",
    "storage": "float16"
}


def new_index(dim):
    """An empty index that stores each vector as float16: half the size of float32, with the same search results.
    Used only for the file on disk; searches run on a float32 copy, because this faiss build searches float16 slowly."""
    import faiss
    return faiss.IndexScalarQuantizer(dim, faiss.ScalarQuantizer.QT_fp16, faiss.METRIC_INNER_PRODUCT)


def _copy_vectors(source, target):
    for start in range(0, source.ntotal, 50000):
        target.add(source.reconstruct_n(start, min(50000, source.ntotal - start)))
    return target


def to_float16(index):
    """The float16 copy of an index, as it is saved to disk."""
    return _copy_vectors(index, new_index(index.d))


def to_float32(index):
    """The float32 copy of an index, for fast searches in memory."""
    import faiss
    return _copy_vectors(index, faiss.IndexFlatIP(index.d))


def is_float16(index):
    import faiss
    return isinstance(index, faiss.IndexScalarQuantizer) and index.sq.qtype == faiss.ScalarQuantizer.QT_fp16


class IndexManager:
    """
    Thread-safe manager for the FAISS vector index and metadata dictionary.
    Shared concurrently between the Flask request handler (search) and the
    background auto-indexing worker (adding new 5-minute video chunks).
    """

    def __init__(self, index_dir=INDEX_DIR):
        self.index_dir = index_dir
        self.lock = threading.Lock()
        self.index = None
        self.metadata = []
        self._load()

    def _load(self):
        idx_path = os.path.join(self.index_dir, "targets.index")
        meta_path = os.path.join(self.index_dir, "metadata.pkl")
        ver_path = os.path.join(self.index_dir, "index_version.json")
        if os.path.exists(idx_path) and os.path.exists(meta_path):
            import faiss
            with self.lock:
                try:
                    on_disk = faiss.read_index(idx_path)
                    with open(meta_path, "rb") as f:
                        self.metadata = pickle.load(f)
                    
                    # Verify Index Version and Vector Dimensions
                    if os.path.exists(ver_path):
                        try:
                            with open(ver_path, "r") as vf:
                                ver_info = json.load(vf)
                            print(f"[IndexManager] Verified Index Version: {ver_info.get('version')} (dim={ver_info.get('dim', 512)})")
                        except Exception as ve:
                            print(f"[IndexManager] Version info read note: {ve}")
                    else:
                        print(f"[IndexManager] Note: index_version.json not found. Assuming schema version {CURRENT_INDEX_VERSION['version']}.")

                    print(f"[IndexManager] loaded {on_disk.ntotal} vectors from {self.index_dir}")
                    if is_float16(on_disk):
                        self.index = to_float32(on_disk)
                    else:
                        self.index = on_disk
                        self._convert_to_float16_locked()
                except Exception as e:
                    print(f"[IndexManager] WARNING: Corrupted index/metadata detected: {e}")
                    # Safely preserve corrupted file for inspection
                    import time
                    corrupt_suffix = f".corrupted_{int(time.time())}"
                    try:
                        if os.path.exists(idx_path):
                            os.rename(idx_path, idx_path + corrupt_suffix)
                        if os.path.exists(meta_path):
                            os.rename(meta_path, meta_path + corrupt_suffix)
                        print(f"[IndexManager] Moved corrupted index to *{corrupt_suffix} and initialized fresh index.")
                    except Exception as re_err:
                        print(f"[IndexManager] Could not move corrupted index files: {re_err}")
                    self.index = None
                    self.metadata = []
        else:
            print("[IndexManager] no existing index on disk - will auto-index live recordings.")

    def add_vectors(self, embeddings, metadatas):
        """Thread-safe append and persist to disk."""
        if not embeddings:
            return 0
        import faiss
        with self.lock:
            dim = len(embeddings[0])
            if self.index is None:
                self.index = faiss.IndexFlatIP(dim)
            self.index.add(np.array(embeddings).astype("float32"))
            self.metadata.extend(metadatas)
            total = self.index.ntotal
            self._save_locked()
        return total

    def replace_video_vectors(self, video_name, types_to_replace, embeddings, metadatas):
        """
        Removes the vectors of `video_name` whose type is in `types_to_replace`, adds the new ones
        and saves. Used to re-index the vehicles of one video without touching its faces.
        Returns (removed_count, added_count).
        """
        import faiss
        types_to_replace = set(types_to_replace)
        with self.lock:
            if self.index is None:
                return 0, 0
            drop = [
                i for i, m in enumerate(self.metadata)
                if m.get("video_name") == video_name and m.get("type") in types_to_replace
            ]
            if drop:
                drop_set = set(drop)
                self.index.remove_ids(np.array(drop, dtype="int64"))
                # IndexFlat.remove_ids shifts later rows down, matching this order-preserving filter
                self.metadata = [m for i, m in enumerate(self.metadata) if i not in drop_set]
            if embeddings:
                self.index.add(np.array(embeddings).astype("float32"))
                self.metadata.extend(metadatas)
            if self.index.ntotal != len(self.metadata):
                raise RuntimeError(
                    f"index/metadata out of step after replace ({self.index.ntotal} vs {len(self.metadata)})"
                )
            self._save_locked()
            return len(drop), len(embeddings or [])

    def forget_video(self, video_name):
        """
        Makes the vectors of a video unfindable. They are blanked, not removed: removing them would shift the
        positions that a search running at this moment relies on. purge_forgotten() removes them later.
        """
        with self.lock:
            count = 0
            for i, m in enumerate(self.metadata):
                if m.get("video_name") == video_name:
                    self.metadata[i] = {"type": "deleted", "video_name": ""}
                    count += 1
            if count:
                self._save_locked()
            return count

    def purge_forgotten(self):
        """Removes the vectors blanked by forget_video. Only for the start of the server, before any search."""
        with self.lock:
            drop = [i for i, m in enumerate(self.metadata) if m.get("type") == "deleted"]
            if drop:
                self.index.remove_ids(np.array(drop, dtype="int64"))
                self.metadata = [m for m in self.metadata if m.get("type") != "deleted"]
                self._save_locked()
            return len(drop)

    def _convert_to_float16_locked(self):
        """Saves an index file written as float32 (before version 1.0.4) as float16, once. The original files are
        first copied to backup_before_fp16_<time>; if the copy fails, the float32 file stays on disk."""
        import shutil
        import time
        backup = os.path.join(self.index_dir, f"backup_before_fp16_{time.strftime('%Y%m%d_%H%M%S')}")
        try:
            os.makedirs(backup, exist_ok=True)
            for name in ("targets.index", "metadata.pkl", "index_version.json"):
                src = os.path.join(self.index_dir, name)
                if os.path.exists(src):
                    shutil.copy2(src, os.path.join(backup, name))
            self._save_locked()
            print(f"[IndexManager] index file saved as float16 (half the size); the original is in {backup}")
        except Exception as e:
            print(f"[IndexManager] could not save the index file as float16, so it stays float32: {e}")

    def _save_locked(self):
        """Atomically persist FAISS index and metadata to disk."""
        if self.index is None:
            return
        os.makedirs(self.index_dir, exist_ok=True)
        import faiss
        idx_final = os.path.join(self.index_dir, "targets.index")
        meta_final = os.path.join(self.index_dir, "metadata.pkl")
        ver_final = os.path.join(self.index_dir, "index_version.json")
        
        idx_tmp = os.path.join(self.index_dir, f"targets.index.tmp.{os.getpid()}")
        meta_tmp = os.path.join(self.index_dir, f"metadata.pkl.tmp.{os.getpid()}")
        ver_tmp = os.path.join(self.index_dir, f"index_version.json.tmp.{os.getpid()}")
        
        try:
            faiss.write_index(to_float16(self.index), idx_tmp)
            with open(meta_tmp, "wb") as f:
                pickle.dump(self.metadata, f)
            with open(ver_tmp, "w") as vf:
                json.dump(CURRENT_INDEX_VERSION, vf, indent=2)
            
            # Atomic replacement (POSIX atomic rename)
            os.replace(idx_tmp, idx_final)
            os.replace(meta_tmp, meta_final)
            os.replace(ver_tmp, ver_final)
        except Exception as e:
            print(f"[IndexManager] ERROR: Failed saving index atomically: {e}")
            for p in (idx_tmp, meta_tmp, ver_tmp):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    def search(self, query_vector, k):
        """Thread-safe FAISS search."""
        with self.lock:
            if self.index is None or self.index.ntotal == 0:
                return None, None
            return self.index.search(query_vector, k)

    def metadata_snapshot(self):
        """Returns a snapshot copy of current metadata."""
        with self.lock:
            return list(self.metadata)

    def type_counts(self):
        """Returns target count per type in the index."""
        with self.lock:
            c = defaultdict(int)
            for m in self.metadata:
                if m.get("type") == "deleted":
                    continue
                c[m.get("type", "unknown")] += 1
            return dict(c)

    def total(self):
        """Returns total count of vectors currently indexed."""
        with self.lock:
            return self.index.ntotal if self.index is not None else 0

    def update_video_drive_info(self, video_name, drive_file_id, drive_path):
        """Updates Google Drive metadata for entries referencing video_name."""
        with self.lock:
            updated = False
            for m in self.metadata:
                if m.get("video_name") == video_name:
                    m["google_drive_file_id"] = drive_file_id
                    m["google_drive_path"] = drive_path
                    updated = True
            if updated:
                self._save_locked()


def load_index():
    """Standalone loader for offline CLI utilities."""
    idx_path = os.path.join(INDEX_DIR, "targets.index")
    meta_path = os.path.join(INDEX_DIR, "metadata.pkl")
    if not (os.path.exists(idx_path) and os.path.exists(meta_path)):
        return None, None
    import faiss
    index = faiss.read_index(idx_path)
    if is_float16(index):
        index = to_float32(index)
    with open(meta_path, "rb") as f:
        metadata = pickle.load(f)
    return index, metadata
