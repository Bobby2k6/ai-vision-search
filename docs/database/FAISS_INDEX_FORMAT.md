# FAISS High-Dimensional Vector Index Specification

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Index Store Directory:** `./index_store`

---

## 1. Index Architecture & Storage Format

Vector similarity search is powered by **FAISS (Facebook AI Similarity Search)**. The index is stored on disk across three synchronized files:

```text
index_store/
├── targets.index          # Binary FAISS IndexFlatIP file (182 MB, 90k+ vectors)
├── metadata.pkl           # Pickled Python list of dicts mapped 1:1 by vector row index
└── index_version.json     # Format and dimension declaration metadata
```

### 1.1 `index_version.json`
```json
{
  "version": "2.0-dino70_hsv30",
  "dimension": 512,
  "description": "512-dim hybrid vehicle (DINOv2 ViT-S/14 70% + 3D HSV color 30%) and InsightFace Buffalo_L person embeddings"
}
```

---

## 2. Vector Metric & Dimensionality

- **Index Type:** `faiss.IndexFlatIP` (Exact Inner Product Search).
- **Vector Dimension:** **512**.
- **Normalization:** All vectors added to the index are **L2-normalized** to unit length:
  $$\|\mathbf{v}\|_2 = 1.0$$
- **Cosine Equivalence:** For unit-normalized vectors, the Inner Product is mathematically identical to Cosine Similarity:
  $$\langle \mathbf{u}, \mathbf{v} \rangle = \cos(\theta)$$
  This enables blazing sub-millisecond similarity search across 90,000+ vectors without requiring approximate quantization loss.

---

## 3. Metadata Structure & Mapping

Each vector added to `targets.index` corresponds to the same integer row position in `metadata.pkl`:

```python
metadata_entry = {
    "video_path": "/path/to/ai-vision-search/video_buffer/REC_20261026_163000.mp4",
    "video_name": "REC_20261026_163000.mp4",
    "google_drive_file_id": "1A2B3C4D5E6F7G8H9I",
    "google_drive_path": "2026/10/26/16/REC_20261026_163000.mp4",
    "time": 142.50,               # Timestamp in seconds from video start
    "bbox": [210, 180, 520, 480], # Bounding box [x1, y1, x2, y2]
    "type": "car"                 # Target class: person, car, motorcycle, bicycle
}
```

---

## 4. Atomic Crash-Resilient Persistence

To prevent index corruption during edge power cuts:
1. `IndexManager` stages new vectors in memory.
2. Writes index to temporary file `targets.index.tmp`.
3. Writes metadata to temporary file `metadata.pkl.tmp`.
4. Executes atomic filesystem rename:
   ```python
   os.replace(index_tmp, index_path)
   os.replace(meta_tmp, meta_path)
   ```
5. File locks ensure thread-safe read/write isolation across background workers.

