# Environment Setup & Hardware Deployment Guide

**Project:** AI Vision Search Platform  
**Target Deployment:** NVIDIA Jetson Nano / Jetson Orin Nano (8GB)  
**Base OS:** Ubuntu 20.04 / 22.04 LTS (JetPack 5.x / 6.x)

---

## 1. System Prerequisites & Hardware Configuration

### Supported Hardware
- **NVIDIA Jetson Orin Nano (8GB)** or **Jetson Nano (4GB B01)**
- **Camera Sensor:** Sony IMX477 (High Quality 12.3MP CSI MIPI) or Sony IMX219 (8MP CSI) or standard USB V4L2 webcams.
- **MicroSD / NVMe:** High-speed NVMe SSD (minimum 64GB recommended) for recording buffers.

### System Packages Installation
Install multimedia frameworks, GStreamer plugins, and OCR tools:
```bash
sudo apt-get update && sudo apt-get install -y \
    python3-dev python3-pip python3-venv \
    ffmpeg v4l-utils libtesseract-dev tesseract-ocr \
    gstreamer1.0-tools gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly \
    libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev
```

---

## 2. Python Environment Setup

Create and bootstrap the isolated Python virtual environment:
```bash
cd /path/to/ai-vision-search
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

---

## 3. Configuration & Environment Variables

1. Copy the template configuration file:
   ```bash
   cp .env.example .env
   ```
2. Configure settings in `.env`:
   ```bash
   # Set application port
   APP_PORT=8000
   
   # Set camera sensor ID and orientation (flip_method=2 for upright CSI)
   CAMERA_SENSOR_ID=0
   CAMERA_FLIP_METHOD=2
   ```

---

## 4. Google Drive OAuth Setup (Optional for Cloud Sync)

To configure Google Drive synchronization:
1. Place your Google Cloud OAuth Client credentials file at `./credentials.json`.
2. Run the interactive authorization tool:
   ```bash
   python setup_gdrive_auth.py
   ```
3. Follow the console prompt to authorize your Google Account and generate `token.json`.

---

## 5. Starting the Application

The top-level script `run.py` automatically detects and activates `./venv/bin/python3`:

```bash
# Start full web server (Dashboard + Camera + Dual Search Pipelines)
python run.py serve

# Start on custom port
python run.py serve --port 8080

# Run in CPU-only mode (useful for testing or non-Jetson development machines)
python run.py serve --cpu
```

Access the dashboard in your web browser:
`http://localhost:8000` (or `http://<jetson-ip>:8000`)

