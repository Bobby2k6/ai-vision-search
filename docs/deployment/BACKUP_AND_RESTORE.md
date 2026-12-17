# Backup, Restore & Disaster Recovery Guide

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. Critical Persistent Assets

The following files and directories constitute the stateful assets of the platform and must be preserved during any maintenance, restructuring, or OS upgrades:

| Asset Path | Description | Typical Size | Criticality |
| :--- | :--- | :--- | :--- |
| `index_store/` | FAISS binary index (`targets.index`), `metadata.pkl`, `index_version.json` | ~220 MB | **CRITICAL:** Re-indexing requires hundreds of hours |
| `detections.db` | SQLite database storing all queries, detection history, and recording registries | ~1 - 5 MB | **CRITICAL:** Contains historical search evidence |
| `models/` | Offline weights: InsightFace Buffalo_L ONNX models, DINOv2 cache | ~800 MB | **HIGH:** Required for offline inference without Internet |
| `yolov8n.pt` | YOLOv8n detector model weights | ~6.5 MB | **HIGH:** Required for object detection |
| `token.json` / `credentials.json` | Google Drive OAuth 2.0 credentials | < 5 KB | **CONFIDENTIAL:** Cloud backup authentication |
| `.env` | Local deployment configuration | < 2 KB | **CONFIDENTIAL:** Environment variables |

---

## 2. Backup Procedures

### 2.1 Complete System State Archive
To take a complete snapshot of all metadata, vector indexes, and database records:

```bash
#!/bin/bash
BACKUP_DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="./backups/backup_${BACKUP_DATE}"
mkdir -p "${BACKUP_DIR}"

# 1. Flush SQLite WAL to disk safely
sqlite3 detections.db "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null || true

# 2. Archive database and FAISS index
tar -czvf "${BACKUP_DIR}/system_state.tar.gz" \
    detections.db \
    index_store/ \
    .env \
    token.json 2>/dev/null || true

echo "Backup created at ${BACKUP_DIR}/system_state.tar.gz"
```

---

## 3. Restoration Procedures

### 3.1 Restoring to a Fresh Deployment
1. Set up the Python virtual environment and system dependencies according to `docs/deployment/ENVIRONMENT_SETUP.md`.
2. Extract the backup archive into the project root:
   ```bash
   tar -xzvf /path/to/backup/system_state.tar.gz -C /path/to/ai-vision-search/
   ```
3. Verify FAISS index integrity:
   ```bash
   ./venv/bin/python3 -c "from backend.index_manager import IndexManager; mgr = IndexManager(); print('Vectors:', mgr.total(), mgr.type_counts())"
   ```
4. Run regression verification suite:
   ```bash
   ./venv/bin/python3 tests/test_vehicle_exact_identification.py
   ./venv/bin/python3 tests/test_mode_switching.py
   ```

