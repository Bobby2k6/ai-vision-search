# AI Models & Multi-Target Inference Pipelines

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)

---

## 1. Deep Learning Model Overview

| Model Name | Framework / Architecture | Input Dimension | Output Dimension | Purpose | Edge Execution Provider |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **YOLOv8n** | PyTorch / CNN | $640 \times 640$ | Bounding boxes + classes | Object detection (person, car, bike, bus, truck) | CUDA / TensorRT / CPU |
| **InsightFace Buffalo_L** | ONNX Runtime / ResNet50 (`w600k_r50.onnx`) | $112 \times 112$ | 512-dim normalized vector | High-accuracy facial feature extraction & person Re-ID | TensorRT / ONNX CPU |
| **DINOv2 ViT-S/14** | PyTorch / Vision Transformer | $224 \times 224$ | 384-dim visual vector | Deep vehicle representation learning | PyTorch CUDA / CPU |
| **3D HSV Color** | OpenCV / Color Histogram | Arbitrary crop | 128-dim color signature | 3D color spatial signature extraction | OpenCV native |
| **ALPR Engine** | OpenCV + EasyOCR / Tesseract | Vehicle lower crop | Alphanumeric plate string | Two-tier license plate verification | CPU OCR Worker |

---

## 2. Vehicle Re-Identification & Hybrid Feature Fusion

To overcome the challenge of identical vehicle models having different colors, and identical colors having different vehicle types, the platform computes a **512-dimensional Hybrid Embedding**:

$$\mathbf{v}_{\text{hybrid}} = \text{L2\_Normalize}\Big(\big[0.70 \cdot \mathbf{v}_{\text{DINO}},\, 0.30 \cdot \mathbf{v}_{\text{HSV}}\big]\Big)$$

```text
Vehicle Crop ─────────► DINOv2 ViT-S/14 ────────► 384-d Vector ──┐
             │                                                    ├──► Concatenate ──► L2 Normalize ──► 512-d Vector
             └────────► 3D HSV Histogram ──────► 128-d Vector ──┘
                        (16H x 4S x 2V Bins)
```

### Color Signature Computation
- **Hue Bins:** 16 bins spanning $0^{\circ} - 180^{\circ}$.
- **Saturation Bins:** 4 bins filtering unsaturated grayscale values.
- **Value Bins:** 2 bins separating highlights from shadows.
- **Color Threshold:** Candidate vehicles must achieve a minimum color histogram cosine similarity of **`0.42`** (`VEHICLE_COLOR_THRESHOLD`).

---

## 3. Two-Tier License Plate Verification

Vehicle candidates undergo verification via `backend/license_plate.py`:
1. **Plate Region Localization:**
   - Filters candidate contours in the lower 60% of the vehicle crop.
   - Rectifies skewed plates using 4-point perspective transformation (`four_point_transform`).
2. **Text Extraction:**
   - Pre-processes plate crop with adaptive thresholding.
   - Runs OCR with character normalization (e.g. mapping `O` to `0`, `I` to `1` in numeric slots).
3. **Verification Logic:**
   - **Plate Match ($\ge 0.85$ Character Similarity):** Promotes match threshold from 0.48 to **0.45** (`VEHICLE_PLATE_PROMOTION_THRESHOLD`).
   - **Plate Mismatch:** If the plate is clearly detected and readable but text differs from query, candidate is **REJECTED** regardless of high visual similarity.
   - **Unreadable / Distant Plate:** Falls back to strict visual ($\ge 0.48$) and color ($\ge 0.42$) matching.

---

## 4. Person & Face Re-Identification Pipeline

- Face detection and landmark alignment executed via InsightFace `det_10g.onnx` and `2d106det.onnx`.
- Feature extraction performed via `w600k_r50.onnx` producing unit 512-dimensional vector.
- **Cosine Similarity Threshold:** **`0.52`** (`FACE_THRESHOLD`). Calibrated to eliminate false positives in CCTV angles while recognizing individuals across varying lighting.

