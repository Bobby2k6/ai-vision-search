# Edge AI Multi-Target Vision Search & Re-Identification Platform

> **Comprehensive Technical Architecture, Tech Stack & Operational Manual**  
> **Target Devices**: NVIDIA Jetson Orin Nano / Nano / Xavier / Linux Edge Platforms  
> **Camera Supported**: Sony IMX477 / IMX219 (CSI MIPI) & USB V4L2

---

## Table of Contents
1. [Executive Summary](#1-executive-summary)
2. [High-Level System Architecture](#2-high-level-system-architecture)
3. [Decoupled Asynchronous Processing Pipeline](#3-decoupled-asynchronous-processing-pipeline)
4. [Complete Technology Stack](#4-complete-technology-stack)
5. [Computer Vision & Deep Learning Engine](#5-computer-vision--deep-learning-engine)
   - [Object Detection (YOLOv8)](#51-object-detection-yolov8)
   - [Person Re-Identification & Face Recognition (InsightFace)](#52-person-re-identification--face-recognition-insightface)
   - [Vehicle Re-Identification (DINOv2)](#53-vehicle-re-identification-dinov2)
   - [License Plate Recognition (ANPR / LPR)](#54-license-plate-recognition-anpr--lpr)
   - [Vector Similarity Search Engine (FAISS)](#55-vector-similarity-search-engine-faiss)
6. [Video Recording, Overlay & Storage Subsystems](#6-video-recording-overlay--storage-subsystems)
   - [Zero-Gap 5-Minute Segmented Recording](#61-zero-gap-5-minute-segmented-recording)
   - [CCTV-Grade Continuous Timestamp Burn-In](#62-cctv-grade-continuous-timestamp-burn-in)
   - [Crash-Resilient Atomic FAISS Persistence](#63-crash-resilient-atomic-faiss-persistence)
7. [Google Drive Resumable Cloud Archival Engine](#7-google-drive-resumable-cloud-archival-engine)
8. [Web Application & REST API Architecture](#8-web-application--rest-api-architecture)
   - [API Endpoints Reference](#81-api-endpoints-reference)
   - [HTTP Range Streaming & Frontend Lazy Loading](#82-http-range-streaming--frontend-lazy-loading)
9. [Project Directory Structure & Inventory](#9-project-directory-structure--inventory)
10. [Installation & Operational Guide](#10-installation--operational-guide)

---

## 1. Executive Summary

The **Edge AI Vision Search Platform** is an enterprise-grade intelligent video analytics platform engineered specifically for edge computing on embedded NVIDIA Jetson platforms.

The platform provides **simultaneous dual-pipeline target search**:
1. **Live Camera Real-Time Matching**: Continuously monitors a live 1080p @ 30 FPS CSI video feed against uploaded target reference images, alerting instantly with an annotated detection frame and a 5-second video clip.
2. **Stored & Cloud Video Historical Search**: Executes sub-second vector similarity search over thousands of recorded hours across local video storage (`video_buffer/`) and Google Drive cloud archives, retrieving the exact detection frame and generating an event-centered 5-second H.264 video clip.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    %% Ingestion
    CAM["Sony IMX477 CSI Camera (1080p @ 30 FPS)"] -->|GStreamer nvarguscamerasrc| CAP["Camera Thread (camera.py)<br/>- 256-byte Fast LUT Adjust<br/>- Timestamp sync"]
    
    CAP -->|Raw Frame| LATEST_BUF["Single-Slot Latest Frame Buffer"]
    CAP -->|Raw Frame| REC_Q["Bounded Recording Queue (120 frames)"]

    %% Web Streaming
    LATEST_BUF -->|Downscaled 720p JPEG| STREAM["/video_feed MJPEG Stream"]
    STREAM --> BROWSER["Web Dashboard Browser"]

    %% Live AI
    LATEST_BUF -->|Latest Frame| AI_LIVE["Live Matcher (matcher.py)<br/>InsightFace + YOLOv8 + DINOv2"]
    AI_LIVE -->|Alert & Detections| SQL_DB[("SQLite Database<br/>detections.db")]
    AI_LIVE --> BROWSER

    %% Continuous Recording
    REC_Q -->|VideoWriter| REC_WRITER["Recorder Thread (recorder.py)<br/>5-Minute Segment Rotation"]
    REC_WRITER -->|MP4 Segment| DISK[("video_buffer/REC_*.mp4")]
    REC_WRITER -->|On Segment Close| DISPATCH["Segment Dispatcher"]

    %% Decoupled Workers
    DISPATCH -->|Enqueue Video| IDX_Q["index_queue"]
    DISPATCH -->|Enqueue Video| UPL_Q["upload_queue"]

    IDX_Q -->|Process Segment| AI_WORKER["ai-index-worker Thread<br/>- Cooperative 15ms Sleep<br/>- torch.inference_mode()<br/>- Pauses on Live Search"]
    AI_WORKER --> FAISS[("FAISS Vector Index<br/>targets.index")]

    UPL_Q -->|Process Segment| DRIVE_WORKER["drive-upload-worker Thread<br/>- 8MB Chunk Resumable Upload<br/>- Rate-Paced 20ms Socket Yield<br/>- Exponential Backoff Retry"]
    DRIVE_WORKER --> GDRIVE[("Google Drive Cloud Archive")]
    DRIVE_WORKER -->|Delete upon verified upload| DISK
```

---

## 3. Decoupled Asynchronous Processing Pipeline

To guarantee that background workloads never starve real-time camera capture, recording, or the web UI on embedded Jetson hardware, operations are strictly divided into isolated queues and threads:

| Component | Thread Name | Execution Priority | Cooperative Yield Strategy |
| :--- | :--- | :--- | :--- |
| **Camera Ingestion** | `camera-reader` | Highest (Real-Time) | Hardware DMA buffer copy directly into memory; non-blocking latest frame swap. |
| **Video Recording** | `recorder-writer` | High | Bounded 120-frame queue (`queue.Queue(maxsize=120)`); dedicated `cv2.VideoWriter`. |
| **AI Vector Indexer** | `ai-index-worker` | Background Cooperative | Sleeps `0.015s` per processed frame; wrapped in `torch.inference_mode()`; automatically yields when user initiates live query. |
| **Drive Cloud Uploader**| `drive-upload-worker`| Background Low | Streams 8MB chunks with `0.02s` socket sleep; exponential backoff ($30\text{s} \to 60\text{s} \to 120\text{s} \to 300\text{s} \to 600\text{s}$). |
| **Web API & Live Feed**| Flask Main Pool | Interactive High | Dedicated generator pulling latest frame; non-blocking HTTP 206 range streaming. |

---

## 4. Complete Technology Stack

| Layer | Component | Technology / Library | Details |
|---|---|---|---|
| **Hardware** | Edge AI Platform | NVIDIA Jetson Orin Nano / Nano / Xavier | 1024-core Ampere GPU, ARM Cortex-A78AE CPU |
| **Sensors** | Video Capture | Sony IMX477 / IMX219 / USB V4L2 | Hardware-accelerated GStreamer (`nvarguscamerasrc`, `nvvidconv`, BGR) |
| **Deep Learning** | Object Detection | Ultralytics YOLOv8n | FP16/CUDA accelerated detection (Person, Car, Motorcycle, Bicycle) |
| **Deep Learning** | Person Re-ID | InsightFace (Buffalo_L / ArcFace) | ResNet-50 backbone (`w600k_r50.onnx`), 512-D L2-normalized feature vector |
| **Deep Learning** | Vehicle Re-ID | DINOv2 (`dinov2_vits14`) + HSV | Vision Transformer self-supervised feature extractor, 512-D embedding |
| **Deep Learning** | License Plate OCR | Fast Plate Detector + OCR | Bounding box plate extraction, character confidence scoring |
| **Vector Search** | Vector Indexing | Meta FAISS (`IndexFlatIP`) | Inner product cosine similarity search in 512-dimensional vector space |
| **Video Engine** | Codec & Transcoding | FFmpeg (`libx264`, `aac`) & OpenCV | Web-compatible MP4 (H.264 baseline profile, YUV420p) |
| **Backend** | Web Framework | Python Flask & Werkzeug | Multi-threaded REST API, MJPEG video streaming, SQLite ORM |
| **Database** | Persistent Storage | SQLite 3 (`detections.db`) | Thread-safe connection pooling, automated schema migrations |
| **Frontend** | UI Dashboard | HTML5, CSS3, Vanilla JavaScript (ES6+) | Dark glassmorphism theme, native `<video preload="none">`, responsive grid |
| **Cloud Storage**| Cloud Archive | Google Drive REST API v3 | Resumable chunked upload, OAuth2 refresh, hierarchical folder organization |

---

## 5. Computer Vision & Deep Learning Engine

### 5.1 Object Detection (YOLOv8)
- **Model**: `yolov8n.pt` (Ultralytics Nano).
- **Target Classes**: Person (0), Bicycle (1), Car (2), Motorcycle (3).
- **Inference Optimization**: CUDA execution provider on Jetson GPU with an input resolution of `640x640`. Non-Maximum Suppression (NMS) removes overlapping boxes.

### 5.2 Person Re-Identification & Face Recognition (InsightFace)
- **Framework**: InsightFace `buffalo_l` suite.
- **Models**:
  - `det_10g.onnx`: High-accuracy face detection.
  - `2d106det.onnx`: 106-point facial landmark alignment.
  - `w600k_r50.onnx`: ArcFace feature extraction generating a 512-dimensional vector:
    $$\vec{v}_{\text{norm}} = \frac{\vec{v}}{\|\vec{v}\|_2}$$
- **Fallback**: Color-Spatial Histogram & HSV feature extractor guarantees person Re-ID continuity even when faces are turned away.

### 5.3 Vehicle Re-Identification (DINOv2)
- **Model**: Facebook Research DINOv2 (`dinov2_vits14`).
- **Input**: Cropped vehicle region resized to `224x224`.
- **Output**: 384-D CLS token projected to 512-D space and L2-normalized.
- **Discriminative Features**: Captures car make, body contour, paint gloss, roof racks, and wheel geometry independent of lighting angle.

### 5.4 License Plate Recognition (ANPR / LPR)
- **Pipeline**:
  1. Detects vehicle bounding box.
  2. Localizes license plate region via edge density and aspect ratio filters.
  3. OCR extracts alphanumeric string.
  4. Computes Levenshtein character similarity:
     $$\text{Similarity} = 1.0 - \frac{\text{LevenshteinDistance}(S_{\text{query}}, S_{\text{detected}})}{\max(|S_{\text{query}}|, |S_{\text{detected}}|)}$$
  5. Status tags: `✓ Plate Verified` ($\ge 85\%$), `⚠ Plate Mismatch`, or `Plate Unreadable`.

### 5.5 Vector Similarity Search Engine (FAISS)
- **Index Type**: `faiss.IndexFlatIP(512)` (Inner Product over unit vectors = exact Cosine Similarity):
  $$\text{Cosine Similarity} = \vec{q} \cdot \vec{d} = \sum_{i=1}^{512} q_i d_i$$

---

## 6. Video Recording, Overlay & Storage Subsystems

### 6.1 Zero-Gap 5-Minute Segmented Recording
- Segments live video into fixed **5-minute MP4 chunks** (`RECORDING_SEGMENT_SECONDS = 300`).
- Background worker thread (`SegmentedRecorder`) seamlessly closes the active `cv2.VideoWriter` and opens the next segment file with zero dropped camera frames.
- Completed files are stored in `video_buffer/REC_YYYYMMDD_HHMMSS.mp4` and registered in SQLite with `index_status='pending'` and `upload_status='pending'`.

### 6.2 CCTV-Grade Continuous Timestamp Burn-In
- Function: `add_timestamp_overlay(frame, dt=None)`.
- Format: `DD-MM-YYYY  HH:MM:SS`.
- **High-Visibility Technology**:
  - Automatically calculates text bounding rectangle.
  - Blends a 75% dark semi-transparent backdrop over the video region.
  - Draws a 1px dark stroke outline followed by pure white (`#FFFFFF`) foreground text.
  - Guarantees 100% legibility under direct sunlight, headlight glare, and dark night vision.

### 6.3 Crash-Resilient Atomic FAISS Persistence
- **Atomic Renaming**: Vector index files (`targets.index`) and metadata files (`metadata.pkl`) are always written to temporary files (`targets.index.tmp.<pid>`) first and moved into place via `os.replace` (POSIX atomic rename).
- **Auto-Recovery on Startup**: If an ungraceful shutdown or power loss damages an index file, `IndexManager` automatically catches the exception, archives the damaged file to `targets.index.corrupted_<timestamp>`, and initializes a clean index so server startup **never crashes**.

---

## 7. Google Drive Resumable Cloud Archival Engine

- **Chunked Resumable Upload**: Videos are uploaded directly in 8MB chunks with HTTP Range PUT headers, eliminating in-memory buffering.
- **Rate-Pacing**: Enforces `0.02s` cooperative yields between chunk transmissions, preventing socket saturation and keeping the web interface ultra-responsive.
- **Exponential Backoff**: If network connectivity drops, uploads retry according to an exponential backoff schedule ($30\text{s} \to 60\text{s} \to 120\text{s} \to 300\text{s} \to 600\text{s}$).
- **Safe Local Retention**: Files in `video_buffer/` are deleted **only** after Google Drive returns an HTTP 200/201 verification confirming successful cloud storage.

---

## 8. Web Application & REST API Architecture

### 8.1 API Endpoints Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Web Dashboard UI (Home Page, Search Center, System Status) |
| `GET` | `/video_feed` | 720p MJPEG live camera stream (isolated generator) |
| `POST`| `/upload` | Upload target image, extract features, start live watch & stored search |
| `GET` | `/api/results/<query_id>` | Poll live & stored search results, match scores, and status |
| `POST`| `/api/query/<query_id>/mode` | Dynamically switch search mode (`stored`, `live`, `both`) |
| `POST`| `/api/query/<query_id>/stop` | Stop live camera watch for a query |
| `DELETE`| `/api/query/<query_id>` | Permanently delete query and all associated detections/media |
| `POST`| `/api/queries/clear` | Purge all search queries and detections |
| `GET` | `/api/system/status` | System health, indexed vectors count, GPU/Camera status |
| `GET` | `/api/system/performance` | Real-time FPS, queue sizes, CPU/RAM/Swap, and Disk I/O |
| `GET` | `/media/frame/<filename>` | Serves annotated detection snapshot image (`image/jpeg`) |
| `GET` | `/media/clip/<filename>` | Serves 5-second video clip (`video/mp4` with HTTP Range) |
| `GET` | `/media/query/<filename>` | Serves original uploaded target query image |

### 8.2 HTTP Range Streaming & Frontend Lazy Loading
- Video clips are served with full HTTP 206 Partial Content support (`conditional=True`).
- Frontend `<video>` tags are configured with `preload="none"` and target frame snapshot posters. Zero video network requests occur until the user clicks **Play**, preventing parallel request congestion.

---

## 9. Project Directory Structure & Inventory

```
final_ui/
├── backend/                         # Core Backend Modules
│   ├── __init__.py                  # Package initializer
│   ├── config.py                    # Constants, paths, thresholds, timestamp regex
│   ├── database.py                  # SQLite schema, queries, detections table management
│   ├── engine.py                    # YOLOv8, InsightFace Buffalo_L, DINOv2 Re-ID engine
│   ├── index_manager.py             # Resilient FAISS index & metadata management (atomic writes)
│   ├── camera.py                    # GStreamer (CSI IMX477/IMX219) & OpenCV V4L2 camera capture
│   ├── recorder.py                  # 5-minute SegmentedRecorder, timestamp overlays, clip cutter
│   ├── matcher.py                   # Decoupled LiveMatcher (dual-queue worker architecture)
│   ├── search_stored.py             # FAISS stored video search across local & Google Drive
│   ├── gdrive.py                    # 8MB chunked resumable Google Drive upload client
│   ├── license_plate.py             # Automatic Number Plate Recognition (ANPR / LPR) verifier
│   ├── app.py                       # Flask web application, range streaming, and REST API
│   └── cli.py                       # Command-line interface dispatcher
│
├── frontend/                        # Web Dashboard UI Assets
│   ├── templates/
│   │   └── index.html               # Main dashboard UI template
│   └── static/
│       ├── css/
│       │   └── style.css            # Dark theme with glassmorphism & responsive layout
│       └── js/
│           └── app.js               # Frontend controller, lazy video players, polling engine
│
├── index_store/                     # FAISS Vector Storage (targets.index, metadata.pkl)
├── cloud_storage/                   # Local Mirror of Match Media (frames/, clips/)
├── video_buffer/                    # Local 5-minute continuous video recording segments
├── dataset/                         # Offline video archive for bulk indexing
├── queries/                         # Uploaded target query reference images
├── detections.db                    # SQLite database (queries, detections, recordings)
├── yolov8n.pt                       # YOLOv8 nano PyTorch weights
└── run.py                           # Auto-bootstrapping entry point
```

---

## 10. Installation & Operational Guide

### 10.1 Running the Web Dashboard (Primary Mode)
```bash
# Launch the full platform with Live Camera, Dual Search & Auto-Indexing
python run.py serve

# Launch on custom network port (e.g. port 8080)
python run.py serve --port 8080
```
Open your browser at `http://localhost:5000` (or `http://<JETSON_IP>:5000`).

### 10.2 Bulk-Indexing Stored Videos
```bash
python run.py index --dataset-dir ./dataset --samples-per-sec 2
```

### 10.3 Manual Camera Recording
```bash
python run.py record --duration 60
```

### 10.4 Console-Only Live Matching Debug
```bash
python run.py live --query-image ./queries/target_person.jpg
```

---
*Jetson Vision AI Search Platform &copy; 2026. Designed and optimized for Edge AI Video Analytics.*
