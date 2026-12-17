# Production Folder Structure & Directory Topology

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Architecture:** Modular Edge AI Microservices & Asynchronous Pipelines

---

## 1. Directory Tree Overview

```text
final_ui/
│
├── run.py                          # Top-level auto-venv bootstrap CLI entry point
├── requirements.txt                # Production Python dependencies
├── .env.example                    # Template environment variables (safe defaults)
├── .env                            # Active deployment configuration & secrets
├── .gitignore                      # Secure ignore rules for credentials, caches, media
├── README.md                       # Comprehensive platform overview & quickstart
│
├── backend/                        # Backend Python Application Package
│   ├── __init__.py                 # Package version (__version__ = "6.1.0")
│   │
│   ├── core/                       # Core Foundations & Cross-Cutting Concerns
│   │   ├── __init__.py             # Exports config, constants, logging
│   │   ├── config.py               # Pure-Python .env parser & centralized path/threshold config
│   │   ├── constants.py            # COCO classes, vehicle types, compatibility checks
│   │   └── logging_config.py       # Standardized console logging for Edge runtime
│   │
│   ├── app/                        # Application Initialization & Factory
│   │   ├── __init__.py             # Exports create_app
│   │   └── factory.py              # Flask app factory, OpenCV concurrency tuning, blueprint registration
│   │
│   ├── api/                        # Modular REST API Route Blueprints
│   │   ├── __init__.py             # Dependency accessors (get_engine, get_conn, get_matcher)
│   │   ├── camera_routes.py        # /camera/start, /camera/stop, /api/camera/status, /video_feed
│   │   ├── search_routes.py        # /upload, /api/query/<id>/mode, /stop, /results, /queries
│   │   ├── history_routes.py       # /api/history/dates, /history, /history/stats, /history/by_query
│   │   ├── drive_routes.py         # /api/query/<id>/sync_drive, /api/history/sync_drive, /sync_recordings
│   │   ├── system_routes.py        # /api/system/status, /api/system/performance
│   │   └── media_routes.py         # /media/query, /media/frame, /media/clip, /media/stored, /drive_clip
│   │
│   ├── services/                   # Business Logic & Edge AI Microservices
│   │   ├── matcher/                # Decomposed Live Camera & Real-Time AI Matching
│   │   │   ├── __init__.py         # LiveMatcher coordinating engine & background threads
│   │   │   ├── capture_mixin.py    # GStreamer frame ingestion, camera lifecycle, ring-buffer
│   │   │   ├── streaming_mixin.py  # MJPEG downsampling (720p) & zero-lag web encoding
│   │   │   ├── ai_mixin.py         # Real-time multi-target inference & match persistence
│   │   │   ├── indexer_mixin.py    # Dedicated background FAISS indexing worker thread
│   │   │   ├── uploader_mixin.py   # Dedicated background Google Drive 8MB resumable uploader
│   │   │   └── telemetry_mixin.py  # FPS, queue sizes, CPU/RAM/Swap/IO performance telemetry
│   │   │
│   │   └── drive/                  # Decomposed Google Drive Integration
│   │       ├── __init__.py         # GoogleDriveStorage unified facade
│   │       ├── client.py           # OAuth 2.0 & Service Account token management & refresh
│   │       ├── storage.py          # Resumable chunked upload, Range seeking, clip extraction
│   │       └── sync.py             # History synchronization, DB recording registration
│   │
│   ├── (facades for 100% backward compatibility):
│   │   ├── app.py                  # Facade re-exporting backend.app.factory.create_app
│   │   ├── config.py               # Facade re-exporting backend.core.config
│   │   ├── matcher.py              # Facade re-exporting backend.services.matcher.LiveMatcher
│   │   ├── gdrive.py               # Facade re-exporting backend.services.drive.GoogleDriveStorage
│   │   ├── engine.py               # Deep learning inference engine (YOLOv8 + InsightFace + DINOv2)
│   │   ├── database.py             # SQLite WAL connection manager and CRUD operations
│   │   ├── camera.py               # Hardware camera pipelines (Sony IMX477 CSI & V4L2)
│   │   ├── recorder.py             # Segmented zero-gap 5-min recorder & H.264 muxer
│   │   ├── search_stored.py        # Stored video FAISS search & evidence extraction
│   │   ├── license_plate.py        # Automatic License Plate Recognition (ALPR / LPR)
│   │   ├── index_manager.py        # FAISS IndexFlatIP 512-dim index wrapper & metadata persistence
│   │   ├── cloud_indexer.py        # Background Google Drive video indexing utility
│   │   ├── sync_drive_index.py     # Drive index synchronization utility
│   │   └── cli.py                  # CLI commands (`serve`, `live`, `index`, `record`, `upload`)
│
├── frontend/                       # Web Client Presentation Layer
│   ├── templates/
│   │   └── index.html              # Modern glassmorphism SPA dashboard
│   └── static/
│       ├── css/
│       │   └── style.css           # Responsive dark theme styling, telemetry modals
│       └── js/
│           └── app.js              # Client-side state manager, video stream, polling loops
│
├── index_store/                    # High-Dimensional Vector Persistence
│   ├── targets.index               # FAISS IndexFlatIP (dim=512, 90k+ visual vectors)
│   ├── metadata.pkl                # Serialized metadata corresponding to vector positions
│   └── index_version.json          # Index version specification (2.0-dino70_hsv30)
│
├── models/                         # Offline Local Deep Learning Weights
│   ├── insightface/models/buffalo_l/ # InsightFace Buffalo_L ONNX models (1k3d68, 2d106det, det_10g, w600k_r50)
│   └── torch/hub/                  # DINOv2 ViT-S/14 PyTorch cache (facebookresearch_dinov2_main)
│
├── detections.db                   # SQLite 3 Database (WAL mode: queries, detections, recordings)
├── yolov8n.pt                      # Ultralytics YOLOv8 nano PyTorch weights
├── video_buffer/                   # Local rolling 5-minute continuous H.264 video recordings
├── queries/                        # Uploaded user reference search images
├── cloud_storage/                  # Evidence artifacts
│   ├── clips/                      # Matched 5-second event clips (centered around detection instant)
│   └── frames/                     # Matched high-resolution annotated keyframes
├── cache/downloads/                # Temporary downloads for remote Google Drive analysis
├── tests/                          # Automated Regression & Verification Tests
│   ├── test_vehicle_exact_identification.py # Tests A-I (visual, HSV color, ALPR verification)
│   └── test_mode_switching.py     # Search mode transitions (Live, Stored, Both)
└── docs/                           # Technical & Architectural Documentation Suite
```

---

## 2. Directory Responsibilities and Boundaries

### 2.1 `backend/core/`
Houses fundamental abstractions shared across the entire system. Modules in `core/` have zero dependencies on other backend packages (`api`, `services`, `app`), preventing cyclic dependencies.
- `config.py`: Single source of truth for runtime directories, timeouts, thresholds, and camera configurations. Loads from `.env` using pure-Python standard library.
- `constants.py`: COCO class IDs, target type groupings, vehicle cross-matching compatibility rules.
- `logging_config.py`: Structured edge logging with timestamp and thread context.

### 2.2 `backend/app/`
Manages application lifecycle and web framework initialization.
- `factory.py`: Instantiates Flask, enforces non-blocking OpenCV concurrency (`cv2.setNumThreads(1)` to protect ARM big.LITTLE architectures), configures HTTP non-caching headers, and mounts blueprints.

### 2.3 `backend/api/`
Encapsulates REST HTTP interfaces separated by functional domain. Routes access backend services via context helpers (`get_engine()`, `get_conn()`, `get_matcher()`).
- Blueprints: `camera_bp`, `search_bp`, `history_bp`, `drive_bp`, `system_bp`, `media_bp`.

### 2.4 `backend/services/`
Contains long-running microservices and worker threads:
- `matcher/`: Decomposed `LiveMatcher` using mixins for camera acquisition, live streaming, AI evaluation, video indexing, and Google Drive upload.
- `drive/`: Decomposed `GoogleDriveStorage` separating authentication, chunked resumable upload/download, and database sync.

### 2.5 Data Storage Boundaries
- `index_store/`: FAISS binary index and metadata pickle. Never modified directly; managed atomically via `IndexManager`.
- `detections.db`: Relational metadata. Always accessed in WAL mode with busy timeout handling.
- `video_buffer/`: Continuous segmented CCTV footage. Monitored and pruned by disk-space retention workers.

