# REST API Specification & Endpoint Reference

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Base URL:** `http://<device-ip>:8000`

---

## 1. Camera & Streaming Endpoints

### `POST /camera/start`
Starts the Sony IMX477 CSI or USB V4L2 camera capture, web streaming encoder, and live AI worker threads.
- **Request:** None
- **Response (200 OK):**
```json
{
  "ok": true,
  "message": "started",
  "running": true
}
```

### `POST /camera/stop`
Gracefully stops camera capture and background AI threads.
- **Request:** None
- **Response (200 OK):**
```json
{
  "ok": true,
  "running": false
}
```

### `GET /api/camera/status`
Returns real-time camera operational state, recording status, and index metrics.
- **Response (200 OK):**
```json
{
  "running": true,
  "error": null,
  "recording": true,
  "recording_file": "REC_20261026_163000.mp4",
  "index_size": 90116,
  "type_counts": {
    "person": 42100,
    "car": 38400,
    "motorcycle": 9616
  },
  "active_queries": 2
}
```

### `GET /video_feed`
Streams multipart JPEG video feed for live browser viewing.
- **Headers:** `Content-Type: multipart/x-mixed-replace; boundary=frame`
- **Resolution:** 720p (1280x720) downscaled from 1080p for efficient edge streaming.

---

## 2. Search & Target Query Endpoints

### `POST /upload`
Uploads a target image (person, car, bike) to initiate a search.
- **Content-Type:** `multipart/form-data`
- **Form Parameters:**
  - `query_image`: Image file (JPG/PNG).
  - `query_name` (optional): Human-readable target name.
  - `search_source` (optional): `live`, `stored`, or `both` (default: `both`).
  - `query_plate_text` (optional): Target license plate for vehicle queries.
  - `selected_target_index` (optional): Index of vehicle chosen during multi-vehicle disambiguation.
- **Response (200 OK - Single Target):**
```json
{
  "query_id": "a1b2c3d4",
  "query_name": "Red Sedan",
  "image_url": "/media/query/a1b2c3d4_query.jpg",
  "target_summary": "car: 1",
  "query_plate_text": "AP39AB1234",
  "search_source": "both",
  "mode": "both",
  "stored_status": "searching",
  "live_status": "monitoring"
}
```
- **Response (200 OK - Multi-Vehicle Selection Required):**
```json
{
  "ok": false,
  "status": "selection_required",
  "query_id": "a1b2c3d4",
  "message": "Multiple vehicles detected (2 found). Please select target vehicle.",
  "detected_vehicles": [
    {
      "target_index": 0,
      "type": "car",
      "bbox": [50, 40, 280, 220],
      "conf": 0.88,
      "plate_text": "AP39AB1234",
      "crop_preview": "data:image/jpeg;base64,..."
    }
  ]
}
```

### `POST /api/query/<query_id>/mode`
Switches query search mode dynamically between `stored`, `live`, and `both`.
- **Request Body (JSON):** `{"mode": "stored"}`
- **Response (200 OK):**
```json
{
  "ok": true,
  "query_id": "a1b2c3d4",
  "mode": "stored",
  "stored_status": "searching",
  "live_status": "disabled"
}
```

### `GET /api/results/<query_id>`
Fetches all live and stored detection matches for a query.
- **Response (200 OK):**
```json
{
  "query_id": "a1b2c3d4",
  "mode": "both",
  "stored_status": "matched",
  "live_status": "monitoring",
  "live": [
    {
      "id": 105,
      "source": "live",
      "target_type": "car",
      "similarity_score": 0.742,
      "detection_date": "2026-10-26",
      "detection_time": "16:45:10",
      "frame_path": "a1b2c3d4_frame_105.jpg",
      "clip_path": "a1b2c3d4_clip_105.mp4",
      "plate_text": "AP39AB1234",
      "plate_status": "verified"
    }
  ],
  "stored": []
}
```

---

## 3. History & Cloud Sync Endpoints

### `GET /api/history`
Returns historical detections with multi-parameter filtering.
- **Query Parameters:**
  - `source`: `live` or `stored`.
  - `from_date`: `YYYY-MM-DD`.
  - `to_date`: `YYYY-MM-DD`.
  - `query_id`: Query identifier.
  - `target_type`: `person`, `vehicle`, `car`, `motorcycle`.
  - `limit`: Maximum records (default: 500).

### `POST /api/query/<query_id>/sync_drive`
Triggers background synchronization of query findings, report JSON, and media to Google Drive.
- **Response (200 OK):**
```json
{
  "ok": true,
  "message": "Google Drive sync for query #a1b2c3d4 dispatched in background.",
  "query_id": "a1b2c3d4"
}
```

---

## 4. Telemetry & Hardware Endpoints

### `GET /api/system/status`
Returns aggregated dashboard metrics.
- **Response (200 OK):**
```json
{
  "camera_running": true,
  "recording_active": true,
  "indexed_vectors": 90116,
  "total_queries": 59,
  "total_matches": 1062,
  "person_findings": 720,
  "vehicle_findings": 342,
  "gdrive_url": "https://drive.google.com/drive/my-drive"
}
```

### `GET /api/system/performance`
Real-time telemetry audit for edge hardware monitoring.
- **Response (200 OK):**
```json
{
  "fps": {
    "camera_capture_fps": 30.0,
    "videowriter_encoded_fps": 30.0,
    "ai_inference_fps": 2.5,
    "web_streaming_fps": 29.8
  },
  "queues": {
    "recorder_queue_size": 2,
    "ai_queue_size": 0,
    "index_queue_size": 0,
    "upload_queue_size": 0
  },
  "latency": {
    "stream_latency_ms": 14.2,
    "ai_latency_ms": 182.5
  },
  "system": {
    "cpu_percent": 34.2,
    "ram_total_mb": 7851.0,
    "ram_used_mb": 4210.0,
    "ram_free_mb": 3641.0,
    "swap_used_mb": 450.0
  }
}
```

