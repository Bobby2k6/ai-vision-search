# Comprehensive Module Reference Guide

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. Core Modules (`backend/core/`)

### `backend.core.config`
- **Purpose:** Centralized runtime settings and filesystem path management. Automatically parses `.env` without third-party dependencies.
- **Key Functions / Constants:**
  - `load_env_file(env_path=None)`: Pure-Python environment variable loader.
  - `get_video_start_time(video_path)`: Recovers real-world wall-clock timestamp from `YYYYMMDD_HHMMSS` filename patterns or filesystem mtime.
  - Constants: `FACE_THRESHOLD` (0.52), `VEHICLE_THRESHOLD` (0.48), `VEHICLE_COLOR_THRESHOLD` (0.42), `VEHICLE_PLATE_PROMOTION_THRESHOLD` (0.45), `RECORDING_SEGMENT_SECONDS` (300).
- **Callers:** All backend modules, CLI commands, tests.

### `backend.core.constants`
- **Purpose:** COCO detection classes and semantic target compatibility definitions.
- **Key Functions / Constants:**
  - `VEHICLE_YOLO_CLASSES`: `{1: 'bicycle', 2: 'car', 3: 'motorcycle', 5: 'bus', 7: 'truck'}`.
  - `is_compatible_target_type(type1: str, type2: str) -> bool`: Evaluates 4-wheel cross-matching (car/bus/truck) and 2-wheel cross-matching (motorcycle/bicycle).
- **Callers:** `backend.engine`, `backend.services.matcher.ai_mixin`, `backend.search_stored`.

---

## 2. API Blueprints (`backend/api/`)

### `backend.api.camera_routes` (`camera_bp`)
- **Endpoints:**
  - `POST /camera/start`: Starts camera capture thread, stream encoder, and re-activates active live queries.
  - `POST /camera/stop`: Stops capture and background threads cleanly.
  - `GET /api/camera/status`: Returns JSON with camera running status, current recording file, index size.
  - `GET /video_feed`: MJPEG multipart video feed (`multipart/x-mixed-replace`).

### `backend.api.search_routes` (`search_bp`)
- **Endpoints:**
  - `POST /upload`: Multipart file upload for query reference images. Extracts targets, prompts vehicle selection if multiple cars are detected, starts asynchronous stored search, and enqueues live matching.
  - `POST /api/query/<query_id>/mode`: Changes query mode (`stored`, `live`, `both`) dynamically.
  - `POST /api/query/<query_id>/stop`: Halts live monitoring for a specific query.
  - `DELETE /api/query/<query_id>`: Removes query, deletes associated media.
  - `POST /api/queries/clear`: Clears all queries and historical detections.
  - `GET /api/results/<query_id>`: Returns matched frames, clips, scores, plate texts, and live thresholds.
  - `GET /api/queries`: Lists active and historical queries with pagination.

### `backend.api.history_routes` (`history_bp`)
- **Endpoints:**
  - `GET /api/history/dates`: Returns available recording and detection dates.
  - `GET /api/history`: Returns detection records filtered by source, date range, query, or target type.
  - `GET /api/history/stats`: Dashboard summary counters (total detections, person/vehicle findings, verified plates).
  - `GET /api/history/by_query`: Grouped query history with first-seen, last-seen, and match breakdowns.
  - `POST /api/query/<query_id>/history/clear`: Clears detections for a specific query.

### `backend.api.drive_routes` (`drive_bp`)
- **Endpoints:**
  - `POST /api/query/<query_id>/sync_drive`: Dispatches background sync of query report and media to Google Drive.
  - `POST /api/history/sync_drive`: Dispatches bulk background sync of all queries to Google Drive.
  - `POST /api/gdrive/sync_recordings`: Scans Google Drive date folders and synchronizes cloud recordings with SQLite.

### `backend.api.system_routes` (`system_bp`)
- **Endpoints:**
  - `GET /api/system/status`: Real-time system telemetry (searches breakdown, findings breakdown, camera and recorder status, Google Drive link).
  - `GET /api/system/performance`: Granular audit metrics (capture FPS, encoded FPS, AI FPS, stream FPS, CPU %, RAM %, Swap %, disk/net IO).

### `backend.api.media_routes` (`media_bp`)
- **Endpoints:**
  - `GET /media/query/<path:fname>`: Serves uploaded target images.
  - `GET /media/frame/<path:fname>`: Serves annotated detection snapshot frames.
  - `GET /media/clip/<path:fname>`: Serves 5-second MP4 evidence clips with HTTP 206 byte-range seeking.
  - `GET /media/stored?path=<path>`: Safe byte-range delivery of full 5-minute video recordings.
  - `GET /media/drive_clip/<file_id>`: Authorized streaming proxy directly from Google Drive.

---

## 3. Services & Pipelines (`backend/services/`)

### `backend.services.matcher.LiveMatcher`
- **Inherits from:** `CaptureMixin`, `StreamingMixin`, `AIMixin`, `IndexerMixin`, `UploaderMixin`, `TelemetryMixin`.
- **Public Methods:**
  - `start_camera() -> (bool, str)`: Initializes Sony IMX477 CSI / V4L2 GStreamer pipeline and starts threads.
  - `stop_camera() -> bool`: Halts pipeline, closes SegmentedRecorder, terminates background workers.
  - `is_running() -> bool`: Returns True if capture thread is active.
  - `add_query(query_id, targets)`: Registers query targets for live visual matching.
  - `remove_query(query_id, status)`: Stops live monitoring for query.
  - `get_best_scores(query_id) -> dict`: Returns highest observed similarity scores per class.
  - `get_latest_stream_jpeg(last_seq, timeout=0.5) -> (seq, bytes)`: Returns newest downscaled MJPEG frame.
  - `get_performance_stats() -> dict`: Comprehensive telemetry dictionary.

### `backend.services.drive.GoogleDriveStorage`
- **Inherits from:** `DriveClient`, `DriveStorageMixin`, `DriveSyncMixin`.
- **Public Methods:**
  - `is_configured() -> bool`: Validates availability of refresh token or service account credentials.
  - `upload_file(local_path, parent_folder_id, target_filename, mime_type) -> (file_id, name, link)`: Resumable chunked upload with rate pacing.
  - `extract_fast_clip_and_frame(file_id, timestamp_sec, clip_dest_path, frame_dest_path, bbox, ...) -> (clip_name, frame_name, frame)`: Direct range-seeking clip generation without downloading full 340 MB file.
  - `sync_query_history_to_drive(conn, query_id)`: Generates JSON report, CSV summary, and uploads query media.
  - `upload_pending_buffer_recordings(conn)`: Scans `video_buffer/` and bulk uploads pending MP4 files.

---

## 4. Deep Learning & Computer Vision Modules

### `backend.engine.Engine`
- **Models Loaded:**
  1. YOLOv8n (`yolov8n.pt`): Fast object detection for persons, cars, motorcycles, bicycles, buses, trucks.
  2. InsightFace Buffalo_L: 512-dimensional face feature embeddings.
  3. DINOv2 ViT-S/14: 384-dimensional deep vision transformer vehicle embeddings.
- **Key Methods:**
  - `extract_vehicle_color_signature(crop_img) -> np.ndarray`: Extracts 128-dimensional 3D HSV color histogram.
  - `extract_vehicle_hybrid_embedding(crop_img) -> np.ndarray`: Returns 512-dim L2-normalized vector ($0.70 \times \text{DINO} + 0.30 \times \text{HSV}$).
  - `verify_vehicle_target_match(query_target, cand_crop, score, ...) -> (is_match, plate_text, plate_status, color_sim, reason)`: Multi-tier vehicle verification applying visual, color, and license plate checks.
  - `extract_targets(frame, det_thresh=0.45, ...) -> list[dict]`: Full-frame target extraction.

### `backend.license_plate.LicensePlateVerifier`
- **Purpose:** Automatic License Plate Recognition (ALPR / ANPR) and verification.
- **Key Methods:**
  - `locate_and_rectify_plate(vehicle_crop) -> list[np.ndarray]`: Bimodal thresholding, contour area filtering, and 4-point perspective warp.
  - `extract_plate_text(vehicle_crop, try_mirror=True) -> str`: Runs EasyOCR or PyTesseract on normal and mirrored crops.
  - `compare_plates(query_plate, candidate_plate) -> (is_match, ratio)`: Normalized string comparison with Levenshtein-based similarity ($\ge 0.85$).
  - `verify_candidate(candidate_crop, query_plate, target_type) -> dict`: Returns verified, mismatch, or unreadable status.

---

## 5. Storage & Database Modules

### `backend.database`
- **Purpose:** SQLite 3 database manager with WAL journal mode, 30s busy timeout, and thread-safe lock.
- **Schema Tables:** `queries`, `detections`, `recordings`.
- **Key Functions:**
  - `init_db() -> Connection`: Creates tables and executes forward schema migrations.
  - `db_add_query(...)`, `db_set_query_mode(...)`, `db_set_stored_status(...)`, `db_set_live_status(...)`: Query CRUD.
  - `db_add_detection(...)`: Records detection events.
  - `db_add_recording(...)`, `db_update_recording_upload(...)`, `db_update_recording_index_status(...)`: Segment management.

### `backend.index_manager.IndexManager`
- **Purpose:** Thread-safe wrapper over FAISS `IndexFlatIP` (512 dimensions) and Python pickle metadata.
- **Key Methods:**
  - `add_vectors(embeddings, metadatas) -> int`: Atomically adds normalized embeddings to FAISS index and persists to `targets.index` and `metadata.pkl`.
  - `search(query_vector, k) -> (scores, metadatas)`: Inner-product similarity search (cosine similarity on unit vectors).
  - `total() -> int`: Returns vector count (currently 90,116+).
  - `type_counts() -> dict`: Counts by class (`person`, `car`, `motorcycle`, etc.).

