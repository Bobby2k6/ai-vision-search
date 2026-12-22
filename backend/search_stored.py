"""
Stored video FAISS vector search with real-world historical event timestamp matching.
"""
import os
import re
import socket
import json
import time
import uuid
import threading
import requests
import numpy as np
from collections import defaultdict
from datetime import datetime, timedelta
import cv2

from .core.constants import GENERIC_VEHICLE_TYPE
from .config import (
    TOP_K,
    get_video_start_time,
    has_clock_time,
    TEMP_DOWNLOADS_DIR,
    LIVE_RECORDINGS_DIR,
    DATASET_DIR,
    FRAMES_DIR,
    CLIPS_DIR,
    VEHICLE_THRESHOLD,
    VEHICLE_COLOR_THRESHOLD,
    is_compatible_target_type,
)
from .database import db_add_detection, db_get_recording_by_filename, _db_lock
from .gdrive import gdrive_storage
from .license_plate import is_full_plate
from .manual_uploads import is_manual_video, manual_video_path, shown_name
from .plate_reader import (
    compare_with_sighting,
    load_sightings,
    plate_reader_problem,
    save_sightings,
    scan_video,
)
from .recorder import save_matched_frame, save_clip_from_stored_video


# --- drive scope helpers (start) ---------------------------------------------
# A "scope" limits the stored search to chosen Drive date/hour folders, e.g.
#   Drive layout: <root>/<year>/<month>/<day>/<hour>/<video>.mp4
#   10 May 2025 10:00 -> 13 May 2025 15:00 means:
#   2025/5/10 hours 10-23, 2025/5/11 and 2025/5/12 hours 0-23, 2025/5/13 hours 0-15
# Folder names may be zero padded ("05") or not ("5") - everything is compared as integers.

_VIDEO_TS_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})[_T ](\d{2})[-:](\d{2})[-:](\d{2})")
_VIDEO_TS_COMPACT_RE = re.compile(r"(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})")  # REC_20261008_094245
_MAX_SCOPE_DAYS = 3660


def _parse_int(value):
    try:
        text = str(value).strip()
        return int(text) if text != "" else None
    except (TypeError, ValueError):
        return None


def build_drive_scope(drive_scope=None, date_from=None, date_to=None, hour_from=None, hour_to=None):
    """
    Returns a scope dict {"days": {(y, m, d): {hours}} | None, "hour_from": int|None, "hour_to": int|None}
    or None when no filter was requested.
    Prefers the exact folder list sent by the frontend (drive_scope); falls back to date/hour fields.
    """
    if isinstance(drive_scope, str) and drive_scope.strip():
        try:
            drive_scope = json.loads(drive_scope)
        except ValueError:
            drive_scope = None

    if isinstance(drive_scope, dict) and drive_scope.get("folders"):
        days = {}
        for folder in drive_scope["folders"]:
            try:
                y, mo, d = [int(p) for p in str(folder.get("path", "")).strip("/").split("/")[:3]]
            except (ValueError, TypeError, AttributeError):
                continue
            hours = set()
            for h in folder.get("hours", []) or []:
                hv = _parse_int(h)
                if hv is not None and 0 <= hv <= 23:
                    hours.add(hv)
            if hours:
                days.setdefault((y, mo, d), set()).update(hours)
        return {"days": days, "hour_from": None, "hour_to": None}

    d_from = str(date_from or "").strip()
    d_to = str(date_to or "").strip()
    h_from = _parse_int(hour_from)
    h_to = _parse_int(hour_to)
    if not (d_from or d_to or h_from is not None or h_to is not None):
        return None

    if not d_from and not d_to:
        # Hours only: applies to every day
        return {"days": None, "hour_from": h_from, "hour_to": h_to}

    try:
        start = datetime.strptime(d_from or d_to, "%Y-%m-%d").date()
        end = datetime.strptime(d_to or d_from, "%Y-%m-%d").date()
    except ValueError:
        print(f"[stored-search] Invalid date filter ignored: from={d_from!r} to={d_to!r}")
        return None
    if end < start or (end - start).days + 1 > _MAX_SCOPE_DAYS:
        print("[stored-search] Date range invalid or too large, ignoring filter")
        return None

    hf = 0 if h_from is None else max(0, min(23, h_from))
    ht = 23 if h_to is None else max(0, min(23, h_to))
    total_days = (end - start).days + 1
    days = {}
    for i in range(total_days):
        cur = start + timedelta(days=i)
        lo = hf if i == 0 else 0
        hi = ht if i == total_days - 1 else 23
        if lo <= hi:
            days[(cur.year, cur.month, cur.day)] = set(range(lo, hi + 1))
    return {"days": days, "hour_from": None, "hour_to": None}


def _scope_allows(scope, dt):
    if dt is None:
        return False
    if scope.get("days") is not None:
        hours = scope["days"].get((dt.year, dt.month, dt.day))
        return bool(hours) and dt.hour in hours
    hf, ht = scope.get("hour_from"), scope.get("hour_to")
    if hf is not None and dt.hour < hf:
        return False
    if ht is not None and dt.hour > ht:
        return False
    return True


def _coerce_datetime(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value))
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip().replace("T", " ").replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text.split("+")[0].strip(), fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _video_datetime(m, conn, cache):
    """Wall-clock start of the recording a vector came from (name -> recordings table -> Drive path)."""
    name = m.get("video_name", "") or ""
    if name in cache:
        return cache[name]

    dt = None
    for pattern in (_VIDEO_TS_RE, _VIDEO_TS_COMPACT_RE):
        match = pattern.search(name)
        if match:
            try:
                dt = datetime(*[int(g) for g in match.groups()])
                break
            except ValueError:
                dt = None

    if dt is None and conn is not None and name:
        try:
            rec = db_get_recording_by_filename(conn, name)
            if rec:
                dt = _coerce_datetime(rec.get("start_time"))
        except Exception:
            dt = None

    if dt is None:
        # Plain "YEAR/MONTH/DAY/HOUR/file" style path (not a URL)
        drive_path = str(m.get("google_drive_path", "") or "")
        if drive_path and not drive_path.startswith(("http://", "https://")):
            parts = [p for p in drive_path.split("/") if p]
            if len(parts) >= 5:
                try:
                    y, mo, d, h = [int(p) for p in parts[-5:-1]]
                    dt = datetime(y, mo, d, h)
                except ValueError:
                    dt = None

    cache[name] = dt
    return dt
# --- Google Drive folder lookup -----------------------------------------------
# Drive layout: <root>/<year>/<month>/<day>/<hour>/<videos>. Folder names are compared as integers
# ("5" == "05"). Only the selected day/hour folders are listed, never the whole Drive.
_FOLDER_MIME = "application/vnd.google-apps.folder"


def _drive_get(url, headers, params):
    last_err = None
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=20)
        except requests.RequestException as err:
            last_err = err
            time.sleep(0.5 * (attempt + 1))
            continue
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503):
            last_err = RuntimeError(f"Drive API {resp.status_code}")
            time.sleep(1.0 * (attempt + 1))
            continue
        raise RuntimeError(f"Drive API {resp.status_code}: {resp.text[:200]}")
    raise RuntimeError(f"Drive API request failed after retries: {last_err}")


def _drive_list(query, fields, headers):
    url = f"{gdrive_storage.DRIVE_API_BASE}/files"
    items, token = [], None
    while True:
        params = {
            "q": query,
            "spaces": "drive",
            "fields": f"nextPageToken, files({fields})",
            "pageSize": 1000,
        }
        if token:
            params["pageToken"] = token
        data = _drive_get(url, headers, params)
        items.extend(data.get("files", []))
        token = data.get("nextPageToken")
        if not token:
            break
    return items


def list_drive_video_ids_for_scope(days):
    """
    days: {(year, month, day): {hours}} -> set of Google Drive file IDs of the videos stored in exactly
    those day/hour folders. Returns None if Drive could not be queried (caller falls back to timestamps).
    """
    try:
        headers = gdrive_storage._get_auth_headers()
        root_id = gdrive_storage.root_folder_id or "root"
        child_cache = {}

        def child_folders(parent_id):
            if parent_id not in child_cache:
                rows = _drive_list(
                    f"'{parent_id}' in parents and mimeType = '{_FOLDER_MIME}' and trashed = false",
                    "id, name",
                    headers,
                )
                mapping = {}
                for r in rows:
                    n = _parse_int(r.get("name"))
                    if n is not None:
                        mapping.setdefault(n, []).append(r["id"])
                child_cache[parent_id] = mapping
            return child_cache[parent_id]

        parent_ids = []
        missing = []
        hour_folder_count = 0
        for (y, mo, d), hours in sorted(days.items()):
            ids = [root_id]
            for part in (y, mo, d):
                nxt = []
                for pid in ids:
                    nxt.extend(child_folders(pid).get(part, []))
                ids = nxt
            if not ids:
                missing.append(f"{y}/{mo}/{d}")
                continue
            for day_id in ids:
                hour_map = child_folders(day_id)
                if hour_map:
                    for h in sorted(hours):
                        found = hour_map.get(h, [])
                        hour_folder_count += len(found)
                        parent_ids.extend(found)
                else:
                    # No hour sub-folders: videos sit directly inside the day folder
                    parent_ids.append(day_id)

        file_ids = set()
        for i in range(0, len(parent_ids), 25):
            chunk = parent_ids[i:i + 25]
            parents_q = " or ".join(f"'{p}' in parents" for p in chunk)
            query = (
                f"({parents_q}) and trashed = false and mimeType != '{_FOLDER_MIME}' "
                f"and (mimeType contains 'video/' or name contains '.mp4')"
            )
            for row in _drive_list(query, "id, name", headers):
                file_ids.add(row["id"])

        if missing:
            print(f"[stored-search] Day folder(s) not found in Drive: {', '.join(missing)}")
        print(
            f"[stored-search] Drive folders resolved: {len(days)} day(s), "
            f"{hour_folder_count} hour folder(s), {len(file_ids)} video(s)"
        )
        return file_ids
    except Exception as err:
        print(f"[stored-search] Could not list Drive folders ({err}); falling back to recording timestamps")
        return None
# --- drive scope helpers (end) -----------------------------------------------

# --- near-miss ("closest candidates") ----------------------------------------
# When a PERSON search finds no match, the closest faces below the match threshold are kept so the
# operator can judge them by eye. They are NOT saved as detections (they do not count as matches).
NEAR_MISS_MIN_SCORE = float(os.environ.get("NEAR_MISS_MIN_SCORE", "0.40"))  # below this a face is ignored
NEAR_MISS_MAX = int(os.environ.get("NEAR_MISS_MAX", "5"))                    # how many candidates to show
NEAR_MISS_MIN_GAP_SEC = 30.0   # two candidates from the same video must be at least this far apart
_near_misses = {}
_near_lock = threading.Lock()


def get_near_misses(query_id):
    with _near_lock:
        return list(_near_misses.get(str(query_id), []))


_search_info = {}  # query_id -> {"done": n, "total": N, "note": "text shown under the results"}


def get_search_info(query_id):
    with _near_lock:
        return dict(_search_info.get(str(query_id), {}))


def _set_search_info(query_id, **fields):
    with _near_lock:
        _search_info.setdefault(str(query_id), {}).update(fields)


def clear_near_misses(query_id=None):
    """Forget the candidates (and progress notes) of one query, or of all queries when query_id is None."""
    with _near_lock:
        if query_id is None:
            _near_misses.clear()
            _search_info.clear()
        else:
            _near_misses.pop(str(query_id), None)
            _search_info.pop(str(query_id), None)


def _pick_near_candidates(near_candidates):
    """Highest scores first, at most NEAR_MISS_MAX, skipping frames right next to an already picked one."""
    picked = []
    for score, m, member in sorted(near_candidates, key=lambda x: x[0], reverse=True):
        name = m.get("video_name", "")
        t = float(m.get("time", 0.0) or 0.0)
        too_close = any(
            m.get("type") == "person"   # vehicles come in here once per place already
            and p[1].get("video_name", "") == name
            and abs(float(p[1].get("time", 0.0) or 0.0) - t) < NEAR_MISS_MIN_GAP_SEC
            for p in picked
        )
        if too_close:
            continue
        picked.append((score, m, member))
        if len(picked) >= NEAR_MISS_MAX:
            break
    return picked
# --- end near-miss ------------------------------------------------------------


def _compute_allowed(conn, metadata, scope, manual_videos=None):
    """
    Positions of the index vectors to search (None = all of them): those of the chosen "My Videos" files, or
    else those of the CCTV videos that belong to the selected date/hour folders.
    """
    if manual_videos is not None:
        chosen = set(manual_videos)
        return {i for i, m in enumerate(metadata) if m.get("video_name") in chosen}
    skipped = {i for i, m in enumerate(metadata)
               if m.get("type") == "deleted" or is_manual_video(m.get("video_name"))}
    if scope is None:
        return set(range(len(metadata))) - skipped if skipped else None
    # Preferred: ask Drive which videos live in the selected year/month/day/hour folders
    drive_ids = None
    if scope.get("days") is not None and gdrive_storage.is_configured():
        drive_ids = list_drive_video_ids_for_scope(scope["days"])

    dt_cache = {}
    fid_cache = {}
    allowed = set()
    for i, m in enumerate(metadata):
        if i in skipped:
            continue
        if drive_ids is not None:
            name = m.get("video_name", "") or ""
            fid = m.get("google_drive_file_id")
            if not fid and name:
                if name not in fid_cache:
                    try:
                        rec = db_get_recording_by_filename(conn, name)
                        fid_cache[name] = (rec or {}).get("google_drive_file_id") or ""
                    except Exception:
                        fid_cache[name] = ""
                fid = fid_cache[name]
            if fid:
                if fid in drive_ids:
                    allowed.add(i)
                continue
        # No Drive file id known (e.g. local-only recording) or Drive unavailable: use recording time
        if _scope_allows(scope, _video_datetime(m, conn, dt_cache)):
            allowed.add(i)
    scoped_videos = {metadata[i].get("video_name") for i in allowed}
    print(
        f"[stored-search] Drive scope applied: {len(allowed)} of {len(metadata)} vectors "
        f"({len(scoped_videos)} videos) are inside the selected date/hour folders"
    )
    return allowed



def _video_start_time(conn, video_path, video_name):
    """Wall-clock start of a recording: registered start_time (from Drive folders) first, else the file name."""
    try:
        rec = db_get_recording_by_filename(conn, video_name) if video_name else None
        dt = _coerce_datetime(rec.get("start_time")) if rec else None
        if dt is not None:
            return dt
    except Exception:
        pass
    return get_video_start_time(video_path if video_path else video_name)



def _group_query_targets(query_targets):
    """
    Splits query targets into groups searched together. Targets carrying the same "group" value are
    different photos of one subject; targets without it each form their own group (old behaviour).
    """
    groups, order = {}, []
    for i, t in enumerate(query_targets):
        key = t.get("group", f"solo{i}")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(t)
    return [groups[k] for k in order]



def _resolve_local_video_path(video_path, video_name, conn=None):
    """Finds the actual local file path for a stored video if present on the filesystem."""
    if is_manual_video(video_name):
        return manual_video_path(video_name)
    if video_path and os.path.exists(video_path):
        return os.path.abspath(video_path)
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [
        os.path.join(LIVE_RECORDINGS_DIR, video_name) if video_name else None,
        os.path.join(DATASET_DIR, video_name) if video_name else None,
        os.path.join(base_dir, "dataset", video_name) if video_name else None,
        os.path.join(base_dir, "video_buffer", video_name) if video_name else None,
        os.path.join(base_dir, "cache", "recordings", video_name) if video_name else None,
    ]
    if conn and video_name:
        try:
            rec = db_get_recording_by_filename(conn, video_name)
            if rec and rec.get("local_cache_path") and os.path.exists(rec["local_cache_path"]):
                candidates.insert(0, rec["local_cache_path"])
        except Exception:
            pass
    for c in candidates:
        if c and os.path.exists(c):
            return os.path.abspath(c)
    return None


def _undated(video_name):
    """True for a "My Videos" file whose name does not tell when it was recorded."""
    return is_manual_video(video_name) and not has_clock_time(video_name)


def _event_labels(video_name, event_dt):
    """(date, time) of a match to store; None for both when the recording time is not known."""
    if _undated(video_name):
        return None, None
    return event_dt.strftime("%Y-%m-%d"), event_dt.strftime("%H:%M:%S")


def _cut_evidence(conn, video_name, video_path, drive_file_id, match_timestamp, bbox, target_type,
                  video_start, event_dt, detection_id, cached_cloud_downloads):
    """Snapshot frame + 5 s clip for one moment of a stored video. Returns (frame_path, clip_path)."""
    frame_path, clip_path = None, None
    resolved_local = _resolve_local_video_path(video_path, video_name, conn=conn)
    is_local = bool(resolved_local and os.path.exists(resolved_local))
    if is_local:
        video_path = resolved_local

    # 1. local copy
    if is_local:
        try:
            cap = cv2.VideoCapture(video_path)
            cap.set(cv2.CAP_PROP_POS_MSEC, match_timestamp * 1000)
            ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                undated = _undated(video_name)
                frame_path = save_matched_frame(frame, bbox, detection_id, event_dt=event_dt,
                                                video_time=match_timestamp if undated else None)
                clip_path = save_clip_from_stored_video(
                    video_path, match_timestamp, bbox, target_type, detection_id, base_dt=video_start,
                    show_video_time=undated,
                )
        except Exception as err:
            print(f"[evidence] local extraction warning: {err}")

    # 2. fast range extraction straight from Google Drive
    if not clip_path and drive_file_id and gdrive_storage.is_configured():
        try:
            stamp = event_dt.strftime("%Y%m%d_%H%M%S")
            clip_dest = os.path.join(CLIPS_DIR, f"clip_{stamp}_{detection_id}.mp4")
            frame_dest = os.path.join(FRAMES_DIR, f"frame_{stamp}_{detection_id}.jpg")
            got_clip, got_frame, _clean = gdrive_storage.extract_fast_clip_and_frame(
                drive_file_id, match_timestamp, clip_dest, frame_dest,
                bbox=bbox, target_type=target_type, base_dt=video_start,
            )
            clip_path = got_clip or clip_path
            frame_path = got_frame or frame_path
        except Exception as err:
            print(f"[evidence] drive fast extraction note: {err}")

    # 3. full download fallback (cached, so one video is downloaded once)
    if not clip_path and not frame_path and drive_file_id and gdrive_storage.is_configured():
        temp_dl_path = cached_cloud_downloads.get(video_name)
        if not temp_dl_path or not os.path.exists(temp_dl_path):
            temp_dl_path = os.path.join(TEMP_DOWNLOADS_DIR, f"cloud_dl_{video_name}")
            try:
                print(f"[evidence] downloading {video_name} to cut the evidence frames...")
                gdrive_storage.download_file(drive_file_id, temp_dl_path, timeout=60)
                if os.path.exists(temp_dl_path):
                    cached_cloud_downloads[video_name] = temp_dl_path
            except Exception as err:
                print(f"[evidence] download error for {video_name}: {err}")
                temp_dl_path = None
        if temp_dl_path and os.path.exists(temp_dl_path):
            try:
                cap = cv2.VideoCapture(temp_dl_path)
                cap.set(cv2.CAP_PROP_POS_MSEC, match_timestamp * 1000)
                ret, frame = cap.read()
                cap.release()
                if ret and frame is not None:
                    frame_path = save_matched_frame(frame, bbox, detection_id, event_dt=event_dt)
                    clip_path = save_clip_from_stored_video(
                        temp_dl_path, match_timestamp, bbox, target_type, detection_id, base_dt=video_start
                    )
            except Exception as err:
                print(f"[evidence] fallback extraction error: {err}")
    return frame_path, clip_path


def _build_near_misses(conn, query_id, near_candidates, cached_cloud_downloads):
    """Creates a snapshot frame + 5 s clip for each closest candidate and returns display entries."""
    entries = []
    for score, m, qt in _pick_near_candidates(near_candidates):
        with _db_lock:
            q_row = conn.execute("SELECT stored_status FROM queries WHERE query_id=?", (query_id,)).fetchone()
            if q_row and q_row["stored_status"] == "disabled":
                return []

        video_name = m.get("video_name", "")
        video_path = m.get("video_path", "")
        match_timestamp = float(m.get("time", 0.0) or 0.0)

        resolved_local = _resolve_local_video_path(video_path, video_name, conn=conn)
        is_local = bool(resolved_local and os.path.exists(resolved_local))
        if is_local:
            video_path = resolved_local

        drive_file_id = m.get("google_drive_file_id")
        if not drive_file_id:
            try:
                rec = db_get_recording_by_filename(conn, video_name)
                if rec and rec.get("google_drive_file_id"):
                    drive_file_id = rec["google_drive_file_id"]
            except Exception:
                pass

        video_start = _video_start_time(conn, video_path, video_name)
        event_dt = video_start + timedelta(seconds=match_timestamp)
        detection_id = str(uuid.uuid4())[:8]
        bbox = m.get("bbox")
        frame_path, clip_path = _cut_evidence(
            conn, video_name, video_path, drive_file_id, match_timestamp, bbox, qt["type"],
            video_start, event_dt, detection_id, cached_cloud_downloads,
        )

        drive_view_path = m.get("google_drive_path") or (
            f"https://drive.google.com/file/d/{drive_file_id}/view" if drive_file_id else video_name
        )
        event_date, event_time = _event_labels(video_name, event_dt)
        entries.append({
            "id": f"near-{detection_id}",
            "query_id": query_id,
            "target_type": qt["type"],
            "source": "stored",
            "video_name": video_name,
            "video_path": drive_view_path,
            "timestamp_sec": match_timestamp,
            "similarity_score": float(score),
            "threshold": float(qt.get("thresh", 0.0)),
            "frame_path": os.path.basename(frame_path) if frame_path else "",
            "clip_path": os.path.basename(clip_path) if clip_path else "",
            "bbox": bbox or [],
            "detection_date": event_date,
            "detection_time": event_time,
            "plate_text": "",
            "plate_status": "not_applicable",
            "near_miss": True,
        })
        print(f"[near-miss] candidate {len(entries)}: {video_name} @ {match_timestamp:.0f}s score={score:.4f}")
    return entries


# --- plate-only search ---------------------------------------------------------
# Search by typed number plate, without a photo. The plates are read when a video is indexed (plate_reader.py),
# so a search only compares text; a video that was not read yet is read by the first search that needs it.
PLATE_VERIFIED_RATIO = 0.95                   # at or above: "verified"; below (but a match): "partial"
PLATE_DEDUP_SEC = 15.0                        # one result per vehicle sighting
PLATE_MAX_RESULTS = 30


def _drive_id_for(conn, m):
    fid = m.get("google_drive_file_id")
    if fid:
        return fid
    try:
        rec = db_get_recording_by_filename(conn, m.get("video_name", ""))
        return (rec or {}).get("google_drive_file_id") or ""
    except Exception:
        return ""


_DOWNLOAD_ATTEMPTS = 3            # tries per video before giving up on it for this search
_DOWNLOAD_RETRY_WAIT_SEC = 5.0    # waits 5 s, then 10 s


def _cleanup_cache(cache):
    """Deletes the temporary video downloads kept in `cache` (video name -> file path)."""
    for path in list(cache.values()):
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass


def _is_offline_error(err):
    """True when err comes from a failed DNS lookup, which means this computer has no internet connection."""
    seen = set()
    while err is not None and id(err) not in seen:
        seen.add(id(err))
        if isinstance(err, socket.gaierror):
            return True
        text = str(err)
        if "NameResolutionError" in text or "getaddrinfo failed" in text or "Failed to resolve" in text:
            return True
        err = err.__cause__ or err.__context__
    return False


def _downloaded_video(name, drive_file_id, cache):
    """Path of a temporary local copy of a Drive video, downloaded once per search; None if that failed."""
    path = cache.get(name)
    if not path or not os.path.exists(path):
        if cache.get(f"failed::{name}") is not None:
            return None   # this video could not be downloaded before
        if cache.get("offline::") is not None:
            return None   # Google Drive could not be reached earlier in this search
        path = os.path.join(TEMP_DOWNLOADS_DIR, f"cloud_dl_{name}")
        print(f"[plate-search] downloading {name} once to read its plates...")
        last_err = None
        for attempt in range(1, _DOWNLOAD_ATTEMPTS + 1):
            try:
                gdrive_storage.download_file(drive_file_id, path, timeout=60)
                if not os.path.exists(path):
                    raise RuntimeError("the download produced no file")
                cache[name] = path
                last_err = None
                break
            except Exception as err:   # e.g. a short network or DNS failure: wait and try again
                last_err = err
                if _is_offline_error(err):
                    # the computer cannot resolve Google's address: every other video would fail the same way
                    print(f"[plate-search] Google Drive cannot be reached (no internet); "
                          f"skipping the videos that are only on Drive")
                    cache["offline::"] = ""
                    break
                if attempt < _DOWNLOAD_ATTEMPTS:
                    wait = _DOWNLOAD_RETRY_WAIT_SEC * attempt
                    print(f"[plate-search] download of {name} failed (attempt {attempt}/{_DOWNLOAD_ATTEMPTS}); "
                          f"retrying in {wait:.0f}s...")
                    time.sleep(wait)
        if last_err is not None:
            print(f"[plate-search] could not download {name}: {last_err}")
            cache[f"failed::{name}"] = ""
            return None
    return path


def _video_file(conn, m, drive_file_id, cache):
    """A file of the vector's video on this computer: the local recording, else a temporary download, else None."""
    name = m.get("video_name", "")
    local = _resolve_local_video_path(m.get("video_path", ""), name, conn=conn)
    if local:
        return local
    if not (drive_file_id and gdrive_storage.is_configured()):
        return None
    return _downloaded_video(name, drive_file_id, cache)


def _vehicle_type_near(vectors, ts, box):
    """Type of the indexed vehicle that carries the plate, or the general "vehicle" if none was indexed there."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    best = None
    for m in vectors:
        b = m.get("bbox") or [0, 0, 0, 0]
        gap = abs(float(m.get("time", 0.0) or 0.0) - ts)
        if m.get("type") in ("person", "bicycle") or gap > 1.0:
            continue
        w, h = (b[2] - b[0]) * 0.25, (b[3] - b[1]) * 0.25
        if b[0] - w <= cx <= b[2] + w and b[1] - h <= cy <= b[3] + h and (best is None or gap < best[0]):
            best = (gap, m["type"])
    return best[1] if best else GENERIC_VEHICLE_TYPE


def _plate_hits(plate, known):
    """
    Compares a plate with the saved sightings {video: sightings}.
    Returns (hits, reads): hits (similarity, video, time, plate box, text), one per sighting; reads are all of the
    best readings (similarity, text, video, time), for the "closest readings" note.
    """
    reads = []
    hits = []
    for video_name, sightings in known.items():
        for s in sightings:
            is_match, ratio, text, moment = compare_with_sighting(plate, s)
            if moment is None:
                continue
            reads.append((ratio, text, video_name, moment["time"]))
            if is_match:
                hits.append((ratio, video_name, moment["time"], moment["bbox"], text))
                print(f"[plate-search] hit: {video_name} @ {moment['time']:.0f}s read '{text}' ({ratio * 100:.0f}%)")

    # one result per sighting: best reading first, drop others within PLATE_DEDUP_SEC in the same video
    hits.sort(key=lambda h: h[0], reverse=True)
    kept = []
    for h in hits:
        if any(k[1] == h[1] and abs(k[2] - h[2]) < PLATE_DEDUP_SEC for k in kept):
            continue
        kept.append(h)
        if len(kept) >= PLATE_MAX_RESULTS:
            break
    kept.sort(key=lambda h: (h[1], h[2]))
    return kept, reads


def _plate_confidence(ratio, look, usual):
    """
    Plate similarity, raised by how far the looks agree with the photo. Looks up to the limit for a match ("usual")
    add nothing, because other vehicles reach that as well.
    """
    extra = min(1.0, max(0.0, (look - usual) / (1 - usual)))
    return 1 - (1 - ratio) * (1 - extra)


def _save_plate_hit(conn, query_id, hit, vectors, cached, confidence=None):
    """Saves one hit of _plate_hits as a result. confidence: replaces the similarity of the plate as its score."""
    ratio, video_name, ts, box, candidate = hit
    m = vectors[0]
    drive_file_id = _drive_id_for(conn, m)
    video_path = m.get("video_path", "")
    video_start = _video_start_time(conn, video_path, video_name)
    event_dt = video_start + timedelta(seconds=ts)
    detection_id = str(uuid.uuid4())[:8]
    vtype = _vehicle_type_near(vectors, ts, box)
    event_date, event_time = _event_labels(video_name, event_dt)
    frame_path, clip_path = _cut_evidence(
        conn, video_name, video_path, drive_file_id, ts, box, vtype,
        video_start, event_dt, detection_id, cached,
    )
    drive_view = m.get("google_drive_path") or (
        f"https://drive.google.com/file/d/{drive_file_id}/view" if drive_file_id else video_name
    )
    db_add_detection(
        conn,
        query_id=query_id,
        target_type=vtype,
        source="stored",
        video_name=video_name,
        video_path=drive_view,
        timestamp_sec=ts,
        similarity_score=ratio if confidence is None else confidence,
        frame_path=frame_path or "",
        clip_path=clip_path or "",
        bbox=box,
        detection_date=event_date,
        detection_time=event_time,
        plate_text=candidate,
        plate_status="verified" if ratio >= PLATE_VERIFIED_RATIO else "partial",
    )


# --- vehicles by their looks ------------------------------------------------------
# The stored vehicle vectors are 70 % shape (DINOv2) and 30 % colour. The same vehicle seen from another side has a
# rather different shape, so the look-alikes shown to the user weigh both equally: on real footage that ranks the
# right vehicle higher. Looks alone cannot prove that it is the same vehicle; the limits for a match stay strict.
VEHICLES_PER_VIDEO = 5
LOOK_ALIKE_MIN_SCORE = 0.30
_MIN_VEHICLE_PX = 45       # smaller ones are rejected by the engine as well


def _no_vectors(video_name):
    """Stands for a video in which no face or vehicle was found: it can still contain a plate."""
    return {"video_name": video_name, "video_path": "", "type": "person"}


def _box_overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / float((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


def _vehicle_scores(index_manager, count, member):
    """(stored similarity, shape similarity, colour similarity) of every index position with one photo, or None."""
    emb = member["emb"].reshape(1, -1).astype("float32")
    even = emb.copy()
    even[:, :384] *= 0.5 / 0.7
    even[:, 384:] *= 0.5 / 0.3
    scores = []
    for query in (emb, even):
        D, I = index_manager.search(query, count)
        if D is None:
            return None
        row = np.full(count, -1.0, dtype="float32")
        valid = (I[0] >= 0) & (I[0] < count)
        row[I[0][valid]] = D[0][valid]
        scores.append(row)
    total, even_score = scores
    shape = (total - 0.6 * even_score) / 0.4   # total = 0.7 shape + 0.3 colour, even = 0.5 shape + 0.5 colour
    return total, shape, 2 * even_score - shape


def _vehicle_candidates(engine, index_manager, metadata, allowed, group):
    """
    (strong, look_alikes), both [(score, vector metadata, query photo)], best first, every vehicle once per place.
    strong: near or above all limits of a match. look_alikes: the most similar ones, whatever their score.
    """
    strong, alike = [], []
    for member in group:
        scores = _vehicle_scores(index_manager, len(metadata), member)
        if scores is None:
            continue
        total, shape, colour = scores
        even = (shape + colour) / 2
        good = ((total >= float(member.get("thresh", engine.vehicle_threshold)) - 0.03)
                & (shape >= engine.vehicle_dino_min - 0.03) & (colour >= VEHICLE_COLOR_THRESHOLD - 0.05))
        for i in np.flatnonzero(good | (even >= LOOK_ALIKE_MIN_SCORE)):
            m, b = metadata[i], metadata[i].get("bbox") or [0, 0, 0, 0]
            if (allowed is not None and i not in allowed) or not is_compatible_target_type(m["type"], member["type"]):
                continue
            if b[2] - b[0] < _MIN_VEHICLE_PX or b[3] - b[1] < _MIN_VEHICLE_PX:
                continue
            if good[i]:
                strong.append((float(total[i]), m, member))
            alike.append((float(even[i]), m, member))

    def distinct(found, limit):
        kept, per_video = [], defaultdict(list)
        for c in sorted(found, key=lambda c: c[0], reverse=True):
            same_video = per_video[c[1].get("video_name")]
            if len(same_video) >= VEHICLES_PER_VIDEO or any(
                    abs(float(k["time"]) - float(c[1]["time"])) <= 3 or _box_overlap(k["bbox"], c[1]["bbox"]) > 0.5
                    for k in same_video):
                continue
            same_video.append(c[1])
            kept.append(c)
            if limit and len(kept) >= limit:
                break
        return kept

    return distinct(strong, None), distinct(alike, 3 * NEAR_MISS_MAX)


def _look_near(index_manager, metadata, allowed, group, hit):
    """How much the vehicle that carries the plate of a hit looks like the photo (0 if no vehicle was indexed there)."""
    _ratio, video_name, ts, box, _text = hit
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    spots = [i for i, m in enumerate(metadata)
             if m.get("video_name") == video_name and (allowed is None or i in allowed)
             and m.get("type") != "person" and abs(float(m.get("time", 0.0)) - ts) <= 1.5
             and m["bbox"][0] <= cx <= m["bbox"][2] and m["bbox"][1] <= cy <= m["bbox"][3]]
    best = 0.0
    for member in (group if spots else []):
        scores = _vehicle_scores(index_manager, len(metadata), member)
        if scores is not None:
            best = max(best, float(scores[0][spots].max()))
    return best


def _carries_other_plate(plate, sightings, m):
    """True if another, completely read plate was seen on this vehicle at least twice."""
    b, ts = m.get("bbox") or [0, 0, 0, 0], float(m.get("time", 0.0))
    for s in sightings or []:
        on_vehicle = any(abs(x["time"] - ts) <= 1.0 and b[0] <= (x["bbox"][0] + x["bbox"][2]) / 2 <= b[2]
                         and b[1] <= (x["bbox"][1] + x["bbox"][3]) / 2 <= b[3] for x in s)
        if on_vehicle and not compare_with_sighting(plate, s)[0]:
            texts = [t for x in s for t in x["texts"] if is_full_plate(t)]
            if any(texts.count(t) >= 2 for t in texts):
                return True
    return False


def _plate_note(plate, known, scoped_metadata, hits):
    """What the user is told about the plate in a photo search. hits: those of _plate_hits."""
    if not plate:
        return "No number plate could be read in the photo, so only the looks of the vehicle were compared."
    if any(h[0] >= PLATE_VERIFIED_RATIO for h in hits):
        note = f"Number plate {plate} was found."
    elif hits:
        note = f"Number plate {plate} was only partly readable in the video, so check the result by eye."
    else:
        note = f"Number plate {plate} was not found in the {len(known)} video(s) whose plates were read."
    unread = len({m.get("video_name") for m in scoped_metadata} - set(known))
    if unread:
        note += f" The plates of {unread} more video(s) were not read yet."
    return note
# --- end vehicles by their looks ----------------------------------------------------


def search_stored_by_plate(engine, conn, query_id, plate_text, index_manager,
                           date_from=None, date_to=None, hour_from=None, hour_to=None, drive_scope=None,
                           manual_videos=None):
    """
    Finds a vehicle in the stored videos from its number plate alone (no photo).
    manual_videos: search these "My Videos" files (names in the index) instead of the CCTV videos.
    Returns the number of matches saved as detections.
    """
    clear_near_misses(query_id)
    plate = str(plate_text or "").strip().upper()
    _set_search_info(query_id, done=0, total=0, note="Preparing plate search...")

    if not plate:
        _set_search_info(query_id, note="No plate was entered.")
        return 0
    metadata = index_manager.metadata_snapshot()
    if not metadata and not manual_videos:
        _set_search_info(query_id, note="The video index is empty. Index the recordings first.")
        return 0

    scope = build_drive_scope(drive_scope, date_from, date_to, hour_from, hour_to)
    allowed = _compute_allowed(conn, metadata, scope, manual_videos)
    if allowed is not None and not allowed and not manual_videos:
        _set_search_info(query_id, note="No indexed videos in the selected dates. Index the recordings first.")
        return 0

    videos = {}   # video name -> its index vectors
    for i in (range(len(metadata)) if allowed is None else sorted(allowed)):
        videos.setdefault(metadata[i].get("video_name", ""), []).append(metadata[i])
    for name in manual_videos or []:
        # a video in which no face or vehicle was found still has plates to compare
        videos.setdefault(name, [_no_vectors(name)])
    dt_cache = {}
    newest_first = sorted(videos, reverse=True,
                          key=lambda name: _video_datetime(videos[name][0], conn, dt_cache) or datetime.min)
    known = load_sightings(newest_first)
    unread = [name for name in newest_first if name not in known]
    print(f"[plate-search] looking for '{plate}' in {len(videos)} video(s); {len(unread)} of them must be read first")

    cached = {}   # video name -> temporary downloaded copy (shared with the evidence step below)
    failed = []   # videos that could not be read

    def canceled():
        with _db_lock:
            q_row = conn.execute("SELECT stored_status FROM queries WHERE query_id=?", (query_id,)).fetchone()
        # a deleted query has no row any more: that stops the search as well
        return q_row is None or q_row["stored_status"] == "disabled"

    # 1. videos whose plates were not read while indexing
    problem = plate_reader_problem() if unread else None
    if problem:
        print(f"[plate-search] {problem}")
        failed, unread = unread, []
    for n, video_name in enumerate(unread):
        if canceled():
            break
        where = f"video {n + 1} of {len(unread)}"
        _set_search_info(query_id, done=n, total=len(unread),
                         note=f"Opening {shown_name(video_name)} ({where}; a long video can take some minutes to download)")
        try:
            first = videos[video_name][0]
            path = _video_file(conn, first, _drive_id_for(conn, first), cached)
            if not path:
                raise RuntimeError("the video is not available")
            print(f"[plate-search] reading the plates in {video_name}...")
            sightings = scan_video(path, canceled=canceled, progress=lambda done, length: _set_search_info(
                query_id, done=n, total=len(unread),
                note=f"Reading plates in {shown_name(video_name)} ({where}): {int(done) // 60} of {int(length) // 60} min"))
            if sightings is not None:
                save_sightings(video_name, sightings)
                known[video_name] = sightings
        except Exception as err:
            print(f"[plate-search] could not read {video_name}: {err}")
            failed.append(video_name)
    if canceled():
        print(f"[plate-search] Query {query_id} was canceled. Stopping.")
        _cleanup_cache(cached)
        return 0

    # 2. compare every sighting with the typed plate
    kept, reads = _plate_hits(plate, known)

    count = 0
    try:
        for hit in kept:
            _save_plate_hit(conn, query_id, hit, videos[hit[1]], cached)
            count += 1
    finally:
        _cleanup_cache(cached)

    note_tail = ""
    summary = f"{len(reads)} plate sighting(s) were compared in {len(known)} video(s)."
    if not kept and reads:
        best, seen = [], set()
        for ratio, text, vname, rts in sorted(reads, key=lambda r: r[0], reverse=True):
            if text in seen:
                continue
            seen.add(text)
            best.append(f"{text} ({ratio * 100:.0f}%, {int(rts) // 60}:{int(rts) % 60:02d} into {shown_name(vname)})")
            if len(best) >= 3:
                break
        summary += " Closest readings: " + "; ".join(best) + "."
    note_tail = f"{note_tail} {summary}".strip()
    print(f"[plate-search] {summary}")
    if failed:
        read_note = f"{len(failed)} of {len(videos)} video(s) could not be read, so this result is incomplete."
        if problem:
            read_note += f" {problem}"
        note_tail = f"{note_tail} {read_note}".strip()
        print(f"[plate-search] {read_note}")
    _set_search_info(query_id, done=len(videos), total=len(videos), note=note_tail)
    print(f"[plate-search] finished: {count} sighting(s) of '{plate}'")
    return count
# --- end plate-only search -----------------------------------------------------


def search_stored_videos(engine, conn, query_id, query_targets, index_manager, date_from=None, date_to=None, hour_from=None, hour_to=None, drive_scope=None, manual_videos=None):
    """
    Performs FAISS nearest neighbor search across stored video embeddings.
    Extracts match clips and logs detection with actual historical wall-clock time.
    Optionally limited to chosen Drive date/hour folders (drive_scope, or date_from/date_to/hour_from/hour_to),
    or to chosen "My Videos" files (manual_videos: their names in the index).
    """
    clear_near_misses(query_id)
    metadata = index_manager.metadata_snapshot()
    if not metadata:
        print(
            "[stored-search] index is empty so far - stored videos are auto-indexed in the "
            "background as 5-minute recordings finish; or run index command to bulk index."
        )
        return 0

    # FAISS returns positions in the FULL index, so keep the full metadata list and only
    # remember which positions are inside the requested scope.
    scope = build_drive_scope(drive_scope, date_from, date_to, hour_from, hour_to)
    allowed = _compute_allowed(conn, metadata, scope, manual_videos)
    if allowed is not None and not allowed:
        print(
            "[stored-search] No indexed videos in the selected folders. "
            "If recordings exist there, they may not be indexed yet."
        )
        return 0

    scoped_metadata = metadata if allowed is None else [metadata[i] for i in allowed]

    indexed_types = defaultdict(int)
    for m in scoped_metadata:
        indexed_types[m["type"]] += 1
    vehicle_types_wanted = {t["type"] for t in query_targets if t["type"] != "person"}
    for vt in vehicle_types_wanted:
        matching_count = sum(
            cnt
            for t_name, cnt in indexed_types.items()
            if is_compatible_target_type(t_name, vt)
        )
        if matching_count == 0:
            print(
                f"[stored-search] WARNING: query has a '{vt}' target but the index has "
                f"0 matching vectors ({dict(indexed_types)})."
            )

    match_count = 0
    near_candidates = []  # (score, vector metadata, query photo) for person faces just below the threshold
    cached_cloud_downloads = {}  # video_name -> temp_local_path
    known_plates = None          # saved plate sightings of the searched videos, loaded when a photo shows a plate
    notes = []                   # shown under the results

    try:
        # Targets that share a "group" (several photos of the same subject) are searched together:
        # a video counts if ANY photo of the group matches, scored by the best photo.
        for group in _group_query_targets(query_targets):
            qt = group[0]
            if len(group) > 1:
                print(f"[stored-search] Searching {len(group)} photos of the same {qt['type']} together")

            # video_name -> (best score, vector metadata, the query photo that produced that score)
            best_per_video = {}
            for member in (group if qt["type"] == "person" else []):
                query_vector = member["emb"].reshape(1, -1).astype("float32")
                if allowed is not None:
                    # Scoped search: look through the whole index so out-of-range vectors cannot crowd out in-range ones
                    search_k = len(metadata)
                else:
                    search_k = min(len(metadata), max(TOP_K, 5000))
                D, I = index_manager.search(query_vector, search_k)
                if D is None:
                    continue

                for score, idx in zip(D[0], I[0]):
                    if idx == -1 or idx >= len(metadata):
                        continue
                    if allowed is not None and idx not in allowed:
                        continue
                    m = metadata[idx]
                    if not is_compatible_target_type(m["type"], member["type"]):
                        continue
                    min_score = member["thresh"]
                    if score < min_score:
                        if score >= (min_score - 0.08):
                            print(f"[STORED-PERSON-REJECT] Query: {query_id} | Video: {m.get('video_name')} @ {m.get('time', 0.0):.2f}s | Score: {score:.4f} < Thresh: {min_score:.2f} | Reason: below face similarity threshold")
                        if score >= NEAR_MISS_MIN_SCORE:
                            near_candidates.append((float(score), m, member))
                        continue
                    key = m["video_name"]
                    if key not in best_per_video or score > best_per_video[key][0]:
                        best_per_video[key] = (float(score), m, member)

            # Sort candidate matches by similarity score descending
            sorted_candidates = sorted(best_per_video.values(), key=lambda x: x[0], reverse=True)
            rel_floor = 0.0
            if qt["type"] != "person":
                # 1. the number plate, compared with the plates that were read in the videos
                plate = next((t["plate_text"] for t in group if t.get("plate_text")), "")
                plate_spots = []
                if plate:
                    if known_plates is None:
                        known_plates = load_sightings({m.get("video_name") for m in scoped_metadata} | set(manual_videos or []))
                    hits, _reads = _plate_hits(plate, known_plates)
                    for hit in hits:
                        vectors = [m for m in scoped_metadata if m.get("video_name") == hit[1]]
                        look = _look_near(index_manager, metadata, allowed, group, hit)
                        _save_plate_hit(conn, query_id, hit, vectors or [_no_vectors(hit[1])], cached_cloud_downloads,
                                        _plate_confidence(hit[0], look, float(qt.get("thresh", engine.vehicle_threshold))))
                        plate_spots.append(hit)
                        match_count += 1
                        print(f"[stored-search] plate match: {hit[1]} @ {hit[2]:.0f}s read '{hit[4]}' "
                              f"({hit[0] * 100:.0f}%), looks {look * 100:.0f}% alike")
                notes.append(_plate_note(plate, known_plates or {}, scoped_metadata, plate_spots))

                # 2. the looks: what reaches the strict limits is checked below, the rest is kept to show the closest
                sorted_candidates, look_alikes = _vehicle_candidates(engine, index_manager, metadata, allowed, group)
                near_candidates.extend(look_alikes)
                sorted_candidates = [
                    (score, m, dict(member, plate_text="")) for score, m, member in sorted_candidates
                    if not any(h[1] == m.get("video_name") and abs(h[2] - float(m.get("time", 0.0))) < PLATE_DEDUP_SEC
                               for h in plate_spots)
                    and not (plate and _carries_other_plate(plate, (known_plates or {}).get(m.get("video_name")), m))
                ]
                vehicle_min = float(qt.get("thresh", engine.vehicle_threshold))
                top_score = sorted_candidates[0][0] if sorted_candidates else 0.0
                rel_floor = max(vehicle_min, top_score - 0.07)
                sorted_candidates = [c for c in sorted_candidates if c[0] >= rel_floor]
                print(f"[stored-search] {qt['type']}: {len(sorted_candidates)} vehicle(s) look alike enough to be checked "
                      f"(top score {top_score:.3f}, threshold {vehicle_min:.2f})")

            # qt is rebound to the query photo that matched best for this video
            for score, m, qt in sorted_candidates:
                with _db_lock:
                    q_row = conn.execute("SELECT stored_status FROM queries WHERE query_id=?", (query_id,)).fetchone()
                    if q_row is None or q_row["stored_status"] == "disabled":   # deleted, or stopped
                        print(f"[stored-search] Query {query_id} stored search was disabled/canceled. Stopping.")
                        return match_count

                video_path = m.get("video_path", "")
                match_timestamp = m.get("time", 0.0)
                video_name = m.get("video_name", "")
                if qt["type"] == "person":
                    print(f"[STORED-PERSON-MATCH] Query: {query_id} | Video: {video_name} @ {match_timestamp:.2f}s | Score: {score:.4f} >= Thresh: {qt['thresh']:.2f} | Decision: ACCEPTED | BBox: {m.get('bbox')}")

                resolved_local = _resolve_local_video_path(video_path, video_name, conn=conn)
                is_local = bool(resolved_local and os.path.exists(resolved_local))
                if is_local:
                    video_path = resolved_local

                # Google Drive Check
                drive_file_id = m.get("google_drive_file_id")
                if not drive_file_id:
                    rec = db_get_recording_by_filename(conn, video_name)
                    if rec and rec.get("google_drive_file_id"):
                        drive_file_id = rec["google_drive_file_id"]

                if not drive_file_id and not is_manual_video(video_name) and gdrive_storage.is_configured():
                    try:
                        print(f"[DRIVE] Looking up Google Drive file ID for: {video_name}")
                        drive_file_id = gdrive_storage.get_file_id_by_name(video_name)
                    except Exception as lookup_err:
                        print(f"[DRIVE] Error finding {video_name} in Google Drive: {lookup_err}")
                        drive_file_id = None

                if not drive_file_id and not is_local:
                    print(f"[DRIVE-SEARCH] Skipping video (not found in Google Drive or active buffer): {video_name}")
                    continue

                if drive_file_id:
                    print(f"[DRIVE-SEARCH] Found Google Drive video: {video_name} (File ID: {drive_file_id})")
                else:
                    print(f"[DRIVE-SEARCH] Found active local buffer video: {video_name}")

                video_start = _video_start_time(conn, video_path, video_name)
                actual_event_time = video_start + timedelta(seconds=match_timestamp)
                detection_id = str(uuid.uuid4())[:8]
                undated = _undated(video_name)
                event_date, event_time = _event_labels(video_name, actual_event_time)

                frame_path = None
                clip_path = None
                drive_view_path = m.get("google_drive_path") or (f"https://drive.google.com/file/d/{drive_file_id}/view" if drive_file_id else video_name)
                plate_text = ""
                plate_status = "not_applicable"

                # 1. Process local copy if already present on disk (zero download time)
                if is_local:
                    try:
                        cap = cv2.VideoCapture(video_path)
                        cap.set(cv2.CAP_PROP_POS_MSEC, match_timestamp * 1000)
                        ret, frame = cap.read()
                        cap.release()

                        if ret and frame is not None:
                            # Secondary Target-Specific Verification for Vehicles
                            if qt["type"] != "person":
                                x1, y1, x2, y2 = m.get("bbox", [0, 0, frame.shape[1], frame.shape[0]])
                                cand_crop = frame[max(0, y1):min(frame.shape[0], y2), max(0, x1):min(frame.shape[1], x2)]
                                is_match, plate_text, plate_status, color_sim, decision_reason = (
                                    engine.verify_vehicle_target_match(
                                        qt,
                                        cand_crop,
                                        score,
                                        context_info=f"local {video_name} @ {match_timestamp}s",
                                        query_id=query_id,
                                    )
                                )
                                if not is_match:
                                    continue
                                if plate_status != "verified" and score < rel_floor:
                                    print(f"[stored-search] REJECTED {video_name} @ {match_timestamp}s: visual score {score:.3f} < relative margin {rel_floor:.3f}")
                                    continue

                            frame_path = save_matched_frame(
                                frame, m.get("bbox"), detection_id, event_dt=actual_event_time,
                                video_time=match_timestamp if undated else None,
                            )
                            clip_path = save_clip_from_stored_video(
                                video_path,
                                match_timestamp,
                                m.get("bbox"),
                                qt["type"],
                                detection_id,
                                base_dt=video_start,
                                show_video_time=undated,
                            )
                    except Exception as e:
                        print(f"[stored-search] Local clip extraction warning: {e}")

                # 2. Fast HTTP Range extraction directly from Google Drive (downloads ~3MB instead of 340MB)
                if not clip_path and drive_file_id and gdrive_storage.is_configured():
                    try:
                        print(f"[DRIVE-FAST] Extracting 5s clip directly from Google Drive: {video_name} (ID: {drive_file_id}) @ {match_timestamp}s...")
                        target_clip_name = f"clip_{actual_event_time.strftime('%Y%m%d_%H%M%S')}_{detection_id}.mp4"
                        target_frame_name = f"frame_{actual_event_time.strftime('%Y%m%d_%H%M%S')}_{detection_id}.jpg"
                        target_clip_dest = os.path.join(CLIPS_DIR, target_clip_name)
                        target_frame_dest = os.path.join(FRAMES_DIR, target_frame_name)

                        extracted_clip, extracted_frame, clean_frame = gdrive_storage.extract_fast_clip_and_frame(
                            drive_file_id,
                            match_timestamp,
                            target_clip_dest,
                            target_frame_dest,
                            bbox=m.get("bbox"),
                            target_type=(m.get("type") or qt["type"]) if qt["type"] == "vehicle" else qt["type"],
                            base_dt=video_start,
                        )
                        if clean_frame is not None and qt["type"] != "person":
                            fh, fw = clean_frame.shape[:2]
                            x1, y1, x2, y2 = m.get("bbox", [0, 0, fw, fh])
                            cand_crop = clean_frame[max(0, y1):min(fh, y2), max(0, x1):min(fw, x2)]
                            is_match, plate_text, plate_status, color_sim, decision_reason = (
                                engine.verify_vehicle_target_match(
                                    qt,
                                    cand_crop,
                                    score,
                                    context_info=f"drive-fast {video_name} @ {match_timestamp}s",
                                    query_id=query_id,
                                )
                            )
                            if (not is_match) or (plate_status != "verified" and score < rel_floor):
                                if is_match:
                                    print(f"[stored-search] REJECTED {video_name} @ {match_timestamp}s: visual score {score:.3f} < relative margin {rel_floor:.3f}")
                                if target_clip_dest and os.path.exists(target_clip_dest):
                                    try: os.remove(target_clip_dest)
                                    except OSError: pass
                                if target_frame_dest and os.path.exists(target_frame_dest):
                                    try: os.remove(target_frame_dest)
                                    except OSError: pass
                                continue

                        if extracted_clip:
                            clip_path = extracted_clip
                            print(f"[DRIVE-FAST] SUCCESS: Extracted clip: {clip_path}")
                        if extracted_frame:
                            frame_path = extracted_frame
                            print(f"[DRIVE-FAST] SUCCESS: Extracted frame: {frame_path}")
                    except Exception as fast_err:
                        print(f"[DRIVE-FAST] Fast range extraction note: {fast_err}")

                # 3. Fallback to full temporary download if fast extraction was unavailable
                if not clip_path and drive_file_id and gdrive_storage.is_configured():
                    temp_dl_path = cached_cloud_downloads.get(video_name)
                    if not temp_dl_path or not os.path.exists(temp_dl_path):
                        temp_dl_path = os.path.join(TEMP_DOWNLOADS_DIR, f"cloud_dl_{video_name}")
                        try:
                            print(f"[DRIVE] Downloading video from Google Drive fallback: {video_name} (ID: {drive_file_id})...")
                            gdrive_storage.download_file(drive_file_id, temp_dl_path, timeout=60)
                            if os.path.exists(temp_dl_path):
                                cached_cloud_downloads[video_name] = temp_dl_path
                                print(f"[DRIVE] Successfully cached: {temp_dl_path}")
                        except Exception as dl_err:
                            print(f"[DRIVE] Download error for {video_name}: {dl_err}")
                            temp_dl_path = None

                    if temp_dl_path and os.path.exists(temp_dl_path):
                        try:
                            cap = cv2.VideoCapture(temp_dl_path)
                            cap.set(cv2.CAP_PROP_POS_MSEC, match_timestamp * 1000)
                            ret, frame = cap.read()
                            cap.release()

                            if ret and frame is not None:
                                if qt["type"] != "person":
                                    x1, y1, x2, y2 = m.get("bbox", [0, 0, frame.shape[1], frame.shape[0]])
                                    cand_crop = frame[max(0, y1):min(frame.shape[0], y2), max(0, x1):min(frame.shape[1], x2)]
                                    is_match, plate_text, plate_status, color_sim, decision_reason = (
                                        engine.verify_vehicle_target_match(
                                            qt,
                                            cand_crop,
                                            score,
                                            context_info=f"drive-full {video_name} @ {match_timestamp}s",
                                            query_id=query_id,
                                        )
                                    )
                                    if not is_match:
                                        continue
                                    if plate_status != "verified" and score < rel_floor:
                                        print(f"[stored-search] REJECTED {video_name} @ {match_timestamp}s: visual score {score:.3f} < relative margin {rel_floor:.3f}")
                                        continue

                                frame_path = save_matched_frame(
                                    frame, m.get("bbox"), detection_id, event_dt=actual_event_time
                                )
                                clip_path = save_clip_from_stored_video(
                                    temp_dl_path,
                                    match_timestamp,
                                    m.get("bbox"),
                                    qt["type"],
                                    detection_id,
                                    base_dt=video_start,
                                )
                        except Exception as err:
                            print(f"[stored-search] Cloud video fallback extraction error: {err}")

                # If no clip could be created or candidate was rejected, skip logging detection
                if not clip_path and not is_local:
                    continue

                # Log verified match detection with frame & clip
                db_add_detection(
                    conn,
                    query_id=query_id,
                    target_type=(m.get("type") or qt["type"]) if qt["type"] == "vehicle" else qt["type"],
                    source="stored",
                    video_name=video_name,
                    video_path=drive_view_path,
                    timestamp_sec=match_timestamp,
                    similarity_score=score,
                    frame_path=frame_path or "",
                    clip_path=clip_path or "",
                    bbox=m.get("bbox", []),
                    detection_date=event_date,
                    detection_time=event_time,
                    plate_text=plate_text or qt.get("plate_text", ""),
                    plate_status=plate_status,
                )
                match_count += 1
                print(
                    f"[API] Verified Stored match #{match_count}: {qt['type']} in {video_name} @ {match_timestamp}s "
                    f"({score*100:.1f}%) -> Frame: {frame_path} | Clip: {clip_path}"
                )

        if notes:
            _set_search_info(query_id, note=" ".join(dict.fromkeys(notes)))
        # No real match: keep the closest faces and vehicles so the operator can check them by eye
        if match_count == 0 and near_candidates:
            try:
                entries = _build_near_misses(conn, query_id, near_candidates, cached_cloud_downloads)
                with _near_lock:
                    _near_misses[str(query_id)] = entries
                print(f"[stored-search] No match above the threshold; kept {len(entries)} closest candidate(s)")
            except Exception as err:
                print(f"[near-miss] could not build candidates: {err}")
    finally:
        # Cleanup cached temporary downloads
        for path in cached_cloud_downloads.values():
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    return match_count