"""
Reads the number plates of videos that were indexed before plates were read during indexing, so that plate
searches over them are fast. Finished videos are skipped: stop it with Ctrl+C at any time and run the same
command again to continue (only the video it was working on starts over). The index itself is not changed.

Usage:
    python -m backend.scripts.read_plates --date 2026-11-05      # indexed videos of that day
    python -m backend.scripts.read_plates --all                  # every indexed video (can take hours)
    python -m backend.scripts.read_plates --all --list           # only show what is left to do
"""
import argparse
import os
import sys
import time

from backend.config import INDEX_DIR, TEMP_DOWNLOADS_DIR, get_video_start_time
from backend.gdrive import gdrive_storage
from backend.index_manager import IndexManager
from backend.plate_reader import load_sightings, plate_reader_problem, save_sightings, scan_video
from backend.search_stored import _resolve_local_video_path


def _unread_videos(metadata, date=None):
    """{video name: one of its index vectors} of the videos not read yet, newest video first."""
    videos = {}
    for m in metadata:
        if m.get("video_name"):
            videos.setdefault(m["video_name"], m)
    if date:
        videos = {n: m for n, m in videos.items() if get_video_start_time(n).strftime("%Y-%m-%d") == date}
    done = load_sightings(videos)
    return dict(sorted(((n, m) for n, m in videos.items() if n not in done),
                       key=lambda item: get_video_start_time(item[0]), reverse=True))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--date", help="YYYY-MM-DD: only indexed videos of that day")
    which.add_argument("--all", action="store_true", help="every indexed video")
    ap.add_argument("--list", action="store_true", help="show the videos that are left and stop")
    args = ap.parse_args(argv)

    videos = _unread_videos(IndexManager(INDEX_DIR).metadata_snapshot(), args.date)
    print(f"[read-plates] {len(videos)} video(s) left to read")
    if args.list:
        for name in videos:
            print(f"  {name}")
        return 0
    problem = plate_reader_problem()
    if problem:
        print(f"[read-plates] {problem}")
        return 1

    failed = 0
    for n, (name, m) in enumerate(videos.items(), 1):
        started, temp_path = time.time(), None
        try:
            path = _resolve_local_video_path(m.get("video_path", ""), name)
            if not path:
                fid = m.get("google_drive_file_id") or gdrive_storage.get_file_id_by_name(name)
                if not fid:
                    raise RuntimeError("not on this computer and not found in Google Drive")
                print(f"[read-plates] [{n}/{len(videos)}] downloading {name}...")
                temp_path = os.path.join(TEMP_DOWNLOADS_DIR, f"plates_{name}")
                path = gdrive_storage.download_file(fid, temp_path, timeout=60)
            sightings = scan_video(path)
            save_sightings(name, sightings)
            print(f"[read-plates] [{n}/{len(videos)}] {name}: {len(sightings)} plate sighting(s) "
                  f"({time.time() - started:.0f}s)")
        except KeyboardInterrupt:
            print("\n[read-plates] stopped. Run the same command again to continue.")
            return 1
        except Exception as err:
            failed += 1
            print(f"[read-plates] [{n}/{len(videos)}] {name}: skipped ({err})")
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)
    print(f"[read-plates] finished: {len(videos) - failed} video(s) done, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
