# Phase 1: Complete Read-Only Project Architecture Audit

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Audit Date:** October 26, 2026  
**Auditor:** Senior Software Architect & Engineering Team  
**Status:** Baseline Audit Completed (Strict Read-Only)

---

## 1. Executive Summary

This document presents a comprehensive, read-only architectural audit of the **AI Vision Search Platform**. The platform is an edge-native, multi-target video search and re-identification system designed to run on resource-constrained embedded edge devices (NVIDIA Jetson Nano and Jetson Orin Nano).

The platform continuously performs dual-pipeline video search:
1. **Live Camera Real-Time Matching:** Monitored live video feed (Sony IMX477 CSI MIPI or USB V4L2) is inspected frame-by-frame against uploaded queries, triggering instantaneous alerts, cropped evidence frames, and 5-second video clips.
2. **Stored & Cloud Historical Search:** Executes vector similarity search using FAISS (IndexFlatIP over 512-dimensional embeddings) across indexed historical recordings stored locally in `video_buffer/` and remotely on Google Drive.

The primary objective of this audit is to identify the current structural topology, module interdependencies, oversized files (>700 lines), hardcoded configurations/secrets, data persistence mechanisms, and potential risks before carrying out a modular restructuring with zero functional regression.

---

## 2. Actual Codebase Inventory & Line Counts

A comprehensive scan of the active repository (`/path/to/ai-vision-search`) reveals the following components:

### 2.1 Backend Modules (`backend/`)

| File Path | Line Count | Primary Responsibility | Oversized (>700 lines)? |
| :--- | :--- | :--- | :--- |
| `backend/matcher.py` | 1,207 | Camera thread, live MJPEG streaming, AI inference loop, auto-indexing queue, Drive upload queue, telemetry | **YES (1,207)** |
| `backend/gdrive.py` | 929 | Google Drive REST API v3 client, OAuth / Service Account auth, resumable uploads, streaming downloads, sync | **YES (929)** |
| `backend/app.py` | 934 | Flask application factory, REST API routes (camera, queries, upload, drive, history, status, media streaming) | **YES (934)** |
| `backend/recorder.py` | 543 | Zero-gap 5-minute segmented recorder, MP4 H.264 muxing, CCTV timestamp overlay, event clip generation | NO (543) |
| `backend/camera.py` | 410 | CSI/V4L2 GStreamer pipeline builder, OpenCV capture, hardware LUT contrast/brightness adjustments | NO (410) |
| `backend/database.py` | 395 | SQLite connection manager (`detections.db`), WAL mode, schema migrations, queries/detections/recordings CRUD | NO (395) |
| `backend/search_stored.py` | 356 | Historical video search engine, FAISS candidate retrieval, bounding box extraction, timeline matching | NO (356) |
| `backend/license_plate.py` | 351 | Automated License Plate Recognition (ALPR), perspective rectification, EasyOCR/Tesseract OCR, character matching | NO (351) |
| `backend/engine.py` | 347 | AI inference hub: YOLOv8n detector, InsightFace Buffalo_L face embeddings, DINOv2 ViT-S/14 + HSV hybrid Re-ID | NO (347) |
| `backend/cli.py` | 336 | Command-line interface subcommands (`serve`, `live`, `index`, `record`, `upload`), signal handling, graceful shutdown | NO (336) |
| `backend/migrate_vehicle_index.py` | 277 | Database and FAISS index migration script for vehicle embedding format changes | NO (277) |
| `backend/index_manager.py` | 181 | FAISS index wrapper (`IndexFlatIP`), metadata serialization (`metadata.pkl`), atomic index persistence | NO (181) |
| `backend/cloud_indexer.py` | 158 | Background worker for indexing Google Drive video recordings into FAISS | NO (158) |
| `backend/sync_drive_index.py` | 144 | Re-syncs Drive recordings with local SQLite recording entries and index metadata | NO (144) |
| `backend/config.py` | 140 | Central configuration constants, file paths, model thresholds, target vehicle class definitions | NO (140) |
| `backend/sync_legacy_media.py` | 43 | Helper to link and rename legacy media recordings into current buffer schema | NO (43) |
| `backend/__init__.py` | 4 | Package initialization, exports `__version__ = "6.1.0"` | NO (4) |
| **Total Backend** | **6,399** | | **3 files oversized** |

### 2.2 Frontend Assets (`frontend/`)

| File Path | Line Count | Primary Responsibility | Oversized (>700 lines)? |
| :--- | :--- | :--- | :--- |
| `frontend/static/js/app.js` | 2,622 | Single monolithic client-side logic: DOM binding, camera toggle, polling loops, tabs, modals, Drive sync UI | **YES (2,622)** |
| `frontend/static/css/style.css` | 3,084 | Complete dark-theme CSS, glassmorphism, responsive grid, animations, modal styles | **YES (3,084)** |
| `frontend/templates/index.html` | 981 | Single-page application HTML structure: dashboard cards, tabs, upload modals, camera feed, video players | **YES (981)** |
| **Total Frontend** | **6,687** | | **3 files oversized** |

### 2.3 Root Scripts, Tests & Configurations

| File Path | Line Count | Primary Responsibility |
| :--- | :--- | :--- |
| `run.py` | 28 | Top-level entry point, auto-detects and re-executes with `./venv/bin/python3`, delegates to `backend.cli:main` |
| `ver6.py` | 12 | Backward-compatibility entry point script delegating to `backend.cli:main` |
| `setup_gdrive_auth.py` | 252 | Interactive Google Drive OAuth 2.0 authorization CLI tool to generate `token.json` |
| `requirements.txt` | 47 | Python package dependencies (Flask, opencv-python, ultralytics, insightface, faiss-cpu/gpu, etc.) |
| `PROJECT_DOCUMENTATION.md` | 276 | Technical architecture overview and system documentation |
| `README.md` | 185 | Quickstart guide and operation instructions |
| `tests/test_vehicle_exact_identification.py` | 261 | Regression test suite (Tests A-I) verifying vehicle visual, HSV color, and license plate matching logic |
| `tests/test_mode_switching.py` | 204 | Regression test suite verifying live, stored, and both search mode toggles and background worker safety |

### 2.4 Data Directories and Persistent State

| Directory / File | Description | Preservation Priority |
| :--- | :--- | :--- |
| `detections.db` (~720 KB + WAL/SHM) | SQLite 3 database containing `queries`, `detections`, and `recordings` tables | **CRITICAL: DO NOT DELETE OR OVERWRITE** |
| `index_store/targets.index` (~182 MB) | FAISS `IndexFlatIP` containing 90,116 512-dim visual embeddings | **CRITICAL: DO NOT DELETE OR OVERWRITE** |
| `index_store/metadata.pkl` (~35 MB) | Serialized metadata list corresponding to vector index positions | **CRITICAL: DO NOT DELETE OR OVERWRITE** |
| `index_store/index_version.json` | Index format version declaration (`2.0-dino70_hsv30`, dim=512) | **CRITICAL: PRESERVE** |
| `models/insightface/models/buffalo_l/` | Buffalo_L ONNX models (1k3d68, 2d106det, det_10g, genderage, w600k_r50) | **CRITICAL: PRESERVE** |
| `models/torch/hub/` | PyTorch Hub cache for DINOv2 (`facebookresearch_dinov2_main`) | **CRITICAL: PRESERVE** |
| `yolov8n.pt` (~6.5 MB) | Ultralytics YOLOv8 nano PyTorch weights | **CRITICAL: PRESERVE** |
| `queries/` | Storage of uploaded reference target images | **PRESERVE** |
| `video_buffer/` | 5-minute rolling recorded video segments (`.mp4`) | **PRESERVE** |
| `cloud_storage/clips/`, `frames/` | Matched detection evidence clips and keyframes | **PRESERVE** |
| `cache/downloads/` | Temporary downloads from Google Drive for stored video verification | Runtime cache |
| `token.json` | Active Google Drive OAuth 2.0 refresh and access tokens | **CONFIDENTIAL: DO NOT COMMIT** |
| `credentials.json` | Google Cloud OAuth Client ID / Secret credentials | **CONFIDENTIAL: DO NOT COMMIT** |

---

## 3. Execution Flows & Architectural Pathways

```mermaid
flowchart TD
    %% Startup & Ingestion
    subgraph Ingestion ["Ingestion & Capture"]
        RUN["run.py serve"] --> CLI["backend.cli:cmd_serve"]
        CLI --> DB_INIT["init_db()"]
        CLI --> ENG_INIT["Engine() YOLOv8 + InsightFace + DINOv2"]
        CLI --> MATCHER_INIT["LiveMatcher()"]
        CLI --> CAM["open_camera() (CSI / V4L2)"]
        CAM --> CAP_LOOP["_capture_loop()"]
        CAP_LOOP --> LATEST_SLOT["Single-Slot Frame Buffer"]
        CAP_LOOP --> RECORDER["SegmentedRecorder (5-min rolling MP4)"]
    end

    %% Web Streaming & Live AI
    subgraph LiveProcessing ["Live Streaming & AI Matching"]
        LATEST_SLOT --> STREAM_LOOP["_stream_loop() (MJPEG /video_feed)"]
        LATEST_SLOT --> AI_LOOP["_ai_loop() (0.40s cycle)"]
        AI_LOOP --> YOLO["YOLOv8 Detection"]
        YOLO --> FACE["InsightFace Buffalo_L (Person 512-d)"]
        YOLO --> DINO["DINOv2 + HSV Color (Vehicle 512-d)"]
        DINO --> LPR["LicensePlateVerifier (OCR Check)"]
        LPR --> DB_DET["db_add_detection()"]
        DB_DET --> SAVE_EVID["save_matched_frame() + save_clip()"]
    end

    %% Background Workers & Archival
    subgraph Workers ["Asynchronous Workers"]
        RECORDER -->|_on_segment_closed| INDEX_Q["Index Worker Queue"]
        INDEX_Q --> INDEX_WRK["_index_video_segment()"]
        INDEX_WRK --> FAISS[("FAISS IndexFlatIP (index_store/)")]
        INDEX_WRK --> DB_REC["db_add_recording()"]
        RECORDER -->|_on_segment_closed| UPLOAD_Q["Upload Worker Queue"]
        UPLOAD_Q --> GDRIVE["GoogleDriveStorage (Date/Hour Folder)"]
    end

    %% Client Frontend
    subgraph FrontendUI ["Web Client UI"]
        CLIENT["Web Browser (index.html / app.js)"] --> REST["Flask REST API (backend/app.py)"]
        REST --> DB_INIT
        REST --> MATCHER_INIT
        REST --> FAISS
    end
```

### 3.1 Application Startup Flow
1. User or supervisor executes `python run.py serve --port 8000`.
2. `run.py` validates `sys.executable`. If running under system Python instead of local `./venv/bin/python3`, it automatically sets `_VENV_REEXEC=1`, prepends `venv/bin` to `PATH`, and invokes `os.execv` to transparently execute under the virtual environment.
3. Execution transfers to `backend.cli:main()`, which parses CLI arguments (`--port`, `--cpu`, `--face-threshold`, etc.) and calls `cmd_serve(args)`.
4. `cmd_serve` executes:
   - `conn = init_db()`: Connects to `detections.db` in SQLite WAL mode and applies schema migrations.
   - `engine = Engine(...)`: Loads InsightFace Buffalo_L ONNX models, YOLOv8n detector, and DINOv2 ViT-S/14 feature extractor.
   - `index_manager = IndexManager(INDEX_DIR)`: Loads FAISS 512-dim index (`targets.index`) and `metadata.pkl`.
   - `matcher = LiveMatcher(...)`: Spawns camera capture thread, stream encoder thread, live AI matching thread, background video indexing worker, and background Drive upload worker.
   - `app = create_app(engine, conn, matcher)`: Configures Flask with non-caching headers and REST API routes.
   - `app.run(host="0.0.0.0", port=args.port, threaded=True)`.

### 3.2 REST API Handling
`backend/app.py` registers all endpoints on a single Flask instance:
- `GET /`: Serves `frontend/templates/index.html`.
- `POST /camera/start` & `POST /camera/stop`: Manages camera sensor capture.
- `GET /api/camera/status`: Returns camera operational state, resolution, FPS, and sensor ID.
- `GET /video_feed`: MJPEG stream generating multipart frames with zero lag.
- `POST /upload`: Handles user query image uploads, extracts targets (person, car, motorcycle, bicycle), performs auto-disambiguation or interactive crop selection, registers query in `detections.db`, initiates immediate stored FAISS search, and enqueues live matching if mode includes 'live'.
- `POST /api/query/<query_id>/mode`: Toggles search mode between `live`, `stored`, and `both`.
- `POST /api/query/<query_id>/stop` & `DELETE /api/query/<query_id>`: Halts or removes query tracking.
- `GET /api/results/<query_id>`: Returns matched frames, clips, similarity scores, timestamps, and plate information.
- `GET /api/queries`: Returns list of all active/historical queries.
- `POST /api/query/<query_id>/sync_drive`: Backs up query results and media to Google Drive folder `History/<query_name>_<query_id>`.
- `POST /api/history/sync_drive`: Bulk-syncs all query findings to Google Drive.
- `GET /api/history/dates` & `GET /api/history`: Date-partitioned historical findings browser.
- `GET /api/history/stats`: Aggregated summary statistics for dashboard telemetry cards.
- `GET /api/system/status`: Real-time camera, recorder, indexing queue, and upload queue metrics.
- `GET /api/system/performance`: Hardware latency benchmarks (YOLO FPS, Face Re-ID latency, DINOv2 latency).
- `GET /media/...`: Static and range-streaming endpoints for queries, frames, clips, and Google Drive cloud videos.

### 3.3 Vehicle Detection, DINOv2 Feature Extraction, and Plate Verification
1. `backend/engine.py` runs YOLOv8n inference on vehicle classes (car, motorcycle, bicycle, bus, truck).
2. For each detected vehicle crop:
   - Computes 384-dimensional deep feature representation via DINOv2 ViT-S/14.
   - Computes 128-dimensional 3D HSV color histogram signature across 16 Hue, 4 Saturation, and 2 Value bins.
   - Combines both representations into a 512-dimensional hybrid vector:
     $$\mathbf{v}_{\text{hybrid}} = \text{L2\_Normalize}\Big(\big[0.70 \cdot \mathbf{v}_{\text{DINO}},\, 0.30 \cdot \mathbf{v}_{\text{HSV}}\big]\Big)$$
   - Runs `backend/license_plate.py` (`LicensePlateVerifier`) to locate candidate plate contours, apply 4-point perspective warp, and extract text via EasyOCR or PyTesseract.
3. Candidate matches are evaluated against the query using a two-tier verification:
   - **Visual Similarity:** Must exceed `VEHICLE_THRESHOLD` (0.48).
   - **Color Similarity:** Must exceed `VEHICLE_COLOR_THRESHOLD` (0.42).
   - **Plate Verification:**
     - If query plate matches candidate plate ($\ge 0.85$ Levenshtein/OCR ratio), visual threshold is promoted/relaxed to 0.45 (`VEHICLE_PLATE_PROMOTION_THRESHOLD`).
     - If candidate plate is clearly read but does NOT match query plate, the candidate is **REJECTED** regardless of visual similarity (eliminates false positives between identical car makes/colors).
     - If candidate plate is unreadable due to angle or distance, visual and color similarity must strictly pass.

### 3.4 Historical Stored Search & FAISS Retrieval
1. `backend/search_stored.py:search_stored_videos` queries the FAISS index (`IndexFlatIP`, inner product on L2-normalized vectors = cosine similarity).
2. Retrieves Top-$K$ candidate matches ($K=2000$).
3. Groups vector hits by video segment to prevent redundant alerts within the same event.
4. Validates color and license plate for vehicle candidates.
5. Generates evidence crop (`cloud_storage/frames/`) and extracts a 5-second synchronized H.264 video clip centered around the match timestamp (`cloud_storage/clips/`).
6. Persists detection records to `detections.db` under `source = 'stored'`.

### 3.5 Google Drive Integration & Synchronization
`backend/gdrive.py` (`GoogleDriveStorage`) provides:
- Dual authentication: OAuth 2.0 user credentials (`token.json` with auto-refresh via client ID & client secret) and Service Account credentials (`service_account.json`).
- Hierarchical folder creation: Automatically creates folders `YYYY-MM-DD/HH-00/` under root or configured parent folder.
- Non-blocking resumable multipart uploads for 5-minute continuous video segments.
- Sync mechanisms for query history: Creates query-specific folders on Drive with `metadata.json`, query image, detection crops, and video clips.
- On-demand streaming/download of cloud-archived video files for historical stored searches.

---

## 4. Identified Architectural Issues & Vulnerabilities

### 4.1 Oversized Monolithic Files (>700 Lines)
1. **`backend/matcher.py` (1,207 lines):**
   - Violates the Single Responsibility Principle.
   - Combines thread management, camera lifecycle, real-time MJPEG encoding, background auto-indexing queues, background Drive upload queues, local disk pruning algorithms, query expiration timers, and hardware telemetry tracking in a single class.
2. **`backend/app.py` (934 lines):**
   - Violates separation of concerns.
   - Houses route handlers for cameras, search, uploads, Drive sync, history, system status, and media streaming alongside helper functions and background thread invocations.
3. **`backend/gdrive.py` (929 lines):**
   - Combines low-level HTTP authentication, token refresh, folder traversal caching, resumable file uploads, media extraction, and high-level database synchronization routines.
4. **`frontend/static/js/app.js` (2,622 lines):**
   - Single gigantic file containing DOM manipulation, camera controls, tab navigation, search queries, polling timers, history timeline rendering, modal video players, and telemetry card updates.

### 4.2 Security, Credentials & Hardcoded Configuration
1. **Hardcoded and Loose Credentials:**
   - `token.json` and `credentials.json` are stored directly in the repository root without environment variable protection.
   - If accidentally committed or shared, Google Drive access tokens would be compromised.
2. **Hardcoded Port and Paths:**
   - Default port `8000`, database path `./detections.db`, and model paths are partially declared in `backend/config.py` with limited `.env` support.
   - `GDRIVE_DIR` is read via `os.environ.get`, but other essential variables lack a structured `.env` file and `.env.example` template.
3. **Missing Comprehensive `.gitignore`:**
   - Current directory lacks a complete `.gitignore` ignoring `.env`, `token.json`, `credentials.json`, `*.db-wal`, `*.db-shm`, `.venv`, and `video_buffer/*.mp4`.

### 4.3 Tightly Coupled Imports & Circular Dependency Risks
- `backend/app.py` imports `backend/matcher.py`, `backend/engine.py`, `backend/database.py`, `backend/index_manager.py`, `backend/recorder.py`, `backend/search_stored.py`, and `backend/gdrive.py`.
- `backend/matcher.py` imports `backend/recorder.py`, `backend/engine.py`, `backend/camera.py`, `backend/database.py`, `backend/gdrive.py`, and `backend/search_stored.py`.
- Any naive restructuring could easily introduce circular imports between `app`, `matcher`, `services`, and `api`.
- Existing tests (`test_vehicle_exact_identification.py`, `test_mode_switching.py`) import directly from `backend.config`, `backend.app`, `backend.engine`, `backend.database`, etc. Reorganizing these files without backward-compatible proxy modules would immediately break test suites.

### 4.4 Data Preservation Constraints
- `index_store/targets.index` contains **90,116 indexed visual vectors**. Rebuilding this index from raw video would take hours on a Jetson Nano. The index file and `metadata.pkl` must remain completely intact.
- `detections.db` contains active search queries, historical detections, and recording registries. Rebuilding the database would wipe out historical evidence.

---

## 5. Confirmed Findings vs. Assumptions

| Item | Status | Verification Evidence |
| :--- | :--- | :--- |
| Virtual environment location | **Confirmed** | `./venv/bin/python3` exists and passes all tests |
| Test suite status | **Confirmed** | `test_vehicle_exact_identification.py` (9 tests OK), `test_mode_switching.py` (4 tests OK) |
| FAISS index dimension | **Confirmed** | 512 dimensions (`2.0-dino70_hsv30`), 90,116 vectors loaded successfully |
| SQLite database mode | **Confirmed** | `detections.db` using WAL mode with tables `queries`, `detections`, `recordings` |
| Deep learning models | **Confirmed** | ONNX Buffalo_L in `models/insightface`, DINOv2 in `models/torch/hub`, `yolov8n.pt` in root |
| Oversized files | **Confirmed** | `matcher.py` (1,207), `app.py` (934), `gdrive.py` (929), `app.js` (2,622), `style.css` (3,084) |
| Live camera hardware | **Assumption / Device Dependent** | Live camera hardware (IMX477 CSI) is attached when running on physical Jetson; tests run on mock/CPU fallback |
| Active Google Drive network | **Assumption / Offline in Sandbox** | Drive API calls fail gracefully when offline (tested with try/except in background sync) |

---

## 6. Proposed Restructuring & Modularization Plan

To resolve the identified architectural issues while strictly preserving 100% backward compatibility, the restructuring will proceed in deliberate stages:

1. **Security & Configuration Centralization:**
   - Establish `.env.example` with safe placeholder defaults.
   - Establish `.env` capturing active local settings.
   - Update `.gitignore` to protect credentials, cache, database WAL files, and recorded media.
   - Create `backend/core/config.py` with typed environment variables and default fallbacks.
   - Maintain `backend/config.py` as a seamless facade re-exporting all symbols.

2. **Backend API Modularization (`backend/app.py`):**
   - Extract routes into Flask Blueprints under `backend/api/`:
     - `camera_routes.py`: Camera start, stop, status, video feed.
     - `search_routes.py`: Query upload, mode switching, query cancellation, query deletion.
     - `history_routes.py`: Date browser, finding history, statistics, per-query findings.
     - `drive_routes.py`: Google Drive sync triggers and status.
     - `system_routes.py`: System status and hardware performance telemetry.
     - `media_routes.py`: Static media and byte-range video streaming.
   - Create `backend/app/factory.py` for application instantiation and blueprint registration.
   - Preserve `backend/app.py` with `create_app(...)` facade for full backward compatibility.

3. **Backend Service Modularization (`backend/matcher.py` & `backend/gdrive.py`):**
   - Modularize `backend/matcher.py` into focused internal service modules under `backend/services/matcher/` (or cohesive submodules):
     - Camera capture & frame distribution
     - MJPEG video streaming encoder
     - Real-time AI detection & matching worker
     - Background video indexing worker
     - Background Drive upload & buffer pruning worker
   - Preserve `LiveMatcher` in `backend/matcher.py` wrapping these services with identical method signatures.
   - Modularize `backend/gdrive.py` into clean submodules (`client`, `storage`, `sync`) while preserving `backend/gdrive.py` with `GoogleDriveStorage` and `gdrive_storage` singleton.

4. **Frontend Script Organization:**
   - Maintain `index.html` DOM element IDs, class selectors, and inline contracts.
   - Ensure clean loading and verify zero browser console errors.

5. **Comprehensive Technical Documentation:**
   - Author full documentation suite under `docs/` covering architecture, APIs, AI models, database, deployment, and testing.

---
*Audit completed and verified against active workspace.*

