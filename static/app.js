/* Amrabad Tiger Reserve - File Management System (front end) */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ICON = { photos: "📷", plans: "🗺️", ppts: "📊", notes: "📝", other: "📁" };
  const COLOR = k => `var(--${["photos", "plans", "ppts", "notes"].includes(k) ? k : "other"})`;
  const state = { me: null, summary: null, view: "list" };

  // ---------- helpers ----------
  async function api(path, opts = {}) {
    const res = await fetch(path, {
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch", "Content-Type": "application/json" },
      ...opts,
    });
    if (res.status === 401 && !path.endsWith("/login")) { showLogin(); throw new Error("login"); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { status: res.status });
    return data;
  }
  const size = b => b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(0) + " KB" : b < 1073741824 ? (b / 1048576).toFixed(1) + " MB" : (b / 1073741824).toFixed(2) + " GB";
  const date = t => new Date(t * 1000).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  const catLabel = k => (state.summary?.categories.find(c => c.key === k) || {}).label || k;
  const parseHash = () => {
    const [p, qs] = location.hash.slice(1).split("?");
    return { parts: (p || "/").split("/").filter(Boolean).map(decodeURIComponent), qs: new URLSearchParams(qs || "") };
  };

  // ---------- auth ----------
  function showLogin() {
    $("#app").classList.add("hidden");
    $("#login").classList.remove("hidden");
    $("#loginForm [name=username]").focus();
  }
  $("#loginForm").addEventListener("submit", async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    $("#loginError").textContent = "";
    try {
      await api("/api/login", { method: "POST", body: JSON.stringify({ username: f.get("username"), password: f.get("password") }) });
      e.target.reset();
      start();
    } catch (err) { $("#loginError").textContent = err.message; }
  });
  $("#logoutBtn").onclick = async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); location.hash = ""; showLogin(); };

  async function start() {
    try { state.me = await api("/api/me"); } catch { return; }
    $("#login").classList.add("hidden");
    $("#app").classList.remove("hidden");
    $("#userName").textContent = state.me.user + (state.me.role === "admin" ? " (admin)" : "");
    await loadSummary();
    route();
  }

  async function loadSummary() {
    state.summary = await api("/api/summary");
    renderNav();
  }

  // ---------- nav ----------
  function renderNav() {
    const s = state.summary, cur = location.hash || "#/";
    const link = (href, label, extra = "") => `<a href="${href}" class="${cur === href || (href !== "#/" && cur.startsWith(href)) ? "active" : ""}">${label}${extra}</a>`;
    let h = link("#/", "🏠 &nbsp;Dashboard");
    h += `<div class="sec">Sections</div>`;
    for (const c of s.categories) {
      if (c.key === "other" && !c.count) continue;
      h += link(`#/cat/${c.key}`, `<span class="dot" style="background:${COLOR(c.key)}"></span>${esc(c.label)}`, `<span class="n">${c.count}</span>`);
    }
    h += `<div class="sec">Server folders</div>`;
    for (const r of s.roots) h += link(`#/browse/${r.index}/`, `📂 &nbsp;${esc(r.name)}`);
    if (state.me.role === "admin") { h += `<div class="sec">Admin</div>` + link("#/admin", "⚙️ &nbsp;Index & activity"); }
    $("#nav").innerHTML = h;
    const sc = s.scan;
    $("#scanInfo").innerHTML = sc.running ? "Indexing files…" :
      (sc.error ? `<span class="warn">⚠ ${esc(sc.error)}</span><br>` : "") +
      (sc.last ? `Index updated ${new Date(sc.last * 1000).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}` : "Index not built yet");
  }

  // ---------- routing ----------
  window.addEventListener("hashchange", route);
  function route() {
    if (!state.me) return;
    $("#sidebar").classList.remove("open");
    renderNav();
    const { parts, qs } = parseHash();
    $("#q").value = parts[0] === "search" ? qs.get("q") || "" : "";
    if (parts[0] === "cat") return renderList({ category: parts[1], qs });
    if (parts[0] === "search") return renderList({ q: qs.get("q") || "", category: qs.get("category") || "", qs, search: true });
    if (parts[0] === "browse") return renderBrowse(+parts[1] || 0, parts.slice(2).join("/"));
    if (parts[0] === "admin") return renderAdmin();
    renderHome();
  }
  $("#searchForm").addEventListener("submit", e => {
    e.preventDefault();
    const q = $("#q").value.trim();
    const { parts } = parseHash();
    const cat = parts[0] === "cat" ? parts[1] : "";
    location.hash = q ? `#/search?q=${encodeURIComponent(q)}${cat ? "&category=" + cat : ""}` : "#/";
  });
  // ---------- advanced search ----------
  const adv = $("#advPanel");
  function fillAdv() {
    const { parts, qs } = parseHash();
    const sec = state.summary.categories.map(c => `<option value="${c.key}">${esc(c.label)}</option>`).join("");
    $("#advCat").innerHTML = `<option value="">All sections</option>${sec}`;
    $("#advYear").innerHTML = `<option value="">All years</option>` + state.summary.years.map(y => `<option>${y}</option>`).join("");
    const cur = parts[0] === "search" ? qs : new URLSearchParams();
    adv.q.value = parts[0] === "search" ? (qs.get("q") || "") : $("#q").value;
    for (const k of ["mode", "in", "type", "category", "year", "folder"]) adv[k].value = cur.get(k) || "";
    if (!adv.mode.value) adv.mode.value = "all";
    if (!adv.in.value) adv.in.value = "all";
    if (parts[0] === "cat" && !cur.get("category")) adv.category.value = parts[1];
  }
  const toggleAdv = open => {
    open = open ?? adv.classList.contains("hidden");
    if (open) fillAdv();
    adv.classList.toggle("hidden", !open);
    $("#advBtn").setAttribute("aria-expanded", open);
    if (open) adv.q.focus();
  };
  $("#advBtn").onclick = () => toggleAdv();
  $("#advClear").onclick = () => { adv.reset(); adv.mode.value = "all"; adv.in.value = "all"; };
  adv.addEventListener("submit", e => {
    e.preventDefault();
    const p = new URLSearchParams();
    for (const k of ["q", "mode", "in", "type", "category", "year", "folder"]) {
      const v = (adv[k].value || "").trim();
      if (v && !(k === "mode" && v === "all") && !(k === "in" && v === "all")) p.set(k, v);
    }
    toggleAdv(false);
    location.hash = "#/search?" + p;
  });
  document.addEventListener("click", e => {
    if (!adv.classList.contains("hidden") && !adv.contains(e.target) && e.target.id !== "advBtn") toggleAdv(false);
  });
  $("#menuBtn").onclick = () => $("#sidebar").classList.toggle("open");

  // ---------- views ----------
  function renderHome() {
    const s = state.summary;
    const total = s.categories.reduce((a, c) => a + c.count, 0);
    let h = `<div class="hero"><h2>Welcome, ${esc(state.me.user)}</h2>
      <p>${total.toLocaleString("en-IN")} files indexed from the Amrabad Tiger Reserve file server. Search above or open a section below.</p></div>
      <div class="cats">`;
    for (const c of s.categories) {
      if (c.key === "other" && !c.count) continue;
      h += `<div class="cat" style="--c:${COLOR(c.key)}" data-href="#/cat/${c.key}">
        <div class="ic">${ICON[c.key] || "📁"}</div><h3>${esc(c.label)}</h3>
        <div class="num">${c.count.toLocaleString("en-IN")}</div><small>${size(c.size)}</small></div>`;
    }
    h += `</div><h3 class="section">Recently added or changed</h3>` + listHTML(sortLocal(s.recent, state.homeSort), false, state.homeSort);
    $("#content").innerHTML = h;
    $("#content").querySelectorAll("[data-href]").forEach(el => el.onclick = () => location.hash = el.dataset.href);
    bindSort(state.homeSort, v => { state.homeSort = v; renderHome(); });
    bindRows();
  }

  async function renderList({ category = "", q = "", qs, search = false }) {
    const year = qs.get("year") || "", sort = qs.get("sort") || "", page = +qs.get("page") || 1, ext = qs.get("ext") || "";
    const isPhotos = category === "photos";
    const view = isPhotos ? (qs.get("view") || "grid") : "list";
    const p = new URLSearchParams({ page, per: isPhotos ? 48 : 50 });
    if (q) p.set("q", q); if (category) p.set("category", category); if (year) p.set("year", year);
    if (sort) p.set("sort", sort); if (ext) p.set("ext", ext);
    for (const k of ["mode", "in", "type", "folder"]) if (qs.get(k)) p.set(k, qs.get(k));
    $("#content").innerHTML = `<p class="cell">Loading…</p>`;
    const data = await api("/api/files?" + p);
    const title = q ? `Results for “${esc(q)}”` : search ? "Search results" : esc(catLabel(category));
    const LBL = { mode: { phrase: "Exact phrase", any: "Any word" }, in: { content: "Inside documents", name: "Names only" },
      type: { word: "Word", excel: "Excel", ppt: "PowerPoint", pdf: "PDF", image: "Photos", text: "Text", other: "Other types" } };
    const chips = ["mode", "in", "type"].filter(k => qs.get(k)).map(k => LBL[k][qs.get(k)] || qs.get(k))
      .concat(qs.get("folder") ? [`Folder: ${qs.get("folder")}`] : []);
    const sub = `${data.total.toLocaleString("en-IN")} file${data.total === 1 ? "" : "s"}${q && category ? " in " + esc(catLabel(category)) : ""}`;
    const years = state.summary.years.map(y => `<option ${String(y) === year ? "selected" : ""}>${y}</option>`).join("");
    const sorts = [["", q ? "Best match" : "Newest first"], ["newest", "Newest first"], ["oldest", "Oldest first"], ["name", "Name A–Z"], ["name_desc", "Name Z–A"],
      ["section", "Section A–Z"], ["section_desc", "Section Z–A"], ["size", "Largest first"], ["size_asc", "Smallest first"]]
      .filter((s, i, a) => i === 0 || s[1] !== a[0][1]).map(([v, l]) => `<option value="${v}" ${v === sort ? "selected" : ""}>${l}</option>`).join("");
    const cats = search ? `<select data-k="category"><option value="">All sections</option>${state.summary.categories.map(c => `<option value="${c.key}" ${c.key === category ? "selected" : ""}>${esc(c.label)}</option>`).join("")}</select>` : "";
    let h = `<div class="page-h"><div><h2>${title}</h2><p>${sub}</p></div>
      <div class="filters">${cats}
        <select data-k="year"><option value="">All years</option>${years}</select>
        <select data-k="sort">${sorts}</select>
        ${isPhotos ? `<div class="seg"><button data-view="grid" class="${view === "grid" ? "on" : ""}">▦ Grid</button><button data-view="list" class="${view === "list" ? "on" : ""}">☰ List</button></div>` : ""}
      </div></div>`;
    if (chips.length) h += `<div class="chips">${chips.map(c => `<span class="chip">${esc(c)}</span>`).join("")}
      <a class="chip" href="javascript:void 0" id="editAdv">Edit search</a></div>`;
    if (data.error) h += `<div class="warnbox">${esc(data.error)}</div>`;
    else if (!data.items.length) h += `<div class="empty"><b>No files found</b>Try fewer words, “Any of these words”, or a different section or year.
      <br><small>Scanned PDFs have no text inside, so only their file names can be searched.</small></div>`;
    else h += view === "grid" ? gridHTML(data.items) : listHTML(data.items, !!q, sort);
    const pages = Math.ceil(data.total / data.per);
    if (pages > 1) h += `<div class="pager"><button class="btn" data-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>← Previous</button>
      Page ${page} of ${pages}<button class="btn" data-page="${page + 1}" ${page >= pages ? "disabled" : ""}>Next →</button></div>`;
    $("#content").innerHTML = h;
    const setQ = (k, v) => { const { parts, qs } = parseHash(); v ? qs.set(k, v) : qs.delete(k); if (k !== "page") qs.delete("page");
      location.hash = "#/" + parts.map(encodeURIComponent).join("/") + "?" + qs; };
    $("#editAdv") && ($("#editAdv").onclick = e => { e.stopPropagation(); toggleAdv(true); });
    $("#content").querySelectorAll("select[data-k]").forEach(s => s.onchange = () => setQ(s.dataset.k, s.value));
    $("#content").querySelectorAll("[data-view]").forEach(b => b.onclick = () => setQ("view", b.dataset.view));
    $("#content").querySelectorAll("[data-page]").forEach(b => b.onclick = () => { setQ("page", b.dataset.page); scrollTo(0, 0); });
    bindSort(sort, v => setQ("sort", v));
    bindRows();
  }

  async function renderBrowse(root, path, cached) {
    const d = cached || await api(`/api/browse?root=${root}&path=${encodeURIComponent(path)}`);
    const sort = state.browseSort || "name";
    const [scol, sdir] = colOf(sort);
    const folders = [...d.folders].sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) * (scol === "name" && sdir === "desc" ? -1 : 1));
    const rname = state.summary.roots[root]?.name || "Files";
    const segs = path ? path.split("/") : [];
    let crumbs = `<a href="#/browse/${root}/">📂 ${esc(rname)}</a>`;
    segs.forEach((s, i) => crumbs += `<span>›</span><a href="#/browse/${root}/${segs.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(s)}</a>`);
    let h = `<div class="page-h"><div><h2>${esc(segs.at(-1) || rname)}</h2><p>${d.folders.length} folders · ${d.files.length} files</p></div></div>
      <div class="crumbs">${crumbs}</div>`;
    if (!d.folders.length && !d.files.length) h += `<div class="empty"><b>This folder is empty</b></div>`;
    else {
      h += `<div class="list">${headHTML(sort)}`;
      for (const f of folders) h += `<div class="row folder-row" data-href="#/browse/${root}/${[...segs, f.name].map(encodeURIComponent).join("/")}">
        <div class="ftype">📁</div><div class="fname"><strong>${esc(f.name)}</strong><span>${f.count} files</span></div><div class="hide-sm"></div><div class="hide-sm"></div><div></div></div>`;
      h += rowsHTML(sortLocal(d.files, sort)) + `</div>`;
    }
    $("#content").innerHTML = h;
    $("#content").querySelectorAll("[data-href]").forEach(el => el.onclick = () => location.hash = el.dataset.href);
    bindSort(sort, v => { state.browseSort = v; renderBrowse(root, path, d); });
    bindRows();
  }

  async function renderAdmin() {
    if (state.me.role !== "admin") { location.hash = "#/"; return; }
    const a = await api("/api/audit");
    const sc = state.summary.scan;
    let h = `<div class="page-h"><div><h2>Index & activity</h2><p>Admin tools</p></div></div>
      <div class="card"><h3 class="section">Search index</h3>
        <p class="cell">${sc.running ? "Indexing in progress…" : `Last updated: ${sc.last ? new Date(sc.last * 1000).toLocaleString("en-IN") : "never"} · ${sc.files} files`}
        ${sc.error ? `<br><b style="color:#b42318">${esc(sc.error)}</b>` : ""}</p>
        <button class="btn primary" id="rescanBtn">Re-scan folders now</button></div>
      <div class="card"><h3 class="section">PDFs without text (probably scanned)</h3>
        ${a.scanned_total ? `<p class="cell">${a.scanned_total} PDF${a.scanned_total === 1 ? "" : "s"} have no readable text, so words inside them can't be searched
          (only their names). To make them searchable, run them through OCR (e.g. "Make searchable / Recognize text" in Adobe Acrobat or a scanner's OCR option) and save over the original.</p>
          <table class="audit"><tr><th>File</th><th>Folder</th></tr>${a.scanned_pdfs.map(f => `<tr><td><a href="javascript:void 0" data-id="${f.id}">${esc(f.name)}</a></td><td>${esc(f.folder)}</td></tr>`).join("")}</table>`
          : `<p class="cell">All PDFs have searchable text.</p>`}</div>
      <div class="card"><h3 class="section">Recent activity (last 300)</h3>
      <table class="audit"><tr><th>When</th><th>User</th><th>IP</th><th>Action</th><th>File / detail</th></tr>
      ${a.items.map(r => `<tr><td>${new Date(r.ts * 1000).toLocaleString("en-IN")}</td><td>${esc(r.user)}</td><td>${esc(r.ip)}</td><td>${esc(r.action)}</td><td>${esc(r.detail)}</td></tr>`).join("")}
      </table></div>`;
    $("#content").innerHTML = h;
    bindRows();
    $("#rescanBtn").onclick = async () => {
      await api("/api/rescan", { method: "POST" });
      $("#rescanBtn").textContent = "Indexing…"; $("#rescanBtn").disabled = true;
      const poll = setInterval(async () => {
        const s = await api("/api/scan-status");
        if (!s.running) { clearInterval(poll); await loadSummary(); renderAdmin(); }
      }, 1500);
    };
  }

  // ---------- list / grid builders ----------
  function rowsHTML(items, showSnip) {
    return items.map(f => {
      const snip = showSnip && f.snippet ? `<div class="snip">${esc(f.snippet).replace(/\[\[/g, "<mark>").replace(/\]\]/g, "</mark>")}</div>` : "";
      return `<div class="row" data-id="${f.id}" style="--c:${COLOR(f.category)}">
        <div class="ftype">${esc(f.ext.slice(0, 4) || "?")}</div>
        <div class="fname"><strong>${esc(f.name)}</strong><span>📂 ${esc(f.folder || "/")}</span>${snip}</div>
        <div class="hide-sm"><span class="tag">${esc(catLabel(f.category))}</span></div>
        <div class="cell hide-sm">${date(f.mtime)}</div><div class="cell">${size(f.size)}</div></div>`;
    }).join("");
  }
  const listHTML = (items, snip, sort = "") => items.length ? `<div class="list">${headHTML(sort)}${rowsHTML(items, snip)}</div>` : `<div class="empty"><b>No files yet</b></div>`;

  // ---------- column sorting (click a header: ascending, click again: descending) ----------
  const SORT_COLS = { name: ["name", "name_desc"], section: ["section", "section_desc"],
                      modified: ["oldest", "newest"], size: ["size_asc", "size"] };
  const colOf = sort => { for (const [c, [a, d]] of Object.entries(SORT_COLS)) { if (sort === a) return [c, "asc"]; if (sort === d) return [c, "desc"]; } return [null, null]; };
  const nextSort = (col, cur) => { const [c, dir] = colOf(cur); return c === col && dir === "asc" ? SORT_COLS[col][1] : SORT_COLS[col][0]; };
  function headHTML(sort) {
    const [ac, dir] = colOf(sort);
    const th = (col, label, cls = "") => `<div class="${cls} sortable ${ac === col ? "on" : ""}" data-col="${col}" role="button" tabindex="0"
      title="Sort by ${label.toLowerCase()}">${label}<span class="arr">${ac === col ? (dir === "asc" ? "▲" : "▼") : "↕"}</span></div>`;
    return `<div class="row head"><div></div>${th("name", "Name")}${th("section", "Section", "hide-sm")}${th("modified", "Modified", "hide-sm")}${th("size", "Size")}</div>`;
  }
  function bindSort(cur, apply) {
    $("#content").querySelectorAll(".sortable").forEach(el => {
      const go = () => apply(nextSort(el.dataset.col, cur));
      el.onclick = go; el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
    });
  }
  function sortLocal(items, sort) {
    const [col, dir] = colOf(sort);
    if (!col) return items;
    const key = { name: f => f.name.toLowerCase(), section: f => catLabel(f.category).toLowerCase() + "\u0000" + f.name.toLowerCase(),
                  modified: f => f.mtime, size: f => f.size }[col];
    const m = dir === "asc" ? 1 : -1;
    return [...items].sort((a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * m; });
  }
  const gridHTML = items => `<div class="grid">${items.map(f => `<div class="tile" data-id="${f.id}">
      <div class="img" style="background-image:url('/api/file/${f.id}/thumb')"><span>${esc(f.ext)}</span></div>
      <div class="cap"><strong>${esc(f.name)}</strong><span>${esc(f.folder)} · ${date(f.mtime)}</span></div></div>`).join("")}</div>`;
  const bindRows = () => $("#content").querySelectorAll("[data-id]").forEach(el => el.onclick = () => openPreview(+el.dataset.id));

  // ---------- preview ----------
  async function openPreview(id) {
    const f = await api(`/api/file/${id}`);
    $("#pvName").textContent = f.name;
    $("#pvMeta").textContent = `${f.root_name} / ${f.path} · ${size(f.size)} · ${date(f.mtime)}`;
    $("#pvDownload").href = `/api/file/${id}/raw?download=1`;
    const body = $("#pvBody"), raw = `/api/file/${id}/raw`, ext = f.ext;
    body.innerHTML = `<p class="noprev">Loading preview…</p>`;
    $("#preview").classList.remove("hidden");
    if (["jpg", "jpeg", "png", "gif", "webp", "bmp"].includes(ext)) body.innerHTML = `<img src="${raw}" alt="${esc(f.name)}">`;
    else if (["tif", "tiff", "heic"].includes(ext)) body.innerHTML = `<img src="/api/file/${id}/thumb" alt="${esc(f.name)}">`;
    else if (ext === "pdf") body.innerHTML = `<iframe src="${raw}" title="${esc(f.name)}"></iframe>`;
    else if (["doc", "docx", "docm", "dot", "dotx", "rtf", "xls", "xlsx", "xlsm", "ppt", "pps", "pptx", "ppsx", "odt", "odp"].includes(ext)
             && await officePreview(id, body, f)) { /* shown */ }
    else if (["txt", "md", "csv", "docx", "odt", "pptx", "odp"].includes(ext)) {
      const t = await api(`/api/file/${id}/text`);
      if (t.kind === "slides") body.innerHTML = `<div class="slides">${t.slides.map((s, i) => `<div class="slide"><b>Slide ${i + 1}</b>${esc(s)}</div>`).join("") || `<p class="noprev">No text in this presentation.</p>`}</div>`;
      else body.innerHTML = t.text.trim() ? `<pre>${esc(t.text.trim())}</pre>` : `<p class="noprev">No text preview available.</p>`;
    } else body.innerHTML = `<div class="noprev"><div style="font-size:48px">${ICON[f.category] || "📁"}</div><p>No preview for .${esc(ext)} files.<br>Use Download to open it.</p></div>`;
  }
  async function officePreview(id, body, f) {
    body.innerHTML = `<p class="noprev">Preparing preview…</p>`;
    let p;
    try { p = await api(`/api/file/${id}/preview`); } catch { return false; }
    if (p.kind === "pdf") { body.innerHTML = `<iframe src="${p.url}" title="${esc(f.name)}"></iframe>`; return true; }
    if (p.kind === "html") {
      const fr = document.createElement("iframe");
      fr.setAttribute("sandbox", "");            // no scripts from documents
      fr.title = f.name; fr.srcdoc = p.html;
      body.innerHTML = ""; body.appendChild(fr); return true;
    }
    if (p.error) { body.innerHTML = `<div class="noprev"><p>${esc(p.error)}<br>Use Download to open it.</p></div>`; return true; }
    return false;
  }
  const closePreview = () => { $("#preview").classList.add("hidden"); $("#pvBody").innerHTML = ""; };
  $("#pvClose").onclick = closePreview;
  $("#preview").addEventListener("click", e => { if (e.target.id === "preview") closePreview(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") closePreview(); if (e.key === "/" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); $("#q").focus(); } });

  start().catch(() => showLogin());
})();
