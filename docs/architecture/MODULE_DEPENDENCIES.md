# Module Dependency & Coupling Analysis

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. System Dependency Graph

```mermaid
graph TD
    %% Entry Points
    RUN["run.py / ver6.py"] --> CLI["backend.cli"]
    
    %% CLI
    CLI --> CORE_CFG["backend.core.config"]
    CLI --> CORE_CONST["backend.core.constants"]
    CLI --> DB["backend.database"]
    CLI --> ENG["backend.engine"]
    CLI --> IDX_MGR["backend.index_manager"]
    CLI --> MATCHER["backend.services.matcher"]
    CLI --> FACTORY["backend.app.factory"]

    %% App Factory & Blueprints
    FACTORY --> CAM_BP["backend.api.camera_routes"]
    FACTORY --> SEARCH_BP["backend.api.search_routes"]
    FACTORY --> HIST_BP["backend.api.history_routes"]
    FACTORY --> DRIVE_BP["backend.api.drive_routes"]
    FACTORY --> SYS_BP["backend.api.system_routes"]
    FACTORY --> MEDIA_BP["backend.api.media_routes"]

    %% API Blueprints to Services
    CAM_BP --> MATCHER
    SEARCH_BP --> MATCHER
    SEARCH_BP --> ENG
    SEARCH_BP --> STORED_SRCH["backend.search_stored"]
    SEARCH_BP --> GDRIVE["backend.services.drive"]
    HIST_BP --> DB
    DRIVE_BP --> GDRIVE
    SYS_BP --> MATCHER
    SYS_BP --> DB
    MEDIA_BP --> GDRIVE

    %% Services
    MATCHER --> REC["backend.recorder"]
    MATCHER --> CAM["backend.camera"]
    MATCHER --> ENG
    MATCHER --> DB
    MATCHER --> IDX_MGR
    MATCHER --> GDRIVE

    %% AI Engine
    ENG --> LPR["backend.license_plate"]
    ENG --> CORE_CONST
    ENG --> CORE_CFG

    %% Stored Search
    STORED_SRCH --> ENG
    STORED_SRCH --> IDX_MGR
    STORED_SRCH --> DB
    STORED_SRCH --> REC
    STORED_SRCH --> GDRIVE
```

---

## 2. Coupling & Cohesion Analysis

### 2.1 Eliminating Monolithic Coupling
- **Before Restructuring:**
  `backend/matcher.py` (1,207 lines) and `backend/app.py` (934 lines) served as monolithic god objects tightly coupled to camera hardware, file formats, and network requests.
- **After Restructuring:**
  - `backend/app.py` is decomposed into 6 discrete blueprints (`camera_bp`, `search_bp`, `history_bp`, `drive_bp`, `system_bp`, `media_bp`) mounted via `factory.create_app`.
  - `backend/matcher.py` coordinates 6 focused mixin services (`capture`, `streaming`, `ai`, `indexer`, `uploader`, `telemetry`).
  - `backend/gdrive.py` separates low-level OAuth/JWT token exchange (`client.py`) from chunked resumable upload operations (`storage.py`) and historical synchronization (`sync.py`).

### 2.2 Circular Import Prevention
- Shared dependencies (SQLite connection, AI Engine, Live Matcher) are injected during application startup and retrieved in endpoints via `backend.api.get_engine()`, `backend.api.get_conn()`, `backend.api.get_matcher()`.
- No module in `core/`, `database/`, or `models/` imports from the API layer.
- All legacy entry points (`from backend.app import create_app`, `from backend.matcher import LiveMatcher`) point to the new modular components through backward-compatible facade wrappers.

