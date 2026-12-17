"""
Re-index only the VEHICLES of already-indexed videos, using the indexing detector settings
(INDEX_VEHICLE_IMGSZ / INDEX_VEHICLE_CONF_MIN in .env). Face vectors are left untouched.

Stop the web server first: it keeps its own copy of the index in memory and would
overwrite this change the next time it saves.

Usage:
    python -m backend.scripts.reindex_vehicles --date 2026-11-05            # all indexed videos of that day
    python -m backend.scripts.reindex_vehicles --video NAME.avi             # one video (repeatable)
    python -m backend.scripts.reindex_vehicles --video NAME.avi --file local.avi   # use a local copy
"""
import argparse
import os
import shutil
import sys
import time

import cv2

from backend.config import (
    INDEX_DIR,
    TEMP_DOWNLOADS_DIR,
    INDEX_SAMPLES_PER_SEC,
    INDEX_VEHICLE_IMGSZ,
    INDEX_VEHICLE_CONF_MIN,
    VEHICLE_YOLO_CLASSES,
)
from backend.gdrive import gdrive_storage
from backend.index_manager import IndexManager
from backend.plate_reader import read_plates_after_indexing

VEHICLE_TYPES = set(VEHICLE_YOLO_CLASSES.values())


def _videos_for_date(metadata, date_str):
    """Indexed video names whose name or recording date matches YYYY-MM-DD."""
    compact = date_str.replace("-", "")
    return sorted({m["video_name"] for m in metadata if compact in (m.get("video_name") or "")})


def _drive_file_id(metadata, video_name):
    for m in metadata:
        if m.get("video_name") == video_name and m.get("google_drive_file_id"):
            return m["google_drive_file_id"]
    return gdrive_storage.get_file_id_by_name(video_name) if gdrive_storage.is_configured() else None


def reindex_video(engine, idx_mgr, video_name, local_file=None):
    metadata = idx_mgr.metadata_snapshot()
    fid = _drive_file_id(metadata, video_name)
    old_vehicles = sum(1 for m in metadata if m.get("video_name") == video_name and m.get("type") in VEHICLE_TYPES)

    temp_path = None
    path = local_file
    if not path:
        if not fid:
            print(f"[reindex] {video_name}: no Drive file id and no --file given, skipped")
            return
        os.makedirs(TEMP_DOWNLOADS_DIR, exist_ok=True)
        temp_path = os.path.join(TEMP_DOWNLOADS_DIR, f"reidx_{video_name}")
        print(f"[reindex] downloading {video_name} ...")
        gdrive_storage.download_file(fid, temp_path, timeout=600)
        path = temp_path

    try:
        cap = cv2.VideoCapture(path)
        fps = int(cap.get(cv2.CAP_PROP_FPS)) or 30
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        step = max(1, int(round(fps / max(1, INDEX_SAMPLES_PER_SEC))))
        print(f"[reindex] {video_name}: {total} frames @ {fps} fps, 1 sample every {step} frames, "
              f"vehicle detector imgsz={INDEX_VEHICLE_IMGSZ} conf>={INDEX_VEHICLE_CONF_MIN}")

        embeddings, metas = [], []
        started = time.time()
        frame_idx = 0
        while frame_idx < total:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            ts = round(frame_idx / fps, 2)
            for t in engine.extract_targets(frame, extract_plates=False, for_index=True, skip_faces=True):
                embeddings.append(t["emb"])
                metas.append({
                    "video_path": "",
                    "video_name": video_name,
                    "google_drive_file_id": fid or "",
                    "google_drive_path": f"https://drive.google.com/file/d/{fid}/view" if fid else "",
                    "time": ts,
                    "bbox": t["bbox"],
                    "type": t["type"],
                })
            frame_idx += step
            n = frame_idx // step
            if n % 100 == 0:
                print(f"[reindex]   {ts:.0f}s / {total / fps:.0f}s, {len(embeddings)} vehicles so far "
                      f"({time.time() - started:.0f}s elapsed)")
        cap.release()
        print(f"[reindex] {video_name}: reading number plates ...")
        read_plates_after_indexing(video_name, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass

    removed, added = idx_mgr.replace_video_vectors(video_name, VEHICLE_TYPES, embeddings, metas)
    print(f"[reindex] {video_name}: vehicle vectors {old_vehicles} -> {added} (removed {removed})")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", action="append", default=[], help="indexed video name (repeatable)")
    ap.add_argument("--date", help="YYYY-MM-DD: every indexed video of that day")
    ap.add_argument("--file", help="local copy of the video (only with a single --video)")
    args = ap.parse_args(argv)

    idx_mgr = IndexManager(INDEX_DIR)
    videos = list(args.video)
    if args.date:
        videos += _videos_for_date(idx_mgr.metadata_snapshot(), args.date)
    videos = list(dict.fromkeys(videos))
    if not videos:
        print("[reindex] no matching indexed videos")
        return 1
    if args.file and len(videos) != 1:
        print("[reindex] --file needs exactly one --video")
        return 1

    # Back up the index once before changing it
    backup_dir = os.path.join(INDEX_DIR, f"backup_{time.strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(backup_dir, exist_ok=True)
    for name in ("targets.index", "metadata.pkl", "index_version.json"):
        src = os.path.join(INDEX_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, backup_dir)
    print(f"[reindex] index backed up to {backup_dir}")

    from backend.engine import Engine
    engine = Engine()
    for v in videos:
        reindex_video(engine, idx_mgr, v, local_file=args.file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
