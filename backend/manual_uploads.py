"""
"My Videos": footage the user adds from this computer, searched by file name instead of by date.

The files live in MANUAL_UPLOADS_DIR, uploaded in the page or copied there by hand. A background worker indexes them
one at a time (faces, vehicles, number plates). They never go to Google Drive, and Drive searches leave them out.
"""
import os
import re
import shutil
import threading
import time

import cv2

from .config import INDEX_SAMPLES_PER_SEC, MANUAL_UPLOADS_DIR
from .database import _db_lock, _safe_commit
from .plate_reader import (
    delete_sightings,
    load_sightings,
    plate_reader_problem,
    plate_workers,
    save_sightings,
    scan_video,
)

VIDEO_EXTENSIONS = (".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm", ".wmv", ".mpg", ".mpeg", ".ts", ".3gp")
# In the index these videos are called "manual_uploads/<file name>", so that a file with the same name as a
# CCTV recording is never mixed up with it.
NAME_PREFIX = "manual_uploads/"
MIN_FREE_BYTES = 1024 ** 3     # an upload must leave this much space on the disk
SCAN_INTERVAL_SEC = 3.0


class UploadError(Exception):
    """A problem to show to the user."""


def is_manual_video(video_name):
    return str(video_name or "").startswith(NAME_PREFIX)


def index_name(file_name):
    return NAME_PREFIX + file_name


def shown_name(video_name):
    """The video's name for the user: without the index prefix."""
    return video_name[len(NAME_PREFIX):] if is_manual_video(video_name) else video_name


def manual_video_path(video_name):
    """Path of a video from its name in the index; None if the file is gone."""
    path = os.path.join(MANUAL_UPLOADS_DIR, os.path.basename(video_name[len(NAME_PREFIX):]))
    return path if os.path.isfile(path) else None


def clean_file_name(name):
    """The file name without folders and without characters Windows does not allow."""
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", re.split(r"[\\/]", str(name or ""))[-1]).strip(" .")
    stem, ext = os.path.splitext(name)
    stem = stem.strip(" .")[:150]
    if ext.lower() not in VIDEO_EXTENSIONS or not stem:
        raise UploadError("This is not a supported video file. Use " + ", ".join(e[1:] for e in VIDEO_EXTENSIONS) + ".")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem.split(".")[0]):
        stem = "_" + stem
    return stem + ext


class ManualUploads:
    def __init__(self, engine, conn, index_manager, camera_running=lambda: False, folder=None):
        self.engine, self.conn, self.index = engine, conn, index_manager
        self.camera_running = camera_running
        self.folder = folder or MANUAL_UPLOADS_DIR
        self._name_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._sizes = {}        # file name -> size at the previous look, to notice files still being copied
        self._current = None    # {"name", "stage", "percent"} of the video being indexed
        os.makedirs(self.folder, exist_ok=True)
        with _db_lock:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS manual_videos (
                    name TEXT PRIMARY KEY,
                    size INTEGER,
                    status TEXT,         -- queued | indexing | ready | failed | deleting
                    note TEXT DEFAULT '',
                    vectors INTEGER DEFAULT 0,
                    added_at REAL
                )
            """)
            _safe_commit(self.conn)

    # --- start / stop ----------------------------------------------------------
    def start(self):
        self.prepare()
        threading.Thread(target=self._loop, daemon=True, name="manual-videos-worker").start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def prepare(self):
        """After a start: drop unfinished uploads and continue the indexing that was interrupted."""
        for entry in os.scandir(self.folder):
            if entry.name.endswith(".part"):
                try:
                    os.remove(entry.path)
                except OSError:
                    pass
        self.index.purge_forgotten()
        indexed = {m.get("video_name") for m in self.index.metadata_snapshot()}
        for name, row in self._rows().items():
            lost = row["status"] == "ready" and row["vectors"] and index_name(name) not in indexed
            if row["status"] == "indexing" or lost:
                self._set(name, status="queued", note="")

    # --- table and folder ------------------------------------------------------
    def _rows(self):
        with _db_lock:
            return {r["name"]: dict(r) for r in self.conn.execute("SELECT * FROM manual_videos").fetchall()}

    def _set(self, name, **values):
        """Updates a video, unless it is being deleted."""
        columns = ", ".join(f"{c}=?" for c in values)
        with _db_lock:
            self.conn.execute(f"UPDATE manual_videos SET {columns} WHERE name=? AND status!='deleting'",
                              (*values.values(), name))
            _safe_commit(self.conn)

    def _files(self):
        """{file name: size} of the videos in the folder."""
        return {e.name: os.path.getsize(e.path) for e in os.scandir(self.folder)
                if e.is_file() and e.name.lower().endswith(VIDEO_EXTENSIONS)}

    def list(self):
        """What the page shows, newest video first."""
        rows, current, out = self._rows(), self._current, []
        for name, size in self._files().items():
            row = rows.get(name) or {"status": "queued", "note": "", "added_at": time.time()}
            if row["status"] == "deleting":
                continue
            item = {"name": name, "size": size, "status": row["status"], "note": row["note"] or "", "percent": 0,
                    "added_at": row["added_at"]}
            if row["status"] == "indexing" and current and current["name"] == name:
                item["note"], item["percent"] = current["stage"], current["percent"]
            out.append(item)
        return sorted(out, key=lambda v: (-v["added_at"], v["name"].lower()))

    def ready_videos(self, names):
        """Index names of the chosen videos. Raises UploadError if one cannot be searched."""
        status = {v["name"]: v["status"] for v in self.list()}
        names = [*dict.fromkeys(str(n) for n in names)]
        if not names:
            raise UploadError("Choose at least one of your videos to search.")
        for name in names:
            if name not in status:
                raise UploadError(f"'{name}' is no longer in My Videos.")
            if status[name] != "ready":
                raise UploadError(f"'{name}' is not ready to search yet.")
        return [index_name(n) for n in names]

    # --- user actions ----------------------------------------------------------
    def save(self, file_name, stream, length):
        """Stores an uploaded video and returns the name it got."""
        wanted = clean_file_name(file_name)
        if not length:
            raise UploadError("The video is empty.")
        if shutil.disk_usage(self.folder).free < length + MIN_FREE_BYTES:
            raise UploadError("There is not enough free disk space for this video.")
        stem, ext = os.path.splitext(wanted)
        with self._name_lock:
            taken = {e.name.lower() for e in os.scandir(self.folder)} | {n.lower() for n in self._rows()}
            name, n = wanted, 2
            while name.lower() in taken or f"{name}.part".lower() in taken:
                name, n = f"{stem} ({n}){ext}", n + 1
            final = os.path.join(self.folder, name)
            part = final + ".part"
            out = open(part, "xb")
        try:
            with out:
                received = 0
                while received < length:
                    chunk = stream.read(min(1024 * 1024, length - received))
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
            if received != length:
                raise UploadError("The upload was interrupted. Please try again.")
            os.replace(part, final)
        except BaseException:
            if os.path.exists(part):
                os.remove(part)
            raise
        self._register(name, length)
        print(f"[my-videos] added {name} ({length / 1024 ** 2:.0f} MB)")
        self._wake.set()
        return name

    def _register(self, name, size):
        with _db_lock:
            self.conn.execute("INSERT OR IGNORE INTO manual_videos (name, size, status, added_at) "
                              "VALUES (?, ?, 'queued', ?)", (name, size, time.time()))
            _safe_commit(self.conn)

    def retry(self, name):
        if self._rows().get(name, {}).get("status") != "failed":
            raise UploadError("Only a video that failed can be tried again.")
        self._set(name, status="queued", note="")
        self._wake.set()

    def delete(self, name):
        """Marks the video; the worker removes it as soon as nothing reads the file any more."""
        if name not in self._files():
            raise UploadError(f"'{name}' is not in My Videos.")
        self._register(name, 0)
        self._set(name, status="deleting")
        self._wake.set()

    # --- worker ----------------------------------------------------------------
    def _loop(self):
        while not self._stop.is_set():
            try:
                busy = self.work_once()
            except Exception as err:
                print(f"[my-videos] {err}")
                busy = False
            if not busy:
                self._wake.wait(SCAN_INTERVAL_SEC)
                self._wake.clear()

    def work_once(self):
        """Handles deletions and new files, then indexes one waiting video. True if a video was indexed."""
        files, rows = self._files(), self._rows()
        for name, row in rows.items():
            if row["status"] == "deleting":
                self._remove(name)
                files.pop(name, None)
        for name, size in files.items():
            row = rows.get(name)
            if row is None:
                self._register(name, size)
            elif row["size"] != size:    # still being copied, or replaced by another video
                delete_sightings(index_name(name))
                self._set(name, size=size, status="queued", note="")
        settled = [n for n, size in files.items() if self._sizes.get(n) == size]
        self._sizes = files
        rows = self._rows()
        waiting = [n for n in settled if rows[n]["status"] == "queued" and self._copy_finished(n)]
        if not waiting:
            return False
        self._index(min(waiting, key=lambda n: rows[n]["added_at"]))
        return True

    def _copy_finished(self, name):
        """Windows does not let a file be opened for writing while another program is still copying it."""
        path = os.path.join(self.folder, name)
        if not os.access(path, os.W_OK):
            return True    # a read-only file: this check is not possible
        try:
            with open(path, "r+b"):
                return True
        except OSError:
            return False

    def _remove(self, name):
        try:
            os.remove(os.path.join(self.folder, name))
        except FileNotFoundError:
            pass
        except OSError:
            return    # a search is still reading it: the next round tries again
        self.index.forget_video(index_name(name))
        delete_sightings(index_name(name))
        with _db_lock:
            self.conn.execute("DELETE FROM manual_videos WHERE name=?", (name,))
            _safe_commit(self.conn)
        print(f"[my-videos] deleted {name}")

    def _canceled(self, name):
        return self._stop.is_set() or self._rows().get(name, {}).get("status") == "deleting"

    def _index(self, name):
        path, started = os.path.join(self.folder, name), time.time()
        print(f"[my-videos] indexing {name}...")
        self._current = {"name": name, "stage": "Finding faces and vehicles", "percent": 0}
        self._set(name, status="indexing", note="")
        try:
            self.index.forget_video(index_name(name))
            found = self._find_targets(name, path)
            if found is None:
                return
            embeddings, metadatas = found
            if embeddings:
                self.index.add_vectors(embeddings, metadatas)
            note = self._read_plates(name, path)
            if self._canceled(name):
                return
            self._set(name, status="ready", note=note, vectors=len(embeddings))
            print(f"[my-videos] {name} is ready: {len(embeddings)} faces/vehicles ({time.time() - started:.0f}s)")
        except Exception as err:
            print(f"[my-videos] could not index {name}: {err}")
            self._set(name, status="failed", note=str(err)[:200])
        finally:
            self._current = None

    def _progress(self, stage, done, total):
        self._current = {**self._current, "stage": stage, "percent": min(99, int(100 * done / total)) if total else 0}

    def _find_targets(self, name, path):
        """(embeddings, metadata) of the faces and vehicles in the video, or None if it was canceled."""
        cap = cv2.VideoCapture(path)
        try:
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not fps or not 1 <= fps <= 240:
                fps = 25.0
            total = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            step = max(1, int(round(fps / max(1, INDEX_SAMPLES_PER_SEC))))
            embeddings, metadatas, n, seen = [], [], -1, 0
            while cap.grab():
                n += 1
                if n % step:
                    continue
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    continue
                if self._canceled(name):
                    return None
                seen += 1
                for t in self.engine.extract_targets(frame, extract_plates=False, for_index=True):
                    embeddings.append(t["emb"])
                    metadatas.append({"video_path": os.path.abspath(path), "video_name": index_name(name),
                                      "google_drive_file_id": "", "google_drive_path": "",
                                      "time": round(n / fps, 2), "bbox": t["bbox"], "type": t["type"]})
                self._progress("Finding faces and vehicles", n, total)
            if not seen:
                raise RuntimeError("The file could not be read as a video.")
            return embeddings, metadatas
        finally:
            cap.release()

    def _read_plates(self, name, path):
        """Reads and saves the number plates. A problem is returned as a note: photo search still works."""
        key = index_name(name)
        if load_sightings([key]):
            return ""
        problem = plate_reader_problem()
        if problem:
            return f"Number plates were not read: {problem}"
        self._progress("Reading number plates", 0, 1)
        workers = plate_workers()
        if self.camera_running():
            workers = max(1, workers // 4)    # leave room for the live camera
        try:
            sightings = scan_video(path, workers=workers, canceled=lambda: self._canceled(name),
                                   progress=lambda done, total: self._progress("Reading number plates", done, total))
        except Exception as err:
            return f"Number plates were not read: {err}"
        if sightings is not None:
            save_sightings(key, sightings)
        return ""
