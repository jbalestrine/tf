"""MasterChief System Diagnostics — HTML Template"""

DIAGNOSTICS_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MasterChief · System Diagnostics</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"></script>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/styles/github-dark.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/highlight.min.js"></script>
<style>
/* ── Reset & base ────────────────────────────────────────── */
*{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg0:#0d1117;--bg1:#161b22;--bg2:#21262d;--bg3:#2d333b;
  --border:#30363d;--text:#e6edf3;--muted:#8b949e;--accent:#7c3aed;
  --green:#3fb950;--yellow:#d29922;--red:#f85149;--blue:#58a6ff;
  --cyan:#39d353;--orange:#d18616;
  --node-route:#7c3aed;--node-fn:#2563eb;--node-handler:#059669;
  --node-template:#d97706;--node-ext:#dc2626;--node-orphan:#4b5563;
  --node-file:#0891b2;--node-flask:#6366f1;
}
body{font-family:'Segoe UI',system-ui,sans-serif;background:var(--bg0);color:var(--text);
  height:100vh;display:flex;flex-direction:column;overflow:hidden;font-size:13px}

/* ── Header ─────────────────────────────────────────────── */
#header{background:var(--bg1);border-bottom:1px solid var(--border);
  padding:0 16px;height:48px;display:flex;align-items:center;gap:12px;flex-shrink:0;
  z-index:100;position:relative}
#header .logo{font-size:16px;font-weight:700;color:var(--accent);display:flex;align-items:center;gap:6px}
#header .logo svg{width:20px;height:20px}
.summary-chips{display:flex;gap:6px;margin-left:8px;flex-wrap:wrap}
.chip{background:var(--bg3);border:1px solid var(--border);border-radius:20px;
  padding:2px 10px;font-size:11px;cursor:default;white-space:nowrap}
.chip.err{border-color:var(--red);color:var(--red)}
.chip.warn{border-color:var(--yellow);color:var(--yellow)}
.chip.ok{border-color:var(--green);color:var(--green)}
.chip.info{border-color:var(--blue);color:var(--blue)}
.spacer{flex:1}
.header-btn{background:var(--bg3);border:1px solid var(--border);color:var(--text);
  padding:5px 14px;border-radius:6px;cursor:pointer;font-size:12px;
  display:flex;align-items:center;gap:5px;transition:all .15s}
.header-btn:hover{background:var(--accent);border-color:var(--accent)}
.header-btn.primary{background:var(--accent);border-color:var(--accent)}
.header-btn.primary:hover{background:#6d28d9}
#scan-status{font-size:11px;color:var(--muted);min-width:120px;text-align:right}

/* ── Body layout ─────────────────────────────────────────── */
#body{display:flex;flex:1;overflow:hidden}

/* ── Left: File Tree ─────────────────────────────────────── */
#tree-panel{width:260px;min-width:180px;background:var(--bg1);border-right:1px solid var(--border);
  display:flex;flex-direction:column;overflow:hidden;flex-shrink:0;transition:width .2s}
#tree-panel.collapsed{width:0;min-width:0}
#tree-header{padding:8px 12px;font-size:11px;font-weight:600;letter-spacing:.06em;
  text-transform:uppercase;color:var(--muted);border-bottom:1px solid var(--border);
  display:flex;align-items:center;justify-content:space-between;flex-shrink:0}
#tree-search{padding:6px 10px;border-bottom:1px solid var(--border);flex-shrink:0}
#tree-search input{width:100%;background:var(--bg3);border:1px solid var(--border);
  color:var(--text);border-radius:4px;padding:4px 8px;font-size:12px;outline:none}
#tree-search input:focus{border-color:var(--accent)}
#tree-content{overflow-y:auto;flex:1;padding:4px 0}
.tree-item{display:flex;align-items:center;gap:5px;padding:2px 8px 2px 0;
  cursor:pointer;border-radius:4px;margin:0 4px;position:relative;user-select:none}
.tree-item:hover{background:var(--bg3)}
.tree-item.selected{background:var(--accent)22;border-left:2px solid var(--accent)}
.tree-item .indent{display:inline-block;width:12px;flex-shrink:0}
.tree-item .arrow{width:12px;font-size:9px;color:var(--muted);flex-shrink:0;text-align:center}
.tree-item .icon{flex-shrink:0;font-size:13px}
.tree-item .fname{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}
.tree-item .badge{font-size:9px;padding:1px 5px;border-radius:8px;flex-shrink:0}
.badge-orphan{background:#4b556322;color:#9ca3af;border:1px solid #4b5563}
.badge-active{background:#05966922;color:#34d399;border:1px solid #059669}
.badge-err{background:#dc262622;color:#f87171;border:1px solid #dc2626}

/* ── Center: Main ────────────────────────────────────────── */
#main-panel{flex:1;display:flex;flex-direction:column;overflow:hidden;min-width:0}
#tabs{background:var(--bg1);border-bottom:1px solid var(--border);
  display:flex;align-items:center;padding:0 12px;gap:0;flex-shrink:0;overflow-x:auto}
.tab{padding:10px 16px;cursor:pointer;font-size:12px;color:var(--muted);
  border-bottom:2px solid transparent;white-space:nowrap;transition:color .15s;
  display:flex;align-items:center;gap:5px}
.tab:hover{color:var(--text)}
.tab.active{color:var(--text);border-bottom-color:var(--accent)}
.tab .count{background:var(--bg3);border-radius:10px;padding:1px 6px;font-size:10px;
  color:var(--muted)}
.tab.active .count{background:var(--accent)33;color:var(--accent)}
#tab-content{flex:1;overflow:hidden;position:relative}
.tab-pane{display:none;height:100%;overflow:hidden}
.tab-pane.active{display:flex;flex-direction:column}

/* ── Graph pane ──────────────────────────────────────────── */
#graph-toolbar{background:var(--bg2);border-bottom:1px solid var(--border);
  padding:6px 12px;display:flex;align-items:center;gap:8px;flex-shrink:0;flex-wrap:wrap}
.graph-mode-control{display:flex;align-items:center;gap:6px}
.graph-mode-label{font-size:11px;color:var(--muted);font-weight:600}
.graph-mode-buttons{display:flex;gap:3px}
.graph-mode-button{background:var(--bg3);border:1px solid var(--border);color:var(--muted);
  padding:3px 9px;border-radius:4px;cursor:pointer;font-size:11px;transition:all .15s}
.graph-mode-button:hover,.graph-mode-button.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.graph-mode-context{font-size:10px;color:var(--muted);white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;max-width:230px}
.graph-depth-control{display:flex;align-items:center;gap:5px;color:var(--muted);font-size:10px}
.graph-depth-control select{background:var(--bg3);border:1px solid var(--border);
  border-radius:4px;color:var(--text);padding:3px 5px;font-size:11px}
.graph-depth-control[hidden],#graph-focus-root[hidden]{display:none}
.zoom-btns{display:flex;gap:3px}
.zb{background:var(--bg3);border:1px solid var(--border);color:var(--muted);
  padding:3px 10px;border-radius:4px;cursor:pointer;font-size:11px;transition:all .15s}
.zb:hover,.zb.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.filter-btns{display:flex;gap:4px;flex-wrap:wrap}
.fb{display:flex;align-items:center;gap:4px;padding:3px 8px;border-radius:4px;
  cursor:pointer;font-size:11px;border:1px solid var(--border);
  background:var(--bg3);transition:all .15s}
.fb .dot{width:8px;height:8px;border-radius:50%}
.fb.active{border-color:currentColor}
.fb.inactive{opacity:.4}
#graph-container{flex:1;overflow:hidden;position:relative;cursor:grab}
#graph-container:active{cursor:grabbing}
#graph-svg,#graph-3d-canvas{width:100%;height:100%}
#graph-3d-canvas{display:none;cursor:grab;touch-action:none}
#graph-3d-canvas:active{cursor:grabbing}
#graph-container.rotate-3d #graph-svg{display:none}
#graph-container.rotate-3d #graph-3d-canvas{display:block}
#graph-container.rotate-3d .legend{display:none}
.graph-3d-legend{display:none;position:absolute;bottom:12px;left:12px;gap:12px;
  background:var(--bg2)ee;border:1px solid var(--border);border-radius:8px;
  padding:9px 12px;color:var(--muted);font-size:10px;flex-wrap:wrap;max-width:70%}
#graph-container.rotate-3d .graph-3d-legend{display:flex}
.graph-3d-legend span{display:flex;align-items:center;gap:5px;white-space:nowrap}
.graph-3d-legend i{width:8px;height:8px;border-radius:50%}
.graph-3d-help{display:none;position:absolute;top:10px;right:12px;padding:7px 10px;
  background:var(--bg2)dd;border:1px solid var(--border);border-radius:6px;
  color:var(--muted);font-size:10px;pointer-events:none}
#graph-container.rotate-3d .graph-3d-help{display:block}
.graph-3d-controls{display:none;position:absolute;top:44px;right:12px;align-items:center;
  gap:5px;padding:5px;background:var(--bg2)ee;border:1px solid var(--border);border-radius:7px}
#graph-container.rotate-3d .graph-3d-controls{display:flex}
.graph-3d-controls button{width:28px;height:26px;border:1px solid var(--border);border-radius:4px;
  background:var(--bg3);color:var(--text);font-size:17px;line-height:1;cursor:pointer}
.graph-3d-controls button:hover{background:var(--accent);border-color:var(--accent)}
.graph-3d-zoom-level{min-width:52px;text-align:center;color:var(--muted);font-size:10px}
.legend{position:absolute;bottom:12px;left:12px;background:var(--bg2)ee;
  border:1px solid var(--border);border-radius:8px;padding:10px 14px;
  display:grid;grid-template-columns:1fr 1fr;gap:4px 20px;min-width:280px}
.legend-title{grid-column:1/-1;font-size:10px;text-transform:uppercase;
  letter-spacing:.08em;color:var(--muted);margin-bottom:4px}
.legend-item{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--muted)}
.legend-dot{width:10px;height:10px;border-radius:50%}
.legend-line{width:20px;height:2px}
.legend-dash{width:20px;height:0;border-top:2px dashed}
.graph-tooltip{position:absolute;background:var(--bg2);border:1px solid var(--border);
  border-radius:6px;padding:8px 12px;font-size:12px;pointer-events:none;
  max-width:240px;z-index:50;display:none}
.graph-tooltip .tt-type{font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.graph-tooltip .tt-name{font-weight:600;margin:2px 0 4px}
.graph-tooltip .tt-file{color:var(--blue);font-size:11px}

/* ── Table panes ─────────────────────────────────────────── */
.table-toolbar{padding:8px 12px;background:var(--bg2);border-bottom:1px solid var(--border);
  display:flex;align-items:center;gap:8px;flex-shrink:0}
.table-toolbar input{background:var(--bg3);border:1px solid var(--border);color:var(--text);
  border-radius:4px;padding:4px 10px;font-size:12px;outline:none;min-width:200px}
.table-toolbar input:focus{border-color:var(--accent)}
.tbl-wrap{flex:1;overflow:auto}
table{width:100%;border-collapse:collapse;font-size:12px}
thead th{background:var(--bg2);padding:7px 12px;text-align:left;font-weight:500;
  color:var(--muted);border-bottom:1px solid var(--border);position:sticky;top:0;
  white-space:nowrap;cursor:pointer;user-select:none}
thead th:hover{color:var(--text)}
thead th.sorted{color:var(--accent)}
tbody tr{border-bottom:1px solid var(--border)55;transition:background .1s}
tbody tr:hover{background:var(--bg2)}
tbody tr.clickable{cursor:pointer}
tbody td{padding:6px 12px;line-height:1.4;vertical-align:top}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:10px;font-weight:500}
.pill-get{background:#05966922;color:#34d399;border:1px solid #059669}
.pill-post{background:#2563eb22;color:#60a5fa;border:1px solid #2563eb}
.pill-put{background:#d9772222;color:#fbbf24;border:1px solid #d97706}
.pill-del{background:#dc262622;color:#f87171;border:1px solid #dc2626}
.pill-route{background:#7c3aed22;color:#a78bfa;border:1px solid #7c3aed}
.pill-fn{background:#2563eb22;color:#60a5fa;border:1px solid #2563eb}
.pill-orphan{background:#4b556322;color:#9ca3af;border:1px solid #4b5563}
.pill-active{background:#05966922;color:#34d399;border:1px solid #059669}
.pill-error{background:#dc262622;color:#f87171;border:1px solid #dc2626}
.pill-warn{background:#d9772222;color:#fbbf24;border:1px solid #d97706}
.pill-info{background:#2563eb22;color:#60a5fa;border:1px solid #2563eb}
td.mono{font-family:'Cascadia Code','Fira Code',monospace;font-size:11px}
td.link{color:var(--blue);cursor:pointer}
td.link:hover{text-decoration:underline}

/* ── Issues pane ─────────────────────────────────────────── */
.issue-row{display:flex;gap:10px;padding:8px 12px;border-bottom:1px solid var(--border)44;
  cursor:pointer;align-items:flex-start;transition:background .1s}
.issue-row:hover{background:var(--bg2)}
.issue-sev{width:6px;border-radius:3px;flex-shrink:0;margin-top:3px;align-self:stretch}
.sev-error{background:var(--red)}
.sev-warning{background:var(--yellow)}
.sev-info{background:var(--blue)}
.issue-body{flex:1}
.issue-msg{font-size:12px;line-height:1.4}
.issue-meta{font-size:11px;color:var(--muted);margin-top:2px}
.issue-suggest{font-size:11px;color:var(--cyan);margin-top:3px;padding-left:6px;
  border-left:2px solid var(--cyan)55}

/* ── Services pane ───────────────────────────────────────── */
.svc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));
  gap:12px;padding:16px;overflow-y:auto;align-content:start}
.svc-card{background:var(--bg2);border:1px solid var(--border);border-radius:8px;
  padding:14px;transition:border-color .2s}
.svc-card:hover{border-color:var(--accent)66}
.svc-card.running{border-left:3px solid var(--green)}
.svc-card.stopped{border-left:3px solid var(--muted)}
.svc-name{font-weight:600;font-size:13px;margin-bottom:6px}
.svc-meta{font-size:11px;color:var(--muted);display:flex;gap:10px;flex-wrap:wrap}
.svc-badge{padding:2px 8px;border-radius:10px;font-size:11px;font-weight:500}
.svc-badge.running{background:#05966922;color:#34d399;border:1px solid #059669}
.svc-badge.stopped{background:#4b556322;color:#9ca3af;border:1px solid #4b5563}
.svc-actions{margin-top:10px;display:flex;gap:6px}
.svc-btn{background:var(--bg3);border:1px solid var(--border);color:var(--text);
  padding:3px 10px;border-radius:4px;cursor:pointer;font-size:11px}
.svc-btn:hover{background:var(--accent);border-color:var(--accent);color:#fff}

/* ── Right: Inspector ────────────────────────────────────── */
#inspector{width:0;min-width:0;background:var(--bg1);border-left:1px solid var(--border);
  display:flex;flex-direction:column;overflow:hidden;flex-shrink:0;transition:width .2s}
#inspector.open{width:400px;min-width:300px}
#insp-header{padding:8px 12px;border-bottom:1px solid var(--border);
  display:flex;align-items:center;gap:8px;flex-shrink:0}
#insp-header .insp-title{font-size:12px;font-weight:600;flex:1;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
#insp-close{cursor:pointer;color:var(--muted);font-size:16px;padding:2px 4px}
#insp-close:hover{color:var(--text)}
#insp-meta{padding:10px 12px;border-bottom:1px solid var(--border);flex-shrink:0}
.insp-tag{display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;
  margin-right:5px;margin-bottom:4px}
#insp-actions{padding:8px 12px;border-bottom:1px solid var(--border);
  display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap}
.insp-btn{background:var(--bg3);border:1px solid var(--border);color:var(--text);
  padding:4px 12px;border-radius:5px;cursor:pointer;font-size:11px;
  display:flex;align-items:center;gap:4px;transition:all .15s;text-decoration:none}
.insp-btn:hover{background:var(--accent);border-color:var(--accent);color:#fff}
.insp-btn.primary{background:var(--accent);border-color:var(--accent)}
#insp-code{flex:1;overflow:auto}
#insp-code pre{margin:0;border-radius:0!important}
#insp-code code{font-size:11px!important;background:transparent!important}
#insp-suggestions{border-top:1px solid var(--border);flex-shrink:0}
#insp-sug-header{padding:8px 12px;cursor:pointer;display:flex;align-items:center;
  gap:6px;font-size:11px;color:var(--muted)}
#insp-sug-header:hover{color:var(--text)}
#insp-sug-body{padding:8px 12px;max-height:180px;overflow-y:auto;display:none}
.sug-item{display:flex;gap:7px;padding:5px 0;font-size:11px;border-bottom:1px solid var(--border)44}
.sug-item:last-child{border-bottom:none}
.sug-icon{flex-shrink:0;width:16px;text-align:center}

/* ── Bottom status bar ───────────────────────────────────── */
#status-bar{background:var(--accent);height:22px;display:flex;align-items:center;
  padding:0 12px;gap:16px;flex-shrink:0;font-size:11px}
.sb-item{display:flex;align-items:center;gap:4px;cursor:default;color:#ffffffcc}
.sb-item span{color:#fff}

/* ── Scrollbars ──────────────────────────────────────────── */
::-webkit-scrollbar{width:6px;height:6px}
::-webkit-scrollbar-track{background:var(--bg1)}
::-webkit-scrollbar-thumb{background:var(--bg3);border-radius:3px}
::-webkit-scrollbar-thumb:hover{background:var(--muted)}

/* ── Overlay / loading ───────────────────────────────────── */
#scan-overlay{position:fixed;inset:0;background:#0d111799;z-index:200;
  display:none;align-items:center;justify-content:center;flex-direction:column;gap:12px}
#scan-overlay.visible{display:flex}
.spinner{width:36px;height:36px;border:3px solid var(--bg3);
  border-top-color:var(--accent);border-radius:50%;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.scan-msg{color:var(--text);font-size:14px}

/* ── Resize handle ───────────────────────────────────────── */
.resize-handle{width:4px;cursor:col-resize;background:transparent;flex-shrink:0}
.resize-handle:hover{background:var(--accent)55}

/* ── Sweep Modal ─────────────────────────────────────────── */
#sweep-modal{position:fixed;inset:0;background:#0d111799;z-index:300;
  display:none;align-items:flex-start;justify-content:center;padding-top:60px}
#sweep-modal.visible{display:flex}
#sweep-box{background:var(--bg1);border:1px solid var(--border);border-radius:10px;
  width:680px;max-width:95vw;max-height:80vh;display:flex;flex-direction:column;
  box-shadow:0 20px 60px #00000088}
.sweep-header{padding:14px 18px;border-bottom:1px solid var(--border);
  display:flex;align-items:center;gap:8px}
.sweep-header h3{flex:1;font-size:14px;font-weight:600}
.sweep-body{padding:16px 18px;overflow-y:auto;flex:1}
.sweep-field{margin-bottom:14px}
.sweep-field label{display:block;font-size:11px;font-weight:600;
  text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin-bottom:5px}
.sweep-field textarea,.sweep-field input[type=text]{width:100%;background:var(--bg3);
  border:1px solid var(--border);color:var(--text);border-radius:5px;
  padding:6px 10px;font-size:12px;outline:none;font-family:inherit}
.sweep-field textarea{resize:vertical;min-height:70px}
.sweep-field textarea:focus,.sweep-field input:focus{border-color:var(--accent)}
.sweep-check{display:flex;align-items:center;gap:7px;font-size:12px;cursor:pointer}
.sweep-footer{padding:12px 18px;border-top:1px solid var(--border);
  display:flex;gap:8px;align-items:center;flex-wrap:wrap}
#sweep-log{background:var(--bg0);border:1px solid var(--border);border-radius:5px;
  padding:10px 12px;font-size:11px;font-family:'Cascadia Code','Fira Code',monospace;
  max-height:240px;overflow-y:auto;min-height:60px;display:none}
.log-archived{color:var(--green)}.log-restored{color:var(--yellow)}
.log-skip{color:var(--muted)}.log-error{color:var(--red)}
.log-phase{color:var(--blue);font-weight:600}.log-backup{color:var(--muted)}
.log-heartbeat{display:none}
.sweep-progress{height:4px;background:var(--bg3);border-radius:2px;
  margin-bottom:10px;overflow:hidden;display:none}
.sweep-progress-bar{height:100%;background:var(--accent);border-radius:2px;
  transition:width .3s;width:0}
</style>
</head>
<body>

<!-- Loading overlay -->
<div id="scan-overlay">
  <div class="spinner"></div>
  <div class="scan-msg" id="scan-msg">Scanning workspace…</div>
</div>

<!-- Header -->
<div id="header">
  <div class="logo">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
      <circle cx="12" cy="12" r="10"/><path d="M12 8v4l3 3"/>
    </svg>
    MasterChief · Diagnostics
  </div>
  <div class="summary-chips" id="summary-chips"></div>
  <div class="spacer"></div>
  <div id="scan-status">Not scanned</div>
  <button class="header-btn" onclick="exportData()">⬇ Export JSON</button>
  <a class="header-btn" href="/sys/api/export-active" title="Download all active app files as ZIP">📦 Export ZIP</a>
  <a class="header-btn" href="/sys/ops" title="Unified operations cockpit">🧭 Ops Center</a>
  <a class="header-btn" href="/sys/scm" title="Source control manager">🗂 SCM</a>
  <a class="header-btn" href="/static/git-workflow-guide.html#activity-status" title="Recent changes and Python import relationships">File activity &amp; relationships</a>
  <button class="header-btn primary" onclick="startScan()">⟳ Scan Workspace</button>
</div>

<div id="project-workspace-context" hidden></div>

<!-- Body -->
<div id="body">

  <!-- File Tree -->
  <div id="tree-panel">
    <div id="tree-header">
      Explorer
      <span style="cursor:pointer;font-size:16px;color:var(--muted)" onclick="toggleTree()" title="Collapse">⟨</span>
    </div>
    <div id="tree-search"><input type="text" placeholder="Filter files…" oninput="filterTree(this.value)"></div>
    <div id="tree-content"></div>
  </div>
  <div class="resize-handle" id="tree-resize"></div>

  <!-- Main panel -->
  <div id="main-panel">
    <div id="tabs">
      <div class="tab active" data-tab="graph">🗺 Architecture<span class="count" id="cnt-graph">—</span></div>
      <div class="tab" data-tab="routes">🔌 Routes<span class="count" id="cnt-routes">—</span></div>
      <div class="tab" data-tab="files">📁 Files<span class="count" id="cnt-files">—</span></div>
      <div class="tab" data-tab="issues">⚠️ Issues<span class="count" id="cnt-issues">—</span></div>
      <div class="tab" data-tab="services">⚙ Services<span class="count" id="cnt-services">—</span></div>
    </div>

    <div id="tab-content">

      <!-- GRAPH TAB -->
      <div class="tab-pane active" id="pane-graph">
        <div id="graph-toolbar">
          <div class="graph-mode-control">
            <span class="graph-mode-label">MODE</span>
            <div class="graph-mode-buttons" role="group" aria-label="Graph exploration mode">
              <button type="button" class="graph-mode-button active" id="gm-overview"
                aria-pressed="true" title="Show the full application relationship graph"
                onclick="setGraphMode('overview')">Overview</button>
              <button type="button" class="graph-mode-button" id="gm-focus"
                aria-pressed="false" title="Focus on a selected node and its direct relationships"
                onclick="setGraphMode('focus')">Focus</button>
              <button type="button" class="graph-mode-button" id="gm-deep-dive"
                aria-pressed="false" title="Explore multiple relationship layers around a selected node"
                onclick="setGraphMode('deep-dive')">Deep Dive</button>
            </div>
          </div>
          <span id="graph-mode-context" class="graph-mode-context" aria-live="polite">
            Full application map
          </span>
          <label id="graph-depth-control" class="graph-depth-control" hidden>
            <span>HOPS</span>
            <select id="graph-depth-select" aria-label="Relationship depth"
              onchange="setGraphDepth(this.value)">
              <option value="1">1</option>
              <option value="2">2</option>
              <option value="3" selected>3</option>
              <option value="4">4</option>
              <option value="5">5</option>
            </select>
          </label>
          <button type="button" class="header-btn" id="graph-focus-root" hidden
            title="Center the exploration on main.py" onclick="focusGraphRoot()"
            style="padding:3px 8px;font-size:10px">main.py</button>
          <span style="font-size:11px;color:var(--muted);font-weight:600">ZOOM LEVEL</span>
          <div class="zoom-btns">
            <div class="zb active" id="zb-overview" onclick="setZoom('overview')">Overview</div>
            <div class="zb" id="zb-module" onclick="setZoom('module')">Module</div>
            <div class="zb" id="zb-detail" onclick="setZoom('detail')">Detailed</div>
          </div>
          <div style="width:1px;height:18px;background:var(--border);margin:0 4px"></div>
          <span style="font-size:11px;color:var(--muted);font-weight:600">SHOW</span>
          <div class="filter-btns" id="filter-btns">
            <div class="fb active" data-type="route" onclick="toggleFilter(this)" style="color:var(--node-route)">
              <div class="dot" style="background:var(--node-route)"></div>Routes
            </div>
            <div class="fb active" data-type="function" onclick="toggleFilter(this)" style="color:var(--node-fn)">
              <div class="dot" style="background:var(--node-fn)"></div>Functions
            </div>
            <div class="fb active" data-type="file" onclick="toggleFilter(this)" style="color:var(--node-file)">
              <div class="dot" style="background:var(--node-file)"></div>Files
            </div>
            <div class="fb active" data-type="external" onclick="toggleFilter(this)" style="color:var(--node-ext)">
              <div class="dot" style="background:var(--node-ext)"></div>External
            </div>
            <div class="fb active" data-type="orphan" onclick="toggleFilter(this)" style="color:var(--node-orphan)">
              <div class="dot" style="background:var(--node-orphan)"></div>Orphans
            </div>
          </div>
          <div class="spacer"></div>
          <button class="header-btn" id="graph-3d-toggle" aria-pressed="false"
            title="Show the Diagnostics relationship graph as a rotating 3D sphere"
            onclick="toggleGraph3D()" style="padding:3px 10px;font-size:11px">3D Sphere</button>
          <button class="header-btn" onclick="resetGraphView()" style="padding:3px 10px;font-size:11px">⊙ Reset View</button>
        </div>
        <div id="graph-container">
          <svg id="graph-svg"></svg>
          <canvas id="graph-3d-canvas" aria-label="Rotatable spherical 3D Diagnostics relationship graph centered on main.py"></canvas>
          <div class="graph-3d-help">Drag: rotate · Shift/right-drag: pan · Wheel: zoom</div>
          <div class="graph-3d-controls" aria-label="3D zoom controls">
            <button type="button" aria-label="Zoom out" title="Zoom out" onclick="adjustGraph3DZoom(0.75)">−</button>
            <span class="graph-3d-zoom-level" id="graph-3d-zoom-level">100%</span>
            <button type="button" aria-label="Zoom in" title="Zoom in" onclick="adjustGraph3DZoom(1.5)">+</button>
          </div>
          <div class="graph-3d-legend" aria-label="Graph relationships">
            <span><i style="background:#f0c674"></i>main.py</span>
            <span><i style="background:#0891b2"></i>Files</span>
            <span><i style="background:#7c3aed"></i>Routes</span>
            <span><i style="background:#2563eb"></i>Functions</span>
            <span><i style="background:#dc2626"></i>External</span>
            <span><i style="background:#8b949e"></i>Orphans</span>
          </div>
          <div class="graph-tooltip" id="graph-tooltip">
            <div class="tt-type" id="tt-type"></div>
            <div class="tt-name" id="tt-name"></div>
            <div class="tt-file" id="tt-file"></div>
          </div>
          <!-- Legend -->
          <div class="legend">
            <div class="legend-title">KEY</div>
            <div class="legend-item"><div class="legend-dot" style="background:var(--node-route)"></div>Route endpoint</div>
            <div class="legend-item"><div class="legend-dot" style="background:var(--node-fn)"></div>Function / handler</div>
            <div class="legend-item"><div class="legend-dot" style="background:var(--node-file)"></div>Source file</div>
            <div class="legend-item"><div class="legend-dot" style="background:var(--node-ext)"></div>External / Flask API</div>
            <div class="legend-item"><div class="legend-dot" style="background:var(--node-orphan);border:1px dashed #6b7280"></div>Orphan (unused)</div>
            <div class="legend-item"><div class="legend-dash" style="border-color:#6b7280"></div>Import link</div>
            <div class="legend-item">
              <svg width="20" height="10"><line x1="0" y1="5" x2="18" y2="5" stroke="#f85149" stroke-width="1.5" stroke-dasharray="3,2"/><text x="14" y="8" fill="#f85149" font-size="8">!</text></svg>
              Dead / broken ref
            </div>
          </div>
        </div>
      </div>

      <!-- ROUTES TAB -->
      <div class="tab-pane" id="pane-routes">
        <div class="table-toolbar">
          <input type="text" id="routes-filter" placeholder="Filter routes by path, method, or handler…" oninput="filterRoutes(this.value)">
          <div class="spacer"></div>
          <span style="font-size:11px;color:var(--muted)" id="routes-count"></span>
        </div>
        <div class="tbl-wrap">
          <table id="routes-table">
            <thead>
              <tr>
                <th onclick="sortTable('routes','methods')">Method</th>
                <th onclick="sortTable('routes','path')">Path</th>
                <th onclick="sortTable('routes','handler')">Handler</th>
                <th onclick="sortTable('routes','file')">File</th>
                <th onclick="sortTable('routes','line')">Line</th>
                <th>Calls</th>
                <th>Auth</th>
              </tr>
            </thead>
            <tbody id="routes-tbody"></tbody>
          </table>
        </div>
      </div>

      <!-- FILES TAB -->
      <div class="tab-pane" id="pane-files">
        <div class="table-toolbar">
          <input type="text" id="files-filter" placeholder="Filter files…" oninput="filterFiles(this.value)">
          <div class="spacer"></div>
          <span style="font-size:11px;color:var(--muted)" id="files-count"></span>
          <a class="header-btn" href="/chaos-monkey" style="padding:4px 11px;font-size:11px;text-decoration:none">🐒 Open Chaos Monkey Script Library</a>
          <button class="header-btn" onclick="openSweepModal()" style="padding:4px 11px;font-size:11px">🧹 Orphan Sweep</button>
        </div>
        <div class="tbl-wrap">
          <table id="files-table">
            <thead>
              <tr>
                <th>File</th>
                <th onclick="sortTable('files','lines')">Lines</th>
                <th onclick="sortTable('files','routes')">Routes</th>
                <th onclick="sortTable('files','functions')">Functions</th>
                <th onclick="sortTable('files','imports')">Imports</th>
                <th onclick="sortTable('files','size')">Size</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody id="files-tbody"></tbody>
          </table>
        </div>
      </div>

      <!-- ISSUES TAB -->
      <div class="tab-pane" id="pane-issues">
        <div class="table-toolbar">
          <input type="text" id="issues-filter" placeholder="Filter issues…" oninput="filterIssues(this.value)">
          <label style="font-size:11px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="sev-error" checked onchange="filterIssues()"> Errors
          </label>
          <label style="font-size:11px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="sev-warning" checked onchange="filterIssues()"> Warnings
          </label>
          <label style="font-size:11px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="sev-info" checked onchange="filterIssues()"> Info
          </label>
          <div class="spacer"></div>
          <span style="font-size:11px;color:var(--muted)" id="issues-count"></span>
        </div>
        <div id="issues-list" style="overflow-y:auto;flex:1"></div>
      </div>

      <!-- SERVICES TAB -->
      <div class="tab-pane" id="pane-services">
        <div class="table-toolbar">
          <button class="header-btn" onclick="loadServices()">↻ Refresh</button>
          <span style="font-size:11px;color:var(--muted)" id="services-count"></span>
        </div>
        <div id="services-grid" class="svc-grid"></div>
      </div>

    </div><!-- /tab-content -->
  </div><!-- /main-panel -->

  <!-- Inspector panel -->
  <div id="inspector">
    <div id="insp-header">
      <span id="insp-title" class="insp-title">Inspector</span>
      <span id="insp-close" onclick="closeInspector()">✕</span>
    </div>
    <div id="insp-meta"></div>
    <div id="insp-actions"></div>
    <div id="insp-code"></div>
    <div id="insp-suggestions">
      <div id="insp-sug-header" onclick="toggleSuggestions()">
        💡 <span id="sug-count">0</span> Suggestions <span id="sug-arrow">▶</span>
      </div>
      <div id="insp-sug-body"></div>
    </div>
  </div>
</div>

<!-- Sweep Modal -->
<div id="sweep-modal">
  <div id="sweep-box">
    <div class="sweep-header">
      <span>🧹</span>
      <h3>Orphan File Sweep</h3>
      <button class="header-btn" onclick="closeSweepModal()" style="padding:3px 10px;font-size:11px">✕ Close</button>
    </div>
    <div class="sweep-body">
      <div class="sweep-field">
        <label>Health Check URLs — one per line (all must return 2xx)</label>
        <textarea id="sweep-health-urls" placeholder="http://localhost:8080/&#10;http://localhost:8080/sys/diagnostics"></textarea>
      </div>
      <div class="sweep-field">
        <label style="margin-bottom:8px">Options</label>
        <label class="sweep-check">
          <input type="checkbox" id="sweep-dry-run" checked>
          Dry-run — preview what would happen without moving any files
        </label>
      </div>
      <div class="sweep-field">
        <label>Orphan files queued (<span id="sweep-count">0</span>)</label>
        <div id="sweep-file-list" style="font-size:11px;color:var(--muted);max-height:100px;overflow-y:auto;
          background:var(--bg3);border:1px solid var(--border);border-radius:4px;padding:6px 10px"></div>
      </div>
      <div class="sweep-progress" id="sweep-progress"><div class="sweep-progress-bar" id="sweep-bar"></div></div>
      <div id="sweep-log"></div>
    </div>
    <div class="sweep-footer">
      <button class="header-btn primary" id="sweep-start-btn" onclick="startSweep()">▶ Run Sweep</button>
      <button class="header-btn" id="sweep-abort-btn" onclick="abortSweep()" style="display:none">⏹ Abort</button>
      <span id="sweep-status" style="font-size:11px;color:var(--muted)"></span>
      <div style="flex:1"></div>
      <span id="sweep-summary" style="font-size:11px;color:var(--muted)"></span>
    </div>
  </div>
</div>

<!-- Status bar -->
<div id="status-bar">
  <div class="sb-item">MasterChief System Diagnostics</div>
  <div class="sb-item">Routes: <span id="sb-routes">—</span></div>
  <div class="sb-item">Functions: <span id="sb-fns">—</span></div>
  <div class="sb-item">Errors: <span id="sb-errors">—</span></div>
  <div class="sb-item">Warnings: <span id="sb-warns">—</span></div>
  <div class="spacer" style="flex:1"></div>
  <div class="sb-item" id="sb-scan-time"></div>
</div>

<script>
// ════════════════════════════════════════════════════════════
//  Global state
// ════════════════════════════════════════════════════════════
let _data = null;
let _graphData = null;
let _graphFileTree = null;
let _simulation = null;
let _zoomLevel = 'overview';
let _activeFilters = new Set(['route','function','file','external','orphan']);
let _graphMode = 'overview';
let _graphFocusNodeId = 'file:main.py';
let _graphModeDepths = {focus:1, 'deep-dive':3};
let _overviewZoomLevel = 'overview';
let _sortStates = {};
let _inspItem = null;
let _inspectRequestId = 0;
let _graph3dEnabled = false;
let _graph3dNodes = [];
let _graph3dEdges = [];
let _graph3dProjected = [];
let _graph3dRootNodeId = 'file:main.py';
let _graph3dRotationX = 0.3;
let _graph3dRotationY = 0.5;
let _graph3dZoom = 3;
let _graph3dPanX = 0;
let _graph3dPanY = 0;
let _graph3dDrag = null;
let _graph3dSelectedNode = '';
let _graph3dHoveredNode = '';

// ════════════════════════════════════════════════════════════
//  Bootstrap
// ════════════════════════════════════════════════════════════
document.addEventListener('DOMContentLoaded', () => {
  setupTabs();
  setupResizeHandle();
  setupGraphRotation();
  startScan();
});

function setupGraphRotation() {
  const canvas = document.getElementById('graph-3d-canvas');
  canvas.addEventListener('pointerdown', event => {
    if (!_graph3dEnabled) return;
    const pan = event.button === 1 || event.button === 2 || event.shiftKey;
    if (!pan && event.button !== 0) return;
    _graph3dDrag = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      moved: false,
      pan,
    };
    canvas.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  canvas.addEventListener('pointermove', event => {
    if (!_graph3dEnabled) return;
    if (_graph3dDrag && event.pointerId === _graph3dDrag.pointerId) {
      const dx = event.clientX - _graph3dDrag.x;
      const dy = event.clientY - _graph3dDrag.y;
      if (Math.abs(dx) + Math.abs(dy) > 2) _graph3dDrag.moved = true;
      if (_graph3dDrag.pan) {
        _graph3dPanX += dx;
        _graph3dPanY += dy;
      } else {
        _graph3dRotationY += dx * 0.008;
        _graph3dRotationX = Math.max(-1.4, Math.min(1.4, _graph3dRotationX + dy * 0.008));
      }
      _graph3dDrag.x = event.clientX;
      _graph3dDrag.y = event.clientY;
    } else {
      const hovered = _nearestGraph3dNode(event);
      _graph3dHoveredNode = hovered ? hovered.id : '';
      if (hovered) showTooltip(event, hovered);
      else hideTooltip();
    }
    _drawGraphSphere();
  });
  canvas.addEventListener('pointerup', event => {
    if (!_graph3dDrag || event.pointerId !== _graph3dDrag.pointerId) return;
    if (!_graph3dDrag.pan && !_graph3dDrag.moved) {
      const selected = _nearestGraph3dNode(event);
      _graph3dSelectedNode = selected ? selected.id : '';
      if (selected) nodeClick(selected);
    }
    _graph3dDrag = null;
    _drawGraphSphere();
  });
  canvas.addEventListener('pointercancel', () => {
    _graph3dDrag = null;
  });
  canvas.addEventListener('contextmenu', event => event.preventDefault());
  canvas.addEventListener('wheel', event => {
    if (!_graph3dEnabled) return;
    event.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const anchorX = event.clientX - rect.left - canvas.clientWidth / 2 - _graph3dPanX;
    const anchorY = event.clientY - rect.top - canvas.clientHeight / 2 - _graph3dPanY;
    const previousZoom = _graph3dZoom;
    _graph3dZoom = Math.max(0.15, Math.min(80, _graph3dZoom * (event.deltaY < 0 ? 1.18 : 0.85)));
    const zoomRatio = _graph3dZoom / previousZoom;
    _graph3dPanX -= anchorX * (zoomRatio - 1);
    _graph3dPanY -= anchorY * (zoomRatio - 1);
    _updateGraph3DZoomLabel();
    _drawGraphSphere();
  }, {passive: false});
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (_graph3dEnabled) _drawGraphSphere();
    }).observe(canvas);
  }
  window.addEventListener('resize', () => {
    if (_graph3dEnabled) _drawGraphSphere();
  });
}

function _collectGraphFiles(tree, files = []) {
  if (!tree) return files;
  files.push(...(tree.files || []));
  for (const child of tree.children || []) _collectGraphFiles(child, files);
  return files;
}

function _graph3dNodeColor(node) {
  if (node.id === _graph3dRootNodeId) return '#f0c674';
  return _nodeColor(node);
}

function _graph3dNodeRadius(node) {
  if (node.id === _graph3dRootNodeId) return 9;
  if (node.type === 'route') return 7;
  if (node.type === 'file') return 5.5;
  return 4;
}

function _graph3dDepths(nodes, edges, rootId) {
  const adjacency = new Map(nodes.map(node => [node.id, []]));
  edges.forEach(edge => {
    if (adjacency.has(edge.source) && adjacency.has(edge.target)) {
      adjacency.get(edge.source).push(edge.target);
      adjacency.get(edge.target).push(edge.source);
    }
  });
  const depths = new Map([[rootId, 0]]);
  const queue = [rootId];
  let head = 0;
  while (head < queue.length) {
    const current = queue[head++];
    for (const neighbor of adjacency.get(current) || []) {
      if (depths.has(neighbor)) continue;
      depths.set(neighbor, depths.get(current) + 1);
      queue.push(neighbor);
    }
  }
  return depths;
}

function _updateGraph3DZoomLabel() {
  const label = document.getElementById('graph-3d-zoom-level');
  if (label) label.textContent = `${Math.round(_graph3dZoom * 100)}%`;
}

function adjustGraph3DZoom(factor) {
  _graph3dZoom = Math.max(0.15, Math.min(80, _graph3dZoom * factor));
  _updateGraph3DZoomLabel();
  _drawGraphSphere();
}

function _setGraphSphereData(graphData, fileTree) {
  if (!graphData) graphData = {nodes: [], edges: []};
  const fileByPath = new Map(_collectGraphFiles(fileTree).map(file => [file.rel_path, file]));
  const nodesById = new Map();
  const includeFiles = _activeFilters.has('file');
  const requestedRootId = _graphCenterNodeId();
  const rootId = graphData.nodes.some(node => node.id === requestedRootId)
    ? requestedRootId : 'file:main.py';
  _graph3dRootNodeId = rootId;

  const visible = _visibleNodes(_zoomLevel);
  visible.nodes.forEach(node => {
    if (node.type === 'file') {
      if (includeFiles || node.id === rootId || node.id === 'file:main.py') {
        nodesById.set(node.id, {
          ...node,
          ext: (fileByPath.get(node.file) || {}).ext || '.py',
        });
      }
    } else {
      nodesById.set(node.id, {...node});
    }
  });

  const rootNode = graphData.nodes.find(node => node.id === rootId);
  if (rootNode && !nodesById.has(rootId)) {
    nodesById.set(rootId, {...rootNode});
  } else if (rootId === 'file:main.py' && !nodesById.has(rootId)) {
    const mainFile = fileByPath.get('main.py');
    nodesById.set('file:main.py', {
      id: 'file:main.py',
      label: 'main.py',
      type: 'file',
      file: 'main.py',
      status: (mainFile || {}).status || 'active',
      ext: '.py',
      group: 'files',
    });
  }

  const edgesByKey = new Map();
  visible.edges.forEach(edge => {
    if (!nodesById.has(edge.source) || !nodesById.has(edge.target)) return;
    edgesByKey.set(`${edge.type}:${edge.source}:${edge.target}`, {...edge});
  });
  nodesById.forEach(node => {
    if (node.type === 'file' || !node.file) return;
    const fileId = `file:${node.file}`;
    if (nodesById.has(fileId)) {
      edgesByKey.set(`belongs:${fileId}:${node.id}`, {
        source: fileId, target: node.id, type: 'belongs', status: 'active',
      });
    }
  });

  const nodes = [...nodesById.values()];
  const edges = [...edgesByKey.values()];
  const depths = _graph3dDepths(nodes, edges, rootId);
  const maxDepth = nodes.reduce((max, node) =>
    Math.max(max, depths.has(node.id) ? depths.get(node.id) : 0), 0);
  const layers = new Map();
  nodes.forEach(node => {
    const depth = node.id === rootId ? 0 :
      depths.has(node.id) ? depths.get(node.id) : maxDepth + 1;
    node.depth = depth;
    node.connected = depths.has(node.id);
    if (!layers.has(depth)) layers.set(depth, []);
    layers.get(depth).push(node);
  });

  const spacing = 260;
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  let previousRadius = 0;
  const layoutNodes = [];
  [...layers.keys()].sort((a, b) => a - b).forEach(depth => {
    const layer = layers.get(depth).sort((a, b) => a.id.localeCompare(b.id));
    if (depth === 0) {
      layoutNodes.push({...layer[0], x: 0, y: 0, z: 0});
      return;
    }
    const densityRadius = spacing * Math.sqrt(layer.length / (4 * Math.PI));
    const shellRadius = Math.max(previousRadius + spacing * 1.4, depth * spacing, densityRadius);
    previousRadius = shellRadius;
    layer.forEach((node, index) => {
      const vertical = 1 - 2 * (index + 0.5) / layer.length;
      const ringRadius = Math.sqrt(1 - vertical * vertical);
      const angle = index * goldenAngle + depth * 0.73;
      layoutNodes.push({
        ...node,
        x: Math.cos(angle) * ringRadius * shellRadius,
        y: vertical * shellRadius,
        z: Math.sin(angle) * ringRadius * shellRadius,
      });
    });
  });

  _graph3dNodes = layoutNodes;
  _graph3dEdges = edges;
  _graph3dProjected = [];
  _graph3dSelectedNode = '';
  _graph3dHoveredNode = '';
}

function _drawGraphSphere() {
  const canvas = document.getElementById('graph-3d-canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);

  if (!_graph3dNodes.length) return;
  const cy = Math.cos(_graph3dRotationY), sy = Math.sin(_graph3dRotationY);
  const cx = Math.cos(_graph3dRotationX), sx = Math.sin(_graph3dRotationX);
  const maxRadius = _graph3dNodes.reduce((max, node) => Math.max(max,
    Math.sqrt(node.x * node.x + node.y * node.y + node.z * node.z)), 1);
  const scale = Math.min(width, height) * 0.44 / maxRadius * _graph3dZoom;
  const positions = new Map();
  _graph3dProjected = _graph3dNodes.map(node => {
    const x = node.x * cy + node.z * sy;
    const z0 = -node.x * sy + node.z * cy;
    const y = node.y * cx - z0 * sx;
    const z = node.y * sx + z0 * cx;
    const perspective = 1.25 / (1.25 + z * scale / Math.min(width, height));
    const point = {
      node,
      x: width / 2 + _graph3dPanX + x * scale * perspective,
      y: height / 2 + _graph3dPanY + y * scale * perspective,
      z,
      perspective,
    };
    point.radius = _graph3dNodeRadius(node) * Math.max(0.7, Math.min(1.8, perspective));
    positions.set(node.id, point);
    return point;
  });

  for (const edge of _graph3dEdges) {
    const source = positions.get(edge.source), target = positions.get(edge.target);
    if (!source || !target) continue;
    const focused = _graph3dSelectedNode &&
      (edge.source === _graph3dSelectedNode || edge.target === _graph3dSelectedNode);
    const opacity = focused ? 0.92 : source.z > 0 && target.z > 0 ? 0.035 :
      source.z > 0 || target.z > 0 ? 0.08 : edge.type === 'imports' ? 0.32 : 0.2;
    ctx.strokeStyle = focused ? `rgba(125,211,252,${opacity})` :
      `rgba(148,163,184,${opacity})`;
    ctx.lineWidth = focused ? 1.8 : edge.type === 'imports' ? 1.1 : 0.75;
    ctx.beginPath();
    ctx.moveTo(source.x, source.y);
    ctx.lineTo(target.x, target.y);
    ctx.stroke();
  }

  const selectedNeighbors = new Set();
  if (_graph3dSelectedNode) {
    _graph3dEdges.forEach(edge => {
      if (edge.source === _graph3dSelectedNode) selectedNeighbors.add(edge.target);
      if (edge.target === _graph3dSelectedNode) selectedNeighbors.add(edge.source);
    });
  }
  _graph3dProjected.slice().sort((a, b) => {
    if (a.node.id === _graph3dRootNodeId) return 1;
    if (b.node.id === _graph3dRootNodeId) return -1;
    return b.z - a.z;
  }).forEach(point => {
    const focused = point.node.id === _graph3dSelectedNode || point.node.id === _graph3dHoveredNode;
    const root = point.node.id === _graph3dRootNodeId;
    const linkedToSelection = selectedNeighbors.has(point.node.id);
    const selectionOpacity = _graph3dSelectedNode && !focused && !linkedToSelection ? 0.22 : 1;
    const depthOpacity = point.z > 0 ? 0.12 : point.node.connected ? 1 : 0.55;
    ctx.globalAlpha = focused || root ? 1 : selectionOpacity * depthOpacity;
    ctx.fillStyle = _graph3dNodeColor(point.node);
    ctx.beginPath();
    ctx.arc(point.x, point.y, focused || root ? point.radius + 2 : point.radius, 0, Math.PI * 2);
    ctx.fill();
    if (root || focused) {
      ctx.globalAlpha = 1;
      ctx.fillStyle = '#fff';
      ctx.font = root ? 'bold 12px sans-serif' : '10px sans-serif';
      ctx.fillText(point.node.label || point.node.file || point.node.id,
        point.x + point.radius + 4, point.y - 4);
    }
  });
  ctx.globalAlpha = 1;
  ctx.fillStyle = '#aabbd0';
  ctx.font = '11px sans-serif';
  const root = _graph3dNodes.find(node => node.id === _graph3dRootNodeId);
  ctx.fillText(
    `${_graph3dNodes.length.toLocaleString()} nodes · ${_graph3dEdges.length.toLocaleString()} links · ${root ? root.label : 'main.py'} centered`,
    14, 20,
  );
}

function _nearestGraph3dNode(event) {
  const canvas = document.getElementById('graph-3d-canvas');
  const rect = canvas.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  let closest = null;
  let distance = Infinity;
  for (const point of _graph3dProjected) {
    const candidate = (point.x - x) ** 2 + (point.y - y) ** 2;
    if (candidate < distance && candidate < (point.radius + 7) ** 2) {
      distance = candidate;
      closest = point.node;
    }
  }
  return closest;
}

function toggleGraph3D() {
  _graph3dEnabled = !_graph3dEnabled;
  document.getElementById('graph-container').classList.toggle('rotate-3d', _graph3dEnabled);
  const button = document.getElementById('graph-3d-toggle');
  button.setAttribute('aria-pressed', String(_graph3dEnabled));
  button.textContent = _graph3dEnabled ? '2D View' : '3D Sphere';
  button.title = _graph3dEnabled ? 'Return to the 2D architecture graph' :
    'Show the Diagnostics relationship graph as a rotating 3D sphere';
  document.getElementById('graph-tooltip').style.display = 'none';
  _updateGraph3DZoomLabel();
  if (_graph3dEnabled) {
    if (_simulation) _simulation.stop();
    _setGraphSphereData(_graphData, _data && _data.file_tree);
    _drawGraphSphere();
  } else {
    _renderGraph();
  }
}

function setupTabs() {
  document.querySelectorAll('.tab').forEach(t => {
    t.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
      document.querySelectorAll('.tab-pane').forEach(x => x.classList.remove('active'));
      t.classList.add('active');
      document.getElementById('pane-' + t.dataset.tab).classList.add('active');
      if (t.dataset.tab === 'services') loadServices();
    });
  });
}

function setupResizeHandle() {
  const handle = document.getElementById('tree-resize');
  const panel  = document.getElementById('tree-panel');
  let dragging = false, startX = 0, startW = 0;
  handle.addEventListener('mousedown', e => {
    dragging = true; startX = e.clientX; startW = panel.offsetWidth;
    document.body.style.userSelect = 'none';
  });
  document.addEventListener('mousemove', e => {
    if (!dragging) return;
    panel.style.width = Math.max(0, Math.min(500, startW + e.clientX - startX)) + 'px';
  });
  document.addEventListener('mouseup', () => {
    dragging = false; document.body.style.userSelect = '';
  });
}

// ════════════════════════════════════════════════════════════
//  Scan
// ════════════════════════════════════════════════════════════
async function startScan() {
  showOverlay('Scanning workspace…');
  const statusEl = document.getElementById('scan-status');
  try {
    const scanUrl = new URL('/sys/api/scan', window.location.origin);
    const workspaceId = new URLSearchParams(window.location.search).get('workspace_id');
    if (workspaceId) scanUrl.searchParams.set('workspace_id', workspaceId);
    const res = await fetch(scanUrl);
    const payload = await res.json();
    if (!res.ok) throw new Error(payload.error || `HTTP ${res.status}`);
    _data = payload;
    if (_data.error) {
      hideOverlay();
      if (statusEl) statusEl.textContent = '⚠ Scan error: ' + _data.error;
      return;
    }
    applyData(_data);
    if (_data.workspace_activity_error && statusEl) {
      statusEl.textContent += ' ⚠ ' + _data.workspace_activity_error;
    }
  } catch(e) {
    hideOverlay();
    if (statusEl) statusEl.textContent = '⚠ ' + e;
    console.error('startScan error:', e);
  }
}

function applyData(data) {
  try { updateSummaryChips(data.summary); } catch(e) { console.error('updateSummaryChips', e); }
  try { renderFileTree(data.file_tree); } catch(e) { console.error('renderFileTree', e); }
  try { renderRoutes(data.routes || []); } catch(e) { console.error('renderRoutes', e); }
  try { renderFiles(data.files || []); } catch(e) { console.error('renderFiles', e); }
  try { renderIssues(data.issues || []); } catch(e) { console.error('renderIssues', e); }
  try {
    buildGraph(data.graph || {nodes:[],edges:[]}, data.file_tree);
  } catch(e) {
    console.warn('Graph render skipped (D3 unavailable?):', e);
    const gp = document.getElementById('graph-panel');
    if (gp) gp.innerHTML = '<div style="padding:24px;color:var(--muted);text-align:center">⚠ Graph unavailable (D3 failed to load — check network)</div>';
  }
  try { updateStatusBar(data.summary); } catch(e) { console.error('updateStatusBar', e); }
  document.getElementById('scan-status').textContent =
    `Last scan: ${new Date().toLocaleTimeString()} (${data.scan_time}s)`;
  document.getElementById('sb-scan-time').textContent = `Scan: ${data.scan_time}s`;
  hideOverlay();
}

// ════════════════════════════════════════════════════════════
//  Summary chips
// ════════════════════════════════════════════════════════════
function updateSummaryChips(s) {
  const el = document.getElementById('summary-chips');
  el.innerHTML = `
    <div class="chip ok">📁 ${s.total_files} files</div>
    <div class="chip info">🐍 ${s.python_files} Python</div>
    <div class="chip info">🔌 ${s.routes} routes</div>
    <div class="chip info">⚙ ${s.functions} functions</div>
    ${s.errors > 0   ? `<div class="chip err">❌ ${s.errors} errors</div>` : ''}
    ${s.warnings > 0 ? `<div class="chip warn">⚠ ${s.warnings} warnings</div>` : ''}
    <div class="chip">${s.orphan_functions} orphan fns</div>
  `;
  // Update tab counts
  document.getElementById('cnt-routes').textContent   = s.routes;
  document.getElementById('cnt-files').textContent    = s.python_files;
  document.getElementById('cnt-issues').textContent   = s.issues;
  document.getElementById('cnt-services').textContent = '?';
}

function updateStatusBar(s) {
  document.getElementById('sb-routes').textContent  = s.routes;
  document.getElementById('sb-fns').textContent     = s.functions;
  document.getElementById('sb-errors').textContent  = s.errors;
  document.getElementById('sb-warns').textContent   = s.warnings;
}

// ════════════════════════════════════════════════════════════
//  File Tree
// ════════════════════════════════════════════════════════════
function renderFileTree(tree) {
  const el = document.getElementById('tree-content');
  el.innerHTML = '';
  renderTreeNode(el, tree, 0);
}

function renderTreeNode(container, node, depth) {
  if (node.type === 'dir') {
    const wrap = document.createElement('div');
    wrap.dataset.open = 'true';

    const row = document.createElement('div');
    row.className = 'tree-item';
    row.innerHTML = `
      <span class="indent" style="width:${depth*12}px"></span>
      <span class="arrow" id="arr-${node.name}">▾</span>
      <span class="icon">📂</span>
      <span class="fname">${node.name}</span>
    `;
    row.addEventListener('click', () => {
      const childWrap = wrap.querySelector('.tree-children');
      const arr = row.querySelector('.arrow');
      if (childWrap) {
        const open = wrap.dataset.open === 'true';
        childWrap.style.display = open ? 'none' : '';
        wrap.dataset.open = open ? 'false' : 'true';
        arr.textContent = open ? '▸' : '▾';
      }
    });
    wrap.appendChild(row);

    const childWrap = document.createElement('div');
    childWrap.className = 'tree-children';
    (node.children || []).forEach(child => renderTreeNode(childWrap, child, depth + 1));
    (node.files   || []).forEach(file  => renderFileItem(childWrap, file, depth + 1));
    wrap.appendChild(childWrap);
    container.appendChild(wrap);
  }
}

function renderFileItem(container, file, depth) {
  const row = document.createElement('div');
  row.className = 'tree-item';
  const icon = _fileIcon(file.ext);
  const badge = file.status === 'orphan'
    ? '<span class="badge badge-orphan">orphan</span>'
    : file.status === 'active'
    ? ''
    : '';
  row.innerHTML = `
    <span class="indent" style="width:${depth*12}px"></span>
    <span class="arrow"></span>
    <span class="icon">${icon}</span>
    <span class="fname">${file.name}</span>
    ${badge}
  `;
  if (file.status === 'orphan') row.style.opacity = '0.55';
  row.addEventListener('click', () => inspectFile(file.rel_path, 0));
  container.appendChild(row);
}

function _fileIcon(ext) {
  const icons = {
    '.py':'🐍','.html':'🌐','.js':'📜','.css':'🎨','.json':'📋',
    '.md':'📝','.yml':'⚙','.yaml':'⚙','.sh':'💻','.txt':'📄',
    '.ts':'📘','.jsx':'⚛','.tsx':'⚛','.sql':'🗄','.env':'🔒',
  };
  return icons[ext] || '📄';
}

function filterTree(q) {
  q = q.toLowerCase();
  document.querySelectorAll('#tree-content .tree-item').forEach(row => {
    const name = (row.querySelector('.fname')?.textContent || '').toLowerCase();
    row.style.display = (!q || name.includes(q)) ? '' : 'none';
  });
}

function toggleTree() {
  document.getElementById('tree-panel').classList.toggle('collapsed');
}

// ════════════════════════════════════════════════════════════
//  Routes table
// ════════════════════════════════════════════════════════════
let _routes = [];
let _routeView = [];
const _PAGE = 200;

function renderRoutes(routes) {
  _routes = routes;
  _routeView = routes;
  document.getElementById('routes-count').textContent = `${routes.length} routes`;
  _renderRoutesTable(0);
}

function _routeRow(r, i) {
  const AUTH_HINTS = ['login_required','require_auth','jwt_required','token_required','auth_required'];
  const methods = (r.methods || ['GET']).map(m =>
    `<span class="pill pill-${m.toLowerCase()}">${m}</span>`).join(' ');
  const hasAuth = AUTH_HINTS.some(a =>
    (r.decorators || []).some(d => d.includes(a)) ||
    (r.calls || []).includes(a));
  const authBadge = hasAuth
    ? '<span style="color:var(--green)">✓</span>'
    : '<span style="color:var(--red)">✗</span>';
  const calls = (r.calls || []).slice(0,3).join(', ') + ((r.calls||[]).length > 3 ? '…' : '');
  return `<tr class="clickable" onclick="inspectRoute(_routeView[${i}])">
    <td>${methods}</td>
    <td class="mono">${r.path || ''}</td>
    <td class="mono link">${r.handler || ''}</td>
    <td class="mono" style="color:var(--blue)">${(r.file||'').split('/').pop()}</td>
    <td style="color:var(--muted)">${r.line || ''}</td>
    <td class="mono" style="color:var(--muted);font-size:10px">${calls}</td>
    <td style="text-align:center">${authBadge}</td>
  </tr>`;
}

function _renderRoutesTable(offset) {
  const tbody = document.getElementById('routes-tbody');
  const chunk = _routeView.slice(offset, offset + _PAGE);
  const newRows = chunk.map((r, j) => _routeRow(r, offset + j)).join('');
  if (offset === 0) {
    const rem = _routeView.length - chunk.length;
    const moreBtn = rem > 0
      ? `<tr id="routes-more-row"><td colspan="7" style="text-align:center;padding:8px">
          <button class="header-btn" onclick="_loadMoreRoutes(${offset + _PAGE})">Load ${Math.min(rem,_PAGE)} more (${rem} remaining)</button></td></tr>`
      : '';
    tbody.innerHTML = newRows + moreBtn;
  } else {
    const moreRow = document.getElementById('routes-more-row');
    if (moreRow) moreRow.remove();
    const rem = _routeView.length - (offset + chunk.length);
    const moreBtn = rem > 0
      ? `<tr id="routes-more-row"><td colspan="7" style="text-align:center;padding:8px">
          <button class="header-btn" onclick="_loadMoreRoutes(${offset + _PAGE})">Load ${Math.min(rem,_PAGE)} more (${rem} remaining)</button></td></tr>`
      : '';
    tbody.insertAdjacentHTML('beforeend', newRows + moreBtn);
  }
}

function _loadMoreRoutes(offset) { _renderRoutesTable(offset); }

function filterRoutes(q) {
  q = q.toLowerCase();
  _routeView = q ? _routes.filter(r =>
    (r.path||'').toLowerCase().includes(q) ||
    (r.handler||'').toLowerCase().includes(q) ||
    (r.methods||[]).some(m => m.toLowerCase().includes(q))
  ) : _routes;
  document.getElementById('routes-count').textContent = `${_routeView.length} of ${_routes.length}`;
  _renderRoutesTable(0);
}

// ════════════════════════════════════════════════════════════
//  Files table
// ════════════════════════════════════════════════════════════
let _files = [];
let _fileView = [];

function renderFiles(files) {
  _files = files;
  _fileView = files;
  document.getElementById('files-count').textContent = `${files.length} Python files`;
  _renderFilesTable(0);
}

function _fileRow(f) {
  const sz = f.size > 1024*1024
    ? (f.size/1024/1024).toFixed(1)+'MB'
    : f.size > 1024 ? (f.size/1024).toFixed(0)+'KB' : f.size+'B';
  const stpill = f.status === 'active'
    ? '<span class="pill pill-active">active</span>'
    : f.has_error
    ? '<span class="pill pill-error">error</span>'
    : '<span class="pill pill-orphan">orphan</span>';
  return `<tr class="clickable" onclick="inspectFile('${f.rel_path}',0)">
    <td class="mono link">${f.rel_path}</td>
    <td style="color:var(--muted);text-align:right">${f.lines.toLocaleString()}</td>
    <td style="text-align:center">${f.routes > 0 ? `<span style="color:var(--node-route)">${f.routes}</span>` : '<span style="color:var(--muted)">0</span>'}</td>
    <td style="text-align:center">${f.functions > 0 ? `<span style="color:var(--node-fn)">${f.functions}</span>` : '<span style="color:var(--muted)">0</span>'}</td>
    <td style="text-align:center;color:var(--muted)">${f.imports}</td>
    <td style="text-align:right;color:var(--muted)">${sz}</td>
    <td>${stpill}</td>
  </tr>`;
}

function _renderFilesTable(offset) {
  const tbody = document.getElementById('files-tbody');
  const chunk = _fileView.slice(offset, offset + _PAGE);
  const newRows = chunk.map(f => _fileRow(f)).join('');
  if (offset === 0) {
    const rem = _fileView.length - chunk.length;
    const moreBtn = rem > 0
      ? `<tr id="files-more-row"><td colspan="7" style="text-align:center;padding:8px">
          <button class="header-btn" onclick="_loadMoreFiles(${offset + _PAGE})">Load ${Math.min(rem,_PAGE)} more (${rem} remaining)</button></td></tr>`
      : '';
    tbody.innerHTML = newRows + moreBtn;
  } else {
    const moreRow = document.getElementById('files-more-row');
    if (moreRow) moreRow.remove();
    const rem = _fileView.length - (offset + chunk.length);
    const moreBtn = rem > 0
      ? `<tr id="files-more-row"><td colspan="7" style="text-align:center;padding:8px">
          <button class="header-btn" onclick="_loadMoreFiles(${offset + _PAGE})">Load ${Math.min(rem,_PAGE)} more (${rem} remaining)</button></td></tr>`
      : '';
    tbody.insertAdjacentHTML('beforeend', newRows + moreBtn);
  }
}

function _loadMoreFiles(offset) { _renderFilesTable(offset); }

function filterFiles(q) {
  q = q.toLowerCase();
  _fileView = q ? _files.filter(f => f.rel_path.toLowerCase().includes(q)) : _files;
  document.getElementById('files-count').textContent = `${_fileView.length} of ${_files.length}`;
  _renderFilesTable(0);
}

function sortTable(which, col) {
  const key = which + '.' + col;
  _sortStates[key] = !_sortStates[key];
  const asc = _sortStates[key];
  if (which === 'routes') {
    _routeView.sort((a,b) => {
      const av = a[col]||'', bv = b[col]||'';
      return asc ? (av > bv ? 1 : -1) : (av < bv ? 1 : -1);
    });
    _renderRoutesTable(0);
  } else {
    _fileView.sort((a,b) => {
      const av = a[col]||0, bv = b[col]||0;
      return asc ? (av > bv ? 1 : -1) : (av < bv ? 1 : -1);
    });
    _renderFilesTable(0);
  }
}

// ════════════════════════════════════════════════════════════
//  Issues
// ════════════════════════════════════════════════════════════
let _issues = [];
let _issueView = [];

function renderIssues(issues) {
  _issues = issues;
  _issueView = issues;
  _renderIssuesList(0);
}

function _renderIssuesList(offset) {
  const el = document.getElementById('issues-list');
  document.getElementById('issues-count').textContent = `${_issueView.length} issues`;
  if (!_issueView.length) {
    el.innerHTML = '<div style="padding:40px;text-align:center;color:var(--muted)">✅ No issues found</div>';
    return;
  }
  const chunk = _issueView.slice(offset, offset + _PAGE);
  const newHtml = chunk.map(i => {
    const sevClass = `sev-${i.severity}`;
    const meta = [i.file, i.line ? `line ${i.line}` : ''].filter(Boolean).join(' · ');
    return `<div class="issue-row" onclick="inspectFile('${i.file}',${i.line||0})">
      <div class="issue-sev ${sevClass}"></div>
      <div class="issue-body">
        <div class="issue-msg">${i.message}</div>
        <div class="issue-meta">${meta} · <span style="color:var(--muted)">${i.type||''}</span></div>
        ${i.suggestion ? `<div class="issue-suggest">💡 ${i.suggestion}</div>` : ''}
      </div>
    </div>`;
  }).join('');
  const rem = _issueView.length - (offset + chunk.length);
  const moreBtn = rem > 0
    ? `<div id="issues-more-row" style="text-align:center;padding:8px">
        <button class="header-btn" onclick="_loadMoreIssues(${offset + _PAGE})">Load ${Math.min(rem,_PAGE)} more (${rem} remaining)</button></div>`
    : '';
  if (offset === 0) {
    el.innerHTML = newHtml + moreBtn;
  } else {
    const moreRow = document.getElementById('issues-more-row');
    if (moreRow) moreRow.remove();
    el.insertAdjacentHTML('beforeend', newHtml + moreBtn);
  }
}

function _loadMoreIssues(offset) { _renderIssuesList(offset); }

function filterIssues(q) {
  q = (document.getElementById('issues-filter')?.value || '').toLowerCase();
  const showErr  = document.getElementById('sev-error')?.checked ?? true;
  const showWarn = document.getElementById('sev-warning')?.checked ?? true;
  const showInfo = document.getElementById('sev-info')?.checked ?? true;
  _issueView = _issues.filter(i => {
    if (i.severity === 'error'   && !showErr)  return false;
    if (i.severity === 'warning' && !showWarn) return false;
    if (i.severity === 'info'    && !showInfo) return false;
    if (!q) return true;
    return (i.message||'').toLowerCase().includes(q) ||
           (i.file||'').toLowerCase().includes(q);
  });
  _renderIssuesList(0);
}

// ════════════════════════════════════════════════════════════
//  Services
// ════════════════════════════════════════════════════════════
async function loadServices() {
  try {
    const res = await fetch('/sys/api/services');
    const data = await res.json();
    const svcs = data.services || [];
    document.getElementById('cnt-services').textContent = svcs.length;
    document.getElementById('services-count').textContent = `${svcs.filter(s=>s.status==='running').length} running`;
    const grid = document.getElementById('services-grid');
    if (!svcs.length) {
      grid.innerHTML = '<div style="padding:40px;color:var(--muted)">No running services detected.</div>';
      return;
    }
    grid.innerHTML = svcs.map(s => `
      <div class="svc-card ${s.status}">
        <div class="svc-name">${s.name}</div>
        <div class="svc-meta">
          <span class="svc-badge ${s.status}">${s.status}</span>
          ${s.pid ? `PID: <b>${s.pid}</b>` : ''}
          ${s.port ? `Port: <b>${s.port}</b>` : ''}
          ${s.entry_point ? `Entry: <code>${s.entry_point}</code>` : ''}
        </div>
        ${s.port ? `
        <div class="svc-actions">
          <a class="svc-btn" href="http://localhost:${s.port}" target="_blank">🌐 Open</a>
        </div>` : ''}
      </div>
    `).join('');
  } catch(e) {
    document.getElementById('services-grid').innerHTML =
      `<div style="padding:20px;color:var(--red)">Error loading services: ${e}</div>`;
  }
}

// ════════════════════════════════════════════════════════════
//  D3 Graph
// ════════════════════════════════════════════════════════════
const NODE_COLORS = {
  route:'#7c3aed', function:'#2563eb', handler:'#059669',
  file:'#0891b2', external:'#dc2626', flask:'#6366f1',
  template:'#d97706', orphan:'#4b5563', unknown:'#4b5563',
};

function _nodeColor(d) {
  if (d.status === 'orphan') return NODE_COLORS.orphan;
  return NODE_COLORS[d.type] || '#6b7280';
}

function buildGraph(graphData, fileTree) {
  _graphData = graphData;
  _graphFileTree = fileTree || (_data && _data.file_tree);
  if (!_graph3dEnabled && typeof d3 === 'undefined') throw new Error('D3 not loaded');
  _updateGraphModeControls();
  _refreshGraphView();
}

function _refreshGraphView() {
  if (!_graphData) return;
  if (_graph3dEnabled) {
    _setGraphSphereData(_graphData, _graphFileTree);
    _drawGraphSphere();
    return;
  }
  _renderGraph();
}

function _visibleNodes(level) {
  if (!_graphData) return {nodes:[], edges:[], depths:new Map()};
  let nodes = _graphData.nodes.filter(n => _activeFilters.has(n.type) ||
    (n.status === 'orphan' && _activeFilters.has('orphan')));

  if (level === 'overview') {
    // Only file-level and route nodes
    nodes = nodes.filter(n => n.type === 'file' || n.type === 'route');
  } else if (level === 'module') {
    // Routes + handlers, no deep utils
    nodes = nodes.filter(n => n.type === 'file' || n.type === 'route' ||
      (n.type === 'function' && n.group === 'handlers'));
  }
  // 'detail' = all nodes

  const rootId = _graphCenterNodeId();
  if (_graphMode !== 'overview' && !nodes.some(node => node.id === rootId)) {
    const root = _graphData.nodes.find(node => node.id === rootId);
    if (root) nodes.push(root);
  }

  const nodeIds = new Set(nodes.map(n => n.id));
  let edges = _graphData.edges.filter(e =>
    nodeIds.has(e.source) && nodeIds.has(e.target) &&
    !(level === 'overview' && e.type === 'calls'));

  if (_graphMode !== 'overview') {
    return _graphNeighborhood(nodes, edges, rootId, _graphModeDepths[_graphMode]);
  }
  return {nodes, edges, depths:new Map()};
}

function _graphCenterNodeId() {
  return _graphMode === 'overview' ? 'file:main.py' : _graphFocusNodeId;
}

function _graphNeighborhood(nodes, edges, rootId, maxDepth) {
  const nodeIds = new Set(nodes.map(node => node.id));
  if (!nodeIds.has(rootId)) return {nodes, edges, depths:new Map()};

  const adjacency = new Map(nodes.map(node => [node.id, []]));
  edges.forEach(edge => {
    adjacency.get(edge.source).push(edge.target);
    adjacency.get(edge.target).push(edge.source);
  });
  const depths = new Map([[rootId, 0]]);
  const queue = [rootId];
  for (let index = 0; index < queue.length; index++) {
    const current = queue[index];
    if (depths.get(current) >= maxDepth) continue;
    for (const neighbor of adjacency.get(current) || []) {
      if (depths.has(neighbor)) continue;
      depths.set(neighbor, depths.get(current) + 1);
      queue.push(neighbor);
    }
  }
  const visibleIds = new Set(depths.keys());
  return {
    nodes: nodes.filter(node => visibleIds.has(node.id)),
    edges: edges.filter(edge => visibleIds.has(edge.source) && visibleIds.has(edge.target)),
    depths,
  };
}

function _renderGraph() {
  const container = document.getElementById('graph-container');
  const w = container.clientWidth || 800;
  const h = container.clientHeight || 600;

  if (_simulation) _simulation.stop();
  d3.select('#graph-svg').selectAll('*').remove();

  const {nodes, edges, depths} = _visibleNodes(_zoomLevel);
  if (!nodes.length) return;

  // Clone for simulation
  const simNodes = nodes.map(n => ({...n}));
  simNodes.forEach(node => { node.focusDepth = depths.get(node.id) || 0; });
  const nodeById  = new Map(simNodes.map(n => [n.id, n]));
  const simEdges  = edges
    .map(e => ({...e, source: nodeById.get(e.source), target: nodeById.get(e.target)}))
    .filter(e => e.source && e.target);

  const svg = d3.select('#graph-svg')
    .attr('width', w).attr('height', h);

  // Arrow markers
  const defs = svg.append('defs');
  ['active','dead','orphan','imports'].forEach(t => {
    defs.append('marker')
      .attr('id', `arrow-${t}`)
      .attr('viewBox','0 -4 8 8').attr('refX',12).attr('refY',0)
      .attr('markerWidth',6).attr('markerHeight',6).attr('orient','auto')
      .append('path').attr('d','M0,-4L8,0L0,4')
      .attr('fill', t==='dead'?'#f85149':t==='orphan'?'#4b5563':t==='imports'?'#30363d':'#8b949e');
  });

  const zoom = d3.zoom().scaleExtent([0.1, 4])
    .on('zoom', e => g.attr('transform', e.transform));
  svg.call(zoom);

  const g = svg.append('g');

  // Edges
  const link = g.append('g').selectAll('line')
    .data(simEdges).join('line')
    .attr('stroke', d => d.type === 'imports' ? '#30363d' : d.status === 'dead' ? '#f85149' : '#444c56')
    .attr('stroke-width', d => d.type === 'calls' ? 1.5 : 1)
    .attr('stroke-dasharray', d => d.type === 'imports' ? '3,3' : d.status === 'dead' ? '4,2' : null)
    .attr('marker-end', d => `url(#arrow-${d.type === 'imports' ? 'imports' : d.status || 'active'})`);

  // Dead edge warning icon
  const deadEdgeLabels = g.append('g').selectAll('text')
    .data(simEdges.filter(e => e.status === 'dead')).join('text')
    .attr('font-size', 10).attr('fill', '#f85149').attr('text-anchor','middle').text('⚠');

  // Nodes
  const node = g.append('g').selectAll('g')
    .data(simNodes).join('g')
    .attr('cursor', 'pointer')
    .call(d3.drag()
      .on('start', (event, d) => {
        if (!event.active) _simulation.alphaTarget(0.3).restart();
        d.fx = d.x; d.fy = d.y;
      })
      .on('drag', (event, d) => { d.fx = event.x; d.fy = event.y; })
      .on('end', (event, d) => {
        if (!event.active) _simulation.alphaTarget(0);
        d.fx = null; d.fy = null;
      }))
    .on('click', (event, d) => { event.stopPropagation(); nodeClick(d); })
    .on('mouseover', (event, d) => showTooltip(event, d))
    .on('mousemove', (event) => moveTooltip(event))
    .on('mouseout', () => hideTooltip());

  // Node shape
  node.each(function(d) {
    const sel = d3.select(this);
    const color = _nodeColor(d);
    const r = d.type === 'route' ? 16 : d.type === 'file' ? 18 : 12;
    const isDead = d.status === 'orphan';

    if (d.type === 'file') {
      sel.append('rect')
        .attr('x', -r).attr('y', -r).attr('width', r*2).attr('height', r*2)
        .attr('rx', 4).attr('fill', color + '33').attr('stroke', color)
        .attr('stroke-width', isDead ? 1 : 1.5)
        .attr('stroke-dasharray', isDead ? '3,2' : null);
    } else if (d.type === 'route') {
      sel.append('rect')
        .attr('x', -r*1.8).attr('y', -r*0.7).attr('width', r*3.6).attr('height', r*1.4)
        .attr('rx', r*0.7).attr('fill', color + '33').attr('stroke', color)
        .attr('stroke-width', 1.5);
    } else {
      sel.append('circle')
        .attr('r', r).attr('fill', color + '33').attr('stroke', color)
        .attr('stroke-width', isDead ? 1 : 1.5)
        .attr('stroke-dasharray', isDead ? '3,2' : null);
    }

    // Label
    sel.append('text')
      .attr('dy', r + 12)
      .attr('text-anchor', 'middle')
      .attr('font-size', 9)
      .attr('fill', isDead ? '#6b7280' : '#8b949e')
      .text(d.label.length > 20 ? d.label.slice(0,18)+'…' : d.label);
  });

  // Simulation
  _simulation = d3.forceSimulation(simNodes)
    .force('link', d3.forceLink(simEdges).distance(d =>
      d.type === 'imports' ? 180 : d.source.type === 'route' ? 100 : 70).strength(0.4))
    .force('charge', d3.forceManyBody().strength(-200))
    .force('center', d3.forceCenter(w/2, h/2))
    .force('collide', d3.forceCollide(30))
    .force('radial', _graphMode === 'overview' ? null :
      d3.forceRadial(d => d.focusDepth * 145, w/2, h/2).strength(0.7))
    .on('tick', () => {
      link
        .attr('x1', d => d.source.x).attr('y1', d => d.source.y)
        .attr('x2', d => d.target.x).attr('y2', d => d.target.y);
      deadEdgeLabels
        .attr('x', d => (d.source.x + d.target.x)/2)
        .attr('y', d => (d.source.y + d.target.y)/2);
      node.attr('transform', d => `translate(${d.x},${d.y})`);
    });

  svg.on('click', () => {
    document.getElementById('graph-tooltip').style.display = 'none';
  });
}

function setZoom(level) {
  _zoomLevel = level;
  ['overview','module','detail'].forEach(l => {
    document.getElementById('zb-'+l).classList.toggle('active', l === level);
  });
  _refreshGraphView();
}

function _updateGraphModeControls() {
  const modes = ['overview','focus','deep-dive'];
  modes.forEach(mode => {
    const button = document.getElementById(`gm-${mode}`);
    if (!button) return;
    const active = _graphMode === mode;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  const exploring = _graphMode !== 'overview';
  const depthControl = document.getElementById('graph-depth-control');
  if (depthControl) depthControl.hidden = !exploring;
  const depthSelect = document.getElementById('graph-depth-select');
  if (depthSelect && exploring) depthSelect.value = String(_graphModeDepths[_graphMode]);
  const rootButton = document.getElementById('graph-focus-root');
  if (rootButton) rootButton.hidden = !exploring || _graphFocusNodeId === 'file:main.py';
  const context = document.getElementById('graph-mode-context');
  if (!context) return;
  if (!exploring) {
    context.textContent = 'Full application map';
    return;
  }
  const focusedNode = _graphData && _graphData.nodes.find(node => node.id === _graphFocusNodeId);
  const label = focusedNode ? focusedNode.label : _graphFocusNodeId.replace(/^file:/, '');
  const depth = _graphModeDepths[_graphMode];
  context.textContent = `${_graphMode === 'focus' ? 'Focus' : 'Deep Dive'}: ${label} · ${depth} hop${depth === 1 ? '' : 's'}`;
}

function setGraphMode(mode) {
  if (!['overview','focus','deep-dive'].includes(mode) || mode === _graphMode) return;
  if (_graphMode === 'overview' && mode !== 'overview') {
    _overviewZoomLevel = _zoomLevel;
    _zoomLevel = 'detail';
  } else if (mode === 'overview') {
    _zoomLevel = _overviewZoomLevel;
  }
  _graphMode = mode;
  _updateGraphModeControls();
  ['overview','module','detail'].forEach(level => {
    document.getElementById('zb-' + level).classList.toggle('active', level === _zoomLevel);
  });
  _refreshGraphView();
}

function setGraphDepth(value) {
  const depth = Number.parseInt(value, 10);
  if (_graphMode === 'overview' || !Number.isInteger(depth) || depth < 1 || depth > 5) return;
  _graphModeDepths[_graphMode] = depth;
  _updateGraphModeControls();
  _refreshGraphView();
}

function focusGraphRoot() {
  _graphFocusNodeId = 'file:main.py';
  _updateGraphModeControls();
  _refreshGraphView();
}

function toggleFilter(el) {
  const type = el.dataset.type;
  if (_activeFilters.has(type)) _activeFilters.delete(type);
  else _activeFilters.add(type);
  el.classList.toggle('active', _activeFilters.has(type));
  el.classList.toggle('inactive', !_activeFilters.has(type));
  _refreshGraphView();
}

function resetGraphView() {
  if (_graph3dEnabled) {
    _graph3dRotationX = 0.3;
    _graph3dRotationY = 0.5;
    _graph3dZoom = 1;
    _graph3dPanX = 0;
    _graph3dPanY = 0;
    _graph3dSelectedNode = '';
    _updateGraph3DZoomLabel();
    _drawGraphSphere();
    return;
  }
  _renderGraph();
}

function showTooltip(event, d) {
  const tt = document.getElementById('graph-tooltip');
  document.getElementById('tt-type').textContent = (d.type || '').toUpperCase();
  document.getElementById('tt-name').textContent = d.label;
  document.getElementById('tt-file').textContent = d.file ? `${d.file}:${d.line||'?'}` : '';
  tt.style.display = 'block';
  moveTooltip(event);
}

function moveTooltip(event) {
  const container = document.getElementById('graph-container').getBoundingClientRect();
  const tt = document.getElementById('graph-tooltip');
  tt.style.left = (event.clientX - container.left + 12) + 'px';
  tt.style.top  = (event.clientY - container.top  + 12) + 'px';
}
function hideTooltip() { document.getElementById('graph-tooltip').style.display = 'none'; }

async function nodeClick(d) {
  _graphFocusNodeId = d.id;
  if (_graphMode !== 'overview') {
    _updateGraphModeControls();
    _refreshGraphView();
  }
  if (d.file) {
    await inspectFile(d.file, d.line || 0);
  }
}

// ════════════════════════════════════════════════════════════
//  Inspector
// ════════════════════════════════════════════════════════════
async function inspectFile(relPath, focusLine) {
  if (!relPath) return;
  const requestId = ++_inspectRequestId;
  document.getElementById('inspector').classList.add('open');
  document.getElementById('insp-title').textContent = relPath.split('/').pop();
  document.getElementById('insp-meta').innerHTML =
    `<span class="insp-tag" style="background:var(--bg3);color:var(--blue)">${relPath}</span>
     ${focusLine ? `<span class="insp-tag" style="background:var(--bg3);color:var(--muted)">line ${focusLine}</span>` : ''}`;

  // Build action buttons
  const vscodeUri = `vscode://file/${location.hostname !== 'localhost'
    ? relPath
    : ('c:/Users/Echo/masterchief/' + relPath).replace(/\//g,'\\')}${focusLine ? `:${focusLine}` : ''}`;

  const actions = document.getElementById('insp-actions');
  actions.innerHTML = `
    <a class="insp-btn primary" href="${vscodeUri}">✏️ Open in VS Code</a>
    <button class="insp-btn" onclick="copyPath('${relPath}')">📋 Copy Path</button>
    <a class="insp-btn" href="/sys/api/file?path=${encodeURIComponent(relPath)}" target="_blank">⬇ Raw</a>
  `;

  const inspectedFile = (_data && _data.files || []).find(file => file.rel_path === relPath);
  const runnableExtensions = new Set(['.py', '.ps1', '.sh', '.bash', '.js', '.tf']);
  if (inspectedFile && inspectedFile.status === 'orphan' && runnableExtensions.has((inspectedFile.ext || '').toLowerCase())) {
    const ideaButton = document.createElement('button');
    ideaButton.className = 'insp-btn';
    ideaButton.type = 'button';
    ideaButton.textContent = '🧺 Save as future idea';
    ideaButton.addEventListener('click', () => saveOrphanIdea(relPath, ideaButton));
    actions.appendChild(ideaButton);
  }

  // Load content
  document.getElementById('insp-code').innerHTML =
    '<pre><code style="color:var(--muted);padding:20px">Loading…</code></pre>';

  let data;
  try {
    const res  = await fetch(`/sys/api/file?path=${encodeURIComponent(relPath)}&line=${focusLine}`);
    data = await res.json();
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  } catch(e) {
    if (requestId !== _inspectRequestId) return;
    document.getElementById('insp-code').innerHTML =
      `<pre><code style="color:var(--red);padding:16px">File request failed: ${e.message || e}</code></pre>`;
    return;
  }
  if (requestId !== _inspectRequestId) return;
  if (data.error) {
    document.getElementById('insp-code').innerHTML =
      `<pre><code style="color:var(--red);padding:16px">Error: ${data.error}</code></pre>`;
    return;
  }

  try {
    const lang = {'.py':'python','.js':'javascript','.html':'html','.css':'css',
      '.json':'json','.yml':'yaml','.yaml':'yaml','.sh':'bash','.md':'markdown'}[
        '.' + relPath.split('.').pop()] || 'plaintext';

    const codeEl = document.createElement('code');
    codeEl.className = `language-${lang}`;
    codeEl.textContent = data.content;
    const pre = document.createElement('pre');
    pre.appendChild(codeEl);
    document.getElementById('insp-code').innerHTML = '';
    document.getElementById('insp-code').appendChild(pre);
    hljs.highlightElement(codeEl);

    // Scroll to focus line
    if (focusLine > 1) {
      setTimeout(() => {
        const lines = pre.querySelectorAll
          ? null : null;
        // Approx scroll using line height ~18px
        pre.scrollTop = Math.max(0, (focusLine - 5) * 18);
      }, 50);
    }

    loadSuggestions(relPath, data);
  } catch(e) {
    if (requestId !== _inspectRequestId) return;
    document.getElementById('insp-code').innerHTML =
      `<pre><code style="color:var(--red);padding:16px">Could not display file: ${e.message || e}</code></pre>`;
  }
}

async function saveOrphanIdea(relPath, button) {
  const note = window.prompt(
    `Why might this script be useful later?\n\n${relPath}\n\nThe file will not be moved or changed.`,
    'Review this disconnected script and decide how it could be used.'
  );
  if (note === null) return;

  button.disabled = true;
  button.textContent = 'Saving idea…';
  try {
    const response = await fetch('/api/core-scripts/ideas', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({path: relPath, note}),
    });
    const result = await response.json();
    if (!response.ok || !result.ok) {
      throw new Error(result.error || `Request failed (${response.status})`);
    }
    button.textContent = '✓ Saved to Ideas Basket';
  } catch (error) {
    button.disabled = false;
    button.textContent = '🧺 Save as future idea';
    window.alert(`Could not save this idea: ${error.message}`);
  }
}

async function inspectRoute(r) {
  if (r && typeof r === 'string') r = JSON.parse(r);
  await inspectFile(r.file, r.line || 0);
}

function loadSuggestions(relPath, data) {
  const suggestions = [];
  if (_data) {
    const myIssues = (_data.issues || []).filter(i => i.file === relPath);
    myIssues.forEach(i => {
      suggestions.push({
        icon: i.severity === 'error' ? '❌' : i.severity === 'warning' ? '⚠️' : '💡',
        text: i.message,
        sub: i.suggestion,
      });
    });
  }
  if (data.lines > 1000) {
    suggestions.push({icon:'📐',text:'Large file',sub:'Consider refactoring into smaller modules.'});
  }

  const header = document.getElementById('insp-sug-header');
  const body = document.getElementById('insp-sug-body');
  if (!suggestions.length) {
    header.textContent = '✅ No issues in this file';
    body.innerHTML = '';
    body.style.display = 'none';
    return;
  }
  header.innerHTML =
    `💡 <span id="sug-count">${suggestions.length}</span> Suggestions <span id="sug-arrow">▶</span>`;
  body.innerHTML =
    suggestions.map(s => `
      <div class="sug-item">
        <span class="sug-icon">${s.icon}</span>
        <div>
          <div>${s.text}</div>
          ${s.sub ? `<div style="color:var(--cyan);font-size:10px;margin-top:2px">${s.sub}</div>` : ''}
        </div>
      </div>`).join('');
}

function toggleSuggestions() {
  const body = document.getElementById('insp-sug-body');
  const arrow = document.getElementById('sug-arrow');
  const open = body.style.display !== 'none';
  body.style.display = open ? 'none' : 'block';
  if (arrow) arrow.textContent = open ? '▶' : '▼';
}

function closeInspector() {
  document.getElementById('inspector').classList.remove('open');
}

function copyPath(path) {
  navigator.clipboard.writeText(path).catch(() => {});
}

// ════════════════════════════════════════════════════════════
//  Export
// ════════════════════════════════════════════════════════════
function exportData() {
  if (!_data) { alert('Run a scan first.'); return; }
  const blob = new Blob([JSON.stringify(_data, null, 2)], {type:'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `masterchief-diagnostics-${new Date().toISOString().slice(0,10)}.json`;
  a.click();
}

// ════════════════════════════════════════════════════════════
//  Overlay
// ════════════════════════════════════════════════════════════
function showOverlay(msg) {
  document.getElementById('scan-msg').textContent = msg;
  document.getElementById('scan-overlay').classList.add('visible');
}
function hideOverlay() {
  document.getElementById('scan-overlay').classList.remove('visible');
}

// ════════════════════════════════════════════════════════════
//  Orphan Sweep
// ════════════════════════════════════════════════════════════
let _sweepEvtSource = null;
let _sweepTotal     = 0;
let _sweepDone      = 0;

function _orphanFiles() {
  return (_data ? (_data.files || []) : [])
    .filter(f => f.status === 'orphan')
    .map(f => f.rel_path);
}

function openSweepModal() {
  if (!_data) { alert('Run a scan first (⟳ Scan Workspace).'); return; }
  const orphans = _orphanFiles();
  document.getElementById('sweep-count').textContent = orphans.length;
  document.getElementById('sweep-file-list').innerHTML =
    orphans.length
      ? orphans.map(p => `<div style="padding:1px 0">${p}</div>`).join('')
      : '<em>No orphan files detected in last scan.</em>';

  const base = `${window.location.protocol}//${window.location.hostname}${window.location.port ? ':'+window.location.port : ''}`;
  document.getElementById('sweep-health-urls').value = `${base}/\n${base}/sys/diagnostics`;

  const log = document.getElementById('sweep-log');
  log.style.display = 'none'; log.innerHTML = '';
  document.getElementById('sweep-progress').style.display = 'none';
  document.getElementById('sweep-bar').style.width   = '0';
  document.getElementById('sweep-status').textContent  = '';
  document.getElementById('sweep-summary').textContent = '';
  document.getElementById('sweep-start-btn').style.display = '';
  document.getElementById('sweep-abort-btn').style.display = 'none';
  document.getElementById('sweep-modal').classList.add('visible');
}

function closeSweepModal() {
  if (_sweepEvtSource) { _sweepEvtSource.close(); _sweepEvtSource = null; }
  document.getElementById('sweep-modal').classList.remove('visible');
}

function _logLine(cls, text) {
  const el = document.getElementById('sweep-log');
  const d  = document.createElement('div');
  d.className = 'log-'+cls; d.textContent = text;
  el.appendChild(d);
  el.scrollTop = el.scrollHeight;
}

async function startSweep() {
  const orphans = _orphanFiles();
  if (!orphans.length) { alert('No orphan files found.'); return; }

  const healthUrls = document.getElementById('sweep-health-urls').value
    .split('\n').map(s => s.trim()).filter(Boolean);
  if (!healthUrls.length) { alert('Enter at least one health-check URL.'); return; }

  const dryRun = document.getElementById('sweep-dry-run').checked;

  // Require explicit confirmation for live runs
  if (!dryRun) {
    const ok = confirm(
      `⚠️ LIVE RUN — this will move ${orphans.length} file(s) out of the workspace.\n\n` +
      `A backup copy is made first, but files in dynamically-loaded directories ` +
      `(managers/, blueprints/, features/, etc.) may still be needed at runtime.\n\n` +
      `Run a dry-run first to verify. Continue with live run?`
    );
    if (!ok) return;
  }

  const log = document.getElementById('sweep-log');
  log.innerHTML = ''; log.style.display = 'block';
  document.getElementById('sweep-progress').style.display = 'block';
  document.getElementById('sweep-start-btn').style.display  = 'none';
  document.getElementById('sweep-abort-btn').style.display  = '';
  document.getElementById('sweep-status').textContent = dryRun ? 'Dry-run…' : 'Sweeping…';
  document.getElementById('sweep-summary').textContent = '';
  _sweepTotal = orphans.length; _sweepDone = 0;

  // Open SSE first to avoid missing early events
  if (_sweepEvtSource) _sweepEvtSource.close();
  _sweepEvtSource = new EventSource('/sys/api/orphan-sweep/stream');
  _sweepEvtSource.onmessage = e => _handleSweepEvent(JSON.parse(e.data));
  _sweepEvtSource.onerror   = () => { _logLine('error','⚠ Stream disconnected'); };

  const resp = await fetch('/sys/api/orphan-sweep/start', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({ orphan_paths:orphans, health_urls:healthUrls, dry_run:dryRun }),
  });
  if (!resp.ok) {
    const d = await resp.json();
    _logLine('error', 'Failed to start: ' + (d.error || resp.status));
    document.getElementById('sweep-start-btn').style.display = '';
    document.getElementById('sweep-abort-btn').style.display = 'none';
    if (_sweepEvtSource) { _sweepEvtSource.close(); _sweepEvtSource = null; }
  }
}

function _handleSweepEvent(ev) {
  switch (ev.type) {
    case 'connected': break;
    case 'heartbeat': break;
    case 'start':
      _logLine('phase', `▶ Sweep started — ${ev.total} file(s)${ev.dry_run?' (DRY RUN)':''}`);
      break;
    case 'phase':
      _logLine('phase', `── ${ev.message}`);
      break;
    case 'backup':
      _logLine('backup', `  📦 ${ev.file} → ${ev.dest}${ev.dry_run?' (dry)':''}`);
      break;
    case 'backup_error':
      _logLine('error', `  ❌ Backup failed: ${ev.file} — ${ev.error}`);
      break;
    case 'moving':
      _logLine('backup', `  ↳ [${ev.index}/${ev.total}] Moving ${ev.file}…`);
      break;
    case 'result': {
      const icon = ev.action === 'archived'     ? '✅ archived'
                 : ev.action === 'would-archive' ? '✅ (dry) archived'
                 : ev.action === 'restored'      ? '⚠ restored'
                 : '⚠ (dry) skip';
      const restore = ev.action === 'restored' ? ` | restore:${ev.restored?'ok':'FAILED'}` : '';
      _logLine(ev.health_ok ? 'archived' : 'restored',
        `  ${icon} — ${ev.file} | ${ev.health_msg}${restore}`);
      _sweepDone++;
      const pct = Math.round((_sweepDone / _sweepTotal) * 100);
      document.getElementById('sweep-bar').style.width   = pct + '%';
      document.getElementById('sweep-status').textContent = `${_sweepDone}/${_sweepTotal}`;
      break;
    }
    case 'skip':
      _logLine('skip', `  ⏭ ${ev.file} (${ev.reason})`);
      break;
    case 'error':
      _logLine('error', `  ❌ ${ev.file} — ${ev.error}`);
      break;
    case 'aborted':
      _logLine('error', `⏹ Aborted after ${ev.completed} files`);
      _finishSweep(ev);
      break;
    case 'done':
      _logLine('phase', '✔ Sweep complete');
      _finishSweep(ev);
      if (ev.results && !document.getElementById('sweep-dry-run').checked) startScan();
      break;
  }
}

function _finishSweep(ev) {
  if (_sweepEvtSource) { _sweepEvtSource.close(); _sweepEvtSource = null; }
  document.getElementById('sweep-start-btn').style.display = '';
  document.getElementById('sweep-abort-btn').style.display = 'none';
  document.getElementById('sweep-status').textContent = '';
  if (ev.results) {
    const r = ev.results;
    document.getElementById('sweep-summary').textContent =
      `✅ ${r.archived.length} archived  ⚠ ${r.skipped.length} skipped  ❌ ${r.errors.length} errors`;
  }
}

async function abortSweep() {
  await fetch('/sys/api/orphan-sweep/abort', {method:'POST'});
  _logLine('error', '⏹ Abort requested…');
}

document.addEventListener('click', e => {
  if (e.target.id === 'sweep-modal') closeSweepModal();
});
</script>
<script src="/static/project_workspace_context.js" defer></script>
</body>
</html>
"""
