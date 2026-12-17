# Coding Standards & Architectural Guidelines

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. File Sizing & Granularity Principles

1. **Target File Size (300 – 500 Lines):**
   - Source code files must be concise and focused on a single responsibility.
   - Files exceeding **600 lines** should be reviewed for decomposition.
   - Files exceeding **700 lines** are strictly disallowed in active development and must be modularized into mixins, sub-services, or blueprints.
2. **Cohesion & Single Responsibility:**
   - A single file must not mix camera hardware I/O, Web HTTP handling, AI model inference, and cloud synchronization.
   - Separate data access (database/FAISS), business orchestration (services), interface delivery (API routes), and core foundations (configuration/constants).
3. **Backward-Compatibility Facades:**
   - When modularizing legacy monolithic files (e.g., `backend/app.py`, `backend/matcher.py`, `backend/gdrive.py`, `backend/config.py`), maintain facade wrapper files at the root of `backend/` that re-export all symbols.
   - Ensure existing scripts, CLI commands, and test suites continue to import without modification.

---

## 2. Python Style, Typing & Documentation

1. **Python Compatibility:**
   - Minimum supported runtime is **Python 3.10**.
   - Standard library solutions are preferred over external dependencies where feasible (e.g. pure-Python `.env` parsing rather than heavy external libraries).
2. **Import Hygiene:**
   - Standard library imports first, followed by third-party packages, followed by local application imports.
   - Avoid circular imports. Never import from `backend.app` inside `backend.services` or `backend.core`.
   - In API blueprints, access shared singletons via `current_app.config` or package helper accessors (`get_engine()`, `get_conn()`, `get_matcher()`).
3. **Docstrings & Comments:**
   - All modules, classes, and public functions must include descriptive docstrings detailing arguments, return values, exceptions, and side effects.
   - Preserve domain logic comments explaining Edge AI calibration (e.g., why HSV color similarity is thresholded at 0.42, why OpenCV thread pool is clamped to 1).

---

## 3. Edge AI & NVIDIA Jetson Performance Constraints

1. **Thread Concurrency & Core Allocation:**
   - Embedded Jetson platforms (Nano 4-core A57 / Orin Nano 6-core A78AE) have limited thread scheduling bandwidth.
   - Always call `cv2.setNumThreads(1)` inside worker processes to prevent thread explosion across OpenCV matrix operations.
   - Camera frame acquisition, live MJPEG web streaming, real-time AI matching, video indexing, and Google Drive uploading must execute in dedicated, rate-controlled threads.
2. **Memory Management & Garbage Collection:**
   - In background video loops (e.g., `_index_video_segment` and `_upload_worker_loop`), explicitly invoke `gc.collect()` and `torch.cuda.empty_cache()` upon segment completion to prevent GPU/RAM memory leaks.
   - Avoid creating large temporary NumPy arrays or keeping historical frames in unbounded lists.
   - Use `collections.deque(maxlen=...)` for rolling buffers.
3. **Rate Pacing & Cooperative Yielding:**
   - Never run tight unthrottled loops (`while True: pass`). Always insert cooperative sleep intervals (`time.sleep(...)`) or condition variable waits.
   - During background FAISS video indexing, insert cooperative yields (`time.sleep(0.04)`) whenever live query matching is active to ensure the live camera stream maintains 30 FPS.
4. **Resilient Database Operations:**
   - SQLite connections must use Write-Ahead Logging (`PRAGMA journal_mode=WAL;`), normal synchronization (`PRAGMA synchronous=NORMAL;`), and a 30-second busy timeout (`PRAGMA busy_timeout=30000;`).
   - Use `threading.Lock()` around write transactions to prevent database locked errors.
   - Catch and gracefully handle `sqlite3.ProgrammingError` or `sqlite3.OperationalError` during asynchronous background thread termination.

---

## 4. Configuration Security & Secret Management

1. **No Hardcoded Credentials:**
   - Never commit tokens, OAuth refresh tokens, client secrets, or private keys to source control.
   - All paths, credentials, and thresholds must be externalized to environment variables and loaded via `backend.core.config`.
2. **Version Controlled Templates:**
   - `.env.example` must contain safe placeholders and documentation for every supported configuration variable.
   - `.env` must remain strictly ignored in `.gitignore`.
3. **Graceful Offline Fallbacks:**
   - If Google Drive credentials or network connectivity are unavailable, the application must run entirely offline in local mode without crashing.
   - Background cloud synchronization routines must wrap external network requests in `try...except` blocks with exponential backoff retry scheduling.

