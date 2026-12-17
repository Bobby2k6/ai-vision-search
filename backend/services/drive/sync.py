"""
Google Drive History Synchronization and SQLite Database Reconciliation.
"""
import os
import re
import json
import uuid
import requests
from datetime import datetime, timedelta
from backend.config import get_video_start_time, VIDEO_BUFFER_DIR, RECORDING_SEGMENT_SECONDS  # get_video_start_time: used by upload_pending_buffer_recordings

# e.g. WIN_20261109_13_56_57_Pro.mp4 -> 2026-11-09 13:56:57 (used only to refine the time inside a day folder)
_NAME_TS_RE = re.compile(r"(\d{4})[-_]?(\d{2})[-_]?(\d{2})[-_ T](\d{2})[-_:]?(\d{2})[-_:]?(\d{2})")


class DriveSyncMixin:
    """Provides query history backup, cloud recording indexing sync, and buffer uploads."""

    def get_or_create_history_root_folder(self):
        """Finds or creates top-level 'History' folder in Google Drive."""
        return self.get_or_create_folder("History", parent_id=self.root_folder_id or "root")

    def get_or_create_query_history_folder(self, query_id, query_name=""):
        """Creates/retrieves: Google Drive / History / <Query_Name>_<Query_ID> /."""
        history_root_id = self.get_or_create_history_root_folder()
        clean_name = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in (query_name or "Target").strip())
        clean_name = "_".join(filter(None, clean_name.split("_"))) or "Target"
        folder_name = f"{clean_name}_{query_id}"
        folder_id = self.get_or_create_folder(folder_name, parent_id=history_root_id)
        return folder_id, folder_name

    def sync_query_history_to_drive(self, conn, query_id):
        """Synchronizes all history data for a query to Google Drive."""
        if not self.is_configured():
            return {"ok": False, "error": "Google Drive not configured"}

        try:
            with conn:
                q = conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
                if not q:
                    return {"ok": False, "error": "Query not found"}
                q_dict = dict(q)
                detections = [
                    dict(r) for r in conn.execute(
                        "SELECT * FROM detections WHERE query_id=? ORDER BY id ASC", (query_id,)
                    ).fetchall()
                ]

            q_name = q_dict.get("query_name") or "Target"
            folder_id, folder_name = self.get_or_create_query_history_folder(query_id, q_name)

            try:
                conn.execute("UPDATE queries SET drive_folder_id=? WHERE query_id=?", (folder_id, query_id))
                conn.commit()
            except Exception:
                pass

            import tempfile
            temp_dir = tempfile.mkdtemp(prefix=f"gdrive_sync_{query_id}_")

            img_path = q_dict.get("image_path")
            if img_path and os.path.exists(img_path):
                ext = os.path.splitext(img_path)[1] or ".jpg"
                target_fname = f"target_image_{query_id}{ext}"
                try:
                    self.upload_file(img_path, parent_folder_id=folder_id, target_filename=target_fname)
                except Exception as e:
                    print(f"[gdrive-sync] Warning uploading target image: {e}")

            report_data = {
                "query_id": query_id,
                "query_name": q_name,
                "uploaded_at": q_dict.get("uploaded_at"),
                "stored_status": q_dict.get("stored_status"),
                "live_status": q_dict.get("live_status"),
                "target_summary": q_dict.get("target_summary"),
                "total_matches": len(detections),
                "synced_at": datetime.now().isoformat(timespec="seconds"),
                "detections": detections,
            }
            json_report_path = os.path.join(temp_dir, "history_report.json")
            with open(json_report_path, "w", encoding="utf-8") as f:
                json.dump(report_data, f, indent=2, ensure_ascii=False)
            self.upload_file(json_report_path, parent_folder_id=folder_id, target_filename="history_report.json", mime_type="application/json")

            csv_report_path = os.path.join(temp_dir, "history_report.csv")
            import csv
            with open(csv_report_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Query ID", "Query Name", "Detection ID", "Event Date", "Event Time",
                    "Source", "Target Type", "Match Score %", "Video Name", "Video Offset (s)",
                    "Frame File", "Clip File"
                ])
                for d in detections:
                    score_pct = f"{(d.get('similarity_score', 0) * 100):.1f}%"
                    writer.writerow([
                        query_id,
                        q_name,
                        d.get("id"),
                        d.get("detection_date"),
                        d.get("detection_time"),
                        d.get("source"),
                        d.get("target_type"),
                        score_pct,
                        d.get("video_name") or "",
                        d.get("timestamp_sec") or 0.0,
                        os.path.basename(d.get("frame_path") or ""),
                        os.path.basename(d.get("clip_path") or ""),
                    ])
            self.upload_file(csv_report_path, parent_folder_id=folder_id, target_filename="history_report.csv", mime_type="text/csv")

            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)

            print(f"[gdrive-sync] Synced history for Query #{query_id} ('{q_name}') -> Google Drive ({folder_name}/) [ID: {folder_id}]")
            return {
                "ok": True,
                "query_id": query_id,
                "query_name": q_name,
                "folder_id": folder_id,
                "folder_name": folder_name,
                "match_count": len(detections),
            }
        except Exception as e:
            print(f"[gdrive-sync] Error syncing query #{query_id} to Google Drive: {e}")
            return {"ok": False, "error": str(e)}

    def sync_all_history_to_drive(self, conn):
        """Syncs all queries and their match history into Google Drive / History /."""
        with conn:
            q_rows = conn.execute("SELECT query_id FROM queries").fetchall()
        results = []
        for r in q_rows:
            res = self.sync_query_history_to_drive(conn, r["query_id"])
            results.append(res)
        return {
            "ok": True,
            "synced_count": sum(1 for r in results if r.get("ok")),
            "total_queries": len(q_rows),
            "details": results,
        }

    def _list_all_drive_folders(self):
        """Returns {folder_id: {"name": ..., "parent": ...}} for every folder in Google Drive (a few API calls)."""
        headers = self._get_auth_headers()
        url = f"{self.DRIVE_API_BASE}/files"
        query = "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        folders = {}
        page_token = None
        while True:
            params = {
                "q": query,
                "spaces": "drive",
                "fields": "nextPageToken, files(id, name, parents)",
                "pageSize": 1000,
            }
            if page_token:
                params["pageToken"] = page_token
            resp = requests.get(url, headers=headers, params=params, timeout=30)
            if resp.status_code != 200:
                raise RuntimeError(f"Could not list Google Drive folders: {resp.status_code} {resp.text[:200]}")
            data = resp.json()
            for f in data.get("files", []):
                parents = f.get("parents") or []
                folders[f["id"]] = {"name": f.get("name", ""), "parent": parents[0] if parents else None}
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return folders

    def _start_time_from_drive_folders(self, video, folders):
        """
        ONE rule for every video, whatever its file name (REC_..., WIN_..., anything):
          * DATE         = the Drive folder:   <root>/<year>/<month>/<day>/[<hour>/]video.mp4
          * TIME OF DAY  = the time digits in the file name (e.g. ..._20261109_135657.mp4 or
                           ..._20261109_13_56_57_... -> 13:56:57). If the name has no time,
                           the hour folder is used, or 00:00 when there is no hour folder.
        Returns None when the video is not inside such a date folder (e.g. clips/, frames/,
        History/, source_videos/ are skipped).
        """
        root = self.root_folder_id or "root"
        names = []
        reached_root = (root == "root")
        parent = (video.get("parents") or [None])[0]
        hops = 0
        while parent and hops < 12:
            if parent == root:
                reached_root = True
                break
            info = folders.get(parent)
            if not info:
                break  # reached My Drive itself (not a listed folder)
            names.append(info["name"])
            parent = info["parent"]
            hops += 1
        if not reached_root:
            return None  # stored outside the configured root folder

        nums = [int(n.strip()) if n.strip().isdigit() else None for n in names]  # closest folder first
        for p, year in enumerate(nums):
            if year is None or not (2000 <= year <= 2100) or len(names[p].strip()) != 4:
                continue
            month = nums[p - 1] if p >= 1 else None
            day = nums[p - 2] if p >= 2 else None
            hour = nums[p - 3] if p >= 3 else None
            if month is None or day is None or not (1 <= month <= 12) or not (1 <= day <= 31):
                continue
            try:
                folder_dt = datetime(year, month, day, hour if (hour is not None and 0 <= hour <= 23) else 0)
            except ValueError:
                continue

            # Time of day from the file name (same way for every name)
            m = _NAME_TS_RE.search(video.get("name", ""))
            if m:
                hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6))
                if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
                    return folder_dt.replace(hour=hh, minute=mm, second=ss)
            return folder_dt
        return None

    def sync_all_drive_recordings_to_db(self, conn):
        """Scans Google Drive recordings, registers new entries in SQLite, and updates IDs."""
        if not self.is_configured():
            return {"ok": False, "error": "Google Drive not configured"}

        try:
            drive_videos = self.list_all_drive_videos()
            folders = self._list_all_drive_folders()

            # Same rule for every video: it must sit in a year/month/day[/hour] folder (see
            # _start_time_from_drive_folders). Anything else (clips, frames, History...) is skipped.
            candidates = []
            skipped = 0
            for v in drive_videos:
                if not v.get("name"):
                    continue
                start_dt = self._start_time_from_drive_folders(v, folders)
                if start_dt is None:
                    skipped += 1
                    continue
                candidates.append((v, start_dt))

            with conn:
                existing_rows = {
                    r["filename"]: dict(r)
                    for r in conn.execute("SELECT * FROM recordings").fetchall()
                }

                new_count = 0
                updated_count = 0
                distinct_dates = set()

                for v, start_dt in candidates:
                    fname = v.get("name", "")
                    file_id = v.get("id", "")
                    drive_url = f"https://drive.google.com/file/d/{file_id}/view"

                    end_dt = start_dt + timedelta(seconds=300)
                    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
                    end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")
                    distinct_dates.add(start_dt.strftime("%Y-%m-%d"))

                    if fname not in existing_rows:
                        rec_id = str(uuid.uuid4())[:12]
                        conn.execute(
                            """
                            INSERT INTO recordings (
                                recording_id, start_time, end_time, filename, local_cache_path,
                                upload_status, google_drive_file_id, google_drive_path,
                                index_status, retry_count
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                rec_id, start_str, end_str, fname, "",
                                "uploaded", file_id, drive_url,
                                "pending", 0,
                            ),
                        )
                        new_count += 1
                    else:
                        existing = existing_rows[fname]
                        id_changed = (not existing.get("google_drive_file_id")
                                      or existing.get("google_drive_file_id") != file_id)
                        time_changed = existing.get("start_time") != start_str  # e.g. video moved to another day folder
                        if id_changed or time_changed:
                            conn.execute(
                                """
                                UPDATE recordings
                                SET google_drive_file_id=?, google_drive_path=?, upload_status='uploaded',
                                    start_time=?, end_time=?
                                WHERE filename=?
                                """,
                                (file_id, drive_url, start_str, end_str, fname),
                            )
                            updated_count += 1

                conn.commit()

            print(
                f"[gdrive-sync] Registered {new_count} new cloud recordings, updated {updated_count} IDs "
                f"from {len(candidates)} Google Drive videos across {len(distinct_dates)} days "
                f"({skipped} videos outside the date folders were skipped)."
            )
            return {
                "ok": True,
                "total_drive_recordings": len(candidates),
                "new_recordings_registered": new_count,
                "updated_recordings": updated_count,
                "dates": sorted(list(distinct_dates)),
            }
        except Exception as e:
            print(f"[gdrive-sync] Error synchronizing Google Drive recordings to DB: {e}")
            return {"ok": False, "error": str(e)}

    def upload_pending_buffer_recordings(self, conn):
        """Scans pending recordings from DB and video_buffer, uploading them to Google Drive."""
        if not self.is_configured():
            print("[gdrive-upload] ERROR: Google Drive is not configured.")
            return {"ok": False, "error": "Google Drive not configured"}

        pending_rows = conn.execute(
            "SELECT * FROM recordings WHERE upload_status != 'uploaded' ORDER BY start_time ASC"
        ).fetchall()

        disk_files = {}
        if os.path.exists(VIDEO_BUFFER_DIR):
            for f in os.listdir(VIDEO_BUFFER_DIR):
                if f.endswith(".mp4") and not f.endswith((".tmp", ".part")) and not f.startswith("_raw_"):
                    fp = os.path.join(VIDEO_BUFFER_DIR, f)
                    if os.path.exists(fp) and os.path.getsize(fp) > 1024:
                        disk_files[f] = fp

        targets_to_upload = []
        seen_filenames = set()

        for r in pending_rows:
            fn = r["filename"]
            lp = r["local_cache_path"]
            if not lp or not os.path.exists(lp):
                lp = disk_files.get(fn)
            if lp and os.path.exists(lp) and os.path.getsize(lp) > 1024:
                targets_to_upload.append((fn, lp, r["recording_id"]))
                seen_filenames.add(fn)

        for fn, lp in disk_files.items():
            if fn not in seen_filenames:
                targets_to_upload.append((fn, lp, None))
                seen_filenames.add(fn)

        print(f"[gdrive-upload] Found {len(targets_to_upload)} video recordings to upload to Google Drive.")
        uploaded_count = 0

        for idx, (filename, full_path, rec_id) in enumerate(targets_to_upload, 1):
            try:
                start_dt = get_video_start_time(full_path)
                size_mb = os.path.getsize(full_path) / (1024 * 1024)
                print(f"[gdrive-upload] [{idx}/{len(targets_to_upload)}] Uploading {filename} ({size_mb:.1f} MB)...")
                target_folder_id, hierarchy_path = self.get_or_create_folder_hierarchy(start_dt)
                file_id, drive_fname, web_link = self.upload_file(full_path, target_folder_id, target_filename=filename)

                if file_id:
                    drive_full_path = f"{hierarchy_path}/{drive_fname}"
                    end_dt = start_dt + timedelta(seconds=RECORDING_SEGMENT_SECONDS)
                    if not rec_id:
                        rec_id = str(uuid.uuid4())[:12]
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO recordings (
                                recording_id, start_time, end_time, filename, local_cache_path,
                                upload_status, google_drive_file_id, google_drive_path,
                                index_status, retry_count
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                rec_id, start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                                end_dt.strftime("%Y-%m-%d %H:%M:%S"), filename, "",
                                "uploaded", file_id, drive_full_path, "pending", 0,
                            )
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE recordings
                            SET upload_status='uploaded', google_drive_file_id=?, google_drive_path=?, local_cache_path=''
                            WHERE recording_id=? OR filename=?
                            """,
                            (file_id, drive_full_path, rec_id, filename)
                        )
                    conn.commit()
                    uploaded_count += 1
                    if os.path.exists(full_path):
                        try:
                            os.remove(full_path)
                            print(f"[gdrive-upload] Deleted local video file after cloud upload: {filename}")
                        except OSError as rm_err:
                            print(f"[gdrive-upload] Note deleting local file {filename}: {rm_err}")
                    print(f"[gdrive-upload] SUCCESS [{idx}/{len(targets_to_upload)}]: {filename} -> Drive ID: {file_id}")
            except Exception as e:
                print(f"[gdrive-upload] ERROR uploading {filename}: {e}")

        print(f"[gdrive-upload] Batch complete: {uploaded_count}/{len(targets_to_upload)} files successfully uploaded to Google Drive.")
        return {"ok": True, "uploaded_count": uploaded_count, "total": len(targets_to_upload)}