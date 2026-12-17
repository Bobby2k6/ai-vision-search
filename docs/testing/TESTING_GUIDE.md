# Automated Testing & Regression Verification Guide

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. Test Architecture & Organization

Test suites are located in the `tests/` directory and designed to run safely and non-destructively:

```text
tests/
├── test_vehicle_exact_identification.py  # Tests A through I: Deep verification of vehicle Re-ID
└── test_mode_switching.py                # Tests 1 through 4: Dynamic mode toggles & thread safety
```

### Safety & Non-Destructive Isolation
- Tests execute with `use_gpu=False` by default, enabling fast execution on CPU without requiring GPU allocation.
- Tests use clean SQLite in-memory or temporary databases (`test_detections.db`) unlinked in `tearDown()`, preventing pollution of production `detections.db`.
- Tests do not overwrite `index_store/targets.index`.

---

## 2. Test Suites Detailed Inventory

### 2.1 Vehicle Exact Identification Suite (`test_vehicle_exact_identification.py`)
Verifies the multi-tier vehicle Re-ID algorithm across 9 distinct scenarios:
- **Test A:** Same physical vehicle yields higher visual & color similarity than distinct vehicles.
- **Test B:** License plate mismatch causes **REJECTION** regardless of high visual similarity.
- **Test C:** Clean OCR normalization and canonicalization (space removal, dash stripping).
- **Test D:** Multi-vehicle disambiguation prompt when reference image contains multiple vehicles.
- **Test E:** Unreadable license plate fallback: relies strictly on visual ($\ge 0.48$) and color ($\ge 0.42$) thresholds.
- **Test F:** License plate match ($\ge 0.85$ OCR ratio) triggers threshold promotion to 0.45.
- **Test G:** Cross-type compatibility check (4-wheel vs 2-wheel separation).
- **Test H:** Read-only integrity check of FAISS vector store.
- **Test I:** SQLite schema compatibility check.

### 2.2 Mode Switching Suite (`test_mode_switching.py`)
Verifies search pipeline transitions:
- **Test 1:** Switch from Live mode to Stored mode (cancels live thread monitoring, enqueues stored search).
- **Test 2:** Switch from Stored mode to Live mode (registers query with live camera matcher).
- **Test 3:** Switch from Both mode to Stored-only mode.
- **Test 4:** Clean background worker termination without dangling threads or closed database errors.

---

## 3. Running Test Suites

Run both suites using the project virtual environment:

```bash
# Run Vehicle Re-ID suite
PYTHONFAULTHANDLER=1 ./venv/bin/python3 tests/test_vehicle_exact_identification.py

# Run Mode Switching suite
PYTHONFAULTHANDLER=1 ./venv/bin/python3 tests/test_mode_switching.py

# Run all tests sequentially
PYTHONFAULTHANDLER=1 ./venv/bin/python3 -m unittest discover -s tests -p "test_*.py"
```

### Expected Output:
```text
Ran 9 tests in ~16s
OK

Ran 4 tests in ~0.3s
OK
```

