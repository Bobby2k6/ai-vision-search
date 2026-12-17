# Import Guide & Architectural Dependency Hierarchy

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. Import Hierarchy & Layering Rules

To eliminate circular dependencies and ensure clean layer boundaries, imports must strictly flow from top to bottom:

```text
Layer 0: Python Standard Library & 3rd-Party Dependencies
   │      (os, sys, time, threading, cv2, torch, numpy, flask, faiss)
   ▼
Layer 1: backend.core
   │      (config, constants, logging_config)
   ▼
Layer 2: Storage & Models
   │      (database, index_manager, engine, camera, recorder, license_plate)
   ▼
Layer 3: Services
   │      (services.drive, services.matcher)
   ▼
Layer 4: API Blueprints & App Factory
          (api.camera_routes, api.search_routes, ..., app.factory)
```

### Strict Boundary Rules:
1. **Never Import Upwards:** Modules in `Layer 1` or `Layer 2` must NEVER import from `backend.api`, `backend.app`, or `backend.services`.
2. **Never Cross-Import Blueprints:** Blueprints in `backend.api` must not import each other. Use `backend.api.get_engine()`, `backend.api.get_conn()`, or `backend.api.get_matcher()` to access shared state.
3. **No Heavy Work at Import Time:** Heavy deep learning models (YOLOv8, InsightFace, DINOv2) and camera sensors must NOT initialize upon module import; they must only initialize when explicitly instantiated (`Engine()`, `LiveMatcher()`).

---

## 2. Legacy vs. Modern Import Matrix

All legacy import paths remain 100% supported via facade modules. Modern code should use modern module paths:

| Module Purpose | Legacy Import Path (Still Supported) | Recommended Modern Import Path |
| :--- | :--- | :--- |
| Configuration & Paths | `from backend.config import ...` | `from backend.core.config import ...` |
| Constants & Classes | `from backend.config import is_compatible_target_type` | `from backend.core.constants import is_compatible_target_type` |
| Flask App Factory | `from backend.app import create_app` | `from backend.app.factory import create_app` |
| Live Matcher Engine | `from backend.matcher import LiveMatcher` | `from backend.services.matcher import LiveMatcher` |
| Google Drive Storage | `from backend.gdrive import gdrive_storage, GoogleDriveStorage` | `from backend.services.drive import gdrive_storage, GoogleDriveStorage` |
| Drive REST Client | `from backend.gdrive import ...` | `from backend.services.drive.client import DriveClient` |
| Database & WAL Connection | `from backend.database import init_db, db_add_query` | `from backend.database import init_db, db_add_query` |
| AI Inference Hub | `from backend.engine import Engine` | `from backend.engine import Engine` |
| FAISS Index Wrapper | `from backend.index_manager import IndexManager` | `from backend.index_manager import IndexManager` |
| License Plate ALPR | `from backend.license_plate import LicensePlateVerifier` | `from backend.license_plate import LicensePlateVerifier` |

---

## 3. Example Code Patterns

### 3.1 Initializing the Web Dashboard (`run.py` or entry scripts)
```python
from backend.core.config import INDEX_DIR
from backend.database import init_db
from backend.engine import Engine
from backend.index_manager import IndexManager
from backend.services.matcher import LiveMatcher
from backend.app.factory import create_app

# 1. Initialize SQLite Database
conn = init_db()

# 2. Load AI Models
engine = Engine(use_gpu=True)

# 3. Load FAISS 512-dim Vector Index
index_manager = IndexManager(INDEX_DIR)

# 4. Initialize Live Matcher & Background Workers
camera_args = {"sensor_id": 0, "width": 1920, "height": 1080, "fps": 30}
matcher = LiveMatcher(engine, conn, camera_args, index_manager=index_manager)

# 5. Create Flask Application
app = create_app(engine, conn, matcher)
```

### 3.2 Accessing Injected Services in API Blueprints
```python
from flask import Blueprint, jsonify
from backend.api import get_engine, get_conn, get_matcher

example_bp = Blueprint("example_api", __name__)

@example_bp.route("/api/example")
def example_endpoint():
    engine = get_engine()
    conn = get_conn()
    matcher = get_matcher()
    return jsonify({
        "camera_running": matcher.is_running(),
        "indexed_vectors": matcher.index_manager.total(),
    })
```

