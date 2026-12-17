/**
 * Jetson AI Vision Search - Modern Frontend Application Script
 */

const pollers = {}; // Map of active query_id -> boolean

// --------------------------------------------------------------------------
// Utilities
// --------------------------------------------------------------------------
function esc(str) {
  if (str === undefined || str === null) return "";
  return str
    .toString()
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.innerText = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateX(100%)";
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

// Videos the user uploaded ("My Videos") are named "manual_uploads/<file name>" in the results
const MY_VIDEOS_PREFIX = "manual_uploads/";

function isMyVideo(name) {
  return (name || "").startsWith(MY_VIDEOS_PREFIX);
}

function videoLabel(name) {
  return isMyVideo(name) ? name.slice(MY_VIDEOS_PREFIX.length) : name || "";
}

function sourceLabel(d) {
  if (d.source === "live") return "🔴 LIVE";
  return isMyVideo(d.video_name) ? "📁 MY VIDEOS" : "☁️ STORED";
}

// 908 -> "15:08", 3908 -> "1:05:08"
function videoTime(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const two = (n) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor(s / 60) % 60;
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

function badgeHtml(status) {
  const clean = esc(status || "unknown");
  return `<span class="badge badge-${clean}">${clean.replace("_", " ")}</span>`;
}

// --------------------------------------------------------------------------
// Notification Center & Search Completion Tracking
// --------------------------------------------------------------------------
let notifications = [];
let unreadNotifCount = 0;
const queryTracking = {}; // query_id -> { stored_status, live_count, notified_stored }

function requestBrowserNotificationPermission() {
  if ("Notification" in window && Notification.permission === "default") {
    Notification.requestPermission();
  }
}

function addNotification({ title, message, type = "info", query_id = null }) {
  const notif = {
    id: "notif_" + Date.now() + "_" + Math.random().toString(36).substr(2, 4),
    title,
    message,
    type,
    query_id,
    timestamp: new Date(),
    read: false,
  };

  notifications.unshift(notif);
  if (notifications.length > 50) notifications.pop();
  unreadNotifCount++;

  updateNotifUI();
  showToast(`${title}: ${message}`, type);

  // Desktop browser notification if enabled
  if ("Notification" in window && Notification.permission === "granted") {
    try {
      const n = new Notification(title, {
        body: message,
        icon: "/static/favicon.ico",
      });
      n.onclick = () => {
        window.focus();
        if (query_id) viewQueryHistory(query_id);
      };
    } catch (e) {}
  }
}

function updateNotifUI() {
  const badge = document.getElementById("notifBadge");
  const countPill = document.getElementById("notifCountPill");
  const notifBtn = document.getElementById("notifBtn");
  const notifList = document.getElementById("notifList");

  if (badge) {
    if (unreadNotifCount > 0) {
      badge.style.display = "flex";
      badge.innerText = unreadNotifCount > 99 ? "99+" : unreadNotifCount;
      if (notifBtn) notifBtn.classList.add("has-unread");
    } else {
      badge.style.display = "none";
      if (notifBtn) notifBtn.classList.remove("has-unread");
    }
  }

  if (countPill) {
    countPill.innerText = `${unreadNotifCount} new`;
  }

  if (notifList) {
    if (notifications.length === 0) {
      notifList.innerHTML = `
        <div class="notif-empty" id="notifEmpty">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
            <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"></path>
            <path d="M13.73 21a2 2 0 0 1-3.46 0"></path>
          </svg>
          <span>No search notifications yet</span>
        </div>`;
    } else {
      notifList.innerHTML = notifications
        .map((n) => renderNotificationItem(n))
        .join("");
    }
  }
}

function renderNotificationItem(n) {
  const timeStr = n.timestamp.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  const iconClass =
    n.type === "success"
      ? "notif-icon-success"
      : n.type === "warning"
        ? "notif-icon-warning"
        : "notif-icon-info";
  const iconSvg =
    n.type === "success" ? "✓" : n.type === "warning" ? "⚡" : "🔍";

  return `
    <div class="notif-item ${n.read ? "" : "unread"}" onclick="openNotifItem('${n.id}', '${n.query_id || ""}')">
      <div class="notif-item-icon ${iconClass}">${iconSvg}</div>
      <div class="notif-content">
        <div class="notif-item-title">
          <span>${esc(n.title)}</span>
          <span class="notif-item-time">${timeStr}</span>
        </div>
        <div class="notif-item-desc">${esc(n.message)}</div>
      </div>
    </div>
  `;
}

function toggleNotifDropdown(e) {
  if (e) e.stopPropagation();
  const dropdown = document.getElementById("notifDropdown");
  if (!dropdown) return;
  const isShow = dropdown.classList.toggle("show");
  if (isShow) {
    markAllNotificationsRead();
  }
}

function openNotifItem(notifId, queryId) {
  const notif = notifications.find((n) => n.id === notifId);
  if (notif) notif.read = true;
  updateNotifUI();

  const dropdown = document.getElementById("notifDropdown");
  if (dropdown) dropdown.classList.remove("show");

  if (queryId) {
    viewQueryHistory(queryId);
  }
}

function markAllNotificationsRead() {
  unreadNotifCount = 0;
  notifications.forEach((n) => (n.read = true));
  updateNotifUI();
}

function clearAllNotifications() {
  notifications = [];
  unreadNotifCount = 0;
  updateNotifUI();
}

// Close dropdown on click outside
document.addEventListener("click", (e) => {
  const dropdown = document.getElementById("notifDropdown");
  const btn = document.getElementById("notifBtn");
  if (dropdown && dropdown.classList.contains("show")) {
    if (!dropdown.contains(e.target) && !btn.contains(e.target)) {
      dropdown.classList.remove("show");
    }
  }
});

// --------------------------------------------------------------------------
// Tab Navigation
// --------------------------------------------------------------------------
function switchTab(tabId) {
  if (!tabId) return;
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-content").forEach((content) => {
    content.classList.toggle("active", content.id === `tab-${tabId}`);
  });

  try {
    if (tabId === "history") {
      refreshHistoryTables();
    } else if (tabId === "search") {
      restartStream();
    } else if (tabId === "system" || tabId === "home") {
      refreshSystemHUD();
    }
  } catch (err) {
    console.error(`Error activating ${tabId} tab:`, err);
  }
}
window.switchTab = switchTab;

// --------------------------------------------------------------------------
// Camera Status & Streaming
// --------------------------------------------------------------------------
async function refreshCameraStatus() {
  try {
    const res = await fetch("/api/camera/status");
    const data = await res.json();

    // Nav pill
    const navDot = document.getElementById("navCamDot");
    const navText = document.getElementById("navCamText");
    // Stream toolbar
    const streamDot = document.getElementById("streamCamDot");
    const streamLabel = document.getElementById("streamCamLabel");
    const streamSubInfo = document.getElementById("streamSubInfo");
    const camToggleBtn = document.getElementById("camToggleBtn");
    const camErrorBox = document.getElementById("camErrorBox");
    const recBadge = document.getElementById("recordingBadge");
    const recFileName = document.getElementById("recFileName");
    const hudCamState = document.getElementById("hudCameraState");
    const hudIndexSize = document.getElementById("hudIndexSize");
    const hudActiveSearches = document.getElementById("hudActiveSearches");
    const heroCamFooterText = document.getElementById("heroCamFooterText");

    if (hudIndexSize) hudIndexSize.innerText = data.index_size || 0;
    if (hudActiveSearches)
      hudActiveSearches.innerText = data.active_queries || 0;

    if (data.running) {
      if (navDot) navDot.className = "status-dot active";
      if (navText) navText.innerText = "Camera Live";
      if (streamDot) streamDot.className = "status-dot active";
      if (streamLabel) streamLabel.innerText = "Live Camera: Running";
      if (hudCamState) hudCamState.innerText = "Streaming";
      if (camToggleBtn) camToggleBtn.innerText = "Stop Live Camera";
      if (heroCamFooterText)
        heroCamFooterText.innerText = "Live Camera Streaming";
      if (camErrorBox) camErrorBox.style.display = "none";
      const isSimulated = data.source_type === "simulated";
      if (navDot)
        navDot.className = isSimulated
          ? "status-dot simulated"
          : "status-dot active";
      if (navText)
        navText.innerText = isSimulated ? "Simulated Live" : "Camera Live";
      if (streamDot)
        streamDot.className = isSimulated
          ? "status-dot simulated"
          : "status-dot active";
      if (streamLabel) {
        streamLabel.innerText = isSimulated
          ? `Simulated Live: ${data.source_name || "Prerecorded Video"}`
          : `Live Camera: Running (${data.source_name || "Hardware"})`;
      }
      if (hudCamState)
        hudCamState.innerText = isSimulated ? "Simulated" : "Streaming";
      if (camToggleBtn)
        camToggleBtn.innerText = isSimulated
          ? "Stop Stream"
          : "Stop Live Camera";
      if (heroCamFooterText) {
        heroCamFooterText.innerText = isSimulated
          ? `Simulated Stream (${data.source_name || "Prerecorded"})`
          : "Live Physical Camera Streaming";
      }
      if (camErrorBox && !data.recording_error)
        camErrorBox.style.display = "none";

      if (data.recording) {
        if (recBadge) recBadge.style.display = "flex";
        if (recFileName)
          recFileName.innerText = data.recording_file || "Segment";
      } else {
        if (recBadge) recBadge.style.display = "none";
      }
    } else {
      if (navDot)
        navDot.className = data.error ? "status-dot error" : "status-dot";
      if (navText)
        navText.innerText = data.error ? "Camera Error" : "Camera Stopped";
      if (streamDot)
        streamDot.className = data.error ? "status-dot error" : "status-dot";
      if (streamLabel)
        streamLabel.innerText = data.error
          ? "Camera: Error"
          : "Live Camera: Stopped";
      if (hudCamState) hudCamState.innerText = "Stopped";
      if (camToggleBtn) camToggleBtn.innerText = "Start Live Camera";
      if (heroCamFooterText) heroCamFooterText.innerText = "Camera Offline";
      if (recBadge) recBadge.style.display = "none";

      if (data.error && camErrorBox) {
        camErrorBox.style.display = "block";
        camErrorBox.className = "alert alert-danger";
        camErrorBox.innerText = "Camera Error: " + data.error;
      } else if (camErrorBox) {
      } else if (camErrorBox && !data.recording_error) {
        camErrorBox.style.display = "none";
      }
    }

    if (data.recording_error && camErrorBox) {
      camErrorBox.style.display = "block";
      camErrorBox.className = "alert alert-warning";
      camErrorBox.innerText = "Recording Warning: " + data.recording_error;
    }

    if (streamSubInfo) {
      streamSubInfo.innerText =
        `Indexed Vectors: ${data.index_size || 0}` +
        (data.recording ? ` | Recording: ${data.recording_file || "..."}` : "");
    }

    return data;
  } catch (err) {
    return { running: false };
  }
}

async function toggleCamera() {
  const btn = document.getElementById("camToggleBtn");
  if (btn) btn.disabled = true;
  const status = await refreshCameraStatus();
  const endpoint = status.running ? "/camera/stop" : "/camera/start";

  try {
    const res = await fetch(endpoint, { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      showToast(
        status.running ? "Live camera stopped." : "Live camera started.",
        "success",
      );
    } else {
      showToast(data.message || "Camera toggle failed.", "danger");
    }
  } catch (e) {
    showToast("Failed to toggle camera.", "danger");
  } finally {
    if (btn) btn.disabled = false;
    await refreshCameraStatus();
    restartStream();
  }
}

function restartStream() {
  const ts = Date.now();
  const heroImg = document.getElementById("heroLiveStream");
  const mainImg = document.getElementById("mainLiveStream");
  if (heroImg) heroImg.src = `/video_feed?ts=${ts}`;
  if (mainImg) mainImg.src = `/video_feed?ts=${ts}`;
}

// --------------------------------------------------------------------------
// Search Card Builder & Rendering
// --------------------------------------------------------------------------
function renderDetectionItem(d, isStored = false) {
  const isDirectUrl =
    d.clip_path &&
    (d.clip_path.startsWith("http://") || d.clip_path.startsWith("https://"));
  const isCloudPreview =
    d.clip_path &&
    (d.clip_path.includes("/preview") ||
      d.clip_path.includes("drive.google.com/file"));

  // 1. Detection Frame Image
  const frameSrc = d.frame_path
    ? d.frame_path.startsWith("http")
      ? d.frame_path
      : `/media/frame/${esc(d.frame_path)}`
    : "";

  let imgHtml = "";
  if (frameSrc) {
    imgHtml = `
      <a href="${esc(frameSrc)}" target="_blank" title="Click to view full image">
        <img class="match-media-img" src="${esc(frameSrc)}" alt="Match Frame" loading="lazy">
      </a>`;
  } else {
    imgHtml = `
      <div class="empty-matches-box" style="padding:10px; font-size:0.75rem; display:flex; flex-direction:column; align-items:center; justify-content:center; height:85px; background:rgba(15,23,42,0.8); border:1px dashed var(--border-color); border-radius:6px;">
        <span style="color:#facc15; font-size:1.1rem; font-weight:800; font-family:var(--font-mono);">${(d.similarity_score * 100).toFixed(1)}%</span>
        <span style="color:#94a3b8; font-size:0.70rem; margin-top:2px;">${esc(d.target_type).toUpperCase()}</span>
      </div>`;
  }

  // 2. Playable Video Clip (lazy loaded with preload="none" to prevent network stalls)
  let mediaHtml = "";
  if (d.clip_path && !isDirectUrl) {
    const clipUrl = `/media/clip/${esc(d.clip_path)}`;
    const posterAttr = frameSrc ? `poster="${esc(frameSrc)}"` : "";
    mediaHtml = `<video controls muted preload="none" ${posterAttr} class="match-media-video" src="${clipUrl}"></video>`;
  } else if (isCloudPreview) {
    mediaHtml = `
      <iframe src="${esc(d.clip_path)}" class="match-media-video" style="border:none; border-radius:6px; background:#000;" allow="autoplay" loading="lazy"></iframe>`;
  } else {
    mediaHtml = `
      <div class="empty-matches-box" style="padding:10px; font-size:0.75rem; display:flex; flex-direction:column; align-items:center; justify-content:center; height:85px; background:rgba(15,23,42,0.8); border:1px dashed var(--border-color); border-radius:6px;">
        <span style="color:#94a3b8; font-size:0.75rem;">Clip processing</span>
        <span style="color:var(--accent-cyan); font-size:0.70rem; font-family:var(--font-mono);">Offset: +${d.timestamp_sec}s</span>
      </div>`;
  }

  // 3. Drive & Cloud Links
  let driveLink = "";
  if (d.video_path && d.video_path.includes("drive.google.com")) {
    driveLink = d.video_path;
  } else if (isDirectUrl) {
    driveLink = d.clip_path;
  } else if (d.video_name && !isMyVideo(d.video_name)) {
    const startSec = Math.max(0, Math.floor(d.timestamp_sec - 2));
    driveLink = `https://drive.google.com/?q=${encodeURIComponent(d.video_name)}#t=${startSec}`;
  }

  const displayPlate = d.plate_text || d.query_plate_text || "";
  let plateBadge = "";
  if (d.plate_status === "verified" && displayPlate) {
    plateBadge = `<div style="margin-top:4px;"><span class="badge badge-plate-verified font-mono">✓ Plate Verified: ${esc(displayPlate)}</span></div>`;
  } else if (d.plate_status === "mismatch") {
    plateBadge = `<div style="margin-top:4px;"><span class="badge badge-plate-mismatch font-mono">⚠ Plate Mismatch: ${esc(displayPlate || "Different")}</span></div>`;
  } else if (displayPlate) {
    const unreadNote =
      d.plate_status === "unreadable"
        ? ' <span style="opacity:0.8; font-size:0.68rem;">(Visual Match)</span>'
        : "";
    plateBadge = `<div style="margin-top:4px;"><span class="badge badge-plate-verified font-mono" style="background:rgba(16,185,129,0.18); border:1px solid rgba(16,185,129,0.45); color:#34d399;">🚘 Plate: ${esc(displayPlate)}${unreadNote}</span></div>`;
  } else if (d.target_type !== "person" && d.plate_status === "unreadable") {
    plateBadge = `<div style="margin-top:4px;"><span class="badge badge-plate-unreadable">Plate Unreadable</span></div>`;
  }

  const isCloudSource = isStored || d.source === "stored";

  return `
    <div class="match-item">
      <div class="match-layout">
        <div>${imgHtml}</div>
        <div>${mediaHtml}</div>
        <div>
          <div class="match-score-pill">${(d.similarity_score * 100).toFixed(1)}%</div>
          <div class="match-meta-line"><strong>${esc(d.target_type).toUpperCase()}</strong></div>
          ${plateBadge}
          ${isCloudSource ? `<div class="match-meta-line" style="color:#cbd5e1; font-size:0.75rem;">📁 ${esc(videoLabel(d.video_name))}</div>` : ""}
          <div class="match-meta-line">${esc(d.detection_date)} ${esc(d.detection_time)}</div>
          <div class="match-meta-line" style="color:var(--accent-cyan); font-family:var(--font-mono);">${isMyVideo(d.video_name) ? `At ${videoTime(d.timestamp_sec)} in the video` : `Offset: +${d.timestamp_sec}s`}</div>
        </div>
      </div>
    </div>
  `;
}

function applyCardMode(query_id, mode) {
  const liveCol = document.getElementById(`liveCol-${query_id}`);
  const storedCol = document.getElementById(`storedCol-${query_id}`);
  const resultsGrid = document.getElementById(`resultsGrid-${query_id}`);
  const pillsBox = document.getElementById(`modePills-${query_id}`);
  const stopBtn = document.getElementById(`stopBtn-${query_id}`);

  if (pillsBox) {
    pillsBox.querySelectorAll(".mode-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === mode);
    });
  }

  if (resultsGrid) {
    resultsGrid.classList.remove("mode-stored", "mode-live", "mode-both");
    resultsGrid.classList.add(`mode-${mode}`);
  }

  if (mode === "stored" || mode === "manual") {
    if (liveCol) liveCol.style.display = "none";
    if (storedCol) storedCol.style.display = "block";
    if (stopBtn) stopBtn.disabled = true;
  } else if (mode === "live") {
    if (liveCol) liveCol.style.display = "block";
    if (storedCol) storedCol.style.display = "none";
  } else {
    // both
    if (liveCol) liveCol.style.display = "block";
    if (storedCol) storedCol.style.display = "block";
  }
}

function createSearchCard(query_id, data) {
  const noCard = document.getElementById("noSearchesCard");
  if (noCard) noCard.style.display = "none";

  const container = document.getElementById("searchesContainer");
  if (!container) return;

  // If card already exists, update mode and don't re-create
  let card = document.getElementById(`search-card-${query_id}`);
  if (card) {
    if (data.mode) {
      applyCardMode(query_id, data.mode);
    }
    return;
  }

  let initMode = data.mode || data.search_source || "both";
  if (!["stored", "live", "both", "manual"].includes(initMode)) {
    if (data.stored_status === "disabled" && data.live_status !== "disabled") {
      initMode = "live";
    } else if (
      data.live_status === "disabled" &&
      data.stored_status !== "disabled"
    ) {
      initMode = "stored";
    } else {
      initMode = "both";
    }
  }

  const isManual = initMode === "manual";
  const archiveName = isManual ? "My Videos" : "Google Drive";

  card = document.createElement("div");
  card.className = "search-card";
  card.id = `search-card-${query_id}`;
  const plateBadge = data.query_plate_text
    ? `<span class="badge badge-success font-mono" id="queryPlateBadge-${query_id}" style="margin-left:6px; font-weight:700; letter-spacing:0.5px;">🚘 ${esc(data.query_plate_text)}</span>`
    : `<span id="queryPlateBadge-${query_id}"></span>`;
  card.innerHTML = `
    <div class="search-card-header">
      <div class="search-thumb-row">
        <img class="search-thumb" src="${data.image_url}" alt="Query ${esc(query_id)}">
        <div class="search-info">
          <div class="search-title-row">
            <span class="search-qid">Query #${esc(query_id)}${data.query_name ? " &bull; " + esc(data.query_name) : ""}</span>
            <span class="search-summary-tag">${esc(data.target_summary || "Targets detected")}</span>
            ${plateBadge}
          </div>
          <div class="search-badges-row">
            <span>${isManual ? "My Videos" : "Drive Archive"}: <span id="storedBadge-${query_id}">${badgeHtml(data.stored_status)}</span></span>
            <span style="${isManual ? "display: none;" : ""}">Live Stream: <span id="liveBadge-${query_id}">${badgeHtml(data.live_status)}</span></span>
          </div>
          <div class="card-mode-row" style="${isManual ? "display: none;" : ""}">
            <span class="card-mode-label">Mode:</span>
            <div class="card-mode-pills" id="modePills-${query_id}">
              <button class="mode-pill ${initMode === "stored" ? "active" : ""}" data-mode="stored" onclick="switchQueryMode('${query_id}', 'stored')">Google Drive</button>
              <button class="mode-pill ${initMode === "live" ? "active" : ""}" data-mode="live" onclick="switchQueryMode('${query_id}', 'live')">Live Stream</button>
              <button class="mode-pill ${initMode === "both" ? "active" : ""}" data-mode="both" onclick="switchQueryMode('${query_id}', 'both')">Both</button>
            </div>
          </div>
        </div>
      </div>
      <div class="search-card-actions">
        <button class="btn btn-secondary btn-sm" title="View Historical Matches for this Query" onclick="viewQueryHistory('${query_id}')">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>
          History
        </button>
        <button class="btn btn-outline btn-sm" id="stopBtn-${query_id}" onclick="stopQueryWatch('${query_id}')"
          ${data.live_status === "monitoring" ? "" : "disabled"}>
          Stop Watch
        </button>
        <button class="btn btn-danger btn-sm" title="Delete Search" onclick="deleteQuery('${query_id}')">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
          Delete
        </button>
      </div>
    </div>

    <div class="search-results-grid mode-${initMode}" id="resultsGrid-${query_id}">
      <div class="result-column" id="liveCol-${query_id}" style="${initMode === "stored" || isManual ? "display: none;" : ""}">
        <div class="result-column-title">
          <span>Live Camera Matches</span>
          <span class="badge badge-live">LIVE</span>
        </div>
        <div id="liveResults-${query_id}">
          <div class="empty-matches-box">${data.live_status === "disabled" ? "Live capture search was not selected for this query." : "Monitoring live stream for matches..."}</div>
        </div>
      </div>

      <div class="result-column" id="storedCol-${query_id}" style="${initMode === "live" ? "display: none;" : ""}">
        <div class="result-column-title">
          <span>${isManual ? "Matches in My Videos" : "Google Drive Cloud Matches"}</span>
          <span class="badge badge-stored">${archiveName.toUpperCase()}</span>
        </div>
        <div id="storedResults-${query_id}">
          <div class="empty-matches-box">${data.stored_status === "disabled" ? "Google Drive search was not selected for this query." : `Searching ${archiveName}...`}</div>
        </div>
      </div>
    </div>
  `;

  container.prepend(card);
}

// --------------------------------------------------------------------------
// Polling Query Results
// --------------------------------------------------------------------------
async function pollQuery(query_id) {
  if (pollers[query_id]) return;
  pollers[query_id] = true;

  const tick = async () => {
    // If card was deleted from DOM, abort polling
    if (!document.getElementById(`search-card-${query_id}`)) {
      delete pollers[query_id];
      return;
    }

    try {
      const res = await fetch(`/api/results/${query_id}`);
      if (!res.ok) {
        delete pollers[query_id];
        return;
      }
      const data = await res.json();

      const storedBadge = document.getElementById(`storedBadge-${query_id}`);
      const liveBadge = document.getElementById(`liveBadge-${query_id}`);
      const stopBtn = document.getElementById(`stopBtn-${query_id}`);

      if (storedBadge) storedBadge.innerHTML = badgeHtml(data.stored_status);
      if (liveBadge) liveBadge.innerHTML = badgeHtml(data.live_status);
      if (stopBtn) stopBtn.disabled = data.live_status !== "monitoring";

      if (data.query_plate_text) {
        const qPlateBadge = document.getElementById(
          `queryPlateBadge-${query_id}`,
        );
        if (
          qPlateBadge &&
          (!qPlateBadge.innerHTML || qPlateBadge.innerHTML.trim() === "")
        ) {
          qPlateBadge.className = "badge badge-success font-mono";
          qPlateBadge.style.cssText =
            "margin-left:6px; font-weight:700; letter-spacing:0.5px;";
          qPlateBadge.innerHTML = `🚘 ${esc(data.query_plate_text)}`;
        }
      }

      const activeMode =
        data.mode ||
        (data.live_status === "disabled"
          ? "stored"
          : data.stored_status === "disabled"
            ? "live"
            : "both");
      applyCardMode(query_id, activeMode);

      // 1. Live results box
      const liveBox = document.getElementById(`liveResults-${query_id}`);
      if (liveBox) {
        if (activeMode === "stored" || data.live_status === "disabled") {
          liveBox.innerHTML =
            '<div class="empty-matches-box">Live capture search is disabled for this query.</div>';
        } else if (data.live && data.live.length > 0) {
          liveBox.innerHTML = data.live
            .map((d) => renderDetectionItem(d, false))
            .join("");
        } else if (data.live_status === "inactive") {
          liveBox.innerHTML =
            '<div class="empty-matches-box">Live camera not running for this search.</div>';
        } else if (data.live_status === "stopped") {
          liveBox.innerHTML =
            '<div class="empty-matches-box">Live watch stopped.</div>';
        } else {
          const bests = data.live_best_scores || {};
          const thresholds = data.live_thresholds || {};
          const scoreLines = Object.keys(bests).map((t) => {
            const best = (bests[t] * 100).toFixed(1);
            const need = ((thresholds[t] || 0) * 100).toFixed(0);
            return `${esc(t)}: closest ${best}% (threshold ${need}%)`;
          });
          liveBox.innerHTML = `
            <div class="empty-matches-box">
              No live matches triggered yet.
              ${scoreLines.length ? "<br>" + scoreLines.join("<br>") : "<br>Point the camera at target to match."}
            </div>
          `;
        }
      }

      // 2. Stored results box
      const storedBox = document.getElementById(`storedResults-${query_id}`);
      if (storedBox) {
        if (activeMode === "live" || data.stored_status === "disabled") {
          storedBox.innerHTML =
            '<div class="empty-matches-box">Google Drive search is disabled for this query.</div>';
        } else if (data.stored && data.stored.length > 0) {
          const noteHtml =
            data.search_info && data.search_info.note
              ? `<div style="color:#94a3b8; font-size:0.72rem; margin-top:6px;">${esc(data.search_info.note)}</div>`
              : "";
          storedBox.innerHTML =
            data.stored.map((d) => renderDetectionItem(d, true)).join("") +
            noteHtml;
        } else if (data.stored_status === "no_match") {
          const near = data.near_misses || [];
          if (near.length > 0) {
            const nearVehicle = near.every((d) => d.target_type !== "person");
            const thr =
              data.live_thresholds && data.live_thresholds.person
                ? Math.round(data.live_thresholds.person * 100)
                : null;
            storedBox.innerHTML = `
              <div class="empty-matches-box" style="margin-bottom:8px;">${nearVehicle ? "No certain match." : `No match above the ${thr ? thr + "% " : ""}threshold.`}${
                data.search_info && data.search_info.note
                  ? `<br><span style="font-size:0.74rem; color:#94a3b8;">${esc(data.search_info.note)}</span>`
                  : ""
              }</div>
              <div style="color:#fbbf24; font-size:0.78rem; font-weight:600; margin:4px 0 8px;">
                ⚠ ${nearVehicle ? "Vehicles that look most alike" : "Closest candidates"} (low confidence) - check each one by eye before trusting it
              </div>
              ${near
                .map(
                  (d) => `
                <div style="border-left:3px solid #f59e0b; padding-left:6px; margin-bottom:8px;">
                  <div style="font-size:0.7rem; color:#fbbf24; margin-bottom:2px;">
                    LOW CONFIDENCE - ${d.target_type === "person" ? `${(d.similarity_score * 100).toFixed(1)}% (needs ${thr || Math.round((d.threshold || 0) * 100)}%)` : `looks ${(d.similarity_score * 100).toFixed(0)}% alike`}
                  </div>
                  ${renderDetectionItem(d, true)}
                </div>`,
                )
                .join("")}
              <div style="color:#94a3b8; font-size:0.72rem;">
                Tip: add another photo of the same ${nearVehicle ? "vehicle (side and back)" : "person (different angle)"} to raise the score.
              </div>`;
          } else {
            const infoNote =
              data.search_info && data.search_info.note
                ? esc(data.search_info.note)
                : "";
            storedBox.innerHTML = `<div class="empty-matches-box">No matching target found in stored video archives.${infoNote ? '<br><span style="font-size:0.74rem; color:#94a3b8;">' + infoNote + "</span>" : ""}</div>`;
          }
        } else {
          const runNote =
            data.search_info && data.search_info.note
              ? esc(data.search_info.note)
              : "Searching stored video index...";
          storedBox.innerHTML = `<div class="empty-matches-box">${runNote}</div>`;
        }
      }

      refreshSystemHUD();

      // --------------------------------------------------------------------
      // Notification Trigger: Check for search completion or new matches
      // --------------------------------------------------------------------
      if (!queryTracking[query_id]) {
        queryTracking[query_id] = {
          stored_status: data.stored_status,
          live_count: (data.live || []).length,
          notified_stored: data.stored_status !== "searching",
        };
      } else {
        const tracker = queryTracking[query_id];

        // 1. Notify when Stored Video Search finishes (only if stored or both mode)
        const isStoredActive =
          activeMode !== "live" && data.stored_status !== "disabled";
        if (
          isStoredActive &&
          !tracker.notified_stored &&
          data.stored_status &&
          data.stored_status !== "searching"
        ) {
          tracker.notified_stored = true;
          tracker.stored_status = data.stored_status;

          if (data.stored_status === "matched") {
            const cnt = (data.stored || []).length;
            addNotification({
              title: "🎯 Search Completed: Target Found!",
              message: `Search finished for Query #${query_id}. Discovered ${cnt} match(es) in stored video recordings.`,
              type: "success",
              query_id: query_id,
            });
          } else if (data.stored_status === "no_match") {
            addNotification({
              title: "🔍 Search Completed: No Matches",
              message: `Stored video search finished for Query #${query_id}. No matching target found in recorded footage.`,
              type: "info",
              query_id: query_id,
            });
          }
        }

        // 2. Notify when new Live Match is spotted on camera (only if live or both mode)
        const isLiveActive =
          activeMode !== "stored" && data.live_status !== "disabled";
        const currentLiveCount = (data.live || []).length;
        if (isLiveActive && currentLiveCount > (tracker.live_count || 0)) {
          const newMatches = currentLiveCount - (tracker.live_count || 0);
          tracker.live_count = currentLiveCount;
          addNotification({
            title: "🚨 Live Target Match Spotted!",
            message: `Target detected on live camera! (${newMatches} new detection${newMatches > 1 ? "s" : ""}, clip uploaded to Drive).`,
            type: "warning",
            query_id: query_id,
          });
        }
      }

      const isLiveMonitoring =
        activeMode !== "stored" && data.live_status === "monitoring";
      const isStoredSearching =
        activeMode !== "live" && data.stored_status === "searching";
      const stillGoing = isLiveMonitoring || isStoredSearching;

      if (stillGoing && document.getElementById(`search-card-${query_id}`)) {
        setTimeout(tick, 3000);
      } else {
        delete pollers[query_id];
      }
    } catch (err) {
      setTimeout(tick, 4000);
    }
  };

  tick();
}

async function switchQueryMode(query_id, mode) {
  try {
    const payload = { mode };

    // Switching to Drive/Both when Drive search is not running yet: ask which date/hour folders to scan
    if (mode !== "live") {
      const storedBadgeEl = document.getElementById(`storedBadge-${query_id}`);
      const driveNotRunning =
        !storedBadgeEl || /disabled|pending/i.test(storedBadgeEl.innerText);
      if (driveNotRunning) {
        const range = await openDriveRangeModal();
        if (!range) return; // cancelled
        payload.date_from = range.dateFrom;
        payload.date_to = range.dateTo;
        payload.hour_from = range.hourFrom;
        payload.hour_to = range.hourTo;
        if (range.dateFrom) {
          const scope = buildDriveScope(
            range.dateFrom,
            range.dateTo || range.dateFrom,
            range.hourFrom,
            range.hourTo,
          );
          if (scope && scope.folders.length) payload.drive_scope = scope;
        }
      }
    }

    const res = await fetch(`/api/query/${query_id}/mode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.ok) {
      showToast(
        `Query #${query_id} mode switched to ${mode.toUpperCase()}`,
        "info",
      );
      applyCardMode(query_id, mode);
      delete pollers[query_id];
      pollQuery(query_id);
    } else {
      showToast(data.error || "Failed to switch search mode.", "danger");
    }
  } catch (e) {
    showToast("Failed to switch search mode: " + e.message, "danger");
  }
}

async function stopQueryWatch(query_id) {
  const btn = document.getElementById(`stopBtn-${query_id}`);
  if (btn) btn.disabled = true;
  try {
    await fetch(`/api/query/${query_id}/stop`, { method: "POST" });
    showToast(`Live watch stopped for Query #${query_id}`, "info");
  } catch (e) {}
  pollQuery(query_id);
}

// --------------------------------------------------------------------------
// SEARCH HISTORY DELETION (Individual & All)
// --------------------------------------------------------------------------
async function deleteQuery(query_id) {
  if (
    !confirm(
      `Delete Search #${query_id}? This will remove its search card and media records.`,
    )
  ) {
    return;
  }

  try {
    const res = await fetch(`/api/query/${query_id}`, { method: "DELETE" });
    const data = await res.json();
    if (data.ok) {
      delete pollers[query_id];
      const card = document.getElementById(`search-card-${query_id}`);
      if (card) {
        card.style.transition = "all 0.3s ease";
        card.style.opacity = "0";
        card.style.transform = "translateY(-10px)";
        setTimeout(() => {
          card.remove();
          checkEmptySearches();
        }, 300);
      }
      showToast(`Search #${query_id} deleted.`, "success");
      refreshHistoryTables();
      refreshSystemHUD();
    } else {
      showToast("Failed to delete query.", "danger");
    }
  } catch (e) {
    showToast("Error deleting search query.", "danger");
  }
}

async function clearAllSearches() {
  if (
    !confirm(
      "Clear ALL search history? This will delete all query cards, match media, and clean up the database.",
    )
  ) {
    return;
  }

  try {
    const res = await fetch("/api/queries/clear", { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      // Clear all active pollers
      Object.keys(pollers).forEach((qid) => delete pollers[qid]);

      const container = document.getElementById("searchesContainer");
      if (container) container.innerHTML = "";
      checkEmptySearches();

      showToast("All search history cleared successfully.", "success");
      refreshHistoryTables();
      refreshSystemHUD();
    }
  } catch (e) {
    showToast("Failed to clear search history.", "danger");
  }
}

function checkEmptySearches() {
  const container = document.getElementById("searchesContainer");
  const noCard = document.getElementById("noSearchesCard");
  if (container && noCard) {
    const hasChildren = container.children.length > 0;
    noCard.style.display = hasChildren ? "none" : "block";
  }
}

// --------------------------------------------------------------------------
// Upload Forms Handling
// --------------------------------------------------------------------------
const MAX_QUERY_PHOTOS = 6;

function describeSelectedFiles(files) {
  if (!files || files.length === 0) return "";
  if (files.length === 1) return files[0].name;
  const names = Array.from(files)
    .map((f) => f.name)
    .join(", ");
  return `${files.length} photos of the same subject: ${names}`;
}

// Keeps a list of photos: every new pick or drop is ADDED to it (up to MAX_QUERY_PHOTOS)
function createPhotoCollector(input, onChange) {
  const store = [];
  const keyOf = (f) => `${f.name}|${f.size}|${f.lastModified}`;
  const notify = () => {
    if (onChange) onChange(store.slice());
  };
  return {
    add(files) {
      let skipped = 0;
      Array.from(files || []).forEach((f) => {
        if (store.some((x) => keyOf(x) === keyOf(f))) return;
        if (store.length >= MAX_QUERY_PHOTOS) {
          skipped++;
          return;
        }
        store.push(f);
      });
      if (skipped)
        showToast(
          `Up to ${MAX_QUERY_PHOTOS} photos can be searched together.`,
          "warning",
        );
      try {
        const dt = new DataTransfer();
        store.forEach((f) => dt.items.add(f));
        input.files = dt.files; // keeps the form's "required" check satisfied
      } catch (err) {
        /* very old browsers: the input keeps the last selection only */
      }
      notify();
    },
    clear() {
      store.length = 0;
      try {
        input.value = "";
      } catch (err) {
        /* ignore */
      }
      try {
        input.files = new DataTransfer().files;
      } catch (err) {
        /* ignore */
      }
      notify();
    },
    list() {
      return store.length ? store.slice() : Array.from(input.files || []);
    },
  };
}

function makeClearPhotosButton(afterEl, onClick) {
  if (!afterEl) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-outline btn-sm";
  btn.textContent = "Clear photos";
  btn.style.display = "none";
  btn.addEventListener("click", onClick);
  afterEl.insertAdjacentElement("afterend", btn);
  return btn;
}

async function handleImageUpload(
  file,
  searchSource = "both",
  queryName = "",
  selectedTargetIndex = null,
  existingQueryId = null,
  queryPlate = "",
  dateFrom = "",
  dateTo = "",
  hourFrom = "",
  hourTo = "",
  plateOnly = false,
  myVideos = [], // file names to search when searchSource is "manual"
) {
  // `file` can be one File or several photos of the same person/vehicle (searched together)
  let files = Array.isArray(file) ? file.slice() : file ? [file] : [];
  if (files.length === 0 && !existingQueryId && !(plateOnly && queryPlate))
    return;
  if (files.length > MAX_QUERY_PHOTOS) {
    showToast(`Only the first ${MAX_QUERY_PHOTOS} photos are used.`, "warning");
    files = files.slice(0, MAX_QUERY_PHOTOS);
  }

  requestBrowserNotificationPermission();

  const fd = new FormData();
  files.forEach((f) => fd.append("query_image", f));
  if (plateOnly && files.length === 0) fd.append("plate_only", "1");
  if (existingQueryId) {
    fd.append("existing_query_id", existingQueryId);
  }
  fd.append("search_source", searchSource);
  if (searchSource === "manual") {
    fd.append("manual_videos", JSON.stringify(myVideos));
  }
  if (queryName) {
    fd.append("query_name", queryName);
  }
  if (queryPlate) {
    fd.append("query_plate_text", queryPlate);
  }
  // Vehicle type picked in the form (Home or Search page, whichever is visible); "auto" = detector decides
  const vehicleTypeSelect = ["homeVehicleType", "searchVehicleType"]
    .map((id) => document.getElementById(id))
    .find((el) => el && el.offsetParent !== null);
  if (vehicleTypeSelect && vehicleTypeSelect.value && vehicleTypeSelect.value !== "auto") {
    fd.append("vehicle_type", vehicleTypeSelect.value);
  }
  if (selectedTargetIndex !== null && selectedTargetIndex !== undefined) {
    fd.append("selected_target_index", selectedTargetIndex);
  }
  if (dateFrom) {
    fd.append("date_from", dateFrom);
  }
  if (dateTo) {
    fd.append("date_to", dateTo);
  }
  if (hourFrom !== "" && hourFrom !== undefined) {
    fd.append("hour_from", hourFrom);
  }
  if (hourTo !== "" && hourTo !== undefined) {
    fd.append("hour_to", hourTo);
  }

  // Exact Drive folders to scan (e.g. 2025/5/10 -> hours [10..23]); skipped for live-only searches
  if (searchSource !== "live" && dateFrom) {
    const scope = buildDriveScope(
      dateFrom,
      dateTo || dateFrom,
      hourFrom,
      hourTo,
    );
    if (scope && scope.folders.length) {
      fd.append("drive_scope", JSON.stringify(scope));
    }
  }

  showToast(
    files.length > 1
      ? `Uploading ${files.length} photos and running AI analysis...`
      : "Uploading target image and running AI analysis...",
    "info",
  );

  try {
    const res = await fetch("/upload", { method: "POST", body: fd });
    const rawText = await res.text();
    let data;
    try {
      data = JSON.parse(rawText);
    } catch (parseErr) {
      // The server answered with an HTML error page (usually a crash). Say so instead of a JSON error.
      throw new Error(
        `The server failed to process the image (HTTP ${res.status}). Check the backend terminal for the error details.`,
      );
    }

    if (data.status === "selection_required") {
      showTargetSelectionModal(
        data,
        file,
        searchSource,
        queryName,
        queryPlate,
        { dateFrom, dateTo, hourFrom, hourTo, myVideos },
      );
      return;
    }

    if (data.error) {
      showToast("Upload error: " + data.error, "danger");
      return;
    }

    // Register query tracker for search completion notification
    queryTracking[data.query_id] = {
      stored_status: data.stored_status || "searching",
      live_count: 0,
      notified_stored: data.stored_status === "disabled",
    };

    const displayName = data.query_name || (file ? file.name : "Target");
    addNotification({
      title: "🔍 Target Search Started",
      message: `"${displayName}" uploaded. Searching ${searchSource === "manual" ? "My Videos" : searchSource.toUpperCase() + " video sources"}...`,
      type: "info",
      query_id: data.query_id,
    });

    createSearchCard(data.query_id, data);
    pollQuery(data.query_id);
    switchTab("search");
    showToast(`Search #${data.query_id} (${displayName}) started!`, "success");
  } catch (err) {
    showToast("Upload failed: " + err.message, "danger");
  }
}

// --------------------------------------------------------------------------
// Multi-Vehicle Query Target Disambiguation Modal
// --------------------------------------------------------------------------
let pendingSelectionState = null;

function showTargetSelectionModal(
  data,
  file,
  searchSource,
  queryName,
  queryPlate = "",
  range = {},
) {
  pendingSelectionState = {
    range: range,
    file: file,
    query_id: data.query_id,
    query_name: queryName || data.query_name,
    query_plate: queryPlate || data.query_plate_text || "",
    search_source: searchSource,
    image_url: data.image_url,
    detected_vehicles: data.detected_vehicles || [],
  };

  const modal = document.getElementById("targetSelectionModal");
  const listEl = document.getElementById("targetSelectionCards");
  if (!modal || !listEl) return;

  listEl.innerHTML = (data.detected_vehicles || [])
    .map((v) => {
      const bboxText = Array.isArray(v.bbox)
        ? `BBox: [${v.bbox.join(", ")}]`
        : "";
      const plateBadge = v.plate_text
        ? `<span class="badge badge-success font-mono" style="margin-left:6px;">🚘 Plate: ${esc(v.plate_text)}</span>`
        : "";
      const primaryBadge = v.is_primary
        ? `<span class="badge badge-warning" style="margin-left:6px; background:rgba(234,179,8,0.2); color:#facc15; border:1px solid rgba(234,179,8,0.4);">⭐ Primary Subject</span>`
        : "";
      const imgHtml = v.crop_preview
        ? `<img src="${v.crop_preview}" style="width:84px; height:64px; object-fit:cover; border-radius:6px; border:1px solid rgba(255,255,255,0.25); margin-right:14px; flex-shrink:0;" />`
        : "";
      return `
      <div class="target-select-card" onclick="confirmTargetVehicle(${v.target_index})" style="display:flex; align-items:center; justify-content:space-between; padding:14px; background:rgba(255,255,255,0.05); border:1px solid rgba(255,255,255,0.14); border-radius:8px; cursor:pointer; transition:all 0.2s ease; margin-bottom:8px;">
        <div style="display:flex; align-items:center; min-width:0;">
          ${imgHtml}
          <div style="display:flex; flex-direction:column; gap:4px; min-width:0;">
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <strong style="color:var(--accent-primary); font-size:0.95rem;">Vehicle #${v.target_index + 1}: ${esc(v.type).toUpperCase()}</strong>
              <span class="badge badge-secondary font-mono">${(v.conf * 100).toFixed(0)}% conf</span>
              ${primaryBadge}
              ${plateBadge}
            </div>
            <span style="font-size:0.75rem; color:#64748b; font-family:var(--font-mono);">${bboxText}</span>
          </div>
        </div>
        <button class="btn btn-primary btn-sm" style="pointer-events:none; margin-left:12px; flex-shrink:0;">Select Target &rarr;</button>
      </div>
    `;
    })
    .join("");

  modal.style.display = "flex";
  showToast(
    data.message || "Multiple vehicles detected. Please select your target.",
    "warning",
  );
}

function closeTargetSelectionModal() {
  const modal = document.getElementById("targetSelectionModal");
  if (modal) modal.style.display = "none";
  pendingSelectionState = null;
}

function handleSelectionModalBackdropClick(event) {
  if (event.target && event.target.id === "targetSelectionModal") {
    closeTargetSelectionModal();
  }
}

function confirmTargetVehicle(targetIndex) {
  if (!pendingSelectionState) return;
  const state = pendingSelectionState;
  closeTargetSelectionModal();
  const r = state.range || {};
  handleImageUpload(
    state.file,
    state.search_source,
    state.query_name,
    targetIndex,
    state.query_id,
    state.query_plate,
    r.dateFrom || "",
    r.dateTo || "",
    r.hourFrom ?? "",
    r.hourTo ?? "",
    false,
    r.myVideos || [],
  );
}

// --------------------------------------------------------------------------
// Google Drive Range Picker (limit Drive search to chosen date/hour folders)
// Drive layout: <Recordings>/<year>/<month>/<day>/<hour>/video files
// Folder names are plain numbers with no zero padding (2025/5/10/13), hour is 24h.
// --------------------------------------------------------------------------
const MAX_DRIVE_SCAN_DAYS = 366;

function parseISODateParts(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  if (!m) return null;
  return {
    y: parseInt(m[1], 10),
    m: parseInt(m[2], 10),
    d: parseInt(m[3], 10),
  };
}

function buildDriveScope(dateFrom, dateTo, hourFrom, hourTo) {
  const a = parseISODateParts(dateFrom);
  const b = parseISODateParts(dateTo || dateFrom);
  if (!a || !b) return null;

  const start = new Date(Date.UTC(a.y, a.m - 1, a.d));
  const end = new Date(Date.UTC(b.y, b.m - 1, b.d));
  if (end < start) return null;

  const hasFrom =
    hourFrom !== "" && hourFrom !== undefined && hourFrom !== null;
  const hasTo = hourTo !== "" && hourTo !== undefined && hourTo !== null;
  const hFrom = hasFrom
    ? Math.min(23, Math.max(0, parseInt(hourFrom, 10) || 0))
    : 0;
  const hTo = hasTo ? Math.min(23, Math.max(0, parseInt(hourTo, 10))) : 23;

  const range = (lo, hi) => {
    const out = [];
    for (let h = lo; h <= hi; h++) out.push(h);
    return out;
  };

  const folders = [];
  const dayCount = Math.round((end - start) / 86400000) + 1;
  for (let i = 0; i < dayCount; i++) {
    const cur = new Date(start.getTime() + i * 86400000);
    const y = cur.getUTCFullYear();
    const mo = cur.getUTCMonth() + 1;
    const d = cur.getUTCDate();
    // First day starts at hour_from, last day ends at hour_to, days in between are full
    const lo = i === 0 ? hFrom : 0;
    const hi = i === dayCount - 1 ? hTo : 23;
    const hours = lo <= hi ? range(lo, hi) : [];
    if (!hours.length) continue;
    folders.push({ path: `${y}/${mo}/${d}`, hours: hours });
  }

  return {
    date_from: dateFrom,
    date_to: dateTo || dateFrom,
    hour_from: hFrom,
    hour_to: hTo,
    days: dayCount,
    folders: folders,
  };
}

function ensureDriveRangeModal() {
  let modal = document.getElementById("driveRangeModal");
  if (modal) return modal;

  const hourOptions = ['<option value="">Any</option>']
    .concat(
      Array.from(
        { length: 24 },
        (_, h) =>
          `<option value="${h}">${String(h).padStart(2, "0")}:00</option>`,
      ),
    )
    .join("");

  modal = document.createElement("div");
  modal.id = "driveRangeModal";
  modal.style.cssText =
    "display:none; position:fixed; inset:0; z-index:10000; align-items:center; justify-content:center; background:rgba(2,6,23,0.75); backdrop-filter:blur(4px);";
  modal.innerHTML = `
    <div style="width:min(460px, 92vw); background:#0f172a; border:1px solid rgba(255,255,255,0.14); border-radius:12px; padding:22px; color:#e2e8f0; box-shadow:0 20px 50px rgba(0,0,0,0.5);">
      <div style="font-size:1.05rem; font-weight:700; margin-bottom:4px;">☁️ Choose Google Drive search range</div>
      <div style="font-size:0.78rem; color:#94a3b8; margin-bottom:16px;">Only the selected date and hour folders will be scanned, instead of the whole Drive.</div>

      <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
        <label style="display:flex; flex-direction:column; gap:4px; font-size:0.78rem; color:#94a3b8;">From date
          <input type="date" id="driveRangeDateFrom" style="padding:8px; border-radius:6px; border:1px solid rgba(255,255,255,0.2); background:#1e293b; color:#e2e8f0;">
        </label>
        <label style="display:flex; flex-direction:column; gap:4px; font-size:0.78rem; color:#94a3b8;">To date
          <input type="date" id="driveRangeDateTo" style="padding:8px; border-radius:6px; border:1px solid rgba(255,255,255,0.2); background:#1e293b; color:#e2e8f0;">
        </label>
        <label style="display:flex; flex-direction:column; gap:4px; font-size:0.78rem; color:#94a3b8;">From hour (24h)
          <select id="driveRangeHourFrom" style="padding:8px; border-radius:6px; border:1px solid rgba(255,255,255,0.2); background:#1e293b; color:#e2e8f0;">${hourOptions}</select>
        </label>
        <label style="display:flex; flex-direction:column; gap:4px; font-size:0.78rem; color:#94a3b8;">To hour (24h)
          <select id="driveRangeHourTo" style="padding:8px; border-radius:6px; border:1px solid rgba(255,255,255,0.2); background:#1e293b; color:#e2e8f0;">${hourOptions}</select>
        </label>
      </div>

      <div id="driveRangePreview" style="margin-top:14px; padding:10px; border-radius:6px; background:rgba(255,255,255,0.05); font-size:0.75rem; font-family:var(--font-mono, monospace); color:#67e8f9; min-height:34px; word-break:break-word;"></div>
      <div id="driveRangeError" style="margin-top:8px; font-size:0.75rem; color:#f87171; display:none;"></div>

      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-top:18px; flex-wrap:wrap;">
        <button type="button" id="driveRangeAllBtn" class="btn btn-outline btn-sm" title="Scan the entire Drive archive (slow)">Search entire Drive</button>
        <div style="display:flex; gap:8px;">
          <button type="button" id="driveRangeCancelBtn" class="btn btn-outline btn-sm">Cancel</button>
          <button type="button" id="driveRangeOkBtn" class="btn btn-primary btn-sm">Start Search</button>
        </div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  return modal;
}

// Resolves to { dateFrom, dateTo, hourFrom, hourTo } (all '' = entire Drive) or null if cancelled
function openDriveRangeModal(prefill = {}) {
  return new Promise((resolve) => {
    const modal = ensureDriveRangeModal();
    const elFrom = document.getElementById("driveRangeDateFrom");
    const elTo = document.getElementById("driveRangeDateTo");
    const elHFrom = document.getElementById("driveRangeHourFrom");
    const elHTo = document.getElementById("driveRangeHourTo");
    const preview = document.getElementById("driveRangePreview");
    const errBox = document.getElementById("driveRangeError");
    const okBtn = document.getElementById("driveRangeOkBtn");
    const cancelBtn = document.getElementById("driveRangeCancelBtn");
    const allBtn = document.getElementById("driveRangeAllBtn");

    const today = formatLocalDateISO(new Date());
    elFrom.value = prefill.dateFrom || today;
    elTo.value = prefill.dateTo || prefill.dateFrom || today;
    elHFrom.value = prefill.hourFrom ?? "";
    elHTo.value = prefill.hourTo ?? "";

    const validate = () => {
      errBox.style.display = "none";
      const scope = buildDriveScope(
        elFrom.value,
        elTo.value,
        elHFrom.value,
        elHTo.value,
      );
      if (!elFrom.value || !elTo.value) {
        preview.innerText = "Pick a from and to date.";
        return null;
      }
      if (!scope) {
        preview.innerText = "";
        errBox.innerText = '"To date" must be on or after "From date".';
        errBox.style.display = "block";
        return null;
      }
      if (scope.days > MAX_DRIVE_SCAN_DAYS) {
        preview.innerText = "";
        errBox.innerText = `Range too large (${scope.days} days). Please pick at most ${MAX_DRIVE_SCAN_DAYS} days.`;
        errBox.style.display = "block";
        return null;
      }
      if (!scope.folders.length) {
        preview.innerText = "";
        errBox.innerText =
          "Hour range is empty for the selected dates (from hour is after to hour).";
        errBox.style.display = "block";
        return null;
      }
      const hourCount = scope.folders.reduce((n, f) => n + f.hours.length, 0);
      const sample = scope.folders
        .slice(0, 4)
        .map((f) => f.path)
        .join(", ");
      const more =
        scope.folders.length > 4 ? ` … +${scope.folders.length - 4} more` : "";
      preview.innerText = `${scope.folders.length} day folder(s), ${hourCount} hour folder(s)\n${sample}${more}`;
      return scope;
    };

    const cleanup = () => {
      modal.style.display = "none";
      [elFrom, elTo, elHFrom, elHTo].forEach((el) => {
        el.removeEventListener("input", validate);
        el.removeEventListener("change", validate);
      });
      okBtn.onclick = cancelBtn.onclick = allBtn.onclick = null;
      modal.onclick = null;
    };

    [elFrom, elTo, elHFrom, elHTo].forEach((el) => {
      el.addEventListener("input", validate);
      el.addEventListener("change", validate);
    });

    okBtn.onclick = () => {
      const scope = validate();
      if (!scope) return;
      cleanup();
      resolve({
        dateFrom: elFrom.value,
        dateTo: elTo.value,
        hourFrom: elHFrom.value,
        hourTo: elHTo.value,
      });
    };
    allBtn.onclick = () => {
      cleanup();
      resolve({ dateFrom: "", dateTo: "", hourFrom: "", hourTo: "" });
    };
    cancelBtn.onclick = () => {
      cleanup();
      resolve(null);
    };
    modal.onclick = (e) => {
      if (e.target === modal) {
        cleanup();
        resolve(null);
      }
    };

    validate();
    modal.style.display = "flex";
  });
}

// Home Quick Upload
const homeUploadForm = document.getElementById("homeUploadForm");
if (homeUploadForm) {
  const homeFileInput = document.getElementById("homeQueryImage");
  const homeFileLabelText = document.getElementById("homeFileLabelText");
  const homeQueryNameInput = document.getElementById("homeQueryName");

  const homeQueryPlateInput = document.getElementById("homeQueryPlate");

  const HOME_LABEL_DEFAULT =
    "Choose target image(s)... add several photos of the same person";
  let homePhotos = null;
  let homeClearBtn = null;
  if (homeFileInput) {
    homeFileInput.multiple = true; // several photos of the same person can be searched together
    homeFileInput.required = false; // a number plate alone is enough
    if (homeQueryPlateInput)
      homeQueryPlateInput.placeholder =
        "License Plate (e.g. AP39AB1234). Type it alone, with no photo, to search Drive videos by plate";
    if (homeFileLabelText) homeFileLabelText.innerText = HOME_LABEL_DEFAULT;
    homePhotos = createPhotoCollector(homeFileInput, (files) => {
      if (homeFileLabelText) {
        homeFileLabelText.innerText = files.length
          ? describeSelectedFiles(files) +
            (files.length < MAX_QUERY_PHOTOS ? "  (click to add more)" : "")
          : HOME_LABEL_DEFAULT;
      }
      if (homeClearBtn) homeClearBtn.style.display = files.length ? "" : "none";
    });
    homeClearBtn = makeClearPhotosButton(
      homeFileInput.closest(".file-input-wrapper") || homeFileInput,
      () => homePhotos.clear(),
    );
    homeFileInput.addEventListener("change", () => {
      if (homeFileInput.files.length > 0) {
        homePhotos.add(homeFileInput.files);
        const first = homePhotos.list()[0];
        if (first && homeQueryNameInput && !homeQueryNameInput.value) {
          const autoName = first.name
            .replace(/\.[^/.]+$/, "")
            .replace(/[-_]/g, " ");
          homeQueryNameInput.value = autoName;
        }
      }
    });
  }

  homeUploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const homeFiles = homePhotos
      ? homePhotos.list()
      : Array.from(homeFileInput ? homeFileInput.files : []);
    const qPlate = homeQueryPlateInput
      ? homeQueryPlateInput.value.trim().toUpperCase()
      : "";
    if (homeFiles.length === 0 && !qPlate) {
      showToast(
        "Choose a target image, or type a number plate to search by plate only.",
        "warning",
      );
      return;
    }
    const plateOnly = homeFiles.length === 0;
    let source =
      document.querySelector('input[name="home_search_source"]:checked')
        ?.value || "both";
    const myVideos = source === "manual" ? MyVideos.selected() : [];
    if (source === "manual" && myVideos.length === 0) {
      showToast("Tick at least one video in My Videos first.", "warning");
      return;
    }
    if (plateOnly && source !== "stored" && source !== "manual") {
      source = "stored";
      showToast("A plate-only search runs on the Google Drive videos.", "info");
    }
    const qName = homeQueryNameInput ? homeQueryNameInput.value.trim() : "";
    let dateFrom = document.getElementById("homeDateFrom")?.value || "";
    let dateTo = document.getElementById("homeDateTo")?.value || "";
    let hourFrom = document.getElementById("homeHourFrom")?.value || "";
    let hourTo = document.getElementById("homeHourTo")?.value || "";

    // Drive search needs a date/hour range (unless the user explicitly chooses the whole Drive)
    if (source === "manual") {
      dateFrom = dateTo = hourFrom = hourTo = "";
    } else if (source !== "live" && !dateFrom) {
      const range = await openDriveRangeModal({
        dateFrom,
        dateTo,
        hourFrom,
        hourTo,
      });
      if (!range) return; // cancelled, keep what was entered
      ({ dateFrom, dateTo, hourFrom, hourTo } = range);
    }
    handleImageUpload(
      homeFiles,
      source,
      qName,
      null,
      null,
      qPlate,
      dateFrom,
      dateTo,
      hourFrom,
      hourTo,
      plateOnly,
      myVideos,
    );
    if (homePhotos) homePhotos.clear();
    else if (homeFileInput) homeFileInput.value = "";
    if (homeQueryNameInput) homeQueryNameInput.value = "";
    if (homeQueryPlateInput) homeQueryPlateInput.value = "";
    homeFileLabelText.innerText = HOME_LABEL_DEFAULT;
  });
}

// Main Search Page Upload & Drag & Drop
const searchUploadForm = document.getElementById("searchUploadForm");
const dropZone = document.getElementById("dropZone");
const searchFileInput = document.getElementById("searchQueryImage");
const searchQueryNameInput = document.getElementById("searchQueryName");
const selectedFileName = document.getElementById("selectedFileName");
let searchPhotos = null;
let searchClearBtn = null;

if (dropZone && searchFileInput) {
  ["dragenter", "dragover"].forEach((name) => {
    dropZone.addEventListener(name, (e) => {
      e.preventDefault();
      dropZone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((name) => {
    dropZone.addEventListener(name, (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
    });
  });

  searchFileInput.multiple = true; // several photos of the same person can be searched together
  searchFileInput.required = false; // a number plate alone is enough

  const dropSub = dropZone.querySelector(".dropzone-sub");
  if (dropSub) {
    dropSub.innerText =
      "JPEG/PNG of a person, car, motorcycle or bike. Add 2+ photos of the SAME person (front, side...) to search them together.";
  }

  searchClearBtn = makeClearPhotosButton(selectedFileName, () =>
    searchPhotos.clear(),
  );
  searchPhotos = createPhotoCollector(searchFileInput, (files) => {
    if (selectedFileName) {
      selectedFileName.innerText = files.length
        ? "Selected: " +
          describeSelectedFiles(files) +
          (files.length < MAX_QUERY_PHOTOS
            ? "  (pick or drop more to add)"
            : "")
        : "";
    }
    if (searchClearBtn)
      searchClearBtn.style.display = files.length ? "" : "none";
  });

  const autoNameFromFirst = () => {
    const first = searchPhotos.list()[0];
    if (first && searchQueryNameInput && !searchQueryNameInput.value) {
      searchQueryNameInput.value = first.name
        .replace(/\.[^/.]+$/, "")
        .replace(/[-_]/g, " ");
    }
  };

  dropZone.addEventListener("drop", (e) => {
    const files = e.dataTransfer.files;
    if (files.length > 0) {
      searchPhotos.add(files);
      autoNameFromFirst();
    }
  });

  searchFileInput.addEventListener("change", () => {
    if (searchFileInput.files.length > 0) {
      searchPhotos.add(searchFileInput.files);
      autoNameFromFirst();
    }
  });
}

if (searchUploadForm) {
  const searchQueryPlateInput = document.getElementById("searchQueryPlate");
  if (searchQueryPlateInput)
    searchQueryPlateInput.placeholder =
      "e.g. AP39AB1234. Type it alone, with no photo, to search Drive videos by plate";
  searchUploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const searchFiles = searchPhotos
      ? searchPhotos.list()
      : Array.from(searchFileInput ? searchFileInput.files : []);
    const qPlate = searchQueryPlateInput
      ? searchQueryPlateInput.value.trim().toUpperCase()
      : "";
    if (searchFiles.length === 0 && !qPlate) {
      showToast(
        "Choose a target image, or type a number plate to search by plate only.",
        "warning",
      );
      return;
    }
    const plateOnly = searchFiles.length === 0;
    let source =
      document.querySelector('input[name="search_source"]:checked')?.value ||
      "both";
    const myVideos = source === "manual" ? MyVideos.selected() : [];
    if (source === "manual" && myVideos.length === 0) {
      showToast("Tick at least one video in My Videos first.", "warning");
      return;
    }
    if (plateOnly && source !== "stored" && source !== "manual") {
      source = "stored";
      showToast("A plate-only search runs on the Google Drive videos.", "info");
    }
    const qName = searchQueryNameInput ? searchQueryNameInput.value.trim() : "";
    let dateFrom = document.getElementById("searchDateFrom")?.value || "";
    let dateTo = document.getElementById("searchDateTo")?.value || "";
    let hourFrom = document.getElementById("searchHourFrom")?.value || "";
    let hourTo = document.getElementById("searchHourTo")?.value || "";

    // Drive search needs a date/hour range (live-only skips this). If the panel is empty, ask in a popup.
    if (source === "manual") {
      dateFrom = dateTo = hourFrom = hourTo = "";
    } else if (source !== "live" && !dateFrom) {
      const range = await openDriveRangeModal({
        dateFrom,
        dateTo,
        hourFrom,
        hourTo,
      });
      if (!range) return; // cancelled, keep what was entered
      ({ dateFrom, dateTo, hourFrom, hourTo } = range);
    }
    handleImageUpload(
      searchFiles,
      source,
      qName,
      null,
      null,
      qPlate,
      dateFrom,
      dateTo,
      hourFrom,
      hourTo,
      plateOnly,
      myVideos,
    );
    if (searchPhotos) searchPhotos.clear();
    else if (searchFileInput) searchFileInput.value = "";
    if (searchQueryNameInput) searchQueryNameInput.value = "";
    if (searchQueryPlateInput) searchQueryPlateInput.value = "";
    if (selectedFileName) selectedFileName.innerText = "";
  });
}

// Show the inline From/To date + hour panels (already in index.html) when Drive or Both is selected
function wireDriveRangePanel(radioName, panelId) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  const update = () => {
    const src =
      document.querySelector(`input[name="${radioName}"]:checked`)?.value ||
      "both";
    panel.style.display =
      src === "live" || src === "manual" ? "none" : "block";
  };
  document
    .querySelectorAll(`input[name="${radioName}"]`)
    .forEach((r) => r.addEventListener("change", update));
  update();
}
wireDriveRangePanel("home_search_source", "homeDateRangeFilter");
wireDriveRangePanel("search_source", "searchDateRangeFilter");

// --------------------------------------------------------------------------
// Existing Queries & History Tables
// --------------------------------------------------------------------------
async function loadExistingQueries() {
  try {
    const res = await fetch("/api/queries?limit=25");
    const rows = await res.json();

    if (rows && rows.length > 0) {
      rows.reverse().forEach((q) => {
        createSearchCard(q.query_id, {
          query_id: q.query_id,
          mode: q.mode || "both",
          query_name: q.query_name,
          image_url: `/media/query/${q.image_basename}`,
          target_summary: q.target_summary,
          query_plate_text: q.query_plate_text || "",
          stored_status: q.stored_status,
          live_status: q.live_status,
        });
        pollQuery(q.query_id);
      });
    }
    checkEmptySearches();
  } catch (e) {}
}

// --------------------------------------------------------------------------
// History Module State & Variables
// --------------------------------------------------------------------------
// --------------------------------------------------------------------------
// History Module State & Variables (Enhanced VMS Edition)
// --------------------------------------------------------------------------
let currentHistoryView = "grouped"; // 'grouped' | 'tables'
let currentFilterQueryId = "";
let currentFilterFromDate = "";
let currentFilterToDate = "";
let currentFilterSource = "";
let currentFilterType = "";
let currentHistSearchTerm = "";
let driveDateInfoCache = null;

// Target dossier pagination & filtering
let currentQuickStatus = "all"; // 'all' | 'matches' | 'live' | 'stored' | 'highscore'
let currentTargetSort = "matches_desc";
let currentTargetPage = 1;
const targetPageSize = 6;
let areAllCardsCollapsed = false;
const collapsedCardsMap = {}; // qid -> boolean
const qhistCardDateFilter = {}; // qid -> dateString

// Global Master Feed pagination
let currentGlobalPage = 1;
const globalPageSize = 15;
let globalDetectionsCache = [];
let lastQueriesDataCache = [];
const cachedDetectionsMap = {};
const queryCardDisplayLimits = {}; // qid -> number (default 6)
const queryCardSubFilter = {}; // qid -> 'all' | 'live' | 'stored'
const queryCardViewMode = {}; // qid -> 'grid' | 'table'

// Modal Carousel State
let currentModalContextDetections = [];
let currentModalDetectionIndex = -1;

function formatLocalDateISO(d) {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getDetectionFrameUrl(d) {
  if (!d || !d.frame_path) return "";
  const p = String(d.frame_path);
  if (
    p.startsWith("http://") ||
    p.startsWith("https://") ||
    p.startsWith("data:")
  ) {
    return p;
  }
  return `/media/frame/${encodeURIComponent(p)}`;
}

function getDetectionClipUrl(d) {
  if (!d || !d.clip_path) return "";
  const p = String(d.clip_path);
  if (p.startsWith("http://") || p.startsWith("https://")) {
    return p;
  }
  return `/media/clip/${encodeURIComponent(p)}`;
}

function getScoreColor(score) {
  if (score >= 0.7) return "#10b981";
  if (score >= 0.5) return "#facc15";
  return "#f97316";
}

function setDatePreset(presetKey) {
  const today = new Date();
  let from = "";
  let to = "";

  if (presetKey === "today") {
    from = formatLocalDateISO(today);
    to = formatLocalDateISO(today);
  } else if (presetKey === "yesterday") {
    const y = new Date();
    y.setDate(today.getDate() - 1);
    from = formatLocalDateISO(y);
    to = formatLocalDateISO(y);
  } else if (presetKey === "7days") {
    const p = new Date();
    p.setDate(today.getDate() - 6);
    from = formatLocalDateISO(p);
    to = formatLocalDateISO(today);
  } else if (presetKey === "30days") {
    const p = new Date();
    p.setDate(today.getDate() - 29);
    from = formatLocalDateISO(p);
    to = formatLocalDateISO(today);
  } else if (presetKey === "all") {
    from = "";
    to = "";
  }

  document
    .querySelectorAll(".preset-btn")
    .forEach((btn) => btn.classList.remove("active"));
  const activeBtn = document.getElementById(`presetBtn-${presetKey}`);
  if (activeBtn) activeBtn.classList.add("active");

  const fromInput = document.getElementById("histFromDate");
  const toInput = document.getElementById("histToDate");
  if (fromInput) fromInput.value = from;
  if (toInput) toInput.value = to;

  currentFilterFromDate = from;
  currentFilterToDate = to;

  updateFilterBadge();
  refreshHistoryTables();
}

function onHistoryDateInputChange() {
  document
    .querySelectorAll(".preset-btn")
    .forEach((btn) => btn.classList.remove("active"));
  applyHistoryDateFilter();
}

function viewQueryHistory(query_id) {
  switchTab("history");
  switchHistoryView("grouped");

  currentFilterQueryId = query_id || "";
  const filterSelect = document.getElementById("histQueryFilter");
  if (filterSelect) {
    filterSelect.value = currentFilterQueryId;
  }

  updateFilterBadge();
  refreshHistoryTables(true);
}

function applyHistoryDateFilter() {
  const fromInput = document.getElementById("histFromDate");
  const toInput = document.getElementById("histToDate");
  const queryInput = document.getElementById("histQueryFilter");
  const sourceInput = document.getElementById("histSourceFilter");
  const typeInput = document.getElementById("histTypeFilter");

  currentFilterFromDate = fromInput ? fromInput.value.trim() : "";
  currentFilterToDate = toInput ? toInput.value.trim() : "";
  currentFilterQueryId = queryInput ? queryInput.value.trim() : "";
  currentFilterSource = sourceInput ? sourceInput.value.trim() : "";
  currentFilterType = typeInput ? typeInput.value.trim() : "";

  if (
    currentFilterFromDate &&
    currentFilterToDate &&
    currentFilterFromDate > currentFilterToDate
  ) {
    const tmp = currentFilterFromDate;
    currentFilterFromDate = currentFilterToDate;
    currentFilterToDate = tmp;
    if (fromInput) fromInput.value = currentFilterFromDate;
    if (toInput) toInput.value = currentFilterToDate;
  }

  currentTargetPage = 1;
  currentGlobalPage = 1;
  updateFilterBadge();
  refreshHistoryTables();
}

function resetHistoryDateFilter() {
  const fromInput = document.getElementById("histFromDate");
  const toInput = document.getElementById("histToDate");
  const queryInput = document.getElementById("histQueryFilter");
  const sourceInput = document.getElementById("histSourceFilter");
  const typeInput = document.getElementById("histTypeFilter");
  const searchInput = document.getElementById("histSearchInput");

  if (fromInput) fromInput.value = "";
  if (toInput) toInput.value = "";
  if (queryInput) queryInput.value = "";
  if (sourceInput) sourceInput.value = "";
  if (typeInput) typeInput.value = "";
  if (searchInput) searchInput.value = "";

  currentFilterFromDate = "";
  currentFilterToDate = "";
  currentFilterQueryId = "";
  currentFilterSource = "";
  currentFilterType = "";
  currentHistSearchTerm = "";
  currentQuickStatus = "all";

  document.querySelectorAll(".quick-chip-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.id === "qchip-all");
  });

  const clearBtn = document.getElementById("histClearSearchBtn");
  if (clearBtn) clearBtn.style.display = "none";

  document
    .querySelectorAll(".preset-btn")
    .forEach((btn) => btn.classList.remove("active"));
  const allBtn = document.getElementById("presetBtn-all");
  if (allBtn) allBtn.classList.add("active");

  currentTargetPage = 1;
  currentGlobalPage = 1;
  updateFilterBadge();
  refreshHistoryTables();
}

function onHistoryFilterChange() {
  applyHistoryDateFilter();
}

function updateFilterBadge() {
  const badge = document.getElementById("filterStatusBadge");
  const text = document.getElementById("activeFilterText");
  if (!badge || !text) return;

  const parts = [];
  if (currentFilterQueryId) parts.push(`Target: #${currentFilterQueryId}`);
  if (currentFilterSource) {
    parts.push(
      `Source: ${currentFilterSource === "live" ? "🔴 Live Stream" : "☁️ Drive Archive"}`,
    );
  }
  if (currentFilterType) {
    parts.push(`Type: ${currentFilterType.toUpperCase()}`);
  }
  if (currentFilterFromDate && currentFilterToDate) {
    if (currentFilterFromDate === currentFilterToDate) {
      parts.push(`Date: ${currentFilterFromDate}`);
    } else {
      parts.push(`Range: ${currentFilterFromDate} to ${currentFilterToDate}`);
    }
  } else if (currentFilterFromDate) {
    parts.push(`From: ${currentFilterFromDate}`);
  } else if (currentFilterToDate) {
    parts.push(`Until: ${currentFilterToDate}`);
  }

  if (parts.length > 0) {
    badge.style.display = "flex";
    text.innerText = "Active Filter: " + parts.join(" | ");
  } else {
    badge.style.display = "none";
  }
}

function onHistorySearchInput() {
  const input = document.getElementById("histSearchInput");
  const clearBtn = document.getElementById("histClearSearchBtn");
  currentHistSearchTerm = input ? input.value.trim().toLowerCase() : "";

  if (clearBtn) {
    clearBtn.style.display = currentHistSearchTerm ? "inline-block" : "none";
  }

  currentTargetPage = 1;
  currentGlobalPage = 1;
  filterHistoryItemsClientSide();
}

function clearHistorySearchInput() {
  const input = document.getElementById("histSearchInput");
  if (input) input.value = "";
  onHistorySearchInput();
}

function filterHistoryItemsClientSide() {
  if (currentHistoryView === "tables") {
    renderGlobalMasterFeed(1);
  } else {
    renderCachedQueryHistory();
  }
}

function setQuickStatusChip(chipKey) {
  currentQuickStatus = chipKey;
  document.querySelectorAll(".quick-chip-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.id === `qchip-${chipKey}`);
  });
  currentTargetPage = 1;
  renderCachedQueryHistory();
}

function onTargetSortChange() {
  const sel = document.getElementById("targetSortSelect");
  if (sel) currentTargetSort = sel.value;
  currentTargetPage = 1;
  renderCachedQueryHistory();
}

function changeTargetPage(delta) {
  currentTargetPage += delta;
  renderCachedQueryHistory();
  const el = document.getElementById("targetPaginationBarTop");
  if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function toggleAllCardsCollapse() {
  areAllCardsCollapsed = !areAllCardsCollapsed;
  const btn = document.getElementById("btnToggleAllCollapse");
  if (btn) btn.innerText = areAllCardsCollapsed ? "Expand All" : "Collapse All";
  (lastQueriesDataCache || []).forEach((q) => {
    collapsedCardsMap[q.query_id] = areAllCardsCollapsed;
  });
  renderCachedQueryHistory();
}

function toggleTargetCardCollapse(qid) {
  collapsedCardsMap[qid] = !Boolean(collapsedCardsMap[qid]);
  const card = document.getElementById(`qhist-${qid}`);
  if (card) {
    const isCollapsed = collapsedCardsMap[qid];
    card.classList.toggle("collapsed", isCollapsed);
    const box = document.getElementById(`qhist-timeline-${qid}`);
    if (box) box.style.display = isCollapsed ? "none" : "block";
  }
}

function setCardDateFilter(qid, dateStr) {
  if (qhistCardDateFilter[qid] === dateStr) {
    qhistCardDateFilter[qid] = "";
  } else {
    qhistCardDateFilter[qid] = dateStr;
  }
  renderCachedQueryHistory();
}

async function checkDriveDateAvailability(hasResults) {
  const driveCard = document.getElementById("noDataDriveCard");
  const emptyCard = document.getElementById("noQueryHistCard");
  const driveMsg = document.getElementById("noDataDriveMsg");
  const driveDatesHint = document.getElementById("availableDatesNotice");
  const archiveHint = document.getElementById("cloudArchiveHint");

  const isDateFiltered = Boolean(currentFilterFromDate || currentFilterToDate);

  try {
    const res = await fetch("/api/history/dates");
    driveDateInfoCache = await res.json();
  } catch (e) {}

  const recDates = driveDateInfoCache?.recording_dates || [];
  const minDate = driveDateInfoCache?.min_date || "";
  const maxDate = driveDateInfoCache?.max_date || "";

  if (archiveHint) {
    if (recDates.length > 0) {
      archiveHint.innerText = `📁 Google Drive: ${recDates.length} recorded day(s) archived (${minDate} - ${maxDate})`;
    } else {
      archiveHint.innerText = "📁 Google Drive: Recording footage sync active";
    }
  }

  if (isDateFiltered && !hasResults) {
    let rangeDesc = "";
    if (currentFilterFromDate && currentFilterToDate) {
      rangeDesc = `${currentFilterFromDate} to ${currentFilterToDate}`;
    } else if (currentFilterFromDate) {
      rangeDesc = `from ${currentFilterFromDate} onwards`;
    } else {
      rangeDesc = `up to ${currentFilterToDate}`;
    }

    if (driveCard) {
      driveCard.style.display = "flex";
      if (driveMsg) {
        driveMsg.innerText = `The given dates data (${rangeDesc}) is not available in Google Drive recordings or detection history.`;
      }
      if (driveDatesHint) {
        if (recDates.length > 0) {
          const sampleDates = recDates.slice(0, 5).join(", ");
          const extra =
            recDates.length > 5 ? ` (+${recDates.length - 5} more)` : "";
          driveDatesHint.innerText = `Available Google Drive recording dates: ${sampleDates}${extra} (Span: ${minDate} to ${maxDate})`;
        } else {
          driveDatesHint.innerText =
            "No recorded video dates currently found in Google Drive / system.";
        }
      }
    }
    if (emptyCard) emptyCard.style.display = "none";
  } else {
    if (driveCard) driveCard.style.display = "none";
  }
}

function populateHistoryQueryDropdown(allQueries) {
  const select = document.getElementById("histQueryFilter");
  if (!select || !allQueries) return;

  const prevValue = select.value || currentFilterQueryId;
  let optionsHtml = '<option value="">All Uploaded Targets</option>';

  allQueries.forEach((q) => {
    const isSel = q.query_id === prevValue ? "selected" : "";
    const qName = q.query_name
      ? `${q.query_name} (#${q.query_id})`
      : `Query #${q.query_id}`;
    const label = `${qName} (${q.target_summary || "Target"}) - ${q.uploaded_at || ""}`;
    optionsHtml += `<option value="${esc(q.query_id)}" ${isSel}>${esc(label)}</option>`;
  });

  select.innerHTML = optionsHtml;
}

function switchHistoryView(view) {
  currentHistoryView = view;
  const btnGrouped = document.getElementById("btnViewGrouped");
  const btnTables = document.getElementById("btnViewTables");
  const groupedSec = document.getElementById("queryHistorySection");
  const tablesSec = document.getElementById("tablesHistorySection");

  if (btnGrouped) btnGrouped.classList.toggle("active", view === "grouped");
  if (btnTables) btnTables.classList.toggle("active", view === "tables");
  if (groupedSec)
    groupedSec.style.display = view === "grouped" ? "block" : "none";
  if (tablesSec) tablesSec.style.display = view === "tables" ? "block" : "none";

  refreshHistoryTables();
}

async function refreshHistoryStats() {
  try {
    const res = await fetch("/api/history/stats");
    const data = await res.json();
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.innerText = val != null ? Number(val).toLocaleString() : "0";
    };
    setVal("histKpiTotal", data.total_detections);
    setVal("histKpiLive", data.live_detections);
    setVal("histKpiStored", data.stored_detections);
    setVal("histKpiPersons", data.person_detections);
    setVal("histKpiVehicles", data.vehicle_detections);
    setVal("histKpiTargets", data.queries_with_matches || data.total_queries);
  } catch (e) {}
}

async function refreshQueryHistory(autoExpandQueryId = null) {
  const container = document.getElementById("queryHistoryList");
  const emptyCard = document.getElementById("noQueryHistCard");
  if (!container) return;

  const params = new URLSearchParams();
  if (currentFilterFromDate) params.set("from_date", currentFilterFromDate);
  if (currentFilterToDate) params.set("to_date", currentFilterToDate);
  if (currentFilterQueryId) params.set("query_id", currentFilterQueryId);
  if (currentFilterSource) params.set("source", currentFilterSource);
  if (currentFilterType) params.set("target_type", currentFilterType);

  try {
    const res = await fetch(`/api/history/by_query?${params.toString()}`);
    const queries = await res.json();
    lastQueriesDataCache = queries || [];

    try {
      const allQRes = await fetch("/api/queries?limit=100");
      const allQList = await allQRes.json();
      populateHistoryQueryDropdown(allQList);
    } catch (e) {}

    const hasQueries = Boolean(queries && queries.length > 0);
    await checkDriveDateAvailability(hasQueries);

    renderCachedQueryHistory(autoExpandQueryId);
  } catch (e) {}
}

function renderCachedQueryHistory(autoExpandQueryId = null) {
  const container = document.getElementById("queryHistoryList");
  const emptyCard = document.getElementById("noQueryHistCard");
  if (!container) return;

  let queries = [...(lastQueriesDataCache || [])];

  if (!queries || queries.length === 0) {
    container.innerHTML = "";
    const driveCard = document.getElementById("noDataDriveCard");
    const isDriveCardVisible = driveCard && driveCard.style.display === "flex";

    if (emptyCard && !isDriveCardVisible) {
      emptyCard.style.display = "block";
      emptyCard.querySelector("p").innerText =
        currentFilterFromDate ||
        currentFilterToDate ||
        currentFilterQueryId ||
        currentFilterSource ||
        currentFilterType
          ? "No detections match the selected date range or query filter."
          : "No detection history recorded yet. Upload target photos on the Search tab to record matches.";
    }
    return;
  }

  if (emptyCard) emptyCard.style.display = "none";

  // 1. Quick status filter
  if (currentQuickStatus === "matches") {
    queries = queries.filter((q) => (q.total_matches || 0) > 0);
  } else if (currentQuickStatus === "live") {
    queries = queries.filter((q) => (q.live_matches || 0) > 0);
  } else if (currentQuickStatus === "stored") {
    queries = queries.filter((q) => (q.stored_matches || 0) > 0);
  } else if (currentQuickStatus === "highscore") {
    queries = queries.filter((q) => (q.highest_score || 0) >= 0.7);
  }

  // 2. Client search term filter across queries
  if (currentHistSearchTerm) {
    queries = queries.filter((q) => {
      const qName = q.query_name || "";
      const summary = q.target_summary || "";
      const qid = String(q.query_id || "");
      const plates =
        `${(q.verified_plates || []).join(" ")} ${q.query_plate_text || ""}`.toLowerCase();
      const matchText = `${qid} ${qName} ${summary} ${plates}`.toLowerCase();
      if (matchText.includes(currentHistSearchTerm)) return true;
      return (q.detections || []).some((d) => {
        const dText =
          `${d.id} ${d.target_type || ""} ${d.source || ""} ${d.video_name || ""} ${d.plate_text || ""} ${d.query_plate_text || ""} ${d.detection_date || ""} ${d.detection_time || ""}`.toLowerCase();
        return dText.includes(currentHistSearchTerm);
      });
    });
  }

  // 3. Sorting
  queries.sort((a, b) => {
    if (currentTargetSort === "matches_desc") {
      return (b.total_matches || 0) - (a.total_matches || 0);
    }
    if (currentTargetSort === "score_desc") {
      return (b.highest_score || 0) - (a.highest_score || 0);
    }
    if (currentTargetSort === "latest_seen") {
      return String(b.last_seen || "").localeCompare(String(a.last_seen || ""));
    }
    if (currentTargetSort === "uploaded_desc") {
      return String(b.uploaded_at || "").localeCompare(
        String(a.uploaded_at || ""),
      );
    }
    if (currentTargetSort === "name_asc") {
      return String(a.query_name || "").localeCompare(
        String(b.query_name || ""),
      );
    }
    return 0;
  });

  const totalFilteredTargets = queries.length;
  const totalTargetPages = Math.max(
    1,
    Math.ceil(totalFilteredTargets / targetPageSize),
  );
  if (currentTargetPage > totalTargetPages)
    currentTargetPage = totalTargetPages;
  if (currentTargetPage < 1) currentTargetPage = 1;

  // Update target pagination UI indicators
  const startTargetIdx = (currentTargetPage - 1) * targetPageSize + 1;
  const endTargetIdx = Math.min(
    totalFilteredTargets,
    currentTargetPage * targetPageSize,
  );
  const infoText =
    totalFilteredTargets === 0
      ? "Showing 0 targets"
      : `Showing Targets ${startTargetIdx}–${endTargetIdx} of ${totalFilteredTargets}`;
  const pageText = `Page ${currentTargetPage} of ${totalTargetPages}`;

  ["targetPaginationInfo", "targetPaginationInfoBottom"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.innerText = infoText;
  });
  const pageIndicator = document.getElementById("targetPageIndicator");
  if (pageIndicator) pageIndicator.innerText = pageText;

  ["btnTargetPrev", "btnTargetPrevBottom"].forEach((id) => {
    const btn = document.getElementById(id);
    if (btn) btn.disabled = currentTargetPage <= 1;
  });
  ["btnTargetNext", "btnTargetNextBottom"].forEach((id) => {
    const btn = document.getElementById(id);
    if (btn)
      btn.disabled =
        currentTargetPage >= totalTargetPages || totalFilteredTargets === 0;
  });

  if (totalFilteredTargets === 0) {
    container.innerHTML = `<div class="card empty-card"><p>No target dossiers match your current filter criteria.</p></div>`;
    return;
  }

  const pageQueries = queries.slice(
    (currentTargetPage - 1) * targetPageSize,
    currentTargetPage * targetPageSize,
  );

  let renderedHtml = "";

  pageQueries.forEach((q) => {
    const qid = q.query_id;
    const qName = q.query_name || "Target";
    const limit = queryCardDisplayLimits[qid] || 6;
    const subFilter = queryCardSubFilter[qid] || "all";
    const viewMode = queryCardViewMode[qid] || "grid";
    const isCollapsed = Boolean(collapsedCardsMap[qid]);

    let dets = q.detections || [];

    // Filter by card-level date timeline chip
    const activeDate = qhistCardDateFilter[qid] || "";
    if (activeDate) {
      dets = dets.filter((d) => d.detection_date === activeDate);
    }

    // Filter by in-card subFilter (live vs stored)
    if (subFilter === "live") {
      dets = dets.filter((d) => d.source === "live");
    } else if (subFilter === "stored") {
      dets = dets.filter((d) => d.source === "stored");
    }

    // Filter by search term inside detection details if active
    if (currentHistSearchTerm) {
      const termMatchesTarget =
        qName.toLowerCase().includes(currentHistSearchTerm) ||
        String(qid).includes(currentHistSearchTerm) ||
        (q.target_summary || "").toLowerCase().includes(currentHistSearchTerm);
      if (!termMatchesTarget) {
        dets = dets.filter((d) => {
          const hay =
            `${d.id} ${d.target_type || ""} ${d.source || ""} ${d.video_name || ""} ${d.plate_text || ""} ${d.query_plate_text || ""} ${d.detection_date || ""} ${d.detection_time || ""}`.toLowerCase();
          return hay.includes(currentHistSearchTerm);
        });
      }
    }

    // Cache detections for modal inspection
    dets.forEach((d) => {
      if (d.id != null) cachedDetectionsMap[d.id] = { ...d, query_name: qName };
    });

    const highestScoreFormatted =
      q.highest_score > 0 ? `${(q.highest_score * 100).toFixed(1)}%` : "None";
    const firstSeenFormatted = q.first_seen ? `${q.first_seen}` : "N/A";
    const lastSeenFormatted = q.last_seen ? `${q.last_seen}` : "N/A";
    const verifiedPlatesText =
      q.verified_plates && q.verified_plates.length > 0
        ? q.verified_plates.join(", ")
        : q.query_plate_text || "";

    // Activity timeline mini-pills grouped by date
    const dateCounts = {};
    (q.detections || []).forEach((d) => {
      const dt = d.detection_date || "Unknown";
      dateCounts[dt] = (dateCounts[dt] || 0) + 1;
    });
    const sortedDates = Object.keys(dateCounts).sort().reverse();

    let timelineStripHtml = "";
    if (sortedDates.length > 0) {
      const datePills = sortedDates
        .slice(0, 7)
        .map((dt) => {
          const isSel = dt === activeDate;
          return `<span class="timeline-date-chip ${isSel ? "active" : ""}" onclick="event.stopPropagation(); setCardDateFilter('${esc(qid)}', '${esc(dt)}')">${esc(dt)} <strong>(${dateCounts[dt]})</strong></span>`;
        })
        .join("");
      const clearChip = activeDate
        ? `<span class="timeline-date-chip active" onclick="event.stopPropagation(); setCardDateFilter('${esc(qid)}', '')" style="background:#ef4444;border-color:#ef4444;" title="Show all dates">✕ Filter: ${esc(activeDate)}</span>`
        : "";
      timelineStripHtml = `
        <div class="qhist-timeline-strip" onclick="event.stopPropagation();">
          <span class="timeline-strip-label">Activity Timeline:</span>
          ${clearChip}
          ${datePills}
        </div>
      `;
    }

    let contentHtml = "";
    if (dets.length === 0) {
      contentHtml =
        '<div class="empty-matches-box" style="padding:16px; font-size:0.85rem; text-align:center;">No match detections recorded for this sub-filter.</div>';
    } else if (viewMode === "grid") {
      const detsSlice = dets.slice(0, limit);
      const gridItems = detsSlice
        .map((d) => {
          const frameUrl = getDetectionFrameUrl(d);
          const clipUrl = getDetectionClipUrl(d);
          const scorePercent =
            d.similarity_score != null
              ? (d.similarity_score * 100).toFixed(1)
              : "0.0";
          const scoreCol = getScoreColor(d.similarity_score || 0);

          const mediaThumb = frameUrl
            ? `<img class="qhist-det-thumb" src="${esc(frameUrl)}" alt="Frame #${d.id}" loading="lazy">`
            : `<div style="display:flex; flex-direction:column; align-items:center; justify-content:center; height:100%; color:#64748b; font-size:0.75rem;"><span style="font-size:1.8rem;">🎯</span><span>${esc(d.target_type || "Match").toUpperCase()}</span></div>`;

          const playBtn = clipUrl
            ? `<button class="qhist-det-btn" onclick="openDetectionModalById(${d.id}, 'clip')" title="Play 5s Video Clip">🎬 Play</button>`
            : "";

          return `
          <div class="qhist-det-card" id="det-card-${d.id}">
            <div class="qhist-det-media" onclick="openDetectionModalById(${d.id}, 'frame')">
              ${mediaThumb}
              <span class="qhist-det-badge-source ${d.source === "live" ? "badge-live" : "badge-stored"}">
                ${sourceLabel(d)}
              </span>
              <span class="qhist-det-badge-score" style="background:${scoreCol}; color:#000;">
                ${scorePercent}%
              </span>
              <span class="qhist-det-zoom-hint">🔍 Inspect</span>
            </div>
            <div class="qhist-det-body">
              <div class="qhist-det-time-row">
                <span class="qhist-det-time">${esc(d.detection_date || "")} ${esc(d.detection_time || "")}</span>
                <span class="qhist-det-offset">+${Number(d.timestamp_sec || 0).toFixed(2)}s</span>
              </div>
              <div class="qhist-det-video-row" title="${esc(d.video_name || (d.source === "live" ? "Live Stream Feed" : "Stored Clip"))}">
                ${d.source === "stored" && d.video_name ? `📹 ${esc(videoLabel(d.video_name))}` : "🔴 Camera Live Feed"}
              </div>
              ${
                d.plate_text || d.query_plate_text || q.query_plate_text
                  ? `
                <div class="qhist-det-plate-row">
                  <span class="badge ${d.plate_status === "verified" || (!d.plate_status && (d.plate_text || d.query_plate_text || q.query_plate_text)) ? "badge-success" : "badge-secondary"} font-mono">
                    🚘 ${esc(d.plate_text || d.query_plate_text || q.query_plate_text)} ${d.plate_status === "verified" ? "✓" : ""}
                  </span>
                </div>
              `
                  : ""
              }
              <div class="qhist-det-footer">
                <button class="qhist-det-btn" onclick="openDetectionModalById(${d.id}, 'frame')" title="Inspect Snapshot Frame">🖼 Frame</button>
                ${playBtn}
              </div>
            </div>
          </div>
        `;
        })
        .join("");

      contentHtml = `<div class="qhist-cards-grid">${gridItems}</div>`;
    } else {
      const detsSlice = dets.slice(0, limit);
      const tableRows = detsSlice
        .map((d) => {
          const frameUrl = getDetectionFrameUrl(d);
          const clipUrl = getDetectionClipUrl(d);
          const scorePercent =
            d.similarity_score != null
              ? (d.similarity_score * 100).toFixed(1)
              : "0.0";
          const scoreCol = getScoreColor(d.similarity_score || 0);

          const thumbCell = frameUrl
            ? `<img class="table-thumb-cell" src="${esc(frameUrl)}" alt="Thumb" loading="lazy" onclick="openDetectionModalById(${d.id}, 'frame')">`
            : `<div class="table-thumb-cell" style="display:flex;align-items:center;justify-content:center;font-size:0.65rem;color:#64748b;" onclick="openDetectionModalById(${d.id}, 'frame')">No Img</div>`;

          return `
          <tr>
            <td>${thumbCell}</td>
            <td><strong style="color:var(--accent-primary); font-family:var(--font-mono); font-size:0.80rem;">${esc(d.detection_date || "")} ${esc(d.detection_time || "")}</strong></td>
            <td>
              <span class="badge ${d.source === "live" ? "badge-live" : "badge-stored"}">
                ${sourceLabel(d)}
              </span>
            </td>
            <td><span class="search-summary-tag">${esc(d.target_type || "").toUpperCase()}</span></td>
            <td>
              <div style="display:flex; align-items:center; gap:8px;">
                <strong style="color:${scoreCol}; font-family:var(--font-mono); font-size:0.85rem;">${scorePercent}%</strong>
                <div style="width:45px; height:5px; background:rgba(255,255,255,0.1); border-radius:3px; overflow:hidden;">
                  <div style="width:${Math.min(100, Math.max(0, scorePercent))}%; height:100%; background:${scoreCol};"></div>
                </div>
              </div>
            </td>
            <td>
              ${d.source === "stored" && d.video_name ? `<span style="font-family:var(--font-mono); font-size:0.75rem; color:#94a3b8; display:block; max-width:140px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${esc(videoLabel(d.video_name))}">${esc(videoLabel(d.video_name))}</span>` : '<span style="font-size:0.75rem; color:#64748b;">Live Stream</span>'}
              <span style="color:var(--accent-cyan); font-family:var(--font-mono); font-size:0.72rem;">+${Number(d.timestamp_sec || 0).toFixed(2)}s</span>
            </td>
            <td>
              ${d.plate_text || d.query_plate_text || q.query_plate_text ? `<span class="badge ${d.plate_status === "verified" || (!d.plate_status && (d.plate_text || d.query_plate_text || q.query_plate_text)) ? "badge-success" : "badge-secondary"} font-mono">${esc(d.plate_text || d.query_plate_text || q.query_plate_text)}</span>` : '<span style="color:#64748b; font-size:0.75rem;">-</span>'}
            </td>
            <td>
              <div style="display:flex; gap:4px;">
                <button class="btn btn-outline btn-sm" style="padding:2px 6px; font-size:0.72rem;" onclick="openDetectionModalById(${d.id}, 'frame')" title="Inspect Snapshot Frame">🖼</button>
                ${clipUrl ? `<button class="btn btn-outline btn-sm" style="padding:2px 6px; font-size:0.72rem;" onclick="openDetectionModalById(${d.id}, 'clip')" title="Play Video Clip">🎬</button>` : ""}
              </div>
            </td>
          </tr>
        `;
        })
        .join("");

      contentHtml = `
        <div class="table-responsive">
          <table class="data-table">
            <thead>
              <tr>
                <th style="width:60px;">Evidence</th>
                <th>Event Date & Time</th>
                <th>Source</th>
                <th>Type</th>
                <th>Match Score</th>
                <th>Video / Offset</th>
                <th>Plate</th>
                <th style="width:90px;">Actions</th>
              </tr>
            </thead>
            <tbody>
              ${tableRows}
            </tbody>
          </table>
        </div>
      `;
    }

    let paginationBarHtml = "";
    if (dets.length > 6) {
      if (limit < dets.length) {
        paginationBarHtml = `
          <div class="qhist-pagination-bar">
            <button class="qhist-show-more-btn" onclick="toggleCardShowMore('${esc(qid)}', true)">
              Show More (${dets.length - limit} remaining) &#x25BC;
            </button>
          </div>
        `;
      } else {
        paginationBarHtml = `
          <div class="qhist-pagination-bar">
            <button class="qhist-show-more-btn" onclick="toggleCardShowMore('${esc(qid)}', false)">
              Show Less &#x25B2;
            </button>
          </div>
        `;
      }
    }

    renderedHtml += `
      <div class="card query-history-card ${isCollapsed ? "collapsed" : ""}" id="qhist-${esc(qid)}">
        <div class="qhist-header" onclick="toggleTargetCardCollapse('${esc(qid)}')">
          <div class="qhist-meta">
            <img class="qhist-thumb" src="${esc(q.image_url)}" alt="Query ${esc(qid)}" onerror="this.onerror=null; this.src='/static/img/placeholder.svg';">
            <div>
              <div class="qhist-title">
                <span class="search-qid">Query #${esc(qid)}: <strong>${esc(qName)}</strong></span>
                <span class="search-summary-tag">${esc(q.target_summary || "Target")}</span>
                <span class="qhist-count-badge">${q.total_matches} Sightings ${q.is_date_filtered ? `(${q.filter_from_date || "Start"} to ${q.filter_to_date || "Today"})` : ""}</span>
                <span class="badge badge-drive" title="Google Drive History Folder">📁 Drive: History/${esc(qName)}_${esc(qid)}/</span>
                <span class="qhist-collapse-indicator" title="Click to collapse / expand dossier">&#x25BC;</span>
              </div>
              <div class="qhist-subtitle">
                <span>Uploaded: <strong>${esc(q.uploaded_at || "N/A")}</strong></span>
                <span>Mode: <strong>${(q.mode || "both").toUpperCase()}</strong></span>
                <span>Stored Status: ${badgeHtml(q.stored_status)}</span>
                <span>Live Status: ${badgeHtml(q.live_status)}</span>
              </div>
              <div class="qhist-kpi-row">
                <div class="qhist-kpi-pill" title="Highest similarity confidence score achieved for this target">
                  <span>🎯 Top Score:</span>
                  <strong style="color:${getScoreColor(q.highest_score || 0)};">${highestScoreFormatted}</strong>
                </div>
                <div class="qhist-kpi-pill" title="Total matches captured across all sources">
                  <span>Matches:</span>
                  <strong>${q.total_matches}</strong>
                </div>
                <div class="qhist-kpi-pill" title="Live camera detections">
                  <span>🔴 Live:</span>
                  <strong>${q.live_matches}</strong>
                </div>
                <div class="qhist-kpi-pill" title="Google Drive historical archive detections">
                  <span>☁️ Stored:</span>
                  <strong>${q.stored_matches}</strong>
                </div>
                ${
                  q.first_seen || q.last_seen
                    ? `
                  <div class="qhist-kpi-pill" title="Detection time span">
                    <span>⏱ Span:</span>
                    <strong>${firstSeenFormatted} &rarr; ${lastSeenFormatted}</strong>
                  </div>
                `
                    : ""
                }
                ${
                  verifiedPlatesText
                    ? `
                  <div class="qhist-kpi-pill" title="Verified License Plates">
                    <span>🚘 Plates:</span>
                    <strong style="color:var(--accent-primary);">${esc(verifiedPlatesText)}</strong>
                  </div>
                `
                    : ""
                }
              </div>
              ${timelineStripHtml}
            </div>
          </div>
          <div class="qhist-actions" onclick="event.stopPropagation();">
            <button class="btn btn-outline btn-sm" title="Sync this query history to Google Drive" onclick="syncQueryHistoryToDrive('${esc(qid)}')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>
              Sync
            </button>
            <button class="btn btn-outline btn-sm" title="Export this query history to CSV" onclick="exportHistoryCSV('${esc(qid)}')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>
              CSV
            </button>
            <button class="btn btn-outline btn-sm" title="Toggle visibility of detections for this target" onclick="toggleTargetCardCollapse('${esc(qid)}')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
              ${isCollapsed ? "Expand" : "Collapse"} (${dets.length})
            </button>
            <button class="btn btn-outline btn-sm" title="Clear match detections for this query" onclick="clearSingleQueryHistory('${esc(qid)}')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/></svg>
              Clear Log
            </button>
            <button class="btn btn-danger btn-sm" title="Delete Search & History" onclick="deleteQuery('${esc(qid)}')">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/></svg>
              Delete
            </button>
          </div>
        </div>

        <div class="qhist-timeline-box" id="qhist-timeline-${esc(qid)}" style="display:${isCollapsed ? "none" : "block"};">
          <div class="qhist-controls-bar">
            <div class="qhist-filter-pills">
              <button class="qhist-filter-pill ${subFilter === "all" ? "active" : ""}" onclick="setQuerySubFilter('${esc(qid)}', 'all')">
                All Matches (${q.total_matches})
              </button>
              <button class="qhist-filter-pill ${subFilter === "live" ? "active" : ""}" onclick="setQuerySubFilter('${esc(qid)}', 'live')">
                🔴 Live Feed (${q.live_matches})
              </button>
              <button class="qhist-filter-pill ${subFilter === "stored" ? "active" : ""}" onclick="setQuerySubFilter('${esc(qid)}', 'stored')">
                ${q.mode === "manual" ? "📁 My Videos" : "☁️ Drive Archive"} (${q.stored_matches})
              </button>
            </div>
            <div class="qhist-view-toggles">
              <button class="qhist-view-btn ${viewMode === "grid" ? "active" : ""}" onclick="setQueryViewMode('${esc(qid)}', 'grid')" title="Visual Cards Grid View">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/></svg>
                Cards Grid
              </button>
              <button class="qhist-view-btn ${viewMode === "table" ? "active" : ""}" onclick="setQueryViewMode('${esc(qid)}', 'table')" title="Dense Data Table View">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18v18H3zM3 9h18M3 15h18M9 3v18"/></svg>
                Table View
              </button>
            </div>
          </div>

          ${contentHtml}
          ${paginationBarHtml}
        </div>
      </div>
    `;
  });

  container.innerHTML = renderedHtml;

  if (autoExpandQueryId) {
    setTimeout(() => {
      const card = document.getElementById(`qhist-${currentFilterQueryId}`);
      if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }, 150);
  }
}

function setQuerySubFilter(queryId, filterVal) {
  queryCardSubFilter[queryId] = filterVal;
  renderCachedQueryHistory();
}

function setQueryViewMode(queryId, mode) {
  queryCardViewMode[queryId] = mode;
  renderCachedQueryHistory();
}

function toggleCardShowMore(queryId, expand) {
  if (expand) {
    queryCardDisplayLimits[queryId] = 9999;
  } else {
    queryCardDisplayLimits[queryId] = 6;
  }
  renderCachedQueryHistory();
}

function toggleQHistTimeline(query_id) {
  toggleTargetCardCollapse(query_id);
}

async function loadGlobalMasterFeed(page = 1) {
  currentGlobalPage = page;
  const tbody = document.getElementById("globalMasterBody");
  if (tbody) {
    tbody.innerHTML =
      '<tr><td colspan="9" class="empty-cell">Loading detection history log...</td></tr>';
  }

  const params = new URLSearchParams();
  if (currentFilterFromDate) params.set("from_date", currentFilterFromDate);
  if (currentFilterToDate) params.set("to_date", currentFilterToDate);
  if (currentFilterQueryId) params.set("query_id", currentFilterQueryId);
  if (currentFilterSource) params.set("source", currentFilterSource);
  if (currentFilterType) params.set("target_type", currentFilterType);
  params.set("limit", "500");

  try {
    const res = await fetch(`/api/history?${params.toString()}`);
    globalDetectionsCache = await res.json();
    renderGlobalMasterFeed(currentGlobalPage);
  } catch (e) {
    if (tbody) {
      tbody.innerHTML =
        '<tr><td colspan="9" class="empty-cell">Failed to load detection history.</td></tr>';
    }
  }
}

function renderGlobalMasterFeed(page = 1) {
  currentGlobalPage = page;
  const tbody = document.getElementById("globalMasterBody");
  const paginationInfo = document.getElementById("globalFeedPaginationInfo");
  const btnPrev = document.getElementById("btnPrevPage");
  const btnNext = document.getElementById("btnNextPage");
  if (!tbody) return;

  let items = globalDetectionsCache || [];

  if (currentHistSearchTerm) {
    items = items.filter((d) => {
      const hay =
        `${d.id} ${d.query_id} ${d.query_name || ""} ${d.target_type || ""} ${d.source || ""} ${d.video_name || ""} ${d.plate_text || ""} ${d.query_plate_text || ""} ${d.detection_date || ""} ${d.detection_time || ""}`.toLowerCase();
      return hay.includes(currentHistSearchTerm);
    });
  }

  const totalItems = items.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / globalPageSize));
  if (currentGlobalPage > totalPages) currentGlobalPage = totalPages;
  if (currentGlobalPage < 1) currentGlobalPage = 1;

  if (paginationInfo) {
    if (totalItems === 0) {
      paginationInfo.innerText = "Showing 0 detections";
    } else {
      const startIdx = (currentGlobalPage - 1) * globalPageSize + 1;
      const endIdx = Math.min(totalItems, currentGlobalPage * globalPageSize);
      paginationInfo.innerText = `Showing ${startIdx}-${endIdx} of ${totalItems} detections (Page ${currentGlobalPage} of ${totalPages})`;
    }
  }

  if (btnPrev) btnPrev.disabled = currentGlobalPage <= 1;
  if (btnNext)
    btnNext.disabled = currentGlobalPage >= totalPages || totalItems === 0;

  if (totalItems === 0) {
    tbody.innerHTML =
      '<tr><td colspan="9" class="empty-cell">No detection records found matching the active filter.</td></tr>';
    return;
  }

  const pageItems = items.slice(
    (currentGlobalPage - 1) * globalPageSize,
    currentGlobalPage * globalPageSize,
  );

  tbody.innerHTML = pageItems
    .map((d) => {
      if (d.id != null) cachedDetectionsMap[d.id] = d;
      const frameUrl = getDetectionFrameUrl(d);
      const clipUrl = getDetectionClipUrl(d);
      const scoreVal =
        d.similarity_score != null
          ? (d.similarity_score * 100).toFixed(1)
          : "0.0";
      const scoreColor = getScoreColor(d.similarity_score || 0);

      const thumbHtml = frameUrl
        ? `<img class="table-thumb-cell" src="${esc(frameUrl)}" alt="Thumb" loading="lazy" onclick="openDetectionModalById(${d.id}, 'frame', globalDetectionsCache)">`
        : `<div class="table-thumb-cell" style="display:flex;align-items:center;justify-content:center;font-size:0.65rem;color:#64748b;" onclick="openDetectionModalById(${d.id}, 'frame', globalDetectionsCache)">No Img</div>`;

      const qThumbUrl = d.query_image_basename
        ? `/media/query/${esc(d.query_image_basename)}`
        : "";
      const qName = d.query_name || `Query #${d.query_id}`;

      return `
      <tr>
        <td>${thumbHtml}</td>
        <td>
          <div style="display:flex; align-items:center; gap:8px;">
            ${qThumbUrl ? `<img src="${esc(qThumbUrl)}" style="width:28px; height:28px; border-radius:4px; object-fit:cover; border:1px solid var(--border-color);">` : ""}
            <div>
              <strong style="color:#fff; font-size:0.82rem;">${esc(qName)}</strong>
              <div style="font-size:0.72rem; color:var(--text-secondary); font-family:var(--font-mono);">#${esc(d.query_id)}</div>
            </div>
          </div>
        </td>
        <td><span class="search-summary-tag">${esc(d.target_type || "").toUpperCase()}</span></td>
        <td>
          <span class="badge ${d.source === "live" ? "badge-live" : "badge-stored"}">
            ${sourceLabel(d)}
          </span>
        </td>
        <td>
          <div style="display:flex; align-items:center; gap:8px;">
            <strong style="color:${scoreColor}; font-family:var(--font-mono); font-size:0.85rem;">${scoreVal}%</strong>
            <div style="width:50px; height:6px; background:rgba(255,255,255,0.1); border-radius:3px; overflow:hidden;">
              <div style="width:${Math.min(100, Math.max(0, scoreVal))}%; height:100%; background:${scoreColor};"></div>
            </div>
          </div>
        </td>
        <td>
          <strong style="color:var(--accent-primary); font-family:var(--font-mono); font-size:0.80rem;">${esc(d.detection_date || "")}</strong>
          <span style="color:#cbd5e1; font-family:var(--font-mono); font-size:0.75rem; margin-left:4px;">${esc(d.detection_time || "")}</span>
        </td>
        <td>
          ${d.source === "stored" && d.video_name ? `<span style="font-family:var(--font-mono); font-size:0.75rem; color:#94a3b8; display:block; max-width:140px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${esc(videoLabel(d.video_name))}">${esc(videoLabel(d.video_name))}</span>` : '<span style="font-size:0.75rem; color:#64748b;">Live Camera</span>'}
          <span style="color:var(--accent-cyan); font-family:var(--font-mono); font-size:0.74rem;">+${Number(d.timestamp_sec || 0).toFixed(2)}s</span>
        </td>
        <td>
          ${d.plate_text || d.query_plate_text ? `<span class="badge ${d.plate_status === "verified" || (!d.plate_status && (d.plate_text || d.query_plate_text)) ? "badge-success" : "badge-secondary"} font-mono">${esc(d.plate_text || d.query_plate_text)}</span>` : '<span style="color:#64748b; font-size:0.75rem;">-</span>'}
        </td>
        <td>
          <div style="display:flex; gap:4px;">
            <button class="btn btn-outline btn-sm" style="padding:2px 6px; font-size:0.72rem;" onclick="openDetectionModalById(${d.id}, 'frame', globalDetectionsCache)" title="Inspect Snapshot Frame">🖼</button>
            ${clipUrl ? `<button class="btn btn-outline btn-sm" style="padding:2px 6px; font-size:0.72rem;" onclick="openDetectionModalById(${d.id}, 'clip', globalDetectionsCache)" title="Play Video Clip">🎬</button>` : ""}
          </div>
        </td>
      </tr>
    `;
    })
    .join("");
}

function changeGlobalPage(delta) {
  const newPage = currentGlobalPage + delta;
  renderGlobalMasterFeed(newPage);
}

async function refreshHistoryTables(scrollQuery = false) {
  refreshHistoryStats();
  if (currentHistoryView === "tables") {
    loadGlobalMasterFeed(currentGlobalPage || 1);
  } else {
    refreshQueryHistory(scrollQuery);
  }
}

// --------------------------------------------------------------------------
// Detection Media Lightbox Modal & Carousel
// --------------------------------------------------------------------------
function openDetectionModalById(id, initialTab = "frame", contextList = null) {
  const det = cachedDetectionsMap[id];
  if (!det) {
    showToast("Detection details not found.", "danger");
    return;
  }
  if (contextList && contextList.length > 0) {
    currentModalContextDetections = contextList;
    currentModalDetectionIndex = contextList.findIndex((d) => d.id === id);
  } else {
    const globalIdx = globalDetectionsCache.findIndex((d) => d.id === id);
    if (globalIdx !== -1) {
      currentModalContextDetections = globalDetectionsCache;
      currentModalDetectionIndex = globalIdx;
    } else {
      currentModalContextDetections = [det];
      currentModalDetectionIndex = 0;
    }
  }
  openDetectionModal(det, initialTab);
}

function navigateModalMatch(delta) {
  if (
    !currentModalContextDetections ||
    currentModalContextDetections.length === 0
  )
    return;
  const newIndex = currentModalDetectionIndex + delta;
  if (newIndex >= 0 && newIndex < currentModalContextDetections.length) {
    currentModalDetectionIndex = newIndex;
    const nextDet = currentModalContextDetections[newIndex];
    const clipBtn = document.getElementById("modalTabClipBtn");
    const isClipActive = clipBtn && clipBtn.classList.contains("active");
    openDetectionModal(nextDet, isClipActive ? "clip" : "frame");
  }
}

function openDetectionModal(det, initialTab = "frame") {
  const modal = document.getElementById("detectionModal");
  if (!modal || !det) return;

  const srcBadge = document.getElementById("modalSourceBadge");
  const title = document.getElementById("modalTitle");
  const score = document.getElementById("modalScore");
  const qVal = document.getElementById("modalQueryVal");
  const typeVal = document.getElementById("modalTypeVal");
  const timeVal = document.getElementById("modalTimeVal");
  const videoVal = document.getElementById("modalVideoVal");
  const offsetVal = document.getElementById("modalOffsetVal");
  const plateRow = document.getElementById("modalPlateRow");
  const plateVal = document.getElementById("modalPlateVal");
  const frameImg = document.getElementById("modalFrameImg");
  const clipPlayer = document.getElementById("modalClipPlayer");
  const clipIframe = document.getElementById("modalClipIframe");
  const dlBtn = document.getElementById("modalDownloadFrameBtn");
  const driveBtn = document.getElementById("modalDriveLinkBtn");

  // Modal carousel navigation controls
  const prevBtn = document.getElementById("modalPrevBtn");
  const nextBtn = document.getElementById("modalNextBtn");
  const counterEl = document.getElementById("modalCounter");

  if (
    currentModalContextDetections &&
    currentModalContextDetections.length > 1
  ) {
    if (prevBtn) prevBtn.disabled = currentModalDetectionIndex <= 0;
    if (nextBtn)
      nextBtn.disabled =
        currentModalDetectionIndex >= currentModalContextDetections.length - 1;
    if (counterEl) {
      counterEl.innerText = `Evidence ${currentModalDetectionIndex + 1} of ${currentModalContextDetections.length}`;
      counterEl.style.display = "inline-block";
    }
  } else {
    if (prevBtn) prevBtn.disabled = true;
    if (nextBtn) nextBtn.disabled = true;
    if (counterEl) counterEl.style.display = "none";
  }

  if (srcBadge) {
    srcBadge.textContent =
      det.source === "live"
        ? "🔴 LIVE CAMERA"
        : isMyVideo(det.video_name)
          ? "📁 MY VIDEOS"
          : "☁️ GOOGLE DRIVE ARCHIVE";
    srcBadge.className =
      "det-modal-badge " +
      (det.source === "live" ? "badge-live" : "badge-stored");
  }

  if (title) {
    title.textContent = `Detection Match - ${det.query_name || "Query #" + det.query_id}`;
  }

  if (score) {
    score.textContent =
      det.similarity_score != null
        ? `${(det.similarity_score * 100).toFixed(1)}%`
        : "N/A";
    score.style.color = getScoreColor(det.similarity_score || 0);
  }

  if (qVal) {
    qVal.textContent = `#${det.query_id} ${det.query_name ? "(" + det.query_name + ")" : ""}`;
  }

  if (typeVal) {
    typeVal.textContent = (det.target_type || "Unknown").toUpperCase();
  }

  if (timeVal) {
    timeVal.textContent =
      `${det.detection_date || ""} ${det.detection_time || ""}`.trim() || "N/A";
  }

  if (videoVal) {
    videoVal.textContent =
      det.source === "stored" && det.video_name
        ? videoLabel(det.video_name)
        : det.source === "live"
          ? "CSI / RTSP Live Camera Stream"
          : "-";
  }

  if (offsetVal) {
    offsetVal.textContent =
      det.timestamp_sec != null
        ? `+${Number(det.timestamp_sec).toFixed(2)}s`
        : "+0.00s";
  }

  if (plateRow && plateVal) {
    const plateToShow = det.plate_text || det.query_plate_text;
    if (plateToShow) {
      plateRow.style.display = "flex";
      const isVerified = det.plate_status === "verified";
      plateVal.innerHTML = `<span class="badge ${isVerified ? "badge-success" : "badge-secondary"} font-mono">🚘 ${esc(plateToShow)} ${isVerified ? "(Verified ✓)" : ""}</span>`;
    } else {
      plateRow.style.display = "none";
    }
  }

  const frameUrl = getDetectionFrameUrl(det);
  if (frameImg) {
    frameImg.src = frameUrl || "";
  }
  if (dlBtn) {
    if (frameUrl) {
      dlBtn.style.display = "inline-flex";
      dlBtn.href = frameUrl;
    } else {
      dlBtn.style.display = "none";
    }
  }

  const clipUrl = getDetectionClipUrl(det);
  const isDirectUrl =
    clipUrl &&
    (clipUrl.startsWith("http://") || clipUrl.startsWith("https://"));
  const isCloudPreview =
    isDirectUrl &&
    (clipUrl.includes("/preview") || clipUrl.includes("drive.google.com"));

  if (isCloudPreview) {
    if (clipPlayer) {
      clipPlayer.style.display = "none";
      clipPlayer.src = "";
    }
    if (clipIframe) {
      clipIframe.style.display = "block";
      clipIframe.src = clipUrl;
    }
    if (driveBtn) {
      driveBtn.style.display = "inline-flex";
      driveBtn.href = clipUrl.replace("/preview", "/view");
    }
  } else if (clipUrl) {
    if (clipIframe) {
      clipIframe.style.display = "none";
      clipIframe.src = "";
    }
    if (clipPlayer) {
      clipPlayer.style.display = "block";
      clipPlayer.src = clipUrl;
    }
    if (driveBtn) driveBtn.style.display = "none";
  } else {
    if (clipPlayer) {
      clipPlayer.style.display = "none";
      clipPlayer.src = "";
    }
    if (clipIframe) {
      clipIframe.style.display = "none";
      clipIframe.src = "";
    }
    if (driveBtn) driveBtn.style.display = "none";
  }

  switchModalMediaTab(initialTab === "clip" && clipUrl ? "clip" : "frame");

  modal.style.display = "flex";
}

function closeDetectionModal() {
  const modal = document.getElementById("detectionModal");
  if (modal) modal.style.display = "none";
  const player = document.getElementById("modalClipPlayer");
  if (player) {
    player.pause();
    player.src = "";
  }
  const iframe = document.getElementById("modalClipIframe");
  if (iframe) iframe.src = "";
}

function switchModalMediaTab(tab) {
  const frameBtn = document.getElementById("modalTabFrameBtn");
  const clipBtn = document.getElementById("modalTabClipBtn");
  const frameView = document.getElementById("modalFrameView");
  const clipView = document.getElementById("modalClipView");

  if (tab === "clip") {
    if (clipBtn) clipBtn.classList.add("active");
    if (frameBtn) frameBtn.classList.remove("active");
    if (clipView) clipView.style.display = "block";
    if (frameView) frameView.style.display = "none";
    const player = document.getElementById("modalClipPlayer");
    if (player && player.src) player.play().catch(() => {});
  } else {
    if (frameBtn) frameBtn.classList.add("active");
    if (clipBtn) clipBtn.classList.remove("active");
    if (frameView) frameView.style.display = "block";
    if (clipView) clipView.style.display = "none";
    const player = document.getElementById("modalClipPlayer");
    if (player) player.pause();
  }
}

function handleModalBackdropClick(event) {
  if (event.target && event.target.id === "detectionModal") {
    closeDetectionModal();
  }
}

window.addEventListener("keydown", (e) => {
  const modal = document.getElementById("detectionModal");
  if (modal && modal.style.display === "flex") {
    if (e.key === "Escape") {
      closeDetectionModal();
    } else if (e.key === "ArrowLeft") {
      navigateModalMatch(-1);
    } else if (e.key === "ArrowRight") {
      navigateModalMatch(1);
    }
  }
});

// --------------------------------------------------------------------------
// CSV Export & Single Query History Operations
// --------------------------------------------------------------------------
async function exportHistoryCSV(targetQid = null) {
  const params = new URLSearchParams();
  if (currentFilterFromDate) params.set("from_date", currentFilterFromDate);
  if (currentFilterToDate) params.set("to_date", currentFilterToDate);
  const qid = targetQid || currentFilterQueryId;
  if (qid) params.set("query_id", qid);
  if (currentFilterSource) params.set("source", currentFilterSource);
  if (currentFilterType) params.set("target_type", currentFilterType);
  params.set("limit", "2000");

  try {
    showToast("Generating CSV detection history export...", "info");
    const res = await fetch(`/api/history?${params.toString()}`);
    const rows = await res.json();
    if (!rows || rows.length === 0) {
      showToast(
        "No detection records to export for the current filter.",
        "info",
      );
      return;
    }

    const headers = [
      "Detection ID",
      "Query ID",
      "Query Name",
      "Target Type",
      "Source",
      "Match Confidence (%)",
      "Date",
      "Time",
      "Video Name",
      "Timestamp Offset (s)",
      "Plate Text",
      "Plate Status",
      "Frame URL",
      "Clip URL",
    ];

    const escapeCsv = (val) => {
      if (val == null) return '""';
      const str = String(val).replace(/"/g, '""');
      return `"${str}"`;
    };

    const csvLines = [headers.join(",")];
    rows.forEach((d) => {
      const score =
        d.similarity_score != null ? (d.similarity_score * 100).toFixed(1) : "";
      const frameUrl = getDetectionFrameUrl(d);
      const clipUrl = getDetectionClipUrl(d);
      const row = [
        escapeCsv(d.id),
        escapeCsv(d.query_id),
        escapeCsv(d.query_name || ""),
        escapeCsv(d.target_type || ""),
        escapeCsv(d.source || ""),
        escapeCsv(score),
        escapeCsv(d.detection_date || ""),
        escapeCsv(d.detection_time || ""),
        escapeCsv(d.video_name || ""),
        escapeCsv(d.timestamp_sec || 0),
        escapeCsv(d.plate_text || d.query_plate_text || ""),
        escapeCsv(d.plate_status || ""),
        escapeCsv(frameUrl ? window.location.origin + frameUrl : ""),
        escapeCsv(
          clipUrl
            ? clipUrl.startsWith("http")
              ? clipUrl
              : window.location.origin + clipUrl
            : "",
        ),
      ];
      csvLines.push(row.join(","));
    });

    const csvContent =
      "data:text/csv;charset=utf-8," + encodeURIComponent(csvLines.join("\n"));
    const link = document.createElement("a");
    link.setAttribute("href", csvContent);
    const dateStr = formatLocalDateISO(new Date());
    link.setAttribute("download", `visual_search_detections_${dateStr}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    showToast(`Exported ${rows.length} detection records to CSV.`, "success");
  } catch (e) {
    showToast("Failed to export detection records: " + e.message, "danger");
  }
}

async function clearSingleQueryHistory(queryId) {
  if (
    !confirm(
      `Clear all detection history for Query #${queryId}? This will delete all recorded matches, frames, and video clips for this search target.`,
    )
  ) {
    return;
  }
  try {
    const res = await fetch(
      `/api/query/${encodeURIComponent(queryId)}/history/clear`,
      { method: "POST" },
    );
    const data = await res.json();
    if (data.ok) {
      showToast(`Detection history cleared for Query #${queryId}.`, "success");
      refreshHistoryTables();
      refreshSystemHUD();
    } else {
      showToast(
        "Failed to clear history: " + (data.error || "Server error"),
        "danger",
      );
    }
  } catch (e) {
    showToast("Error clearing query detection history.", "danger");
  }
}

async function clearDetectionsHistory(source) {
  if (
    !confirm(
      `Clear all ${source} match detection history? This deletes the saved frames and video clips.`,
    )
  ) {
    return;
  }
  try {
    const res = await fetch("/history/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source }),
    });
    const data = await res.json();
    if (data.ok) {
      showToast(`${source.toUpperCase()} history cleared.`, "success");
      refreshHistoryTables();
      refreshSystemHUD();
    }
  } catch (e) {
    showToast("Failed to clear history.", "danger");
  }
}

// --------------------------------------------------------------------------
// Google Drive Cloud Recordings & History Sync
// --------------------------------------------------------------------------
async function syncDriveRecordings() {
  const btn = document.getElementById("btnSyncDriveVideos");
  if (btn) btn.disabled = true;
  showToast(
    "Scanning all dates/hours in Google Drive for cloud recordings...",
    "info",
  );

  try {
    const res = await fetch("/api/gdrive/sync_recordings", { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      const datesCount = (data.dates || []).length;
      showToast(
        `Drive Discovery: Synced ${data.total_drive_recordings} cloud recordings across ${datesCount} dates!`,
        "success",
      );
      addNotification({
        title: "☁️ Google Drive Archive Discovered",
        message: `Registered ${data.total_drive_recordings} CCTV video recordings across ${datesCount} dates in Google Drive archive.`,
        type: "success",
      });
      refreshHistoryTables();
      refreshSystemHUD();
    } else {
      showToast(
        "Drive sync failed: " + (data.error || "Check Drive setup"),
        "danger",
      );
    }
  } catch (e) {
    showToast("Error syncing Drive recordings: " + e.message, "danger");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function syncAllHistoryToDrive() {
  const btn = document.getElementById("btnSyncDrive");
  if (btn) btn.disabled = true;
  showToast(
    "Synchronizing all query history records to Google Drive / History /...",
    "info",
  );

  try {
    const res = await fetch("/api/history/sync_drive", { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      showToast(
        `Google Drive Sync Complete! (${data.synced_count} queries saved to Drive)`,
        "success",
      );
      addNotification({
        title: "☁️ Google Drive History Synced",
        message: `Saved ${data.synced_count} query history reports and match evidence to Google Drive / History / folder.`,
        type: "success",
      });
      refreshHistoryTables();
    } else {
      showToast(
        "Google Drive sync failed: " +
          (data.error || "Check Drive configuration"),
        "danger",
      );
    }
  } catch (e) {
    showToast("Error syncing to Google Drive: " + e.message, "danger");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function syncQueryHistoryToDrive(queryId) {
  showToast(`Syncing Query #${queryId} history to Google Drive...`, "info");
  try {
    const res = await fetch(`/api/query/${queryId}/sync_drive`, {
      method: "POST",
    });
    const data = await res.json();
    if (data.ok) {
      showToast(
        `Query #${queryId} saved to Google Drive (${data.folder_name}/)!`,
        "success",
      );
      addNotification({
        title: "☁️ Query Synced to Drive",
        message: `Query #${queryId} history report and media saved to Drive folder "${data.folder_name}".`,
        type: "info",
        query_id: queryId,
      });
      refreshHistoryTables();
    } else {
      showToast("Drive sync error: " + (data.error || "Failed"), "danger");
    }
  } catch (e) {
    showToast("Failed to sync query history to Google Drive.", "danger");
  }
}

async function refreshSystemHUD() {
  try {
    const res = await fetch("/api/system/status");
    const data = await res.json();

    const elTotalQueries = document.getElementById("hudTotalQueries");
    if (elTotalQueries) elTotalQueries.innerText = data.total_queries || 0;

    const elPersonSearches = document.getElementById("hudPersonSearches");
    if (elPersonSearches)
      elPersonSearches.innerText = data.person_searches || 0;

    const elVehicleSearches = document.getElementById("hudVehicleSearches");
    if (elVehicleSearches)
      elVehicleSearches.innerText = data.vehicle_searches || 0;

    const elActiveSearches = document.getElementById("hudActiveSearches");
    if (elActiveSearches)
      elActiveSearches.innerText = data.active_live_searches || 0;

    const totalMatches =
      data.total_matches !== undefined
        ? data.total_matches
        : (data.total_live_matches || 0) + (data.total_stored_matches || 0);
    const elTotalMatches = document.getElementById("hudTotalMatches");
    if (elTotalMatches) elTotalMatches.innerText = totalMatches;

    const elPersonFindings = document.getElementById("hudPersonFindings");
    if (elPersonFindings)
      elPersonFindings.innerText = data.person_findings || 0;

    const elVehicleFindings = document.getElementById("hudVehicleFindings");
    if (elVehicleFindings)
      elVehicleFindings.innerText = data.vehicle_findings || 0;

    const elLiveMatches = document.getElementById("hudLiveMatches");
    if (elLiveMatches) elLiveMatches.innerText = data.total_live_matches || 0;

    const elLivePersonFindings = document.getElementById(
      "hudLivePersonFindings",
    );
    if (elLivePersonFindings)
      elLivePersonFindings.innerText = data.live_person_findings || 0;

    const elLiveVehicleFindings = document.getElementById(
      "hudLiveVehicleFindings",
    );
    if (elLiveVehicleFindings)
      elLiveVehicleFindings.innerText = data.live_vehicle_findings || 0;

    const elStoredMatches = document.getElementById("hudStoredMatches");
    if (elStoredMatches)
      elStoredMatches.innerText = data.total_stored_matches || 0;

    const elStoredMatchesCard = document.getElementById("hudStoredMatchesCard");
    if (elStoredMatchesCard)
      elStoredMatchesCard.innerText = data.total_stored_matches || 0;

    const elStoredPersonFindings = document.getElementById(
      "hudStoredPersonFindings",
    );
    if (elStoredPersonFindings)
      elStoredPersonFindings.innerText = data.stored_person_findings || 0;

    const elStoredVehicleFindings = document.getElementById(
      "hudStoredVehicleFindings",
    );
    if (elStoredVehicleFindings)
      elStoredVehicleFindings.innerText = data.stored_vehicle_findings || 0;

    const elLiveMatchesCard = document.getElementById("hudLiveMatchesCard");
    if (elLiveMatchesCard)
      elLiveMatchesCard.innerText = data.total_live_matches || 0;

    const elIndexSize = document.getElementById("hudIndexSize");
    if (elIndexSize)
      elIndexSize.innerText = Number(
        data.indexed_vectors || 0,
      ).toLocaleString();

    const elPersonVectors = document.getElementById("hudPersonVectors");
    if (elPersonVectors)
      elPersonVectors.innerText = Number(
        data.person_vectors || 0,
      ).toLocaleString();

    const elVehicleVectors = document.getElementById("hudVehicleVectors");
    if (elVehicleVectors)
      elVehicleVectors.innerText = Number(
        data.vehicle_vectors || 0,
      ).toLocaleString();

    const elTotalRecordings = document.getElementById("hudTotalRecordings");
    if (elTotalRecordings)
      elTotalRecordings.innerText = data.total_recordings || 0;

    const elUploadedRecordings = document.getElementById(
      "hudUploadedRecordings",
    );
    if (elUploadedRecordings)
      elUploadedRecordings.innerText = data.uploaded_recordings || 0;

    if (data.gdrive_url) {
      ["hudGdriveCardLink", "gdriveIconLink", "gdriveHeaderLink"].forEach(
        (id) => {
          const elLink = document.getElementById(id);
          if (elLink) elLink.href = data.gdrive_url;
        },
      );
    }

    const elCameraState = document.getElementById("hudCameraState");
    if (elCameraState)
      elCameraState.innerText = data.camera_running ? "Active" : "Offline";
  } catch (e) {}
}

// --------------------------------------------------------------------------
// Stream Heartbeat & Periodic Polling
// --------------------------------------------------------------------------
setInterval(() => {
  const mainImg = document.getElementById("mainLiveStream");
  const statusFooter = document.getElementById("streamStatusText");
  if (mainImg && statusFooter) {
    statusFooter.innerText =
      mainImg.complete && mainImg.naturalWidth > 0
        ? "Live video stream connected and active."
        : "Waiting for camera frames...";
  }
}, 2000);

// Initialize on page load
document.addEventListener("DOMContentLoaded", () => {
  // Ensure all nav-tab buttons have click listeners attached
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      const targetTab = btn.getAttribute("data-tab");
      if (targetTab) switchTab(targetTab);
    });
  });

  refreshCameraStatus();
  setInterval(refreshCameraStatus, 5000);
  loadExistingQueries();
  refreshHistoryTables();
  refreshSystemHUD();
  setInterval(refreshSystemHUD, 4000);
});
