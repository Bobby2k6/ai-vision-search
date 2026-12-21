# AI Vision Search Platform

Find a person or a vehicle in CCTV footage. Give it a photo of a face, a photo of a vehicle, or a number plate; it
shows where and when the person or vehicle appears, with a snapshot and a short clip.

Footage comes from a live camera, from a Google Drive folder, or from videos uploaded in the page ("My Videos").

This repository contains only the program. It has no footage, no search index, no database and no sign-in data: every
installation starts empty and builds its own.

## Download

**Windows:** [⬇ Download the installer (AIVisionSearch-Setup.exe, 16 MB)](https://github.com/Bobby2k6/ai-vision-search/releases/latest/download/AIVisionSearch-Setup.exe)
· [All releases](https://github.com/Bobby2k6/ai-vision-search/releases)

**Ubuntu or developers:** clone the repository and follow [Install on Ubuntu](#install-on-ubuntu) or
[Install on Windows by hand](#install-on-windows-by-hand).

```
git clone https://github.com/Bobby2k6/ai-vision-search.git
```

## What you need

| | Minimum | Recommended |
|---|---|---|
| Computer | 64-bit, 4 processor cores | 8 cores or more; an NVIDIA graphics card speeds up indexing |
| Memory | 8 GB | 16 GB |
| Free disk space | 10 GB | 50 GB or more, SSD |
| System | Windows 10/11 or Ubuntu 22.04 | |
| Python | 3.10, 64-bit | 3.10 |
| Internet | for installing, the first start and Google Drive | |

## Install on Windows with the installer (easiest)

[Download `AIVisionSearch-Setup.exe`](https://github.com/Bobby2k6/ai-vision-search/releases/latest/download/AIVisionSearch-Setup.exe)
from the latest release and run it. It needs no administrator rights and no Python.

The file is not code-signed, so Windows SmartScreen may show "Windows protected your PC": click
**More info**, then **Run anyway**.

1. Choose the options: the NVIDIA graphics card option appears only on a computer that has one.
2. Optionally choose the department's Google Drive `credentials.json` and paste the Drive folder ID.
3. The installer downloads the libraries (about 1.4 GB, 4–9 minutes) in a console window. Keep it open.
4. Start **AI Vision Search** from the Start menu or the desktop. The first start downloads the AI models
   (about 690 MB, about 7 minutes); then the search page opens at http://localhost:8000.

The program goes to `%LOCALAPPDATA%\Programs\AI Vision Search`. Indexes, databases and footage are kept in
its `app` folder (Start menu: **Data folder**); uninstalling removes the libraries and models but keeps
that data. **Repair AI Vision Search** in the Start menu installs the libraries again.

If the installation fails:

- **"Error reading source file" or missing files such as `camera.py`:** the download is damaged, or an antivirus
  removed files while they were unpacked. Compare `Get-FileHash .\AIVisionSearch-Setup.exe` with the SHA256 on the
  release page, download again if it differs, and add `%LOCALAPPDATA%\Programs\AI Vision Search` to the
  antivirus exclusions.
- **`SETUP FAILED: The libraries were installed but do not load`:** the reason is printed in `setup.log` in the
  program folder. Version 1.0.1 with the graphics card option broke `onnxruntime` when the setup ran a second time
  (for example through **Repair**); 1.0.2 fixes this. To repair a 1.0.1 installation without reinstalling, run in
  the program folder:

  ```powershell
  .\python\python.exe -m pip uninstall -y onnxruntime onnxruntime-gpu
  .\python\python.exe -m pip install --force-reinstall --no-deps onnxruntime-gpu==1.23.2
  .\python\python.exe -c "import torch, onnxruntime, requests; print('OK', onnxruntime.get_available_providers())"
  winget install --id Gyan.FFmpeg -e
  Set-Content .\setup.done (Get-Date -Format s)
  ```

  The third line must print `OK`. The last line marks the setup as finished, so that the next start does not run
  the old setup again. Then start **AI Vision Search**; do not use **Repair** on 1.0.1 with the graphics card option.

To build the installer yourself: install Inno Setup 6 (`winget install JRSoftware.InnoSetup`), then run
`installer\build.ps1`. The result is in `installer\Output`. To publish a new version, raise `AppVersion` in
`installer\AIVisionSearch.iss`, build, copy the result to `AIVisionSearch-Setup.exe`, and attach both files
to a new GitHub release (`gh release create vX.Y.Z ...`). The download link above always points to the
newest release.

## Install on Windows by hand

Open PowerShell and run:

```powershell
winget install Python.Python.3.10
winget install Git.Git
winget install Gyan.FFmpeg
winget install UB-Mannheim.TesseractOCR
```

Close PowerShell, open it again, and go to the folder that contains this README (after `git clone`, or after unpacking the zip file). 
Then:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -r requirements-plates.txt
copy .env.example .env
.\.venv\Scripts\python.exe run.py serve
```

If `insightface` stops with "Microsoft Visual C++ 14.0 or greater is required", install the "Desktop development with
C++" part of the Visual Studio Build Tools and run the `requirements.txt` line again.

## Install on Ubuntu

```bash
sudo apt-get update
sudo apt-get install -y python3.10 python3.10-venv python3-dev build-essential ffmpeg tesseract-ocr git
python3.10 -m venv venv
./venv/bin/python -m pip install --upgrade pip
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m pip install --no-deps -r requirements-plates.txt
cp .env.example .env
./venv/bin/python run.py serve
```

NVIDIA Jetson boards need NVIDIA's own builds of `torch` and `onnxruntime`; see
[docs/deployment/ENVIRONMENT_SETUP.md](docs/deployment/ENVIRONMENT_SETUP.md).

## First start

The first start downloads the recognition models (about 690 MB), so it takes several minutes. When the window says
`Jetson AI Vision Search Platform Ready`, open <http://localhost:8000>. Stop the program with Ctrl+C.

Without a camera the page says that the camera is stopped; searching works all the same.

**Try it without Google Drive:** choose *My Videos* as the search source, upload a short video, wait until it says
*Ready*, tick it, and search with a photo or a number plate.

## Connect Google Drive

1. Open <https://console.cloud.google.com/>, create a project, and enable the **Google Drive API**.
2. Configure the **OAuth consent screen**. While the app is in "Testing", add the Google account that owns the footage
   as a test user. Google ends sign-ins of apps in "Testing" after 7 days; publish the app to avoid that.
3. Under **Credentials** create an **OAuth client ID** of type **Desktop app**, download the file, and save it in this
   folder as `credentials.json`.
4. Run `.\.venv\Scripts\python.exe setup_gdrive_auth.py` (Ubuntu: `./venv/bin/python setup_gdrive_auth.py`), open the
   link it prints, and sign in with that account. This creates `token.json`.
5. Optional: to keep everything inside one Drive folder, open that folder in the browser, copy the last part of the
   address, and set it as `GDRIVE_ROOT_FOLDER_ID` in `.env`.
6. Restart the program.

Videos in Drive must be in folders named `year/month/day/hour`, for example `2026/11/05/07/`. The hour folder is
optional. Videos anywhere else are ignored.

`credentials.json`, `token.json` and `.env` give access to the footage. Never publish or e-mail them.

## Daily commands

Run these with `.\.venv\Scripts\python.exe` (Windows) or `./venv/bin/python` (Ubuntu). Stop the server before the
commands that change the index.

| Command | What it does |
|---|---|
| `run.py serve` | Starts the server |
| `run.py serve --port 8080` | The same on another port |
| `-m backend.cloud_indexer --date 2026-11-05` | Indexes the Drive videos of one day |
| `-m backend.cloud_indexer --from 2026-11-05 --to 2026-11-07` | Indexes several days |
| `-m backend.cloud_indexer --all` | Indexes everything that is left |
| `-m backend.scripts.read_plates --all` | Reads the plates of videos indexed without them |
| `-m unittest test_my_videos test_plate_search` | Runs the quick tests |

## Using a graphics card

With an NVIDIA card, install these builds after the normal installation (about 2.6 GB). On the test laptop indexing became about three times faster:

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps "torch==2.14.1+cu126" "torchvision==0.29.1+cu126" --index-url https://download.pytorch.org/whl/cu126
.\.venv\Scripts\python.exe -m pip uninstall -y onnxruntime
.\.venv\Scripts\python.exe -m pip install onnxruntime-gpu==1.23.2
```

The program uses the card by itself; the first line it prints is then `[Engine] device=cuda`.

## Documentation

- [docs/PROJECT_REPORT.md](docs/PROJECT_REPORT.md): how everything works, measured times, limits, administration
- [docs/architecture/SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md): technical design
- [docs/api/API_REFERENCE.md](docs/api/API_REFERENCE.md): web addresses for programmers
- [docs/database/DATABASE_SCHEMA.md](docs/database/DATABASE_SCHEMA.md): database tables
- [docs/deployment/BACKUP_AND_RESTORE.md](docs/deployment/BACKUP_AND_RESTORE.md): backups

## Security

The page has no login: everybody who can reach the computer over the network can search and delete. Use it only on a
trusted network. See the security chapter of the project report.

## Licences of the recognition models

This project is licensed under AGPL-3.0 (see `LICENSE`), because it uses Ultralytics YOLOv8 (AGPL-3.0).
The InsightFace `buffalo_l` face models are not included; they download on first start and are licensed for
non-commercial research only. Get a commercial licence or replace them before official use.
See `THIRD_PARTY_NOTICES.md` for every model and library.
