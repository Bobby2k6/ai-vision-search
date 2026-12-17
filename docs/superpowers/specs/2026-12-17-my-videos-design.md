# My Videos: search footage uploaded from this device

**Why:** searching one video from the device used to mean uploading it to Drive, downloading it through the app,
indexing it and setting date filters. Google Drive should hold only the automatic CCTV footage.

**What:** a fourth search source, "My Videos".
- Videos live in `manual_uploads/` (setting `MANUAL_UPLOADS_DIR`). They arrive by upload in the page or by copying
  them into the folder.
- They are indexed automatically, one at a time (faces, vehicles, plates), and continue after a restart.
- The user ticks videos by file name and searches by photo, plate or both. There are no date filters.
- Drive searches never include these videos, and My Videos never includes CCTV.
- A video can be deleted together with its index data. A repeated file name keeps both files.

**Not included:** "Both" stays Drive + live. The video itself is never sent to Google Drive; matched snapshots and
clips are saved to the Drive history like those of any other search (agreed with the user).

**Approaches:** (1) local folder, chosen: no upload/download wait; (2) a separate Drive folder: keeps that wait.

**How**
- `backend/manual_uploads.py`: folder, status table `manual_videos`, background worker.
- In the index and the plate store these videos are named `manual_uploads/<file>`, so a file with the same name as a
  CCTV recording cannot be mixed up with it.
- Deleting blanks the entries of a video instead of removing them, because removal shifts the positions a running
  search relies on. The blanks are removed at the next server start.
- A date is shown only if the file name contains one (`YYYYMMDD_HHMMSS`); otherwise the time inside the video is.
