# AI Vision Search Platform: Project Report

Dec 17, 2026 (revised the same day: Windows installer, GitHub repository, security fix, several cameras; revised 21 Dec 2026: installer 1.0.2; revised 22 Dec 2026: installer 1.0.3; revised 25 Dec 2026: installer 1.0.4; revised 27 Dec 2026: installer 1.0.5)

The AI Vision Search Platform finds a person or a vehicle in CCTV footage from a face photo, a vehicle photo or a number plate, and shows each sighting with a snapshot, a 5-second clip and the time. Searching takes seconds; preparing the footage is the slow part, about 100 seconds per 5-minute camera recording on the test laptop.

## Summary

- **Footage** comes from a live camera (one file every 5 minutes), from CCTV files in Google Drive folders named year/month/day/hour, or from videos uploaded in the page (*My Videos*).
- **Preparation:** each video is downloaded, analysed once per second for faces and vehicles, and searched for number plates. That takes 0.28 to 1.54 seconds per second of video on the processor, depending on how crowded the scene is, and about three times less with the laptop’s graphics card.
- **Searching** compares the photo or plate with the stored results in under a second. Each result then needs about 11 seconds to cut its clip from Drive.
- **Users:** any number of officers can search from their own laptops through a browser. Only the server computer holds the index and database, so separate servers cannot share their work.
- **Administration:** the Google account, the Drive folder and the storage folders are set in three files on the server (`credentials.json`, `token.json`, `.env`). Only `cache/downloads` is a true cache that can be emptied.
- **Publishing:** without data the program is about 8 MB. It is kept in a private GitHub repository, [Bobby2k6/ai-vision-search](https://github.com/Bobby2k6/ai-vision-search), without any footage, faces, history or sign-in data, under the AGPL-3.0 licence.
- **Installing:** a 16 MB Windows installer, `AIVisionSearch-Setup.exe`, is attached to each GitHub release. It needs no Python and no administrator rights; a test installation took 8 min 38 s including the library download.
- **Security:** a hole that let anyone on the network download the Drive sign-in and the database through the page was found and fixed on 17 Dec 2026 (version 1.0.1). A login, a record of who searched, and encryption are still missing.

### Must fix before use

1. **Times of camera recordings are wrong.** A 5-minute recording holds only 1 min 45 s of video, so the printed time of a match can be up to 3 min 15 s early. The clock burned into the picture is right.
2. **Date-filtered searches miss most of the archive.** The Drive folder setting points to a test folder, so a search with dates reaches 8 of 403 indexed Drive videos.
3. **The page has no login.** Anybody on the network can search and delete. Installations older than version 1.0.1 must also be updated, because they let anybody on the network download the sign-in files and the database (see Security, privacy and licences).
4. **Model licences.** The face models are licensed for non-commercial research only, and YOLOv8 requires publishing the source code under AGPL-3.0 or buying a licence.

All measurements were taken on 17 Dec 2026 on a laptop with an AMD Ryzen 7 5800H, 14 GB of memory and an RTX 3050 Ti, using the project’s real archive of 530 indexed videos.

## How footage gets in

Footage arrives in three ways. Only the first one records by itself; the other two take finished video files.

|  | Live camera | CCTV files in Google Drive | My Videos |
| --- | --- | --- | --- |
| Source | Camera connected to the server | CCTV system or a person puts files into Drive | A user uploads a file in the web page |
| How often | One file every 5 minutes | Decided by the CCTV system | Whenever needed |
| Stored in | Google Drive | Google Drive | Server computer only, never in Drive |
| Found by | Date and hour | Date and hour | File name |
| Searchable | After upload and indexing | After the server notices and indexes it | As soon as the page shows *Ready* |

### Live camera: one upload every 5 minutes

While the server runs and the camera is on, the program closes a recording every 300 seconds and starts the next one. The finished file goes to the upload queue and the indexing queue at once. Consecutive recordings in the archive are 5 minutes and 0 to 1 seconds apart.

- **Size:** about 148 MB per recording at 1920 × 1080, which is about 43 GB per camera and day.
- **Internet speed:** the upload has to be faster than the recording, so at least 4 Mbit/s must be free for uploading, all the time.
- **Failed upload:** it is tried again after 30 seconds, then 1, 2, 5 and 10 minutes, and every 10 minutes from then on, as long as the camera runs.
- **Local copy:** it is deleted after a successful upload. Without Google Drive the files stay in `video_buffer`, and nothing limits their number.
- **Changing the interval:** set `RECORDING_SEGMENT_SECONDS` in `.env`. Shorter files become searchable sooner but are more numerous.

Live matching is separate from recording. A photo searched with **Live Camera** or **Both** is compared with the camera picture about every 0.4 seconds, for 10 minutes. The search has to be started again after that, or `LIVE_QUERY_TTL_SEC` raised.

### Google Drive: the folder gives the date

Files must be in folders named year, month, day and, if wanted, hour in 24-hour form:

```text
<root folder>/2026/11/05/07/video.mp4
```

The folder decides the date. The time of day comes from digits in the file name such as `_20261105_071530`, or else from the hour folder. Videos outside such folders are ignored.

The server does not watch Drive continuously. It looks for new files when it starts, when somebody presses **Sync Drive Videos** on the history page, and when the indexing command runs. CCTV files that arrive in between wait until then.

### My Videos

The page accepts mp4, avi, mov, mkv, m4v, webm, wmv, mpg, ts and 3gp files. There is no size limit in the program, but 1 GB of disk space must remain free. Files can also be copied straight into the folder `manual_uploads`; the server notices them within seconds.

### Several cameras

One server records from **one** camera: the camera named by `CAMERA_SENSOR_ID` in `.env`. Its recordings are named `REC_<date>_<time>.mp4`, without the name of the camera. A department with many cameras has three ways to bring them in:

|  | 1. Existing CCTV system through Drive | 2. One small computer per camera | 3. Network cameras streamed to the server |
| --- | --- | --- | --- |
| How | The CCTV recorder (NVR) exports its files into the Drive date folders | A Jetson Nano or similar with a camera records and uploads only; one server indexes and searches everything | The server opens several RTSP camera streams at once |
| Program changes | None: works today | Camera name in file names and results, and a record-only mode | Several streams with a name each, recorded, indexed and watched live |
| Camera named in results | Yes, CCTV file names carry the camera address and channel | After the change | After the change |
| Live alerts | No, footage is searchable once it is in Drive and indexed | No | Yes |
| Limits | Delay until the files are copied to Drive | Each unit needs care; a Jetson Nano is too weak to index, since it stays on Ubuntu 18.04 and Python 3.6 | About 4 to 6 busy cameras per server with a laptop graphics card |

The recommended set-up is 1 and 3 together: old footage through the CCTV recorder and Drive, and live alerts on a few important cameras over RTSP. A single CSI camera on a Jetson board, such as an Arducam module, suits a demonstration or a place without a network camera. Before any of these, the timing error of the recordings has to be fixed (Must fix before use, item 1).

## System architecture

One server computer does all the work: it records, uploads, indexes, stores the results and serves the web page. Google Drive only stores footage and copies of search results, and officers only need a browser.

*Figure: Everything runs on one server computer; the footage is kept in Google Drive (system architecture · one server, Google Drive for footage)*

```text
 Cameras (USB / RTSP)              Google Drive (footage + result copies)
        |                                   ^            |
        v                                   | upload     | download CCTV files
 +------------------- Server computer ------+------------v-----------------+
 |  Recorder (300 s segments) -> upload worker                              |
 |  Index worker: YOLOv8n -> InsightFace (faces) / DINOv2 + colour (vehicles)|
 |                -> FAISS index (index_store/) + plate reader (cache/)     |
 |  SQLite databases  |  Flask web server (port 8000)                       |
 +--------------------------------------------------------------------------+
                                   ^
                                   | browser (HTTP)
                        Officers' laptops on the same network
```

Camera recordings are indexed on the server and uploaded to Drive; CCTV files are downloaded from Drive to be indexed. Searches use only the stored data, then read a few seconds of video from Drive for each clip.

| Part | Technology | Job |
| --- | --- | --- |
| Detector | YOLOv8n | Finds people and vehicles in a picture |
| Face model | InsightFace `buffalo_l` | Turns a face into a code of 512 numbers |
| Vehicle model | DINOv2 small + colour histogram | Turns a vehicle into a code of shape (70 %) and colour (30 %) |
| Plate reader | open-image-models YOLOv9 + fast-plate-ocr | Finds and reads number plates |
| Index | FAISS, exact comparison | Compares a code with all stored codes |
| Database | SQLite | Searches, results, list of recordings |
| Web server | Flask, Python 3.10 | Web page and background workers |

## What happens after an upload

A video becomes searchable after five steps; on the test laptop one camera recording takes about 100 seconds in all, and most of that is the download. Times were measured on 17 Dec 2026 with real recordings from the archive.

1. **Noticed.** A camera recording is queued the moment it closes. A Drive file is noticed only at the next server start, **Sync Drive Videos**, or indexing command. A My Videos file is noticed within 3 seconds.
2. **Downloaded.** Drive files are copied to `cache/downloads`. Measured: 148 MB in 63 seconds, at 2.4 MB/s.
3. **Indexed.** One picture per second of video is analysed. Every face becomes a face code, and every car, motorcycle, bus, truck or bicycle becomes a vehicle code. Codes are added to the index with the video name, time and position.
4. **Plates read.** The plate reader looks at 5 pictures per second, but only where something moves, and stores every plate it reads.
5. **Finished.** The video is marked indexed and the downloaded copy is deleted.

### Measured times

| Video | Length of video | Download | Indexing | Plates | Total |
| --- | --- | --- | --- | --- | --- |
| Camera recording, quiet entrance, 148 MB | 1 min 45 s | 63 s | 30 s | 7 s | 1 min 40 s |
| CCTV file, busy parking lot, 1080p | 2 min 45 s | already local | 4 min 16 s | 21 s | 4 min 37 s |

Indexing time depends on how many people and vehicles are in view, not on file size. The quiet recording needed 0.28 seconds per second of video. The parking lot, with about 19 people and vehicles in each picture, needed 1.54 seconds.

### What that means for larger amounts

| Amount of footage | Quiet scene | Busy scene |
| --- | --- | --- |
| One 30-minute CCTV file of 331 MB, downloaded at 2.4 MB/s | about 13 min | about 52 min |
| One camera day: 288 recordings of 5 minutes | about 8 hours | not measured |

One camera therefore keeps this laptop busy for a third of each day, and three cameras would fill it completely. A faster internet line shortens the download share; a graphics card shortens the indexing share (see Computer requirements).

### Only one video at a time

The server indexes one video at a time, in the background, while searches still work. At most 100 videos wait in the queue; more are skipped until the next start. For a large backlog, stop the server and run the indexing command for one day at a time:

```powershell
.\.venv\Scripts\python.exe -m backend.cloud_indexer --date 2026-11-05
```

The command shows a progress bar with the time left, and can be stopped with Ctrl+C. A video interrupted half-way is indexed again from the start on the next run.

## How a search works

A search never scans the videos again: it compares the photo or plate with what indexing stored, then fetches only the few seconds around each match. On the test laptop the comparison takes under a second, and each result then takes about 11 seconds to cut from Google Drive.

### Choosing what to search

- **Search source.** *Google Drive Archive* searches stored footage, *Live Camera* watches the camera, *Both* does both, and *My Videos* searches only the ticked uploaded files.
- **Date and hour.** For Drive footage the user ticks days and hours. The program asks Drive which videos are in exactly those folders and ignores all others. Without a choice, every indexed Drive video is searched.
- **Photos.** Up to 6 photos can be given at once, of the same person or vehicle.

### Person

1. The face detector finds the faces in the photo, 0.3 to 0.5 seconds per photo. With several faces, the largest one is used.
2. The face is turned into a code of 512 numbers and compared with every stored face code in the chosen videos.
3. A stored face counts when the similarity reaches 52 %. Only the best moment per video is kept.
4. For each match, a 5-second clip and a snapshot with a box are cut from the video. Drive videos are read in parts, not downloaded whole.
5. When nothing reaches 52 %, up to 5 faces between 40 % and 52 % are shown as *closest candidates*, at least 30 seconds apart, to be checked by eye.

### Vehicle photo

1. The detector finds the vehicles in the photo. With more than one, the page asks which one is meant.
2. The number plate in the photo is read if possible. A plate typed into the form replaces it.
3. **Plate.** The plate is compared with the plates read from the videos. A match becomes a result even when the vehicle is seen from another side.
4. **Looks.** The vehicle is compared by shape (70 %) and colour (30 %). A match needs at least 48 % overall, 82 % in shape, 42 % in colour, and a vehicle at least 45 pixels wide and high. Up to 5 different vehicles per video are checked.
5. **Both agree.** Looks above 48 % raise the confidence of a plate match. A vehicle that clearly carries a different plate, read at least twice, is rejected.
6. When nothing is certain, the 5 vehicles that look most alike are shown, to be checked by eye.

### Number plate only

A typed plate matches a plate seen in a video in two cases. Either the best reading is at least 80 % alike and the best three readings average 73 %. Or the last four digits were read correctly at least 3 times, at 2 different moments; this catches two-line plates whose small upper line is misread.

- Matches less than 15 seconds apart in one video count once, and at most 30 results are shown.
- *Verified* means at least 95 % alike; anything lower is marked *partial* and must be checked by eye.
- Videos whose plates were not read yet are downloaded and read during the search. That is the only slow case, about 1.5 minutes per camera recording on the test laptop.

### Several photos of the same subject

All photos are searched together: a video counts when any photo matches, and the best score is shown. In a test with 3 photos of one person from the search history, the photos alone found 8, 5 and 8 videos, and all three together found 8. Extra photos do not find more than the best single one, but they protect against a poor photo: here the weakest alone would have missed 3 of the 8 videos.

### Live camera

The photo is compared with the camera picture about every 0.4 seconds. A match saves a snapshot and a 5-second clip and shows a notice; the same person is saved at most once every 8 seconds. Live watching ends after 10 minutes.

### After a search

Results stay on the server and appear in **Match History**. The search photo, the snapshots and the clips are also copied to the folder `History` in Google Drive, one subfolder per search.

## Measured performance and limits

Searching is fast; preparing footage is slow. All figures were measured on 17 Dec 2026 on the test laptop (AMD Ryzen 7 5800H, 8 cores, 14 GB memory, Windows 11, processor only) with the real archive, unless marked as calculated.

### Times

| Step | Time |
| --- | --- |
| Server start, after the first time | 6 s to load the models |
| Analysing a search photo | 0.3 to 0.5 s for a face, 0.9 to 1.1 s for a vehicle |
| Comparing with the whole index of 104,552 codes | 54 ms |
| Person search over the whole archive, 7 results | 82 s, of which about 11 s per result to cut the clip from Drive |
| Plate search in videos whose plates were read | 2.9 s |
| Comparing a plate with 14,000 stored plate sightings | 2.7 s |
| Downloading from Drive | 2.4 MB/s on this line: 63 s for a 148 MB recording |
| Indexing | 0.28 s per second of quiet video, 1.54 s per second of busy video |
| Reading plates | 0.06 s per second of quiet video, 0.12 s per second of busy video |
| Installing on a new computer | 3 min 50 s for the packages, 7 min 13 s for the first start |

### Fixed limits in the program

| Limit | Value | Changeable |
| --- | --- | --- |
| Photos per search | 6 | In the code |
| Results of a plate search | 30, at least 15 s apart per video | In the code |
| Results of a person search | 1 per video | In the code |
| Vehicles checked per video | 5 | In the code |
| Closest candidates when nothing matches | 5 | `NEAR_MISS_MAX` |
| Videos waiting for indexing | 100 | In the code |
| Snapshots and clips kept | 5,000 each, oldest removed first | In the code |
| Length of a clip | 5 s | `LIVE_CLIP_SECONDS` for live matches |
| Live watching | 10 minutes per search | `LIVE_QUERY_TTL_SEC` |
| Free disk space for an upload to My Videos | 1 GB must remain | In the code |
| Size of an uploaded video | No limit |  |

### Memory and disk

The server uses 1.0 to 1.4 GB of memory, plus about 2.2 KB per stored code; the present index of 230 MB is held in memory whole. One camera day adds about 57,000 codes, or 125 MB, to the index, and 43 GB of footage to Google Drive (calculated from the archive’s averages).

## Computer requirements and effect of a GPU

An NVIDIA graphics card makes indexing about three times faster. The test laptop has one, an RTX 3050 Ti with 4 GB, which the installation did not use until now. With the card, indexing took 0.105 instead of 0.282 seconds per second of quiet video, and 0.50 instead of 1.54 seconds for the busy parking lot. Both runs found the same people and vehicles.

### Requirements

|  | Minimum | Recommended |
| --- | --- | --- |
| Processor | 64-bit, 4 cores | 8 cores or more |
| Memory | 8 GB | 16 GB; add 2 GB per million stored codes |
| Graphics card | Not needed | NVIDIA with 4 GB or more; the test used 0.2 GB of it |
| Disk | 10 GB free | 50 GB or more on an SSD, for clips and the index |
| System | Windows 10/11 or Ubuntu 22.04, Python 3.10 |  |
| Internet | Download faster than the cameras record: 4 Mbit/s per camera | 20 Mbit/s or more |

### Where the time goes

| One quiet camera recording | Processor only | With graphics card |
| --- | --- | --- |
| Download from Drive at 2.4 MB/s | 63 s | 63 s |
| Indexing | 30 s | 11 s |
| Reading plates | 7 s | 7 s, not moved to the card |
| Total | 100 s | 81 s |
| One camera day, 288 recordings | 8.0 h | 6.5 h |
| One camera day, footage already on the server | 3.0 h | 1.4 h |

The last row applies when the camera is connected to the server, because its recordings are indexed before upload. With Drive footage, the internet line is the bottleneck: a line twice as fast saves more than the graphics card.

### Switching on the graphics card

Run these lines once after a normal installation. They download about 2.6 GB.

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps "torch==2.14.1+cu126" "torchvision==0.29.1+cu126" --index-url https://download.pytorch.org/whl/cu126
.\.venv\Scripts\python.exe -m pip uninstall -y onnxruntime
.\.venv\Scripts\python.exe -m pip install onnxruntime-gpu==1.23.2
```

The server then prints `[Engine] device=cuda` when it starts. This worked on the test laptop with NVIDIA driver 546.30. The plain `pip install torch` line does not change an existing installation, which is why `--force-reinstall` is needed. To go back, run `pip install --force-reinstall -r requirements.txt`.

### Faster still

- **Fewer pictures:** `INDEX_SAMPLES_PER_SEC` cannot go below 1, but the indexing command accepts `--every 2`, which halves the indexing time and can miss somebody visible for under 2 seconds.
- **Plates on the graphics card:** the plate reader is fixed to the processor in the code; moving it is a small change.
- **A desktop card:** a card with more computing power, such as an RTX 4060 or better, should be faster again, but was not measured.

## Accuracy and known limitations

The two most serious problems found on 17 Dec 2026 affect the time shown for camera recordings and the reach of date-filtered searches. Both are fixable; neither has been fixed yet.

### Problems found in the current installation

| Problem | Evidence | Effect | Remedy |
| --- | --- | --- | --- |
| Camera recordings play too fast | A recording stamped 14:19:10 to 14:24:10 holds only 104.8 s of video | The time printed on a result is up to 3 min 15 s too early; the clock burned into the picture is right | Read the time from the burned-in clock; correct the recorder’s frame rate |
| Drive folder setting points to a test folder | Date-filtered search reaches 8 of 403 indexed Drive videos | People are missed when a date range is chosen; searches without a date are not affected | Set `GDRIVE_ROOT_FOLDER_ID` to the folder that holds the year folders, or to `root` |
| Videos moved or deleted in Drive | 397 of 530 indexed videos still exist under their Drive ID | Matches in the other videos appear without a snapshot or clip | Index the archive again after moving footage |
| Failed videos marked as done | 72 recordings are marked indexed but have nothing in the index | Some had nobody in view; others failed and are never retried | Treat a failed download as failed |
| Backlog | 494 of 1,087 known recordings not indexed; plates read in 4 of 530 indexed videos | Those videos cannot be found by photo, or by plate without a slow search | Run the indexing and plate-reading commands |

### Limits of the method

- **Faces need a usable face.** Faces are found in pictures sampled once per second. A person who looks away, wears a helmet or mask, or passes in under a second can be missed.
- **One result per video.** A person search keeps the best moment of each video, not every appearance.
- **Plates need about 38 × 14 pixels.** Smaller, blurred or dirty plates cannot be read. Two-line plates often lose their upper line; the last-four-digits rule partly makes up for that.
- **Looks alone cannot prove identity.** Vehicles of the same model and colour look alike to the system. In a test with a photo of a scooter with its plate covered, the right scooter ranked third of five look-alikes. A plate or a person’s judgement is needed.
- **Thresholds are compromises.** 52 % for faces and 48 % for vehicles were chosen by testing on this footage. Lower values find more and mistake more. Each can be changed in `.env`.
- **Every result needs checking by eye.** Scores show similarity, not identity.

## Stored data and cache

Only the folder `cache/downloads` is a true cache that can be emptied at any time while the server is stopped. The other folders hold results that take hours to rebuild or cannot be rebuilt at all.

| Folder or file | Purpose | Size on 17 Dec 2026 | Limit | Safe to delete? |
| --- | --- | --- | --- | --- |
| `cache/downloads` | Drive videos while they are indexed | 435 MB, 2 leftover files | None | **Yes** |
| `video_buffer` | Camera recordings waiting for upload | Empty | None | Only files already in Drive |
| `models` | Recognition models | 722 MB | Fixed | Yes, downloaded again on the next start |
| `cloud_storage` | Snapshots and clips of matches | 174 MB | Newest 5,000 of each kind | Yes, but old results lose their pictures |
| `queries` | Search photos | 95 MB | None | Through **Clear All Searches** |
| `manual_uploads` | Footage of My Videos | 193 MB, 2 files | 1 GB must stay free | Through **Delete** in the page |
| `index_store` | Searchable faces and vehicles | 230 MB in use, 704 MB old versions | None | **No**, only the `backup_...` folders inside |
| `cache/plate_sightings.db` | Number plates read in the videos | Under 1 MB | None | **No**, every video would be read again |
| `detections.db` | Searches, results, list of recordings | 2.4 MB | None | **No** |

The cache exists because a video must be on the local disk while it is analysed. Each file is deleted as soon as its video is finished. Files remain only when the server was closed or crashed in the middle of one.

### Clear the cache

1. Stop the server with Ctrl+C.
2. Open PowerShell in the project folder and run:

```powershell
Remove-Item .\cache\downloads\* -Recurse -Force
```

3. Start the server. A video that was interrupted is downloaded and indexed again.

### Free more space

- **Old index versions:** delete the folders `index_store\backup_...` once searches work normally.
- **Search history:** press **Clear All Searches**. This removes searches, results, snapshots and clips from the server computer. The index and the footage are not affected. Copies in the `History` folder of Google Drive remain and have to be deleted there.
- **Clips:** one clip takes about 8 MB, so the limit of 5,000 clips allows up to 39 GB. Plan the disk for that.

### Back up

Copy `index_store`, `detections.db`, `detections.db-wal`, `cache/plate_sightings.db` and `.env` to another disk while the server is stopped. These files are everything the system has learned. Store the copy as carefully as the footage, because it contains faces and the Drive settings.

## Changing the Google Drive account, credentials and database

Four files and settings decide which footage and which database the system uses. All of them are in the project folder on the server computer.

| What | Where | Purpose |
| --- | --- | --- |
| Google app identity | `credentials.json` | Identifies the program to Google; created in Google Cloud Console |
| Google sign-in | `token.json` | Gives access to one Google account; created by the sign-in script |
| Drive folder | `GDRIVE_ROOT_FOLDER_ID` in `.env` | The folder that contains the year folders; `root` means the whole of My Drive |
| Local database and index | `DATABASE_PATH` and `INDEX_STORE_DIR` in `.env` | Search history, list of recordings, searchable faces and vehicles |

The local database is a SQLite file. It has no user name or password: whoever can open the file can read it, so protect the computer and the folder.

### Switch to another Google account

Do this when a police department takes over the system with its own Google account.

1. Stop the server with Ctrl+C.
2. Sign in to [Google Cloud Console](https://console.cloud.google.com/) with an account of the department. Create a project and enable the **Google Drive API**.
3. Configure the OAuth consent screen. While its status is “Testing”, add the Google account that owns the footage as a test user.
4. Under **Credentials**, create an **OAuth client ID** of type **Desktop app** and download the file. Save it in the project folder as `credentials.json`, replacing the old one.
5. Delete the old `token.json`.
6. Run `.\.venv\Scripts\python.exe setup_gdrive_auth.py`. Open the link it prints, sign in with the account that owns the footage, and allow access. The script writes a new `token.json` and prints the connected account.
7. Set `GDRIVE_ROOT_FOLDER_ID` in `.env`. Open the footage folder in the browser and copy the last part of its address, or use `root`.
8. Start with an empty index, as described in the next part, because the old index points to videos of the old account.
9. Start the server again.

Google ends sign-ins after 7 days while the consent screen is in “Testing” ([Google](https://support.google.com/cloud/answer/15549945?hl=en)). Set the app to “In production” and run the sign-in script once more; the new sign-in then stays valid.

### Start with an empty database and index

Rename the old files instead of deleting them, so that the step can be undone.

1. Stop the server.
2. Rename `detections.db`, `detections.db-wal` and `detections.db-shm`, keeping the three together.
3. Rename the folder `index_store` and the file `cache/plate_sightings.db`.
4. Start the server. It creates new, empty files and begins with the videos in the connected Drive.

### Keep the database on another disk

Set `DATABASE_PATH`, `INDEX_STORE_DIR`, `CACHE_DIR` and `MANUAL_UPLOADS_DIR` in `.env` to folders on that disk, move the existing files there while the server is stopped, and start it again. Use a local disk, not a network share: SQLite is not safe when several computers write to the same file.

### End access

To withdraw access from an old installation, open the [connections page of the Google account](https://myaccount.google.com/connections), choose the app and remove its access. Deleting `token.json` alone does not cancel copies of it.

## Use from many laptops and scaling

Many officers can use the system at the same time from their own laptops, through a web browser, without installing anything and without a copy of the index. Only the server computer needs the index, the database and the footage settings.

### How several users work

1. One computer runs the server and holds all data.
2. Other computers open `http://<server address>:8000` in a browser. The address appears in the server window as “Running on http://…”.
3. Everybody sees the same searches and results.

The address works only inside the same network. For officers at other stations, connect the networks with a VPN arranged by the department’s IT staff. Never open the port to the internet: the page has no login (see Security, privacy and licences).

### Why separate servers do not add up

Each server has its own index, built from the footage it indexed itself. Two servers do not see each other’s index or history. Copying the index to a second computer gives a snapshot that is out of date after the next recording.

### Limits as the archive grows

|  | Now | Measured or calculated limit |
| --- | --- | --- |
| Size of the index | 104,552 codes from 530 videos | About 2.2 KB per code, all held in memory |
| Growth per camera | About 57,000 codes per camera day | 1 million codes after about 18 camera days |
| Comparison time | 54 ms over the whole index | Grows in step with the index: about 0.5 s at 1 million codes |
| Saving the index | The whole index is written again after every video | About 2 GB per save at 1 million codes |
| Indexing | One video at a time | One camera fills a third of this laptop’s day |
| Searches at once | Each search runs in its own thread | They share the same processor; several large searches slow each other down |

### Making it larger

For one police station with a few cameras, one stronger computer with a graphics card is enough. For a city-wide system, three changes would be needed: a login with a record of who searched what, an index type that does not have to be rewritten whole after every video, and several indexing computers feeding one shared database. These are development work, not settings.

## Security, privacy and licences

The web page has no login, so it must only be reachable from a trusted network. Anybody who can open the address can search for a person, watch the live camera, and delete the search history.

- **Network.** The server accepts connections from the whole local network on port 8000, without encryption. Allow that port in the firewall only for the computers that need it, and never forward it from the internet.
- **No record of who searched.** The history stores what was searched and when, not by whom. Police use normally needs both a login and such a record; neither exists yet.
- **Sign-in files.** `credentials.json`, `token.json` and `.env` together give full access to the connected Google Drive, including deleting files. Keep them on the server computer only, and use a separate Google account that holds nothing but footage.
- **Personal data.** The index, the snapshots, the clips and the search photos show or describe real people. The snapshots, clips and search photos are also copied to the `History` folder of the connected Drive.
- **Results are leads, not proof.** A person has to compare every match with the footage before acting on it.

### File leak found and fixed

A security check on 17 Dec 2026 found that the addresses for result pictures and clips (`/media/query/`, `/media/frame/`, `/media/clip/`) would return any file of the program folder whose name was put in the address. On the running test server, `token.json` (the Drive sign-in, with full access to the Drive), `.env`, `credentials.json` and the database `detections.db` could all be downloaded by anybody on the same network, using only a browser.

Version 1.0.1 serves only plain picture and video file names (`.jpg`, `.png`, `.mp4` and similar), and only from the folders for search photos, snapshots and clips. Everything else gets “not found”. Results still open on every computer on the network, because the page always asks for them by plain file name: all 1,307 snapshots and 1,396 clips in the archive are stored that way. Eight automatic tests check both sides, and a search made from the Wi-Fi address of the server loaded its snapshot, its clip and its search photo while every sign-in file was refused.

**What to do on older installations:** install 1.0.1 or later, or restart the server after updating the program. If an older version ever ran on a network shared with others, withdraw the Drive access in the Google account (see End access) and sign in again, because the sign-in file may have been copied.

### Status and what to improve

| Area | Status on 17 Dec 2026 | Improvement |
| --- | --- | --- |
| Reading files through the page | Fixed in 1.0.1 | None needed |
| Login | None: anyone on the network can search, watch and delete | Officer accounts with roles (administrator, officer) on every page and action |
| Record of searches | What and when, not who | Log of user, time, photo or plate and results, kept for the legal period |
| Requests from other websites | Accepted: a web page an officer opens could send “delete” or “clear history” to the server | A token on every request that changes something (CSRF protection) |
| Encryption | None: plain HTTP on the network | HTTPS with a certificate of the department |
| Drive permission | Whole Drive, including deleting | Only the footage folder: `drive.file` or a service account with access to that folder |
| Sign-in files | Plain files on the server | Encrypt `token.json` with the Windows data protection (DPAPI) |
| Web server | Flask’s built-in development server | A production server such as waitress behind HTTPS |
| Uploads | No size limit | A size limit per file |
| Keeping personal data | Kept until deleted by hand | Delete history, faces and plates automatically after a fixed number of days |
| Installer | Not signed; library versions pinned, not hashed | Code-signing certificate; `pip install --require-hashes` |

The first four rows matter most before police use. The order of work proposed is: login, record of searches and CSRF protection first, then HTTPS and the narrower Drive permission, then the rest.

### Licences

The program is published under the GNU Affero General Public License v3.0 (`LICENSE` in the repository), because it includes YOLOv8, which uses that licence. Anybody who runs a changed version as a network service must offer the changed source code to its users. `THIRD_PARTY_NOTICES.md` lists the licence of every model and library.

Two recognition models restrict how the system may be used. Settle both before a department puts it into service.

| Part | Licence | What it means |
| --- | --- | --- |
| Face models `buffalo_l` | [Non-commercial research only](https://github.com/deepinsight/insightface/blob/e68b8b076fb11e9f75c87244d234385f0f318181/model_zoo/README.md) | Ask InsightFace for a licence for official use |
| YOLOv8 by Ultralytics | [AGPL-3.0, or a paid licence](https://www.ultralytics.com/license) | Passing the program on requires publishing its source code under AGPL-3.0; the repository does this |
| DINOv2, plate reader models | Apache-2.0, MIT | No restriction beyond keeping the notices |

The face models are not included in the repository or the installer; they are downloaded on the first start. Putting the code on GitHub does not change their licence.

## Installation guide

A new installation needs no data from the original computer. There are two ways: the Windows installer, which does every step itself, and installing by hand, which also works on Ubuntu.

### Windows installer (easiest)

1. Download `AIVisionSearch-Setup.exe` (16 MB) from the [latest release](https://github.com/Bobby2k6/ai-vision-search/releases/latest). The repository is private, so the person downloading must be added to it on GitHub first.
2. Run it. Windows may show “Windows protected your PC”, because the file is not signed: choose **More info**, then **Run anyway**. No administrator rights are needed.
3. Choose the options. The graphics card option appears only on a computer with an NVIDIA card; it adds a 2.6 GB download and makes indexing about three times faster.
4. Optionally choose the department’s `credentials.json` and paste the ID of the Drive footage folder. Both can be added later.
5. A window installs the libraries (about 1.4 GB). Keep it open until it closes by itself.
6. Start **AI Vision Search** from the Start menu or the desktop. A window shows the server messages, and the page opens in the browser when the server is ready. The first start downloads 690 MB of models, about 7 minutes. Close the window to stop the server.

On the test laptop, the installation took 8 min 38 s from start to finish, and a video uploaded through My Videos was indexed afterwards.

| Start menu entry | What it does |
| --- | --- |
| AI Vision Search | Starts the server and opens the page; opens only the page if the server already runs |
| Repair AI Vision Search | Installs the libraries again, for example after a network failure during installation |
| Data folder | Opens the folder with the index, database, footage and `.env` |
| Uninstall AI Vision Search | Removes the program, libraries and models, and keeps the data folder |

The program is installed in `%LOCALAPPDATA%\Programs\AI Vision Search`. Installing a newer version over it keeps all data and settings. To build the installer from the source code, install Inno Setup 6 (`winget install JRSoftware.InnoSetup`) and run `installer\build.ps1`.

### Installing by hand

A new installation by hand takes about 15 minutes on a 20 Mbit/s line. These steps were carried out on 17 Dec 2026 on a clean copy: packages installed in 3 min 50 s, and the first start took 7 min 13 s, most of it downloading 690 MB of models.

### 1. Install the tools (Windows)

Open PowerShell and run these four lines:

```powershell
winget install Python.Python.3.10
winget install Git.Git
winget install Gyan.FFmpeg
winget install UB-Mannheim.TesseractOCR
```

Close PowerShell and open it again, so that the new programs are found.

### 2. Get the program

Download it from GitHub, or unpack a zip file of the repository:

```powershell
git clone https://github.com/Bobby2k6/ai-vision-search.git ai-vision-search
cd ai-vision-search
```

### 3. Install the Python packages

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -r requirements-plates.txt
copy .env.example .env
```

The packages need about 1.4 GB. A warning that `opencv-python-headless` is missing is expected and harmless. If a download fails with “No matching distribution found”, the network dropped: run the same line again.

If `insightface` stops with “Microsoft Visual C++ 14.0 or greater is required”, install the “Desktop development with C++” part of the Visual Studio Build Tools, then repeat the `requirements.txt` line.

### 4. Start it

```powershell
.\.venv\Scripts\python.exe run.py serve
```

Wait until the window shows `Jetson AI Vision Search Platform Ready`, then open <http://localhost:8000>. Without a camera the page shows the camera as stopped; everything else works. Stop the server with Ctrl+C.

### 5. Check it

1. Choose **My Videos**, upload a short video and wait until it shows *Ready*.
2. Tick it and search with a photo of somebody in the video.
3. Optionally run the tests: `.\.venv\Scripts\python.exe -m unittest test_media_security test_my_videos test_plate_search` should end with `OK` (45 tests).

### 6. Connect Google Drive

Follow the steps in Changing the Google Drive account, credentials and database. Without Drive, the camera recordings stay on the computer and only My Videos can be searched.

### On Ubuntu

```bash
sudo apt-get install -y python3.10 python3.10-venv python3-dev build-essential ffmpeg tesseract-ocr git
python3.10 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m pip install --no-deps -r requirements-plates.txt
cp .env.example .env
./venv/bin/python run.py serve
```

### Camera

The server opens camera number `CAMERA_SENSOR_ID` from `.env` when it starts: 0 is the first camera of the computer. A network camera can be given by its RTSP address instead. Set a number that does not exist to start without a camera.

## Publishing the project on GitHub

The program fits on GitHub easily: without data it is about 8 MB, of which 6.5 MB is the YOLOv8n model. The working folder is large only because of what it collects and installs.

| Part of the working folder | Size | On GitHub? |
| --- | --- | --- |
| Program, pages, documents, tests | 1.3 MB | Yes |
| `yolov8n.pt` | 6.5 MB | Yes |
| Installed Python packages (`.venv`) | 3.0 GB | No, installed from `requirements.txt` |
| Search index and its backups (`index_store`) | 934 MB | No, contains faces |
| Recognition models (`models`) | 722 MB | No, downloaded on the first start |
| Temporary files (`cache`) | 436 MB | No |
| Footage (`dataset`, `vehicles`, `manual_uploads`) | 660 MB | No |
| Snapshots, clips and search photos | 268 MB | No, show real people |
| `.env`, `credentials.json`, `token.json` | a few KB | Never, they give access to the footage |

GitHub refuses files over 100 MiB and warns above 50 MiB ([GitHub](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)). The index alone is 214 MB in one file, so the working folder could not be uploaded as it is.

### The repository

The program is in the **private** GitHub repository [Bobby2k6/ai-vision-search](https://github.com/Bobby2k6/ai-vision-search): 96 files, no footage, index, database, search history or sign-in data. Every file was checked for these before the first upload. Its `.gitignore` keeps them out when somebody works in the repository later.

| Where | What |
| --- | --- |
| Code (branch `main`) | Program, pages, tests, documents including this report, installer scripts in `installer/` |
| Releases | The Windows installer, once with its version in the name and once as `AIVisionSearch-Setup.exe`, so the download link always gives the newest version |
| `LICENSE`, `THIRD_PARTY_NOTICES.md` | AGPL-3.0 and the licences of the models and libraries |

| Release | Contents |
| --- | --- |
| 1.0.0 | First installer. **Do not use:** contains the file leak |
| 1.0.1 | File leak fixed |
| 1.0.2 | Setup fix: with the graphics card option, running the setup a second time (for example **Repair**) no longer breaks `onnxruntime`. The final check also covers `requests`, `psutil`, Pillow, SciPy and scikit-image, and writes its error to `setup.log` |
| 1.0.3 | Plate search fixes: deleting a search now stops it, and without internet the search skips the videos that are only on Google Drive at once instead of retrying each one for about a minute. |
| 1.0.4 | Indexing reads past damaged spots in a video instead of stopping there (an NVR export lost 60% of its footage this way). The index stores vectors as float16: half the size, same search results; an older index is converted once at start, with a backup in `index_store\backup_before_fp16_<time>`. With the GPU option, faces and number plates also run on the graphics card (a 17-minute 1080p video: 11 minutes instead of 48 on the processor); without a usable card everything runs on the processor. |
| 1.0.5 | Searches are fast again: 1.0.4 searched the float16 index directly, which took about 250 ms per search with 120,000 vectors instead of 35 ms. The index file stays float16 (half the size); at start it is expanded to float32 in memory, where searches run. Search results do not change. Current version |

To give an officer or a developer access, add their GitHub account under **Settings → Collaborators**. To make the repository public, change its visibility under **Settings**; settle the face model licence first.

### Publishing a change

1. Change and test the program in the local copy of the repository.
2. Commit and upload it: `git add -A`, `git commit -m "What changed"`, `git push`.
3. For a new installer, raise `AppVersion` in `installer\AIVisionSearch.iss`, run `installer\build.ps1`, and attach both files from `installer\Output` to a new release: `gh release create v1.0.5 installer\Output\AIVisionSearch-Setup-1.0.5.exe installer\Output\AIVisionSearch-Setup.exe`. Put the installer's SHA256 in the release notes, so that a download can be checked with `Get-FileHash`.

Before each commit, read the list that `git status` prints. It must not contain `.env`, `token.json`, `credentials.json`, `.db` files or videos. If a sign-in file is ever uploaded by mistake, deleting it is not enough, because it stays in the history. Remove the access in the Google account and create new credentials.

## Troubleshooting and settings reference

Most problems show up as a line in the server window; the table names the line and what to do.

| What you see | Cause | What to do |
| --- | --- | --- |
| `Google Drive not configured` | `token.json` or `credentials.json` missing | Run `setup_gdrive_auth.py` |
| `OAuth2 refresh failed: 400 invalid_grant` | Sign-in expired or withdrawn, often after 7 days in “Testing” | Publish the consent screen, delete `token.json`, sign in again |
| New Drive videos are not found | Drive is only checked at start, on **Sync Drive Videos**, and by the indexing command | Press **Sync Drive Videos** on the history page |
| A date search finds less than a search without dates | `GDRIVE_ROOT_FOLDER_ID` is not the folder holding the year folders | Correct it in `.env` and restart |
| Result without snapshot or clip, `404 Not Found` | The video was moved or deleted in Drive | Index the moved video again |
| `ffmpeg not found` | ffmpeg not installed, or the window was opened before installing it | Install ffmpeg and open a new window |
| `The number-plate reader is not installed` | The plate packages are missing | Run the `requirements-plates.txt` line of the installation |
| `[Engine] device=cpu` although there is an NVIDIA card | The CPU build of torch is installed | Install the GPU build (see Computer requirements) |
| `Index queue full, dropped ...` | More than 100 videos waiting | Use the indexing command for one day at a time |
| `Only one usage of each socket address` | Another server runs on that port | Close it, or start with `--port 8080` |
| Very slow searches by plate | Plates of those videos were never read | Run `python -m backend.scripts.read_plates --all` once |
| “Windows protected your PC” when installing | The installer is not code-signed | Choose **More info**, then **Run anyway** |
| `SETUP FAILED` in the installer window | The network dropped while downloading libraries | Start **Repair AI Vision Search** from the Start menu; details are in `setup.log` |
| Snapshot or clip shows “not found” on an old link | Version 1.0.1 serves results only by plain file name | Open the result again from the history page |
| “Error reading source file”, or files such as `camera.py` missing after installing | Damaged download, or an antivirus removed files while they were unpacked | Compare `Get-FileHash` with the SHA256 on the release page, download again, and add `%LOCALAPPDATA%\Programs\AI Vision Search` to the antivirus exclusions |
| `SETUP FAILED: The libraries were installed but do not load` | In 1.0.1 with the graphics card option, a second setup run (**Repair**) removed files of `onnxruntime-gpu` | Install 1.0.2, or repair by hand as the README describes |

### Settings in .env

Change a setting with a text editor while the server is stopped, then start it again.

| Setting | Default | Meaning |
| --- | --- | --- |
| `GDRIVE_ROOT_FOLDER_ID` | `root` | Drive folder that holds the year folders |
| `GDRIVE_TOKEN_JSON`, `GDRIVE_CREDENTIALS_JSON` | `./token.json`, `./credentials.json` | Sign-in files |
| `DATABASE_PATH`, `INDEX_STORE_DIR`, `CACHE_DIR` | Project folder | Where data is kept |
| `MANUAL_UPLOADS_DIR` | `./manual_uploads` | Folder of My Videos |
| `CAMERA_SENSOR_ID` | `0` | Camera number or RTSP address |
| `CAMERA_WIDTH`, `CAMERA_HEIGHT`, `CAMERA_FPS` | 1920, 1080, 30 | Camera picture |
| `RECORDING_SEGMENT_SECONDS` | 300 | Length of one recording |
| `FACE_THRESHOLD` | 0.52 | Similarity a face needs |
| `VEHICLE_THRESHOLD`, `VEHICLE_COLOR_THRESHOLD` | 0.48, 0.42 | Similarity a vehicle needs, overall and in colour |
| `VEHICLE_DINO_MIN` | 0.82 | Similarity a vehicle needs in shape |
| `INDEX_SAMPLES_PER_SEC` | 1 | Pictures analysed per second of video |
| `PLATE_SCAN_FPS` | 5 | Pictures per second searched for plates |
| `LIVE_QUERY_TTL_SEC` | 600 | How long a live search watches the camera |
| `LIVE_AI_INTERVAL_SEC` | 0.40 | Seconds between live comparisons |

The port is set when starting, with `--port`; `APP_PORT` in `.env` is not used.
