# Comprehensive Data Flow Architecture

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. End-to-End Query Upload & Dual-Pipeline Search Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as Web Client (Browser)
    participant Flask as Flask REST API (/upload)
    participant Engine as AI Engine (YOLOv8 + Buffalo_L + DINOv2)
    participant DB as SQLite (detections.db)
    participant Matcher as LiveMatcher Thread
    participant Stored as Stored Search Worker
    participant FAISS as FAISS Index (targets.index)
    participant Drive as Google Drive Cloud

    User->>Flask: POST /upload (query_image, query_name, mode='both')
    Flask->>Flask: Save image to queries/<query_id>_<name>.jpg
    Flask->>DB: INSERT INTO queries (mode='both', stored_status='searching', live_status='monitoring')
    Flask->>Engine: extract_targets(query_frame, is_query=True)
    Engine-->>Flask: query_targets [person, vehicle (DINOv2 + HSV)]
    
    alt Multiple Vehicles in Query
        Flask-->>User: HTTP 200 {status: "selection_required", detected_vehicles: [...]}
        User->>Flask: POST /upload (selected_target_index=0)
    end

    Flask->>Drive: Dispatch background sync_query_history_to_drive()
    
    par Live Pipeline
        Flask->>Matcher: add_query(query_id, query_targets)
        Matcher->>Matcher: Start real-time frame matching in _ai_loop()
    and Stored Pipeline
        Flask->>Stored: Dispatch _run_stored_search_and_finalize()
        Stored->>FAISS: Search Top-K vectors (Inner Product)
        FAISS-->>Stored: Candidate hit frames & timestamps
        Stored->>Engine: verify_vehicle_target_match() (Visual + Color + ALPR)
        Stored->>DB: INSERT INTO detections (source='stored')
        Stored->>DB: UPDATE queries SET stored_status='matched'/'no_match'
    end

    Flask-->>User: HTTP 200 {query_id, mode, stored_status: 'searching', live_status: 'monitoring'}
```

---

## 2. Live Camera Detection & Evidence Generation Flow

```mermaid
sequenceDiagram
    autonumber
    participant Cam as CSI IMX477 Camera
    participant Capture as Camera Thread (capture_mixin.py)
    participant Ring as Ring Buffer (deque 50 frames)
    participant Recorder as SegmentedRecorder (5-min MP4)
    participant AI as AI Worker Thread (ai_mixin.py)
    participant DB as SQLite (detections.db)
    participant Storage as Evidence Storage (cloud_storage/)

    Cam->>Capture: 1080p @ 30 FPS BGR Frames
    Capture->>Recorder: write(frame)
    Capture->>Ring: append(frame)
    Capture->>AI: queue.put_nowait(frame, timestamp) (every 0.40s)
    
    AI->>AI: extract_targets() + compute cosine similarity
    alt Target Matches Query (Score >= Thresh & Color >= 0.42 & Plate Valid)
        AI->>Storage: save_matched_frame() -> cloud_storage/frames/<id>.jpg
        AI->>Storage: save_clip_from_live_buffer() -> cloud_storage/clips/<id>.mp4
        AI->>DB: INSERT INTO detections (source='live', score, bbox, plate_text)
        AI->>AI: Set cooldown timer (8s) for query
    end
```

---

## 3. Continuous Video Archival & Background Indexing Flow

1. **Segment Rotation:**
   - As continuous recording reaches 300 seconds (5 minutes), `SegmentedRecorder` finalizes the current MP4 file, applies H.264 muxing, and invokes `_on_segment_closed(path)`.
2. **Database Registration:**
   - The file is registered in `recordings` with `upload_status = 'pending'` and `index_status = 'pending'`.
3. **Decoupled Job Dispatch:**
   - The finalized file path is enqueued to `index_queue` and `upload_queue`.
4. **AI Index Worker Execution:**
   - Reads video at 1 FPS (`INDEX_SAMPLES_PER_SEC`).
   - Extracts visual vectors via YOLOv8, Buffalo_L, and DINOv2.
   - Atomically updates FAISS `targets.index` and `metadata.pkl`.
   - Marks recording as `index_status = 'indexed'`.
5. **Drive Upload Worker Execution:**
   - Navigates or creates `YYYY/MM/DD/HH/` folder hierarchy on Google Drive.
   - Executes 8MB chunked resumable upload with rate pacing.
   - Updates `recordings` with Google Drive file ID and web view URL.
   - Unlinks local MP4 file to prevent Jetson disk exhaustion.

