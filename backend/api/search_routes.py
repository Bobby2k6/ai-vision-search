"""
Search Query Management, Target Upload, and Retrieval Routes.
"""
import os
import glob
import json
import threading
import uuid
import base64
import sqlite3
import cv2
import numpy as np
from flask import Blueprint, jsonify, request
from werkzeug.utils import secure_filename
from backend.config import QUERY_DIR, is_compatible_target_type
from backend.database import (
    db_add_query,
    db_set_query_mode,
    db_set_target_summary,
    db_set_stored_status,
    db_set_live_status,
    db_set_query_plate,
    db_delete_query,
    db_clear_all_queries,
    _db_lock,
)
from backend.engine import _target_summary, _print_target_breakdown
from backend.search_stored import (
    search_stored_videos,
    search_stored_by_plate,
    get_near_misses,
    get_search_info,
    clear_near_misses,
)
from backend.gdrive import gdrive_storage
from backend.manual_uploads import UploadError
from . import get_engine, get_conn, get_matcher
from .manual_routes import get_manual_uploads

search_bp = Blueprint("search_api", __name__)


def _as_text(value):
    """Safely turns a form/JSON value (None, number, string) into a stripped string."""
    if value is None:
        return ""
    return str(value).strip()


def _read_drive_scope(raw):
    """Accepts the drive_scope sent by the frontend (JSON string or already-parsed dict)."""
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (TypeError, ValueError):
        print("[upload] Ignoring invalid drive_scope payload")
        return None


MAX_QUERY_IMAGES = 6  # photos of the same subject that can be searched together


def _bbox_area(target):
    b = target.get("bbox") or [0, 0, 0, 0]
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _main_subjects(targets):
    """For an extra photo of the same subject: keep the largest face and the most prominent vehicle."""
    persons = [t for t in targets if t["type"] == "person"]
    vehicles = [t for t in targets if t["type"] != "person"]
    chosen = []
    if persons:
        chosen.append(max(persons, key=_bbox_area))
    if vehicles:
        chosen.append(vehicles[0])  # extract_targets(is_query=True) already sorts by prominence
    return chosen


def _merge_extra_targets(primary_targets, extra_target_lists):
    """
    Adds the subjects found in extra photos to the query and tags them with the same "group" as the
    matching subject of the first photo, so every photo of that subject is searched together.
    """
    merged = list(primary_targets)
    for i, t in enumerate(merged):
        t.setdefault("group", f"g{i}")
    for targets in extra_target_lists:
        for t in _main_subjects(targets):
            main = next((p for p in merged if is_compatible_target_type(p["type"], t["type"])), None)
            t["group"] = main["group"] if main else f"extra_{t['type']}"
            merged.append(t)
    return merged


def _extract_extra_targets(engine, query_id, extra_files):
    """Saves extra photos next to the main query image and extracts their targets."""
    results = []
    for n, ef in enumerate(extra_files, start=1):
        safe = secure_filename(ef.filename) or f"photo{n}.jpg"
        path = os.path.join(QUERY_DIR, f"{query_id}_extra{n}_{safe}")
        ef.save(path)
        frame = cv2.imread(path)
        if frame is None:
            print(f"[upload] Extra photo #{n} could not be read: {ef.filename}")
            results.append([])
            continue
        results.append(engine.extract_targets(frame, is_query=True))
    return results


def _load_all_query_targets(engine, query_id, image_path):
    """Rebuilds query targets from the saved main image plus any saved extra photos."""
    primary = []
    frame = cv2.imread(image_path) if image_path and os.path.exists(image_path) else None
    if frame is not None:
        primary = engine.extract_targets(frame, is_query=True)
    extras = []
    for path in sorted(glob.glob(os.path.join(QUERY_DIR, f"{query_id}_extra*"))):
        fr = cv2.imread(path)
        if fr is not None:
            extras.append(engine.extract_targets(fr, is_query=True))
    return _merge_extra_targets(primary, extras) if extras else primary


def _run_stored_search_and_finalize(engine, conn, query_id, query_targets, index_manager, date_from=None, date_to=None, hour_from=None, hour_to=None, drive_scope=None, manual_videos=None):
    """Executes stored FAISS vector search in background and updates SQLite query status."""
    count = search_stored_videos(
        engine, conn, query_id, query_targets, index_manager,
        date_from, date_to, hour_from, hour_to, drive_scope, manual_videos,
    )
    try:
        with _db_lock:
            q = conn.execute("SELECT stored_status FROM queries WHERE query_id=?", (query_id,)).fetchone()
            if q and q["stored_status"] == "disabled":
                return
        db_set_stored_status(conn, query_id, "matched" if count else "no_match")
    except (sqlite3.ProgrammingError, sqlite3.OperationalError, sqlite3.InterfaceError, Exception):
        return
    if gdrive_storage.is_configured():
        threading.Thread(
            target=gdrive_storage.sync_query_history_to_drive,
            args=(conn, query_id),
            daemon=True,
        ).start()


def _make_plate_image(text, path):
    """Simple picture of the typed plate, used as the thumbnail of a plate-only search."""
    img = np.full((120, 360, 3), 245, dtype=np.uint8)
    cv2.rectangle(img, (4, 4), (355, 115), (30, 30, 30), 3)
    font, scale = cv2.FONT_HERSHEY_SIMPLEX, 1.6
    (tw, th), _ = cv2.getTextSize(text, font, scale, 3)
    while tw > 330 and scale > 0.5:
        scale -= 0.1
        (tw, th), _ = cv2.getTextSize(text, font, scale, 3)
    cv2.putText(img, text, (max(10, (360 - tw) // 2), (120 + th) // 2), font, scale, (20, 20, 20), 3, cv2.LINE_AA)
    cv2.imwrite(path, img)


def _run_plate_search_and_finalize(engine, conn, query_id, plate, index_manager, date_from=None, date_to=None,
                                   hour_from=None, hour_to=None, drive_scope=None, manual_videos=None):
    """Plate-only search in the background; updates the query status like the photo search does."""
    try:
        count = search_stored_by_plate(
            engine, conn, query_id, plate, index_manager,
            date_from, date_to, hour_from, hour_to, drive_scope, manual_videos,
        )
    except Exception as err:
        print(f"[plate-search] failed: {err}")
        count = 0
    try:
        with _db_lock:
            q = conn.execute("SELECT stored_status FROM queries WHERE query_id=?", (query_id,)).fetchone()
            if q and q["stored_status"] == "disabled":
                return
        db_set_stored_status(conn, query_id, "matched" if count else "no_match")
    except (sqlite3.ProgrammingError, sqlite3.OperationalError, sqlite3.InterfaceError, Exception):
        return
    if gdrive_storage.is_configured():
        threading.Thread(
            target=gdrive_storage.sync_query_history_to_drive,
            args=(conn, query_id),
            daemon=True,
        ).start()


def _start_plate_only_search(engine, conn, matcher, query_name, date_from, date_to, hour_from, hour_to, drive_scope,
                             manual_videos=None):
    """Search by typed number plate, no photo. Runs on the stored Google Drive videos or on "My Videos" files."""
    mode = "stored" if manual_videos is None else "manual"
    plate = request.form.get("query_plate_text", "").strip().upper()
    if not plate:
        return jsonify({"error": "Enter a number plate, or upload an image."}), 400

    query_id = str(uuid.uuid4())[:8]
    fname = f"{query_id}_plate.jpg"
    save_path = os.path.join(QUERY_DIR, fname)
    _make_plate_image(plate, save_path)

    query_name = query_name or plate
    db_add_query(
        conn, query_id, save_path,
        query_name=query_name, mode=mode, stored_status="searching", live_status="disabled",
    )
    db_set_target_summary(conn, query_id, "plate only")
    db_set_query_plate(conn, query_id, plate)
    print(f"[upload] Plate-only search for '{plate}' (query {query_id})")

    if gdrive_storage.is_configured():
        threading.Thread(
            target=gdrive_storage.sync_query_history_to_drive,
            args=(conn, query_id),
            daemon=True,
        ).start()
    threading.Thread(
        target=_run_plate_search_and_finalize,
        args=(engine, conn, query_id, plate, matcher.index_manager, date_from, date_to, hour_from, hour_to, drive_scope,
              manual_videos),
        daemon=True,
    ).start()

    return jsonify({
        "query_id": query_id,
        "query_name": query_name,
        "image_url": f"/media/query/{fname}",
        "target_summary": "plate only",
        "query_plate_text": plate,
        "image_count": 0,
        "search_source": mode,
        "mode": mode,
        "stored_status": "searching",
        "live_status": "disabled",
    })



@search_bp.route("/upload", methods=["POST"])
def upload():
    engine = get_engine()
    conn = get_conn()
    matcher = get_matcher()

    uploaded_files = [x for x in request.files.getlist("query_image") if x and x.filename][:MAX_QUERY_IMAGES]
    f = uploaded_files[0] if uploaded_files else None
    extra_files = uploaded_files[1:]  # more photos of the same person/vehicle
    existing_query_id = request.form.get("existing_query_id", "").strip()
    save_path = None
    fname = None
    query_id = None

    query_name = request.form.get("query_name", "").strip()
    search_source = request.form.get("search_source", "both").lower().strip()
    if search_source not in ("stored", "live", "both", "manual"):
        search_source = "both"
    manual_videos = None   # names in the index of the chosen "My Videos" files
    if search_source == "manual":
        try:
            names = json.loads(request.form.get("manual_videos", "") or "[]")
            manual_videos = get_manual_uploads().ready_videos(names if isinstance(names, list) else [])
        except ValueError:
            return jsonify({"error": "The list of videos could not be read."}), 400
        except UploadError as err:
            return jsonify({"error": str(err)}), 400

    run_live = search_source in ("live", "both")
    run_stored = search_source in ("stored", "both", "manual")
    initial_live_status = "monitoring" if (run_live and matcher.is_running()) else ("inactive" if run_live else "disabled")
    initial_stored_status = "searching" if run_stored else "disabled"

    # Get date range filter parameters for stored search
    date_from = request.form.get("date_from", "").strip()
    date_to = request.form.get("date_to", "").strip()
    hour_from = request.form.get("hour_from", "").strip()
    hour_to = request.form.get("hour_to", "").strip()
    # Exact Drive folders chosen in the UI: {"folders": [{"path": "2025/5/10", "hours": [10, 11, ...]}, ...]}
    drive_scope = _read_drive_scope(request.form.get("drive_scope", ""))

    if existing_query_id:
        with _db_lock:
            q_row = conn.execute("SELECT * FROM queries WHERE query_id=?", (existing_query_id,)).fetchone()
        if q_row and q_row["image_path"] and os.path.exists(q_row["image_path"]):
            query_id = existing_query_id
            save_path = q_row["image_path"]
            fname = os.path.basename(save_path)
            if not query_name:
                query_name = q_row["query_name"] or "Target"
            db_set_query_mode(conn, query_id, search_source)
            db_set_stored_status(conn, query_id, initial_stored_status)
            db_set_live_status(conn, query_id, initial_live_status)

    # Number plate typed, no photo: search the stored videos by reading plates
    plate_only = (
        request.form.get("plate_only", "").strip().lower() in ("1", "true", "yes")
        and not uploaded_files
        and not existing_query_id
    )
    if plate_only:
        return _start_plate_only_search(engine, conn, matcher, query_name, date_from, date_to, hour_from, hour_to, drive_scope, manual_videos)

    if not save_path:
        if not f or not f.filename:
            return jsonify({"error": "no file uploaded"}), 400

        if not query_name:
            base_name = os.path.splitext(f.filename)[0].replace("_", " ").strip()
            query_name = base_name if base_name else "Target"

        query_id = str(uuid.uuid4())[:8]
        fname = f"{query_id}_{f.filename}"
        save_path = os.path.join(QUERY_DIR, fname)
        f.save(save_path)

        db_add_query(
            conn,
            query_id,
            save_path,
            query_name=query_name,
            mode=search_source,
            stored_status=initial_stored_status,
            live_status=initial_live_status,
        )

    query_frame = cv2.imread(save_path)

    if query_frame is None:
        db_set_stored_status(conn, query_id, "no_match")
        return jsonify({
            "query_id": query_id,
            "query_name": query_name,
            "image_url": f"/media/query/{fname}",
            "target_summary": "could not read image",
            "search_source": search_source,
            "mode": search_source,
            "stored_status": "no_match",
            "live_status": "inactive" if run_live else "disabled",
        })

    query_targets = engine.extract_targets(query_frame, is_query=True)
    extra_target_lists = _extract_extra_targets(engine, query_id, extra_files) if extra_files else []
    if not query_targets and not any(extra_target_lists):
        db_set_stored_status(conn, query_id, "no_match")
        return jsonify({
            "query_id": query_id,
            "query_name": query_name,
            "image_url": f"/media/query/{fname}",
            "target_summary": "no person/car/bike detected",
            "search_source": search_source,
            "mode": search_source,
            "stored_status": "no_match",
            "live_status": "inactive" if run_live else "disabled",
        })

    # Vehicle type chosen in the form ("auto" = trust the detector). Overrides YOLO's guess,
    # e.g. a bike screenshot YOLO did not recognise is otherwise searched as a generic vehicle.
    manual_vehicle_type = request.form.get("vehicle_type", "auto").strip().lower()
    if manual_vehicle_type in ("car", "motorcycle", "bicycle"):
        for t_list in [query_targets] + list(extra_target_lists):
            for t in t_list:
                if t["type"] != "person" and t["type"] != manual_vehicle_type:
                    print(f"[upload] Vehicle type set by user: {t['type']} -> {manual_vehicle_type}")
                    t["type"] = manual_vehicle_type

    vehicle_targets = [t for t in query_targets if t["type"] != "person"]
    person_targets = [t for t in query_targets if t["type"] == "person"]

    manual_plate = request.form.get("query_plate_text", "").strip()

    # Handle multiple vehicle disambiguation
    selected_idx_raw = request.form.get("selected_target_index")
    if len(vehicle_targets) > 1:
        if selected_idx_raw is not None and str(selected_idx_raw).strip() != "":
            try:
                sel_idx = int(selected_idx_raw)
                if 0 <= sel_idx < len(vehicle_targets):
                    query_targets = [vehicle_targets[sel_idx]] + person_targets
                    print(f"[upload] Multi-vehicle disambiguation: User selected vehicle #{sel_idx} ({vehicle_targets[sel_idx]['type']})")
            except (ValueError, TypeError):
                pass
        else:
            detected_list = []
            for idx, vt in enumerate(vehicle_targets):
                crop_b64 = ""
                if vt.get("crop") is not None and vt["crop"].size > 0:
                    try:
                        thumb = cv2.resize(vt["crop"], (160, 120))
                        _, buf = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, 80])
                        crop_b64 = "data:image/jpeg;base64," + base64.b64encode(buf).decode("utf-8")
                    except Exception:
                        pass
                detected_list.append({
                    "target_index": idx,
                    "type": vt["type"],
                    "bbox": vt["bbox"],
                    "conf": round(float(vt["conf"]), 2),
                    "plate_text": vt.get("plate_text", ""),
                    "crop_preview": crop_b64,
                    "is_primary": (idx == 0),
                })
            return jsonify({
                "ok": False,
                "status": "selection_required",
                "query_id": query_id,
                "query_name": query_name,
                "image_url": f"/media/query/{fname}",
                "message": f"Multiple vehicles detected ({len(vehicle_targets)} found). Please select target vehicle.",
                "detected_vehicles": detected_list,
                "search_source": search_source,
            })

    # Several photos of the same subject: search them together (best score of the group wins)
    if extra_target_lists:
        query_targets = _merge_extra_targets(query_targets, extra_target_lists)
        print(f"[upload] {1 + len(extra_files)} photos combined into {len(query_targets)} search targets")

    if manual_plate:
        for t in query_targets:
            if t["type"] != "person":   # what the user typed counts more than what was read in the photo
                t["plate_text"] = manual_plate

    summary = _target_summary(query_targets)
    query_plate_text = ", ".join([t["plate_text"] for t in query_targets if t.get("plate_text")])
    if not query_plate_text and manual_plate:
        query_plate_text = manual_plate

    db_set_target_summary(conn, query_id, summary)
    if query_plate_text:
        db_set_query_plate(conn, query_id, query_plate_text)
    _print_target_breakdown("query upload", query_targets)

    # Pre-create Google Drive History folder and upload initial target image
    if gdrive_storage.is_configured():
        threading.Thread(
            target=gdrive_storage.sync_query_history_to_drive,
            args=(conn, query_id),
            daemon=True,
        ).start()

    # 1. Register for live matching if selected and camera is active
    if run_live:
        if matcher.is_running():
            matcher.add_query(query_id, query_targets)
            live_status = "monitoring"
        else:
            live_status = "inactive"
            db_set_live_status(conn, query_id, "inactive")
    else:
        matcher.remove_query(query_id, status="disabled")
        live_status = "disabled"
        db_set_live_status(conn, query_id, "disabled")

    # 2. Asynchronous search through stored videos if selected
    if run_stored:
        stored_status = "searching"
        threading.Thread(
            target=_run_stored_search_and_finalize,
            args=(engine, conn, query_id, query_targets, matcher.index_manager, date_from, date_to, hour_from, hour_to, drive_scope,
                  manual_videos),
            daemon=True,
        ).start()
    else:
        stored_status = "disabled"
        db_set_stored_status(conn, query_id, "disabled")

    return jsonify({
        "query_id": query_id,
        "query_name": query_name,
        "image_url": f"/media/query/{fname}",
        "target_summary": summary,
        "query_plate_text": query_plate_text,
        "image_count": 1 + len(extra_files),
        "search_source": search_source,
        "mode": search_source,
        "stored_status": stored_status,
        "live_status": live_status,
    })


@search_bp.route("/api/query/<query_id>/mode", methods=["POST"])
def change_query_mode(query_id):
    """Changes search mode (stored, live, or both) dynamically for an existing query."""
    engine = get_engine()
    conn = get_conn()
    matcher = get_matcher()

    data = request.get_json(silent=True) or request.form
    new_mode = (data.get("mode") or "both").lower().strip()
    if new_mode not in ("stored", "live", "both"):
        return jsonify({"error": "invalid mode"}), 400

    with _db_lock:
        q = conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
    if not q:
        return jsonify({"error": "unknown query"}), 404

    if q["mode"] == "manual":
        return jsonify({"error": "A search in My Videos cannot be switched. Start a new search instead."}), 400
    if q["target_summary"] == "plate only" and new_mode != "stored":
        return jsonify({"error": "A plate-only search works on Google Drive videos only."}), 400

    run_live = new_mode in ("live", "both")
    run_stored = new_mode in ("stored", "both")

    db_set_query_mode(conn, query_id, new_mode)

    qid_str = str(query_id).strip()
    query_targets = []
    with matcher.lock:
        if qid_str in matcher.active_queries:
            query_targets = matcher.active_queries[qid_str].get("targets", [])
    if not query_targets:
        query_targets = _load_all_query_targets(engine, query_id, q["image_path"])

    # 1. Live Mode handling
    if run_live:
        if matcher.is_running() and query_targets:
            matcher.add_query(query_id, query_targets)
            live_status = "monitoring"
        else:
            live_status = "inactive"
        db_set_live_status(conn, query_id, live_status)
    else:
        matcher.remove_query(query_id, status="disabled")
        live_status = "disabled"
        db_set_live_status(conn, query_id, "disabled")

    # 2. Stored Mode handling
    current_stored = q["stored_status"]
    # Get date range / Drive folder filter parameters for stored search from request
    date_from = _as_text(data.get("date_from"))
    date_to = _as_text(data.get("date_to"))
    hour_from = _as_text(data.get("hour_from"))
    hour_to = _as_text(data.get("hour_to"))
    drive_scope = _read_drive_scope(data.get("drive_scope"))

    if run_stored:
        if current_stored in ("disabled", "pending") and query_targets:
            stored_status = "searching"
            db_set_stored_status(conn, query_id, "searching")
            threading.Thread(
                target=_run_stored_search_and_finalize,
                args=(engine, conn, query_id, query_targets, matcher.index_manager, date_from, date_to, hour_from, hour_to, drive_scope),
                daemon=True,
            ).start()
        else:
            stored_status = current_stored if current_stored != "disabled" else "no_match"
    else:
        stored_status = "disabled"
        db_set_stored_status(conn, query_id, "disabled")

    return jsonify({
        "ok": True,
        "query_id": query_id,
        "mode": new_mode,
        "stored_status": stored_status,
        "live_status": live_status,
    })


@search_bp.route("/api/query/<query_id>/stop", methods=["POST"])
def stop_query(query_id):
    matcher = get_matcher()
    matcher.remove_query(query_id, status="stopped")
    return jsonify({"ok": True})


@search_bp.route("/api/query/<query_id>", methods=["DELETE", "POST"])
def delete_query_endpoint(query_id):
    matcher = get_matcher()
    conn = get_conn()
    matcher.remove_query(query_id, status="")
    deleted = db_delete_query(conn, query_id)
    clear_near_misses(query_id)
    return jsonify({"ok": deleted, "query_id": query_id})


@search_bp.route("/api/queries/clear", methods=["POST"])
def clear_all_queries_endpoint():
    matcher = get_matcher()
    conn = get_conn()
    for qid in matcher.active_query_ids():
        matcher.remove_query(qid, status="")
    db_clear_all_queries(conn)
    clear_near_misses()
    return jsonify({"ok": True, "message": "All search history cleared successfully."})


@search_bp.route("/api/results/<query_id>")
def api_results(query_id):
    conn = get_conn()
    matcher = get_matcher()
    engine = get_engine()

    with _db_lock:
        q = conn.execute("SELECT * FROM queries WHERE query_id=?", (query_id,)).fetchone()
        if not q:
            return jsonify({"error": "unknown query"}), 404
        rows = conn.execute(
            "SELECT * FROM detections WHERE query_id=? ORDER BY id DESC", (query_id,)
        ).fetchall()
    live, stored = [], []
    q_plate = q["query_plate_text"] if "query_plate_text" in q.keys() and q["query_plate_text"] else ""
    for r in rows:
        d = dict(r)
        if not d.get("plate_text") and q_plate:
            d["plate_text"] = q_plate
        d["query_plate_text"] = q_plate
        if d.get("frame_path") and not str(d["frame_path"]).startswith(("http://", "https://", "data:")):
            d["frame_path"] = os.path.basename(d["frame_path"])
        if d.get("clip_path") and not str(d["clip_path"]).startswith(("http://", "https://", "data:")):
            d["clip_path"] = os.path.basename(d["clip_path"])
        (live if d["source"] == "live" else stored).append(d)

    mode_val = q["mode"] if ("mode" in q.keys() and q["mode"]) else "both"
    return jsonify({
        "query_id": query_id,
        "mode": mode_val,
        "query_name": q["query_name"] if "query_name" in q.keys() and q["query_name"] else "Target",
        "drive_folder_id": q["drive_folder_id"] if "drive_folder_id" in q.keys() else "",
        "stored_status": q["stored_status"],
        "live_status": q["live_status"],
        "target_summary": q["target_summary"],
        "query_plate_text": q["query_plate_text"] if "query_plate_text" in q.keys() else "",
        "live": live,
        "stored": stored,
        # closest faces below the threshold, only filled when a stored person search found no match
        "near_misses": get_near_misses(query_id) if not stored else [],
        # progress / notes of a plate-only search ("Reading plates: 12/87 frames")
        "search_info": get_search_info(query_id),
        "live_best_scores": matcher.get_best_scores(query_id) if q["live_status"] != "disabled" else {},
        "live_thresholds": {
            "person": engine.face_threshold,
            "car": engine.vehicle_threshold,
            "motorcycle": engine.vehicle_threshold,
            "bicycle": engine.vehicle_threshold,
        },
    })


@search_bp.route("/api/queries")
def api_queries():
    conn = get_conn()
    limit = request.args.get("limit", 20, type=int)
    with _db_lock:
        rows = conn.execute(
            "SELECT * FROM queries ORDER BY uploaded_at DESC LIMIT ?", (limit,)
        ).fetchall()
    out = []
    for r in rows:
        out.append({
            "query_id": r["query_id"],
            "mode": r["mode"] if ("mode" in r.keys() and r["mode"]) else "both",
            "query_name": r["query_name"] if "query_name" in r.keys() and r["query_name"] else "Target",
            "drive_folder_id": r["drive_folder_id"] if "drive_folder_id" in r.keys() else "",
            "image_basename": os.path.basename(r["image_path"]) if r["image_path"] else "",
            "uploaded_at": r["uploaded_at"],
            "stored_status": r["stored_status"],
            "live_status": r["live_status"],
            "target_summary": r["target_summary"],
            "query_plate_text": r["query_plate_text"] if "query_plate_text" in r.keys() else "",
        })
    return jsonify(out)