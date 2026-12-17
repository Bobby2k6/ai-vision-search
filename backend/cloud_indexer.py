"""
Continuous background Google Drive cloud archive indexer.
Indexes all historical 5-minute video segments stored in Google Drive across all dates into the FAISS vector database.
"""
import os
import sys
import gc
import math
import time
import sqlite3
import requests
import cv2
import torch
from datetime import datetime

from .config import DB_PATH, INDEX_DIR, TEMP_DOWNLOADS_DIR, INDEX_SAMPLES_PER_SEC
from .engine import Engine
from .index_manager import IndexManager
from .gdrive import gdrive_storage
from .plate_reader import read_plates_after_indexing


def _fallback_is_valid_mp4(path):
    """Basic check used only if the project's own is_valid_mp4 helper cannot be imported."""
    try:
        if not path or not os.path.exists(path) or os.path.getsize(path) < 1024:
            return False
        cap = cv2.VideoCapture(path)
        ok = cap.isOpened()
        if ok:
            ret, frame = cap.read()
            ok = bool(ret and frame is not None)
        cap.release()
        return ok
    except Exception:
        return False


# The helper has lived in different modules; try the known places, then fall back to the check above.
try:
    from .matcher import is_valid_mp4
except ImportError:
    try:
        from .services.matcher import is_valid_mp4
    except ImportError:
        is_valid_mp4 = _fallback_is_valid_mp4


def _fmt_time(sec):
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class _ProgressLine:
    """One self-updating console line: bar, percent, elapsed time and estimated time left."""

    def __init__(self, label, total, unit_fmt):
        self.label, self.total, self.unit_fmt = label, total, unit_fmt
        self.start = time.time()
        self.last = 0.0

    def update(self, done, force=False):
        now = time.time()
        if not force and now - self.last < 1.0:
            return
        self.last = now
        elapsed = now - self.start
        if self.total and self.total > 0:
            frac = min(1.0, done / self.total)
            filled = int(24 * frac)
            bar = "#" * filled + "-" * (24 - filled)
            eta = _fmt_time(elapsed / frac - elapsed) if frac > 0.005 else "--:--"
            text = (f"  {self.label} [{bar}] {frac * 100:5.1f}%  {self.unit_fmt(done)} / "
                    f"{self.unit_fmt(self.total)}  elapsed {_fmt_time(elapsed)}  ETA {eta}")
        else:
            text = f"  {self.label} {self.unit_fmt(done)}  elapsed {_fmt_time(elapsed)}"
        sys.stdout.write("\r" + text.ljust(118))
        sys.stdout.flush()

    def finish(self, done=None):
        self.update(self.total if done is None else done, force=True)
        sys.stdout.write("\n")
        sys.stdout.flush()


def _mb(n):
    return f"{n / (1024 * 1024):.1f} MB"


def _download_with_progress(file_id, dest_path):
    """Downloads a Drive file to dest_path and shows live progress (size, speed-based time left)."""
    headers = gdrive_storage._get_auth_headers()
    url = f"{gdrive_storage.DRIVE_API_BASE}/files/{file_id}?alt=media"
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    with requests.get(url, headers=headers, stream=True, timeout=60) as r:
        if r.status_code != 200:
            raise RuntimeError(f"Failed to download file {file_id} from Google Drive: {r.status_code} {r.text[:200]}")
        total = int(r.headers.get("Content-Length", 0) or 0)
        progress = _ProgressLine("Downloading", total, _mb)
        done = 0
        with open(dest_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
                    done += len(chunk)
                    progress.update(done)
        progress.finish(done)
    return dest_path


def _build_unindexed_query(date_from=None, date_to=None, limit=None):
    """SQL + parameters for the recordings that still need indexing, optionally limited to a date range."""
    where = [
        "index_status != 'indexed'",
        "(google_drive_file_id != '' OR upload_status = 'uploaded')",
    ]
    params = []
    if date_from:
        where.append("start_time >= ?")
        params.append(f"{date_from} 00:00:00")
    if date_to:
        where.append("start_time <= ?")
        params.append(f"{date_to} 23:59:59")
    sql = "SELECT * FROM recordings WHERE " + " AND ".join(where) + " ORDER BY start_time DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return sql, params


def _is_valid_video(path):
    """.mp4 files use the project's own check; other formats (.avi, .mov, .mkv...) are checked by reading a frame."""
    if str(path).lower().endswith(".mp4"):
        return is_valid_mp4(path)
    return _fallback_is_valid_mp4(path)


def index_all_cloud_recordings(limit=None, max_workers=1, progress_callback=None, date_from=None, date_to=None, sample_every_sec=None):
    """
    Indexes unindexed Google Drive recordings into the FAISS vector database.
    date_from / date_to ("YYYY-MM-DD", inclusive) limit it to recordings from those days;
    without them every unindexed recording is processed.
    sample_every_sec: analyse one frame every N seconds (default: the INDEX_SAMPLES_PER_SEC setting, i.e. 1 s).
    A larger value indexes long videos faster but can miss someone who is visible only briefly.
    """
    if not gdrive_storage.is_configured():
        print("[cloud-indexer] Google Drive is not configured.")
        return 0

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 1. Sync any new files from Google Drive first
    try:
        gdrive_storage.sync_all_drive_recordings_to_db(conn)
    except Exception as e:
        print(f"[cloud-indexer] Note syncing drive: {e}")

    # 2. Get unindexed recordings
    with conn:
        query, params = _build_unindexed_query(date_from, date_to, limit)
        unindexed_rows = [dict(r) for r in conn.execute(query, params).fetchall()]

    scope_text = (
        f" for {date_from}" if (date_from and date_from == date_to)
        else f" from {date_from or 'the beginning'} to {date_to or 'now'}" if (date_from or date_to)
        else ""
    )
    if not unindexed_rows:
        print(f"[cloud-indexer] No unindexed Google Drive recordings found{scope_text}.")
        conn.close()
        return 0

    print(f"[cloud-indexer] Starting indexing of {len(unindexed_rows)} cloud recordings{scope_text}...")
    engine = Engine()
    idx_mgr = IndexManager(INDEX_DIR)
    os.makedirs(TEMP_DOWNLOADS_DIR, exist_ok=True)

    indexed_count = 0
    total_to_index = len(unindexed_rows)

    for i, rec in enumerate(unindexed_rows, 1):
        fname = rec.get("filename", "")
        fid = rec.get("google_drive_file_id", "")
        rec_id = rec.get("recording_id", "")

        if not fid:
            fid = gdrive_storage.get_file_id_by_name(fname)
            if fid:
                try:
                    conn.execute("UPDATE recordings SET google_drive_file_id=? WHERE recording_id=?", (fid, rec_id))
                    conn.commit()
                except Exception:
                    pass

        if not fid:
            print(f"[cloud-indexer] [{i}/{total_to_index}] Skipping {fname}: Drive file ID not found.")
            continue

        temp_path = os.path.join(TEMP_DOWNLOADS_DIR, f"idx_{fname}")
        try:
            print(f"[cloud-indexer] [{i}/{total_to_index}] Downloading {fname} ({rec.get('start_time')})...")
            _download_with_progress(fid, temp_path)
            
            if not os.path.exists(temp_path) or not _is_valid_video(temp_path):
                print(f"[cloud-indexer] [{i}/{total_to_index}] Download invalid for {fname}.")
                continue

            # Fast frame extraction
            cap = cv2.VideoCapture(temp_path)
            fps = int(cap.get(cv2.CAP_PROP_FPS)) or 30
            raw_total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            total_frames = raw_total_frames or 9000
            if sample_every_sec:
                sample_step = max(1, int(round(fps * float(sample_every_sec))))
            else:
                sample_step = max(1, int(round(fps / max(1, INDEX_SAMPLES_PER_SEC))))
            embeddings, metadatas = [], []

            samples_total = int(math.ceil(raw_total_frames / sample_step)) if raw_total_frames > 0 else 0
            if samples_total:
                print(f"[cloud-indexer] [{i}/{total_to_index}] Analysing about {samples_total} frames "
                      f"(1 every {sample_step} frames, video length ~{_fmt_time(raw_total_frames / fps)})...")
            progress = _ProgressLine("Analysing   ", samples_total, lambda n: f"{n} frames")
            samples_done = 0

            frame_idx = 0
            while frame_idx < total_frames:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                ret, frame = cap.read()
                if not ret or frame is None:
                    break

                timestamp_sec = round(frame_idx / fps, 2)
                try:
                    with torch.inference_mode():
                        targets = engine.extract_targets(frame, extract_plates=False, for_index=True)
                except Exception:
                    targets = []

                for t in targets:
                    embeddings.append(t["emb"])
                    metadatas.append({
                        "video_path": "",
                        "video_name": fname,
                        "google_drive_file_id": fid,
                        "google_drive_path": f"https://drive.google.com/file/d/{fid}/view",
                        "time": timestamp_sec,
                        "bbox": t["bbox"],
                        "type": t["type"],
                    })

                frame_idx += sample_step
                samples_done += 1
                progress.update(samples_done)

            progress.finish(samples_done)
            cap.release()

            if embeddings:
                total_vecs = idx_mgr.add_vectors(embeddings, metadatas)
                print(f"[cloud-indexer] [{i}/{total_to_index}] SUCCESS: {fname} -> {len(embeddings)} vectors (Total in index: {total_vecs})")
            else:
                print(f"[cloud-indexer] [{i}/{total_to_index}] SUCCESS: {fname} -> 0 targets found.")

            print(f"[cloud-indexer] [{i}/{total_to_index}] Reading number plates...")
            read_plates_after_indexing(fname, temp_path)

            with conn:
                conn.execute("UPDATE recordings SET index_status='indexed' WHERE recording_id=?", (rec_id,))
                conn.commit()

            indexed_count += 1
            if progress_callback:
                progress_callback(indexed_count, total_to_index, fname)

        except Exception as e:
            print(f"\n[cloud-indexer] [{i}/{total_to_index}] Error processing {fname}: {e}")
        finally:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    conn.close()
    print(f"[cloud-indexer] Finished! Successfully indexed {indexed_count}/{total_to_index} recordings.")
    return indexed_count


def _valid_date(text):
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return text
    except ValueError:
        raise SystemExit(f"Invalid date '{text}'. Use YYYY-MM-DD, for example 2026-11-10.")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Index Google Drive recordings so they become searchable.",
        epilog=(
            "examples:\n"
            "  python -m backend.cloud_indexer --today\n"
            "  python -m backend.cloud_indexer --date 2026-11-10\n"
            "  python -m backend.cloud_indexer --from 2026-11-09 --to 2026-11-10\n"
            "  python -m backend.cloud_indexer --date 2026-11-05 --every 2\n"
            "  python -m backend.cloud_indexer --all"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--today", action="store_true", help="only recordings dated today")
    parser.add_argument("--date", help="only recordings from this day (YYYY-MM-DD)")
    parser.add_argument("--from", dest="date_from", help="first day (YYYY-MM-DD)")
    parser.add_argument("--to", dest="date_to", help="last day (YYYY-MM-DD), inclusive")
    parser.add_argument("--limit", type=int, help="stop after this many recordings (newest first)")
    parser.add_argument("--all", action="store_true", help="index EVERY unindexed recording (can take hours)")
    parser.add_argument("--every", type=float, help="analyse one frame every N seconds (default 1). 2 = about twice as fast")
    args = parser.parse_args()

    d_from, d_to = None, None
    if args.today:
        d_from = d_to = datetime.now().strftime("%Y-%m-%d")
    elif args.date:
        d_from = d_to = _valid_date(args.date)
    else:
        d_from = _valid_date(args.date_from) if args.date_from else None
        d_to = _valid_date(args.date_to) if args.date_to else None

    if not (d_from or d_to or args.limit or args.all):
        parser.print_help()
        print("\nNothing started: choose a day or range (for example --today) or pass --all.")
        raise SystemExit(0)

    index_all_cloud_recordings(limit=args.limit, date_from=d_from, date_to=d_to, sample_every_sec=args.every)