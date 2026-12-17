# Edge AI System Architecture & Asynchronous Pipeline

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Supported Sensors:** Sony IMX477 / IMX219 (CSI MIPI) & USB V4L2

---

## 1. High-Level Architecture Overview

The **AI Vision Search Platform** is an enterprise-grade intelligent video analytics edge platform engineered specifically for edge execution on embedded NVIDIA Jetson platforms.

The platform provides simultaneous dual-pipeline target search:
1. **Live Camera Real-Time Matching:** Continuously monitors a live 1080p @ 30 FPS CSI video feed against uploaded target reference images, alerting instantly with an annotated detection frame and a 5-second video clip.
2. **Stored & Cloud Video Historical Search:** Executes sub-second vector similarity search over thousands of recorded hours across local video storage (`video_buffer/`) and Google Drive cloud archives, retrieving the exact detection frame and generating an event-centered 5-second H.264 video clip.

```mermaid
flowchart TD
    %% Ingestion
    CAM["Sony IMX477 CSI Camera (1080p @ 30 FPS)"] -->|GStreamer nvarguscamerasrc| CAP["Camera Thread (capture_mixin.py)<br/>- 256-byte Fast LUT Adjust<br/>- Timestamp sync"]
    
    CAP -->|Raw Frame| LATEST_BUF["Single-Slot Latest Frame Buffer"]
    CAP -->|Raw Frame| REC_Q["Bounded Recording Queue (120 frames)"]

    %% Web Streaming
    LATEST_BUF -->|Downscaled 720p JPEG| STREAM["/video_feed MJPEG Stream"]
    STREAM --> BROWSER["Web Dashboard Browser"]

    %% Live AI
    LATEST_BUF -->|Latest Frame| AI_LIVE["Live Matcher (ai_mixin.py)<br/>InsightFace + YOLOv8 + DINOv2"]
    AI_LIVE -->|Alert & Detections| SQL_DB[("SQLite Database<br/>detections.db")]
    AI_LIVE --> BROWSER

    %% Continuous Segmented Recording
    REC_Q -->|Worker Thread| ENC["H.264 Segmented Recorder<br/>(recorder.py)"]
    ENC -->|Finalized 5-Min MP4| DISK["Local Buffer Storage<br/>(video_buffer/)"]

    %% Background Workers
    DISK -->|On Segment Closed| IND_Q["Index Queue (FIFO)"]
    DISK -->|On Segment Closed| UPL_Q["Upload Queue (FIFO)"]

    IND_Q -->|Worker Thread| FAISS_WORKER["AI Indexer Worker<br/>(indexer_mixin.py)"]
    FAISS_WORKER -->|512-d Vectors| FAISS_IDX[("FAISS IndexFlatIP<br/>(targets.index)")]
    FAISS_WORKER -->|Status: indexed| SQL_DB

    UPL_Q -->|Worker Thread| GDRIVE_WORKER["Drive Upload Worker<br/>(uploader_mixin.py)"]
    GDRIVE_WORKER -->|8MB Resumable Chunks| GDRIVE_CLOUD[("Google Drive Cloud<br/>YYYY/MM/DD/HH/")]
    GDRIVE_CLOUD -->|File ID| SQL_DB
    GDRIVE_WORKER -->|Prune Local MP4| DISK
```

---

## 2. Decoupled Asynchronous Processing Pipeline

To guarantee deterministic, non-blocking execution on shared Jetson ARM cores and unified CPU/GPU memory, the architecture isolates responsibilities across five independent threads:

| Thread Name | Module | Priority / Rate | Queue / Buffer Policy | Failure Impact |
| :--- | :--- | :--- | :--- | :--- |
| `camera-capture` | `capture_mixin.py` | Highest (30 FPS) | Direct V4L2/GStreamer DMA ring buffer | Hardware watchdog triggers auto-recovery |
| `stream-encoder` | `streaming_mixin.py` | High (30 FPS) | Single-slot overwrite (drops stale frames) | Web view drops FPS; camera unaffected |
| `ai-matcher` | `ai_mixin.py` | Medium (2.5 Hz / 0.40s) | Bounded queue (maxsize=1, drops backlog) | Live alerts delayed; camera unaffected |
| `ai-index-worker` | `indexer_mixin.py` | Low (Background) | Bounded queue (maxsize=100) with sleep yields | Background indexing pauses; live camera unaffected |
| `drive-upload-worker` | `uploader_mixin.py` | Low (Background) | Bounded queue (maxsize=100) with exp. backoff | Local MP4s retained until network restores |

---

## 3. Concurrency & IPC Model

1. **Latest-Frame Overwrite Queue:**
   - Web streaming and live AI inference operate on a latest-frame architecture. Stale frames are immediately discarded if consumers are busy, ensuring that latency never accumulates.
2. **Zero-Gap Segmented Recording:**
   - Video recording uses a separate bounded queue (`maxsize=120`). Frames are stamped with CCTV-grade continuous timestamps and written without dropping frames.
   - Every 300 seconds (5 minutes), the segment is closed, muxed to H.264 MP4, and registered in SQLite.
3. **Cooperative Indexing Yields:**
   - The background indexing worker extracts embeddings from closed recordings at 1 frame/sec.
   - Whenever active live search queries exist, the indexer yields CPU/GPU execution (`time.sleep(0.04)`), preventing any interference with the live camera feed.

