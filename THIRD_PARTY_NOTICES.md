# Third-party licences

This project is released under the GNU Affero General Public License v3.0 (see `LICENSE`), because it uses
Ultralytics YOLOv8, which is licensed under AGPL-3.0. Anyone who runs a changed version of this program as a
network service must offer the changed source code to its users.

## Models

| Model | Used for | Licence | Included in this repository |
| --- | --- | --- | --- |
| Ultralytics YOLOv8n (`yolov8n.pt`) | Finding people and vehicles | AGPL-3.0 | Yes |
| InsightFace `buffalo_l` | Face detection and face matching | Non-commercial research use only | No, downloaded on first start |
| Meta DINOv2 small | Vehicle appearance | Apache-2.0 | No, downloaded on first start |
| open-image-models plate detector | Finding number plates | MIT | No, downloaded on first start |
| fast-plate-ocr | Reading number plates | MIT | No, downloaded on first start |

**InsightFace models:** the `buffalo_l` models may only be used for non-commercial research. Before an official
or commercial deployment, get a commercial licence from InsightFace, or replace the face models with ones whose
licence allows that use.

## Python libraries

Main libraries and their licences: PyTorch and torchvision (BSD-3-Clause), Ultralytics (AGPL-3.0),
InsightFace code (MIT), ONNX Runtime (MIT), FAISS (MIT), OpenCV (Apache-2.0), NumPy and SciPy (BSD-3-Clause),
Flask and Werkzeug (BSD-3-Clause), fast-plate-ocr and open-image-models (MIT). Each library keeps its own
licence; see its package for the full text.
