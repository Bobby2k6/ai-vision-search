// "My Videos": upload footage from this computer and choose, by file name, which of it to search.
// The same list is shown in the Home form and in the Search form; both share one selection.
const MyVideos = (() => {
  const API = "/api/manual-videos";
  const EXTENSIONS = ".mp4,.avi,.mov,.mkv,.m4v,.webm,.wmv,.mpg,.mpeg,.ts,.3gp";
  const panels = []; // { root, radioName, filter, list }
  const selected = new Set();
  const selectWhenReady = new Set(); // uploaded on this page: ticked as soon as they can be searched
  let videos = [];
  let uploads = []; // { name, percent } still being sent
  let loadError = "";
  let timer = null;

  const isVisible = (p) =>
    document.querySelector(`input[name="${p.radioName}"]:checked`)?.value ===
    "manual";

  function sizeText(bytes) {
    const mb = bytes / (1024 * 1024);
    return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`;
  }

  function statusHtml(v) {
    if (v.status === "ready") {
      return `<span class="mv-status mv-ready">Ready</span>${v.note ? `<span class="mv-note">${esc(v.note)}</span>` : ""}`;
    }
    if (v.status === "indexing") {
      return `<span class="mv-status mv-busy">${esc(v.note)} ${v.percent}%</span>`;
    }
    if (v.status === "failed") {
      return `<span class="mv-status mv-failed">Failed: ${esc(v.note)}</span>
        <button type="button" class="btn btn-outline btn-sm" data-action="retry">Retry</button>`;
    }
    return '<span class="mv-status mv-busy">Waiting to be indexed</span>';
  }

  function render() {
    panels.forEach((p) => {
      const wanted = p.filter.value.trim().toLowerCase();
      const shown = videos.filter((v) => v.name.toLowerCase().includes(wanted));
      const sending = uploads
        .map(
          (u) => `<div class="mv-row"><span class="mv-name">${esc(u.name)}</span>
            <span class="mv-status mv-busy">Uploading ${u.percent}%</span></div>`,
        )
        .join("");
      const rows = shown
        .map(
          (v) => `<div class="mv-row" data-name="${esc(v.name)}">
            <label class="mv-name" title="${esc(v.name)}">
              <input type="checkbox" ${selected.has(v.name) ? "checked" : ""} ${v.status === "ready" ? "" : "disabled"}>
              <span>${esc(v.name)}</span>
            </label>
            <span class="mv-size">${sizeText(v.size)}</span>
            ${statusHtml(v)}
            <button type="button" class="btn btn-danger btn-sm" data-action="delete">Delete</button>
          </div>`,
        )
        .join("");
      let empty = "";
      if (loadError) empty = `<div class="mv-empty">${esc(loadError)}</div>`;
      else if (!rows && !sending)
        empty = `<div class="mv-empty">${videos.length ? "No video has this name." : "No videos yet. Upload one, or copy videos into the manual_uploads folder."}</div>`;
      p.list.innerHTML = sending + rows + empty;
      p.count.innerText = selected.size
        ? `${selected.size} video${selected.size > 1 ? "s" : ""} selected`
        : "";
    });
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const res = await fetch(API);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      videos = data.videos;
      loadError = "";
      const ready = new Set(
        videos.filter((v) => v.status === "ready").map((v) => v.name),
      );
      selected.forEach((n) => ready.has(n) || selected.delete(n));
      selectWhenReady.forEach((n) => {
        if (!ready.has(n)) return;
        selected.add(n);
        selectWhenReady.delete(n);
        showToast(`"${n}" is ready to search.`, "success");
      });
    } catch (e) {
      loadError = `Could not load your videos: ${e.message}`;
    }
    render();
    if (panels.some(isVisible) || selectWhenReady.size) {
      const working = videos.some((v) => !["ready", "failed"].includes(v.status));
      timer = setTimeout(refresh, working ? 2000 : 8000);
    }
  }

  function send(file) {
    return new Promise((resolve) => {
      const entry = { name: file.name, percent: 0 };
      uploads.push(entry);
      render();
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API}?name=${encodeURIComponent(file.name)}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.upload.onprogress = (e) => {
        const percent = e.lengthComputable
          ? Math.floor((100 * e.loaded) / e.total)
          : 0;
        if (percent === entry.percent) return;
        entry.percent = percent;
        render();
      };
      xhr.onloadend = () => {
        let data = {};
        try {
          data = JSON.parse(xhr.responseText);
        } catch (e) {}
        if (data.ok) {
          selectWhenReady.add(data.name);
          showToast(`"${data.name}" uploaded. Indexing starts now.`, "success");
        } else {
          showToast(
            `"${file.name}" was not uploaded: ${data.error || "the connection was lost"}`,
            "danger",
          );
        }
        uploads = uploads.filter((u) => u !== entry);
        resolve();
      };
      xhr.send(file);
    });
  }

  async function upload(files) {
    for (const file of files) {
      await send(file);
      await refresh();
    }
  }

  async function act(action, name) {
    if (
      action === "delete" &&
      !confirm(
        `Delete "${name}" from My Videos?\n\nThe file in the manual_uploads folder is deleted too. Results already found stay in the history.`,
      )
    )
      return;
    try {
      const res = await fetch(`${API}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!data.ok) showToast(data.error || "That did not work.", "danger");
    } catch (e) {
      showToast("That did not work: " + e.message, "danger");
    }
    refresh();
  }

  function addPanel(panelId, radioName) {
    const root = document.getElementById(panelId);
    if (!root) return;
    root.innerHTML = `
      <div class="mv-toolbar">
        <button type="button" class="btn btn-secondary btn-sm mv-upload">+ Upload video</button>
        <input type="file" class="mv-file" accept="video/*,${EXTENSIONS}" multiple hidden>
        <input type="text" class="form-input mv-filter" placeholder="Filter by file name" aria-label="Filter by file name">
        <span class="mv-count"></span>
      </div>
      <div class="mv-list"></div>
      <div class="filter-hint mv-hint">Tick the videos to search, then start the search with a photo, a number plate or both. New videos are indexed first; long ones take a while.</div>`;
    const panel = {
      root,
      radioName,
      filter: root.querySelector(".mv-filter"),
      list: root.querySelector(".mv-list"),
      count: root.querySelector(".mv-count"),
    };
    panels.push(panel);

    const fileInput = root.querySelector(".mv-file");
    root
      .querySelector(".mv-upload")
      .addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      const files = Array.from(fileInput.files);
      fileInput.value = "";
      upload(files);
    });
    panel.filter.addEventListener("input", render);
    panel.filter.addEventListener("keydown", (e) => {
      if (e.key === "Enter") e.preventDefault(); // do not start the search
    });
    panel.list.addEventListener("change", (e) => {
      const name = e.target.closest(".mv-row")?.dataset.name;
      if (!name) return;
      if (e.target.checked) selected.add(name);
      else selected.delete(name);
      render();
    });
    panel.list.addEventListener("click", (e) => {
      const action = e.target.dataset.action;
      if (action) act(action, e.target.closest(".mv-row").dataset.name);
    });

    const update = () => {
      root.style.display = isVisible(panel) ? "block" : "none";
      if (isVisible(panel)) refresh();
    };
    document
      .querySelectorAll(`input[name="${radioName}"]`)
      .forEach((r) => r.addEventListener("change", update));
    update();
  }

  addPanel("homeMyVideos", "home_search_source");
  addPanel("searchMyVideos", "search_source");

  return { selected: () => Array.from(selected) };
})();
