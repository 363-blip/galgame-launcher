let clickTimer, detailId;
const $ = id => document.getElementById(id);
const busy = new Set();
const duration = (n=0) => Math.floor(n/3600)+" 小时 "+Math.floor(n%3600/60)+" 分";
function playTime(g) {
  if (!g.seconds) return "暂无记录";
  return g.seconds < 60 ? "不足 1 分钟" : duration(g.seconds);
}
function showPanel(id){
  $(id).classList.add("open");
  if (id === "settings") loadToolsConfig();
}
async function showStats(){
  const games = allGames.slice().sort((a,b)=>(b.seconds||0)-(a.seconds||0));
  $("summary").innerHTML = `<div id="vocabGrowthBox" class="vocab-growth-box"><div class="study-sub">正在读取 MeguLit 日语生词成长数据...</div></div>
  <h3>${duration(games.reduce((n,g)=>n+(g.seconds||0),0))}</h3>
  <p>在玩 ${games.filter(g=>g.status==="在玩").length} 部　·　已通关 ${games.filter(g=>g.status==="已通关").length} 部</p>
  <p>时长按本地及 MeguLit 联动进程退出时自动结算。</p>`+
  games.filter(g=>g.play_count && g.launch_type!=="steam").map(g=>`<label>${escapeHtml(g.title)}<span>${playTime(g)}</span></label>`).join("");
  showPanel("stats");
  loadStudyProgressIntoStats();
}
function directory(id,save){
  const g=allGames.find(x=>x.id===id);
  const path=save?g.save_dir:g.workdir;
  if(!path) return toast("请先在详情中设置目录");
  openDir(path);
}
function home(){
  const recent=allGames.find(g=>g.id===recentId());
  renderSpotlight(recent);
}

function recentId(){
  return allGames.slice().sort((a,b)=>(b.last_played||"").localeCompare(a.last_played||""))[0]?.id;
}
function cardClick(e,id){
  if(e.target.closest("button,.status-dot")) return;
  clearTimeout(clickTimer);
  if(e.detail===2) return launchGame(id,e);
  if(e.detail===1) clickTimer=setTimeout(()=>openDetail(id),310);
}
for(const [id,def] of Object.entries({art:72,density:26,speed:75,opacity:55,size:matchMedia("(min-width:2000px) and (min-aspect-ratio:21/10)").matches?"large":"medium"})){
  const input=$(id);
  input.value=localStorage.getItem("gal_"+id)||def;
  input.oninput=()=>{
    localStorage.setItem("gal_"+id,input.value);
    document.documentElement.dataset.size=$("size").value;
    document.documentElement.style.setProperty("--art",$("art").value/100);
    $("sakuraCanvas").style.opacity=$("opacity").value/100;
  };
}
$("size").oninput();
$("scaleMode").value = localStorage.gal_scale || "quality";
$("scaleMode").onchange = () => localStorage.gal_scale = $("scaleMode").value;
async function openStudy() {
  const res = await api("/api/study", {});
  toast(res.message, 5000);
}
$("studyBtn").onclick = () => openStudyCenter();
$("studySettings").onclick = openStudy;
$("autoBackup").checked=localStorage.gal_auto==="1";
$("autoBackup").onchange=()=>localStorage.gal_auto=$("autoBackup").checked?"1":"0";
function compact(on){
  document.body.classList.toggle("compact",on);
  $("compact").textContent=on?"展开横幅":"紧凑模式";
  localStorage.gal_compact=on?"1":"0";
}
compact(localStorage.gal_compact==="1");
$("compact").onclick=()=>compact(!document.body.classList.contains("compact"));

async function showExtras(g){
  const el=$("extras");
  el.innerHTML=`<div class="row"><strong>路线记录</strong><button class="btn btn-sm" id="addRoute">＋ 添加路线</button>
  <button class="btn btn-sm" id="banner">更换横幅</button></div>
  <div id="routes"></div>
  <div class="row" id="saves"></div><p>${escapeHtml(g.backup_status||"")}</p>`;
  const routes=g.routes||[];
  const update=async fields=>{
    const r=await api("/api/update_game",{id:g.id,...fields});
    if(!r.ok) return toast(r.message);
    allGames[allGames.findIndex(x=>x.id===g.id)]=r.game;
    if(detailId===g.id) openDetail(g.id);
  };
  $("banner").onclick=async()=>{
    const r=await api("/api/pick_file",{mode:"file_image"});
    if(r.ok) update({hero:r.path});
  };
  $("addRoute").onclick=()=>{
    const name=prompt("路线名或角色名")?.trim();
    if(name) update({routes:[...routes,{name,done:false}]});
  };
  routes.forEach((r,i)=>{
    const label=document.createElement("label");
    label.innerHTML=`<input type="checkbox" ${r.done?"checked":""}> ${escapeHtml(r.name)} <button title="删除路线">×</button>`;
    label.querySelector("input").onchange=()=>update({routes:routes.map((x,j)=>i===j?{...x,done:!x.done}:x)});
    label.querySelector("button").onclick=e=>{
      e.preventDefault();
      if(confirm("移除这条路线记录？")) update({routes:routes.filter((_,j)=>j!==i)});
    };
    $("routes").append(label);
  });
  if(!g.can_backup){
    $("saves").textContent="存档备份需要独立的存档目录，请在编辑信息中设置。";
    return;
  }
  const request=(action,version)=>api("/api/saves",{id:g.id,action,version});
  const r=await request("list");
  if(!el.isConnected) return;
  if(!r.ok) return toast(r.message);
  $("saves").innerHTML=`<button class="btn btn-sm" id="backup">备份存档</button>`+
    (r.versions.length?`<select class="pill-select" id="versions">${r.versions.map(v=>`<option value="${escapeHtml(v)}">${escapeHtml(v.slice(0,15))} · ${v.endsWith("auto")?"自动":"手动"}</option>`).join("")}</select><button class="btn btn-sm" id="restore">恢复</button>`:"");
  async function run(action){
    if(!confirm("请确认游戏已关闭。\n"+g.save_dir+"\n"+(action==="save"?"创建手动备份？":"先备份当前文件，再覆盖同名存档。其他文件将保留。继续？"))) return;
    const result=await request(action,$("versions")?.value);
    toast(result.ok?"操作完成":result.message);
    if(el.isConnected) showExtras(g);
  }
  $("backup").onclick=()=>run("save");
  if($("restore")) $("restore").onclick=()=>run("restore");
}
async function refreshSessions(){
  if(document.hidden || !allGames.some(g=>g.running)) return;
  const state=await api("/api/games");
  if(state.ok && allGames.some(g=>g.running&&!state.games.find(x=>x.id===g.id)?.running)){
    await loadGames();
    if(detailId) openDetail(detailId);
  }
}



let allGames = [];
let currentFilter = "all";
let editingGameId = null;
let activeBg = "A";
let currentBgUrl = "";
let spotlightId = null;
let sakuraEnabled = localStorage.getItem("gal_sakura") !== "0";
let minimizeOnLaunch = localStorage.getItem("gal_min_launch") !== "0";

/* Theme & Toggles */
function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  localStorage.setItem("gal_theme", t);
  document.getElementById("themeSelect").value = t;
}
applyTheme(localStorage.getItem("gal_theme") || "sakura");

function syncToggleButtons() {
  const b1 = document.getElementById("btnSakura");
  b1.textContent = sakuraEnabled ? "已开启" : "已关闭";
  b1.classList.toggle("toggle-on", sakuraEnabled);
  document.getElementById("sakuraCanvas").style.display = sakuraEnabled ? "block" : "none";
  const b2 = document.getElementById("btnMinLaunch");
  b2.classList.toggle("toggle-on", minimizeOnLaunch);
  b2.textContent = minimizeOnLaunch ? "自动最小化" : "保留窗口";
}
function toggleSakura() {
  sakuraEnabled = !sakuraEnabled;
  localStorage.setItem("gal_sakura", sakuraEnabled ? "1" : "0");
  syncToggleButtons();
}
function toggleMinLaunch() {
  minimizeOnLaunch = !minimizeOnLaunch;
  localStorage.setItem("gal_min_launch", minimizeOnLaunch ? "1" : "0");
  syncToggleButtons();
  toast(minimizeOnLaunch ? "已开启：启动游戏后自动置顶游戏并最小化启动器" : "已关闭：启动游戏后保留启动器窗口");
}
syncToggleButtons();

/* Lush 3-Layer Sakura Blizzard & Starlight Canvas */
(function initSakura() {
  const canvas = document.getElementById("sakuraCanvas");
  const ctx = canvas.getContext("2d");
  let w = 0, h = 0;
  let timer, pending, until=0;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  function resize(){
    w=innerWidth; h=innerHeight;
    const scale=Math.min(1,Math.sqrt(1200000/(w*h)));
    canvas.width=Math.round(w*scale);
    canvas.height=Math.round(h*scale);
    ctx.setTransform(scale,0,0,scale,0,0);
    wake();
  }
  function stop(){
    clearTimeout(timer);
    cancelAnimationFrame(pending);
    pending=timer=0;
  }
  function wake(){
    if(!sakuraEnabled || document.hidden) return stop();
    until=performance.now()+1200;
    if(!pending && !timer) pending=requestAnimationFrame(frame);
  }

  const COUNT = 72;
  const petals = Array.from({ length: COUNT }, (_, i) => {
    const layer = i < 16 ? 2 : (i < 50 ? 1 : 0); // 0=far, 1=mid, 2=near
    const sizeBase = layer === 2 ? 9.5 : (layer === 1 ? 6.5 : 4.2);
    return {
      layer,
      x: Math.random() * window.innerWidth,
      y: Math.random() * window.innerHeight,
      r: sizeBase + Math.random() * 3.8,
      vx: -(0.35 + layer * 0.35 + Math.random() * 0.55),
      vy: 0.45 + layer * 0.38 + Math.random() * 0.65,
      rot: Math.random() * Math.PI * 2,
      vrot: (Math.random() - 0.5) * (0.025 + layer * 0.015),
      flip: Math.random() * Math.PI * 2,
      vflip: 0.02 + Math.random() * 0.035,
      sway: Math.random() * Math.PI * 2,
      alpha: layer === 2 ? 0.88 : (layer === 1 ? 0.72 : 0.48),
      isSpark: layer === 0 && Math.random() < 0.45,
      tint: Math.random(),
    };
  });

  let tick = 0;
  function drawNotchedPetal(r) {
    // Authentic cherry blossom petal silhouette with tip notch
    ctx.beginPath();
    ctx.moveTo(0, r * 0.9);
    ctx.bezierCurveTo(-r * 0.95, r * 0.35, -r * 0.9, -r * 0.75, -r * 0.22, -r * 0.95);
    ctx.lineTo(0, -r * 0.62);
    ctx.lineTo(r * 0.22, -r * 0.95);
    ctx.bezierCurveTo(r * 0.9, -r * 0.75, r * 0.95, r * 0.35, 0, r * 0.9);
    ctx.closePath();
    ctx.fill();
  }

  function frame(now) {
    pending=0;
    if (!sakuraEnabled || document.hidden) return;
    const count=Number($("density").value);
    const speed=Number($("speed").value)/100;
    ctx.clearRect(0, 0, w, h);
    if (sakuraEnabled) {
      tick += 0.008;
      const gust = Math.sin(tick) * 0.45 + Math.sin(tick * 2.3) * 0.2;
      const style = getComputedStyle(document.documentElement);
      const cA = style.getPropertyValue("--petal-a").trim() || "rgba(255,175,210,0.88)";
      const cB = style.getPropertyValue("--petal-b").trim() || "rgba(255,226,240,0.8)";
      const cS = style.getPropertyValue("--sparkle").trim() || "rgba(92,225,230,0.85)";

      for (let i=0; i<count; i++) {
        const p = petals[i];
        p.sway += 0.02 + p.layer * 0.006;
        p.flip += p.vflip;
        p.x += p.vx + gust * (0.4 + p.layer * 0.35) + Math.sin(p.sway) * (0.35 + p.layer * 0.25);
        p.y += speed * p.vy + Math.cos(p.sway * 0.7) * 0.15;
        p.rot += p.vrot;

        if (p.y > h + 28) { p.y = -22; p.x = Math.random() * (w + 180); }
        if (p.x < -28) { p.x = w + 24; p.y = Math.random() * h * 0.85; }
        if (p.x > w + 180) { p.x = -20; }

        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        if (p.isSpark) {
          ctx.fillStyle = cS;
          ctx.globalAlpha = 0.35 + 0.55 * Math.abs(Math.sin(p.sway * 1.6));
          const s = p.r * 0.85;
          ctx.beginPath();
          ctx.moveTo(0, -s); ctx.quadraticCurveTo(0, 0, s, 0);
          ctx.quadraticCurveTo(0, 0, 0, s); ctx.quadraticCurveTo(0, 0, -s, 0);
          ctx.quadraticCurveTo(0, 0, 0, -s);
          ctx.fill();
        } else {
          // 3D fluttering tumble
          const sy = 0.38 + 0.62 * Math.abs(Math.cos(p.flip));
          ctx.scale(1, sy);
          ctx.globalAlpha = p.alpha;
          ctx.fillStyle = p.tint > 0.45 ? cA : cB;
          drawNotchedPetal(p.r);
        }
        ctx.restore();
      }
    }
    if(now<until && !reduced.matches){
      timer=setTimeout(()=>{timer=0; pending=requestAnimationFrame(frame);},28);
    }
  }
  let resizeHandle;
  window.addEventListener("resize",()=>{
    clearTimeout(resizeHandle);
    resizeHandle=setTimeout(resize,100);
  });
  document.addEventListener("visibilitychange",wake);
  document.addEventListener("click",wake);
  $("settings").addEventListener("input",wake);
  $("gameGrid").addEventListener("pointerover",e=>{
    if(e.target.closest(".card")!==e.relatedTarget?.closest?.(".card")) wake();
  });
  resize();
})();

function toast(msg, ms = 3000) {
  const el = document.getElementById("toast");
  document.getElementById("toastText").textContent = `「${msg}」`;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}

async function api(url, data = null) {
  try {
    const opts = data ? {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    } : {};
    const res = await fetch(url, opts);
    return await res.json();
  } catch (e) {
    return { ok: false, message: "本地服务未响应，请关闭并重新双击桌面快捷方式打开启动器" };
  }
}

function setBackdrop(url) {
  if (url === currentBgUrl) return;
  if (!url) {
    currentBgUrl = "";
    $("bg" + activeBg).classList.remove("active");
    return;
  }
  currentBgUrl = url;
  const next = activeBg === "A" ? "B" : "A";
  const nextEl = document.getElementById("bg" + next);
  const prevEl = document.getElementById("bg" + activeBg);
  nextEl.style.backgroundImage = `url('${url}')`;
  nextEl.classList.add("active");
  prevEl.classList.remove("active");
  activeBg = next;
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, m => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[m]));
}

function badgeClass(g) {
  if (!g.ready) return "warn";
  if (g.launch_type === "steam") return "steam";
  if (g.launch_type === "ppsspp" || g.platform === "PSP") return "psp";
  return "pc";
}

function statusClass(status) {
  if (status === "在玩") return "playing";
  if (status === "已通关") return "done";
  return "todo";
}

function renderSpotlight(g) {
  const el = document.getElementById("spotlight");
  if (!g) { el.style.display = "none"; setBackdrop(""); return; }
  spotlightId = g.id;
  el.style.display = "grid";
  const heroSrc = g.hero || g.cover ? "/" + encodeURI(g.hero || g.cover) : "";
  const coverSrc = g.cover ? "/" + g.cover : "";
  setBackdrop(g.cover ? "/" + encodeURI(g.cover) : heroSrc);

  const note=escapeHtml(g.notes || g.subtitle || g.title);
  el.innerHTML = `
    <div class="spotlight-bg" ${!g.hero || g.hero===g.cover ? "hidden" : ""} style="background-image:url('${heroSrc.replace(/'/g, "\\'")}')"></div>
    <div class="spot-cover" onclick="openDetail('${g.id}')" style="cursor:pointer;">
      ${coverSrc ? `<img src="${escapeHtml(coverSrc)}" alt="${escapeHtml(g.title)}" />` : `<div class="card-placeholder">🎮</div>`}
    </div>
    <div class="spot-body">
      <div class="spot-kicker">
        <span>${g.running ? "正在运行" : g.last_played ? "继续游玩" : "作品预览"}</span>
        <span class="badge ${badgeClass(g)}">${escapeHtml(!g.ready ? g.ready_label : (g.platform || "PC"))}</span>

        <span class="badge">${escapeHtml(g.studio)}</span>

      </div>
      <div class="spot-title">
        <span>${escapeHtml(g.title)}</span>
        <span class="spot-sub">${escapeHtml(g.subtitle || "")}</span>
      </div>
      <div class="vn-dialogue">
        <span class="vn-nameplate">${escapeHtml(g.status || "未玩")}</span>
        <span class="vn-note" title="${note}">${note}</span>
        <span class="vn-cursor">▼</span>
      </div>
      <div class="spot-actions">
        <button class="btn btn-primary btn-start-big" onclick="launchGame('${g.id}')">
          ${g.ready ? (g.last_played ? "▶  继续游玩" : "▶  启动游戏") : "📂 打开目录"}
        </button>
        ${g.japanese_launch?.ready ? `<button class="btn btn-jp" onclick="launchGameVariant('${g.id}','ja',${Boolean(g.needs_external_study_tool && g.megulit_available)},event)" title="${g.needs_external_study_tool && g.megulit_available ? "单一入口直拉 MeguLit 翻译阅读层 + 全屏超分" : "以 Locale Emulator 日区启动原版日文"}">${g.needs_external_study_tool && g.megulit_available ? "🇯🇵 日文 + MeguLit" : "🇯🇵 原版日文"}</button>` : (g.launch_type !== "ppsspp" && g.megulit_available && (g.megulit_game_id || g.needs_external_study_tool) ? `<button class="btn btn-jp" onclick="launchGameVariant('${g.id}','default',true,event)" title="单一入口委托 MeguLit 启动翻译阅读层 + Magpie 启动全屏超分">✨ MeguLit 翻译+超分</button>` : "")}
        ${g.needs_external_study_tool && g.megulit_available ? `<button class="btn btn-megulit" onclick="openMeguLit(event)" title="单独打开 MeguLit 主窗口">📖 MeguLit</button>` : ""}
        <button class="btn" onclick="directory('${g.id}',false)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z M3 10h18"/></svg>游戏目录</button>
        <button class="btn" onclick="directory('${g.id}',true)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h13l3 3v13H4Z M8 4v6h8V4 M8 20v-6h8v6"/></svg>存档目录</button>
        <button class="btn" onclick="openDetail('${g.id}')"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h10"/></svg>查看详情</button>
      </div>
    </div>
    ${g.launch_type==="steam" ? "" : `<aside class="time-panel">
      <span><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>累计游玩</span>
      <strong>${playTime(g)}</strong>
      ${g.last_played ? `<small>上次游玩　${escapeHtml(g.last_played.slice(0,16))}</small>` : ""}
    </aside>`}
  `;
}

let previewDelay;
function queuePreview(id) {
  clearTimeout(previewDelay);
  if(id!==spotlightId) previewDelay=setTimeout(()=>previewGame(id),65);
}
function previewGame(id) {
  const g = allGames.find(x => x.id === id);
  if (!detailId && g && g.id !== spotlightId) renderSpotlight(g);
}

async function loadGames() {
  const res = await api("/api/games");
  if (!res.ok) return toast(res.message);
  allGames = res.games || [];
  renderFilters();
  renderGrid();
  home();
}

function renderFilters() {
  const favCnt = allGames.filter(g => g.favorite).length;
  const steamCnt = allGames.filter(g => g.launch_type === "steam").length;
  const localCnt = allGames.filter(g => g.launch_type !== "steam").length;

  const seriesMap = new Map();
  for (const g of allGames) {
    const s = g.series || "其他";
    seriesMap.set(s, (seriesMap.get(s) || 0) + 1);
  }

  const pills = [
    { key: "all", label: "全部", count: allGames.length },
    { key: "fav", label: "收藏", count: favCnt },
    { key: "recent", label: "最近玩过", count: allGames.filter(g=>g.last_played).length },
    { key: "local", label: "本地", count: localCnt },
    { key: "steam", label: "Steam", count: steamCnt },
  ];
  const series = [];
  for (const [s, cnt] of seriesMap.entries()) {
    series.push({ key: "series:" + s, label: s, count: cnt });
  }

  document.getElementById("filterBar").innerHTML = pills.map(p => `
    <button class="filter-pill ${currentFilter === p.key ? "active" : ""}" data-key="${escapeHtml(p.key)}" onclick="setFilter(this.dataset.key)">
      ${escapeHtml(p.label)} <span class="cnt">${p.count}</span>
    </button>
  `).join("");

  if (series.length) {
    const menu = document.createElement("select");
    menu.className="pill-select";
    menu.add(new Option("全部系列","all"));
    for (const item of series) menu.add(new Option(item.label+" · "+item.count,item.key));
    menu.value=currentFilter.startsWith("series:") ? currentFilter : "all";
    menu.onchange=()=>setFilter(menu.value);
    $("filterBar").append(menu);
  }
  const playingCnt = allGames.filter(g => g.status === "在玩").length;
  document.getElementById("headerStats").textContent = `${allGames.length} 部作品 · 在玩 ${playingCnt} 部`;
}

function setFilter(key) {
  currentFilter = key;
  renderFilters();
  renderGrid();
}

function getFilteredGames() {
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const st = document.getElementById("statusFilter").value;
  const sort = document.getElementById("sortSelect").value;

  let list = allGames.filter(g => {
    if (currentFilter === "recent" && !g.last_played) return false;
    if (currentFilter === "fav" && !g.favorite) return false;
    if (currentFilter === "steam" && g.launch_type !== "steam") return false;
    if (currentFilter === "local" && g.launch_type === "steam") return false;
    if (currentFilter.startsWith("series:")) {
      if ((g.series || "其他") !== currentFilter.slice(7)) return false;
    }
    if (st !== "all" && g.status !== st) return false;
    if (q) {
      const hay = `${g.title} ${g.subtitle} ${g.studio} ${g.series} ${g.platform} ${g.notes}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (sort === "recent" || (sort === "default" && currentFilter === "recent")) {
    list = [...list].sort((a, b) => (b.last_played || "").localeCompare(a.last_played || ""));
  } else if (sort === "duration") {
    list = [...list].sort((a, b) => (b.seconds || 0) - (a.seconds || 0));
  } else if (sort === "title") {
    list = [...list].sort((a, b) => a.title.localeCompare(b.title, "zh-CN"));
  }
  return list;
}

function renderGrid() {
  const list = getFilteredGames();
  const grid = document.getElementById("gameGrid");
  const empty = document.getElementById("emptyState");
  document.getElementById("gridCountLabel").textContent = `${list.length} / ${allGames.length}`;

  if (!list.length) {
    grid.innerHTML = "";
    empty.style.display = "block";
    const isColdEmpty = allGames.length === 0;
    const emptyText = $("emptyStateText");
    const emptyAct = $("emptyStateActions");
    if (emptyText) emptyText.textContent = isColdEmpty ? "书架还是空的！一键同步 MeguLit 游戏库或扫盘导入吧~" : "没有找到匹配的 Galgame，换个关键词试试吧~";
    if (emptyAct) emptyAct.style.display = isColdEmpty ? "flex" : "none";
    return;
  }
  empty.style.display = "none";

  const previous = new Map([...grid.children].map(node=>[node.dataset.id,node]));
  for (let index=0;index<list.length;index++){
    const g=list[index];
    let node=previous.get(g.id);
    previous.delete(g.id);
    if (node && node.game===g) {
      if(grid.children[index]!==node) grid.insertBefore(node,grid.children[index]||null);
      continue;
    }
    if(node) node.remove();
    const tpl=document.createElement("template");
    const coverSrc = g.cover ? "/" + g.cover : "";
    const bText = !g.ready ? g.ready_label : (g.platform || "PC");
    tpl.innerHTML = `
      <div class="card"
           tabindex="0" onkeydown="if(event.target===this && event.key==='Enter')openDetail('${g.id}')" onfocus="previewGame('${g.id}')" onmouseenter="queuePreview('${g.id}')" onmouseleave="clearTimeout(previewDelay)"
           onclick="cardClick(event,'${g.id}')">
        ${coverSrc
          ? `<img class="cover" src="${escapeHtml(coverSrc)}" alt="${escapeHtml(g.title)}" loading="lazy" />`
          : `<div class="card-placeholder"><div style="font-size:32px;">🎮</div><div>${escapeHtml(g.title)}</div></div>`
        }
        <div class="card-overlay">
          <div class="card-title">${escapeHtml(g.title)}</div>
          <div class="card-meta">
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(g.studio)}</span>
            <span class="status-dot ${statusClass(g.status)}" onclick="cycleStatus('${g.id}', event)" title="点击快速切换：未玩 → 在玩 → 已通关">${escapeHtml(g.status || "未玩")}</span>
          </div>
        </div>
        <div class="card-hover-actions">
          ${g.launch_type==="steam" ? "" : `<span class="mini-time">累计游玩 · ${playTime(g)}</span>`}
          <div class="quick-play-row">
            <button class="quick-play" onclick="launchGame('${g.id}', event)">${g.running ? "运行中" : g.ready ? "▶ 启动" : "📂 打开目录"}</button>
            ${g.japanese_launch?.ready ? `<button class="quick-play quick-play-jp" onclick="launchGameVariant('${g.id}','ja',${Boolean(g.needs_external_study_tool && g.megulit_available)},event)" title="${g.needs_external_study_tool && g.megulit_available ? "单一入口：原版日文 + MeguLit + 全屏超分" : "原版日文启动"}">🇯🇵 日文</button>` : (g.launch_type !== "ppsspp" && g.megulit_available && (g.megulit_game_id || g.needs_external_study_tool) ? `<button class="quick-play quick-play-jp" onclick="launchGameVariant('${g.id}','default',true,event)" title="单一入口：MeguLit 翻译阅读层 + Magpie 启动全屏超分">✨ 翻译</button>` : "")}
          </div>
        </div>
        <div class="card-badges">
          <span class="badge ${badgeClass(g)}">${escapeHtml(bText)}</span>
          <button class="fav-btn ${g.favorite ? "active" : ""}" onclick="toggleFav('${g.id}', event)" title="收藏 / 取消收藏">
            ${g.favorite ? "★" : "☆"}
          </button>
        </div>
      </div>
    `;
    node=tpl.content.firstElementChild;
    node.dataset.id=g.id;
    node.game=g;
    grid.insertBefore(node,grid.children[index]||null);
  }
  previous.forEach(node=>node.remove());
}

async function launchGame(id, ev) {
  return launchGameVariant(id, "default", false, ev);
}

async function launchGameVariant(id, variant = "default", withMegulit = false, ev = null) {
  if (ev) ev.stopPropagation();
  clearTimeout(clickTimer);
  const game = allGames.find(x=>x.id===id);
  if (variant === "default" && !game?.ready) return directory(id,false);
  if (variant === "ja" && !game?.japanese_launch?.ready) {
    return toast(game?.japanese_launch?.reason || "当前游戏未就绪原版日文入口");
  }
  if (busy.has(id)) return;
  busy.add(id);
  const payload = { id, minimize_launcher: minimizeOnLaunch, scaling: $("scaleMode").value, auto_backup: $("autoBackup").checked };
  if (variant && variant !== "default") payload.variant = variant;
  if (withMegulit) payload.with_megulit = true;
  const res = await api("/api/launch", payload);
  busy.delete(id);
  toast(res.message || (res.ok ? "已启动" : "启动失败"), 4000);
  if (res.game) {
    const idx = allGames.findIndex(x => x.id === id);
    if (idx >= 0) allGames[idx] = res.game;
    renderFilters();
    renderGrid();
    home();
    if (document.getElementById("detailModal").classList.contains("open")) {
      openDetail(id);
    }
  }
}

async function openMeguLit(ev = null) {
  if (ev) ev.stopPropagation();
  const res = await api("/api/tools/megulit", {});
  toast(res.message || (res.ok ? "已启动 MeguLit" : "启动 MeguLit 失败"), 4000);
}

async function cycleStatus(id, ev) {
  if (ev) ev.stopPropagation();
  const g = allGames.find(x => x.id === id);
  if (!g) return;
  const order = ["未玩", "在玩", "已通关"];
  const next = order[(order.indexOf(g.status || "未玩") + 1) % order.length];
  const res = await api("/api/update_game", { id, status: next });
  if (!res.ok) return toast(res.message);
  if (res.game) {
    const idx = allGames.findIndex(x => x.id === id);
    allGames[idx] = res.game;
    renderFilters();
    renderGrid();
    if (spotlightId === id) renderSpotlight(res.game);
    toast(`《${g.title}》已标记为「${next}」`);
  }
}

async function toggleFav(id, ev) {
  if (ev) ev.stopPropagation();
  const g = allGames.find(x => x.id === id);
  if (!g) return;
  const res = await api("/api/update_game", { id, favorite: !g.favorite });
  if (!res.ok) return toast(res.message);
  if (res.game) {
    const idx = allGames.findIndex(x => x.id === id);
    allGames[idx] = res.game;
    renderFilters();
    renderGrid();
  }
}

async function openDir(path) {
  const res = await api("/api/open_dir", { path });
  if (!res.ok) toast(res.message || "打开失败");
}

function openDetail(id) {
  clearTimeout(previewDelay);
  const g = allGames.find(x => x.id === id);
  if (!g) return;
  detailId=id;
  renderSpotlight(g);

  const coverHtml = g.cover
    ? `<img src="/${escapeHtml(g.cover)}" alt="${escapeHtml(g.title)}" />`
    : `<div class="card-placeholder" style="aspect-ratio:2/3;border-radius:14px;">🎮<br/>暂无封面</div>`;

  document.getElementById("detailContent").innerHTML = `
    <div class="detail-wrap">
      <div class="detail-cover-box">
        ${coverHtml}
        <div class="detail-cover-actions">
          <button class="btn btn-sm" onclick="changeLocalCover('${g.id}')">🖼 本地换图</button>
          <button class="btn btn-sm" onclick="openEditModal('${g.id}', true)">🔍 VNDB 搜图</button>
        </div>
      </div>
      <div class="detail-info">
        <h2>${escapeHtml(g.title)}</h2>
        <div class="detail-subtitle">${escapeHtml(g.subtitle || g.studio)}</div>
        <div class="detail-tags">
          <span class="badge ${badgeClass(g)}">${escapeHtml(g.platform || "PC")}</span>
          <span class="badge">${escapeHtml(g.studio)}</span>

          <span class="badge">${escapeHtml(g.series)}</span>
          <span class="badge ${g.ready ? "pc" : "warn"}">${escapeHtml(g.ready_label)}</span>
          ${g.japanese_launch?.ready ? `<span class="badge jp-badge">日文双启动</span>` : ""}
          ${g.megulit_game_id ? `<span class="badge jp-badge">已关联 MeguLit</span>` : ""}
          ${g.scaling_mode && g.scaling_mode !== "inherit" ? `<span class="badge">超分:${escapeHtml(g.scaling_mode)}</span>` : ""}
        </div>

        ${g.study_hint ? '<div class="study-info"><button class="btn btn-sm" onclick="openStudy()">中日学习</button><span>'+escapeHtml(g.study_hint)+'</span></div>' : ""}
        <div class="detail-cta">
          <button class="btn btn-primary btn-launch" onclick="launchGame('${g.id}')">
            ${g.ready ? "▶ 启动游戏" : "📂 打开目录"}
          </button>
          ${g.japanese_launch?.ready && g.needs_external_study_tool && g.megulit_available ? `<button class="btn btn-jp" onclick="launchGameVariant('${g.id}','ja',true,event)" title="单一入口：通过 MeguLit 拉起原版日文 + 注音翻译 + 启动全屏超分">🇯🇵 日文 + MeguLit</button>` : ""}
          ${g.japanese_launch?.ready ? `<button class="btn btn-jp-subtle" onclick="launchGameVariant('${g.id}','ja',false,event)" title="通过 Locale Emulator 日区启动独立原版日文副本">${g.needs_external_study_tool && g.megulit_available ? "🇯🇵 仅原版日文" : "🇯🇵 原版日文启动"}</button>` : ""}
          ${!g.japanese_launch?.ready && g.launch_type !== "ppsspp" && g.megulit_available ? `<button class="btn btn-jp" onclick="launchGameVariant('${g.id}','default',true,event)" title="单一入口：委托 MeguLit 启动阅读翻译层并自动套 Magpie 启动全屏超分">✨ MeguLit 翻译+全屏超分</button>` : ""}
          ${g.needs_external_study_tool && g.megulit_available ? `<button class="btn btn-megulit" onclick="openMeguLit(event)" title="单独打开 MeguLit 主窗口">📖 打开 MeguLit</button>` : ""}
          <button class="btn" onclick="directory('${g.id}',false)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z M3 10h18"/></svg>游戏目录</button>
          <button class="btn" onclick="directory('${g.id}',true)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h13l3 3v13H4Z M8 4v6h8V4 M8 20v-6h8v6"/></svg>存档目录</button>
        </div>

        <div class="status-seg">
          ${["未玩", "在玩", "已通关"].map(s => `
            <button class="seg-btn ${g.status === s ? "active" : ""}" onclick="setGameStatus('${g.id}', '${s}')">${s}</button>
          `).join("")}
        </div>

        <div id="extras"></div><div class="info-grid">
          <div class="info-item">
            <label>最近游玩</label>
            <div class="val">${g.last_played || "尚未通过启动器启动"}</div>
          </div>
          <div class="info-item">
            <label>启动目标</label>
            <div class="val">${escapeHtml(g.resolved_target || g.launch_target || g.workdir)}</div>
          </div>
          <div class="info-item" style="grid-column:1 / -1;">
            <label>个人备注</label>
            <div class="val">${escapeHtml(g.notes || "暂无备注")}</div>
          </div>
        </div>

        <div style="display:flex;gap:10px;margin-top:16px;justify-content:flex-end;">
          <button class="btn btn-sm" onclick="openEditModal('${g.id}')">⚙ 编辑信息</button>
          <button class="btn btn-sm btn-danger" onclick="removeGame('${g.id}')">🗑 移除条目</button>
        </div>
      </div>
    </div>
  `;
  document.getElementById("detailModal").classList.add("open");
  showExtras(g);
}

async function setGameStatus(id, status) {
  const res = await api("/api/update_game", { id, status });
  if (!res.ok) return toast(res.message);
  if (res.game) {
    const idx = allGames.findIndex(x => x.id === id);
    allGames[idx] = res.game;
    renderFilters();
    renderGrid();
    openDetail(id);
    toast(`状态已更新为「${status}」`);
  }
}

async function changeLocalCover(id) {
  const res = await api("/api/pick_file", { mode: "file_image", game_id: id });
  if (res.ok) {
    const saved=await api("/api/update_game",{id,cover:res.path});
    if (!saved.ok) return toast(saved.message);
    await loadGames();
    openDetail(id);
    toast("封面已更换！");
  }
}

async function removeGame(id) {
  const g = allGames.find(x => x.id === id);
  if (!g) return;
  if (!confirm(`确定要从启动器移除《${g.title}》吗？\n（硬盘上的游戏本体文件绝对不会被删除）`)) return;
  const res = await api("/api/delete_game", { id });
  if (res.ok) {
    closeModal("detailModal");
    await loadGames();
    toast(res.message);
  } else toast(res.message);
}

function closeModal(id) { if(id==="detailModal"){ detailId=null; } document.getElementById(id).classList.remove("open"); }

function onLaunchTypeChange() {
  const lt = document.getElementById("f_launch_type").value;
  const lbl = document.getElementById("lbl_target");
  const btn = document.getElementById("btn_pick_target");
  const rowIso = document.getElementById("row_iso");
  const targetInput = document.getElementById("f_target");

  rowIso.style.display = lt === "ppsspp" ? "flex" : "none";
  if (lt === "steam") {
    lbl.textContent = "Steam AppID（纯数字，例如 1144400）";
    targetInput.placeholder = "例如：1144400";
    btn.style.display = "none";
  } else if (lt === "ppsspp") {
    lbl.textContent = "PPSSPP 模拟器路径（留空自动探测便携/已装目录）";
    targetInput.placeholder = "可留空，自动探测 PPSSPPWindows64.exe";
    btn.style.display = "inline-flex";
  } else if (lt === "folder_auto") {
    lbl.textContent = "首选启动文件（选填，留空则自动扫描游戏目录内的 .exe）";
    targetInput.placeholder = "可留空，自动检测";
    btn.style.display = "inline-flex";
  } else {
    lbl.textContent = "启动文件路径 (.exe)";
    targetInput.placeholder = "E:\\Galgame\\...\\game.exe";
    btn.style.display = "inline-flex";
  }
}

function openAddModal(prefill = null) {
  editingGameId = null;
  document.getElementById("formModalTitle").textContent = "＋ 添加新游戏";
  document.getElementById("f_title").value = prefill?.title || "";
  document.getElementById("f_subtitle").value = prefill?.subtitle || "";
  document.getElementById("f_studio").value = prefill?.studio || "";
  document.getElementById("f_series").value = prefill?.series || "独立游戏";
  document.getElementById("f_launch_type").value = prefill?.launch_type || "exe";
  document.getElementById("f_platform").value = prefill?.platform || "PC 独立";
  document.getElementById("f_target").value = prefill?.launch_target || "";
  document.getElementById("f_iso").value = prefill?.iso || "";
  document.getElementById("f_workdir").value = prefill?.workdir || "";
  document.getElementById("f_savedir").value = prefill?.save_dir || "";
  document.getElementById("f_cover").value = "";
  document.getElementById("f_native_bilingual").value = "auto";
  document.getElementById("f_use_le").value = "false";
  document.getElementById("f_scaling_mode").value = "inherit";
  document.getElementById("f_megulit_game_id").value = prefill?.megulit_game_id || "";
  document.getElementById("f_notes").value = "";
  document.getElementById("vndbQuery").value = prefill?.title || "";
  document.getElementById("vndbResults").innerHTML = "";
  onLaunchTypeChange();
  document.getElementById("formModal").classList.add("open");
}

function openEditModal(id, focusVndb = false) {
  const g = allGames.find(x => x.id === id);
  if (!g) return;
  closeModal("detailModal");
  editingGameId = id;
  document.getElementById("formModalTitle").textContent = `⚙ 编辑《${g.title}》`;
  document.getElementById("f_title").value = g.title || "";
  document.getElementById("f_subtitle").value = g.subtitle || "";
  document.getElementById("f_studio").value = g.studio || "";
  document.getElementById("f_series").value = g.series || "";
  document.getElementById("f_launch_type").value = g.launch_type || "exe";
  document.getElementById("f_platform").value = g.platform || "";
  document.getElementById("f_target").value = g.launch_target || "";
  document.getElementById("f_iso").value = (g.launch_args && g.launch_args[0]) || "";
  document.getElementById("f_workdir").value = g.workdir || "";
  document.getElementById("f_savedir").value = g.save_dir || "";
  document.getElementById("f_cover").value = g.cover || "";
  document.getElementById("f_native_bilingual").value = g.native_bilingual === true ? "true" : (g.native_bilingual === false ? "false" : "auto");
  document.getElementById("f_use_le").value = g.use_locale_emulator ? "true" : "false";
  document.getElementById("f_scaling_mode").value = g.scaling_mode || "inherit";
  document.getElementById("f_megulit_game_id").value = g.megulit_game_id || "";
  document.getElementById("f_notes").value = g.notes || "";
  document.getElementById("vndbQuery").value = g.subtitle || g.title || "";
  document.getElementById("vndbResults").innerHTML = "";
  onLaunchTypeChange();
  document.getElementById("formModal").classList.add("open");
  if (focusVndb) {
    setTimeout(() => { document.getElementById("vndbQuery").focus(); searchVNDB(); }, 120);
  }
}

async function pickFormTarget() {
  const res = await api("/api/pick_file", { mode: "file_exe" });
  if (res.ok && res.path) {
    document.getElementById("f_target").value = res.path;
    if (!document.getElementById("f_workdir").value) {
      const dir = res.path.replace(/[\\/][^\\/]+$/, "");
      document.getElementById("f_workdir").value = dir;
      if (!document.getElementById("f_title").value) {
        document.getElementById("f_title").value = dir.split(/[\\/]/).pop();
      }
    }
  }
}

async function pickPathInto(inputId, mode) {
  const res = await api("/api/pick_file", { mode });
  if (res.ok && res.path) document.getElementById(inputId).value = res.path;
}

async function pickCoverForForm() {
  const res = await api("/api/pick_file", { mode: "file_image", game_id: "" });
  if (res.ok && res.path) {
    document.getElementById("f_cover").value = res.path;
    toast("已选择本地封面");
  }
}

async function searchVNDB() {
  const q = document.getElementById("vndbQuery").value.trim();
  if (!q) return toast("请先输入搜索关键词");
  const box = document.getElementById("vndbResults");
  box.innerHTML = `<div style="grid-column:1/-1;color:var(--text-dim);font-size:12.5px;">正在搜索 VNDB 官方数据库...</div>`;
  const res = await api("/api/vndb_search", { query: q });
  if (!res.ok) {
    box.innerHTML = `<div style="grid-column:1/-1;color:#ff8e9e;font-size:12.5px;">${escapeHtml(res.message)}</div>`;
    return;
  }
  const items = (res.results || []).filter(x => x.image_url);
  if (!items.length) {
    box.innerHTML = `<div style="grid-column:1/-1;color:var(--text-dim);font-size:12.5px;">未找到结果，试试日文原名或英文罗马音。</div>`;
    return;
  }
  box.innerHTML = items.map((it, i) => `
    <div class="vndb-card" id="vc_${i}" onclick='selectVndbCover(${i}, ${JSON.stringify(it).replace(/'/g, "&#39;")})'>
      <img src="${it.image_url}" loading="lazy" />
      <div class="vtitle">${escapeHtml(it.alttitle || it.title)}</div>
    </div>
  `).join("");
}

async function selectVndbCover(idx, item) {
  document.querySelectorAll(".vndb-card").forEach(el => el.classList.remove("selected"));
  document.getElementById("vc_" + idx)?.classList.add("selected");
  toast("正在下载高清封面到本地...");
  const res = await api("/api/download_cover", { url: item.image_url, game_id: "" });
  if (res.ok && res.path) {
    document.getElementById("f_cover").value = res.path;
    if (!document.getElementById("f_subtitle").value && (item.alttitle || item.title)) {
      document.getElementById("f_subtitle").value = item.alttitle || item.title;
    }
    if (!document.getElementById("f_studio").value && item.studio) {
      document.getElementById("f_studio").value = item.studio;
    }
    toast("已下载并应用 VNDB 封面！");
  } else {
    toast(res.message || "下载失败");
  }
}

async function submitGameForm() {
  const lt = document.getElementById("f_launch_type").value;
  const coverVal = document.getElementById("f_cover").value.trim();
  const payload = {
    title: document.getElementById("f_title").value.trim(),
    subtitle: document.getElementById("f_subtitle").value.trim(),
    studio: document.getElementById("f_studio").value.trim() || "未知开发商",
    series: document.getElementById("f_series").value.trim() || "独立游戏",
    platform: document.getElementById("f_platform").value.trim() || (lt === "steam" ? "Steam" : "PC 独立"),
    launch_type: lt,
    launch_target: document.getElementById("f_target").value.trim(),
    launch_args: lt === "ppsspp" && document.getElementById("f_iso").value.trim()
      ? [document.getElementById("f_iso").value.trim()] : [],
    workdir: document.getElementById("f_workdir").value.trim(),
    save_dir: document.getElementById("f_savedir").value.trim(),
    native_bilingual: document.getElementById("f_native_bilingual").value === "true" ? true : (document.getElementById("f_native_bilingual").value === "false" ? false : null),
    use_locale_emulator: document.getElementById("f_use_le").value === "true",
    scaling_mode: document.getElementById("f_scaling_mode").value || "inherit",
    megulit_game_id: document.getElementById("f_megulit_game_id").value.trim() || null,
    notes: document.getElementById("f_notes").value.trim(),
  };
  if (!payload.title) return toast("请输入游戏名称");

  if (coverVal.startsWith("http://") || coverVal.startsWith("https://")) {
    payload.cover_url = coverVal;
  } else if (coverVal) {
    payload.cover = coverVal;

  }

  if (editingGameId) {
    payload.id = editingGameId;
    const old = allGames.find(g=>g.id===editingGameId);
    if (lt===old.launch_type) {
      if (lt!=="ppsspp" || payload.launch_args[0]===old.launch_args?.[0]) delete payload.launch_args;
      else payload.launch_args.push(...(old.launch_args||[]).slice(1));
    }
    if (payload.cover===old.cover) delete payload.cover;
    if (payload.cover_url) {
      const dl = await api("/api/download_cover", { url: payload.cover_url, game_id: editingGameId });
      if (!dl.ok) return toast(dl.message);
      if (dl.ok) { payload.cover = dl.path;  }
    }
    const res = await api("/api/update_game", payload);
    if (res.ok) { closeModal("formModal"); await loadGames(); toast("保存成功！"); }
    else toast(res.message || "保存失败");
  } else {
    const res = await api("/api/add_game", payload);
    if (res.ok) { closeModal("formModal"); await loadGames(); toast(res.message || "已添加新游戏！"); }
    else toast(res.message || "添加失败");
  }
}

let scanState = { source: "auto", dir: "", rescan: false, candidates: [] };

async function openScanModal() {
  document.getElementById("scanModal").classList.add("open");
  await loadGames();
  await runSmartScan("auto", false, "");
}

async function pickAndScanDir() {
  const res = await api("/api/pick_file", { mode: "dir" });
  if (res.ok && res.path) {
    await runSmartScan("native", false, res.path);
  }
}

async function runSmartScan(source = "auto", rescan = false, customDir = "") {
  const box = document.getElementById("scanResults");
  const sub = document.getElementById("scanSubtitle");
  const warn = document.getElementById("scanWarning");
  const bar = document.getElementById("scanBatchBar");
  warn.style.display = "none";
  bar.style.display = "none";
  box.innerHTML = `<div style="color:var(--text-dim);font-size:13px;">正在${source === "megulit" ? (rescan ? "调用 MeguLit 深度扫盘" : "读取 MeguLit 游戏库") : (customDir ? "扫描 " + escapeHtml(customDir) : "自动扫描游戏库")} ...</div>`;
  try {
    const qs = new URLSearchParams({ source, rescan: rescan ? "true" : "false" });
    if (customDir) qs.set("dir", customDir);
    const res = await api(`/api/scan_megulit?${qs.toString()}`);
    if (!res.ok) {
      box.innerHTML = `<div style="color:#ff8e9e;font-size:13px;">${escapeHtml(res.message || "扫描失败")}</div>`;
      return;
    }
    const list = res.candidates || [];
    scanState = { source: res.source || source, dir: customDir, rescan: Boolean(rescan), candidates: list };
    const srcLabel = res.source === "megulit" ? "MeguLit 游戏库" : "本地目录 & Steam 扫描";
    sub.textContent = `来源：${srcLabel}（共发现 ${list.length} 项候选）`;
    if (res.warning) {
      warn.textContent = "提示：" + res.warning;
      warn.style.display = "block";
    }
    if (!list.length) {
      box.innerHTML = `<div style="padding:26px;text-align:center;color:var(--text-dim);">当前来源下暂无可导入或可补绑的新候选。<br/><span style="font-size:12px;">可点上方「🔄 MeguLit 深度扫盘」或「📂 选目录扫描...」扫描其他盘符。</span></div>`;
      return;
    }
    box.innerHTML = list.map((c, idx) => {
      const canBind = c.already_added && c.game_id && c.megulit_game_id && !c.conflict && c.available;
      const canAdd = !c.already_added && !c.conflict && c.available;
      const selectable = canAdd || canBind;
      const tag = c.conflict ? `<span class="badge warn">存在冲突</span>`
        : !c.available ? `<span class="badge warn">路径不可用</span>`
        : canBind ? `<span class="badge jp-badge">可补绑 MeguLit</span>`
        : c.already_added ? `<span class="badge">已收录</span>`
        : `<span class="badge pc">可导入</span>`;
      const extra = [c.engine, c.platform, c.source].filter(Boolean).join(" · ");
      return `
        <label class="scan-item scan-check-item ${selectable ? "" : "disabled"}">
          <input type="checkbox" class="scan-cb" data-idx="${idx}" value="${escapeHtml(c.key)}" ${canAdd || canBind ? "checked" : ""} ${selectable ? "" : "disabled"} onchange="updateScanSelectedCount()" />
          <div style="flex:1;min-width:0;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong>${escapeHtml(c.title)}</strong>${tag}
            </div>
            <div class="spath">${escapeHtml(c.executable || c.launch_target || c.workdir)}${extra ? "  [" + escapeHtml(extra) + "]" : ""}</div>
          </div>
        </label>
      `;
    }).join("");
    bar.style.display = "flex";
    updateScanSelectedCount();
  } catch (e) {
    box.innerHTML = `<div style="color:#ff8e9e;font-size:13px;">扫描请求异常：${escapeHtml(e.message || String(e))}</div>`;
  }
}

function updateScanSelectedCount() {
  const checked = document.querySelectorAll("#scanResults .scan-cb:checked").length;
  $("scanSelectedCount").textContent = `已选 ${checked} 项`;
  $("btnBatchImport").disabled = checked === 0;
}

function toggleScanSelectAll(on) {
  document.querySelectorAll("#scanResults .scan-cb:not(:disabled)").forEach(cb => { cb.checked = on; });
  updateScanSelectedCount();
}

async function submitScanImport() {
  const keys = [...document.querySelectorAll("#scanResults .scan-cb:checked")].map(cb => cb.value);
  if (!keys.length) return toast("请至少勾选一项");
  const btn = $("btnBatchImport");
  btn.disabled = true;
  btn.textContent = "正在导入...";
  const payload = { source: scanState.source, rescan: scanState.rescan, keys };
  if (scanState.dir) payload.dir = scanState.dir;
  const res = await api("/api/import_games", payload);
  btn.textContent = "✅ 批量导入 / 补绑选中项";
  if (!res.ok) {
    btn.disabled = false;
    return toast(res.message || "批量导入失败", 4000);
  }
  const added = (res.added || []).length;
  const bound = (res.bound || []).length;
  const skipped = (res.skipped || []).length;
  toast(`导入完成：新增 ${added} 部 · 补绑 MeguLit ${bound} 部` + (skipped ? ` · 跳过 ${skipped} 项` : ""), 4500);
  await loadGames();
  await runSmartScan(scanState.source, false, scanState.dir);
}

// ===== V4.1 Tools Health, Vocab Growth & Safe NTFS Hardlink Dedupe =====
const TOOL_ORDER = ["magpie", "megulit", "locale_emulator", "ppsspp"];
let lastDedupePreviewOk = false;

async function loadToolsConfig() {
  const box = $("toolsHealthList");
  if (!box) return;
  const res = await api("/api/tools/config");
  if (!res.ok) {
    box.innerHTML = `<div class="study-sub" style="color:#fda4af;">${escapeHtml(res.message || "工具体检失败")}</div>`;
    return;
  }
  renderToolsHealth(res.tools || {});
}

async function rescanTools() {
  const box = $("toolsHealthList");
  if (box) box.innerHTML = `<div class="study-sub">正在重新扫描本机四个工具...</div>`;
  const res = await api("/api/tools/rescan", {});
  if (!res.ok) return toast(res.message || "重扫失败");
  renderToolsHealth(res.tools || {});
  toast("已完成四大工具体检！");
  loadGames();
}

function renderToolsHealth(tools) {
  const box = $("toolsHealthList");
  if (!box) return;
  box.innerHTML = TOOL_ORDER.map(key => {
    const t = tools[key] || {};
    const ok = Boolean(t.available);
    const dotCls = ok ? "ok" : "missing";
    const pathText = t.path || t.configured || t.detected_path || "未检测到路径";
    const dlHtml = !ok && t.download_url
      ? `<a class="btn btn-sm btn-primary" href="${escapeHtml(t.download_url)}" target="_blank" rel="noopener noreferrer">⬇ 官方下载</a>`
      : "";
    const resetHtml = t.configured
      ? `<button class="btn btn-sm" type="button" onclick="resetToolPath('${key}')">重置自动</button>`
      : "";
    return `
      <div class="tool-health-card">
        <div class="th-top">
          <div class="th-name"><span class="th-dot ${dotCls}"></span><strong>${escapeHtml(t.display_name || key)}</strong><span class="badge ${ok ? "pc" : "warn"}">${escapeHtml(t.status_label || (ok ? "可用" : "未找到"))}</span></div>
          <div class="th-btns">${dlHtml}<button class="btn btn-sm" type="button" onclick="pickToolPath('${key}')">选目录</button>${resetHtml}</div>
        </div>
        <div class="th-desc">${escapeHtml(t.description || "")}</div>
        <div class="th-path" title="${escapeHtml(pathText)}">${escapeHtml(pathText)}</div>
      </div>
    `;
  }).join("");
}

async function pickToolPath(key) {
  const pick = await api("/api/pick_file", { mode: "dir" });
  if (!pick.ok || !pick.path) return;
  const res = await api("/api/tools/config", { tools: { [key]: pick.path } });
  if (!res.ok) return toast(res.message || "路径无效", 4000);
  renderToolsHealth(res.tools || {});
  toast("工具路径已更新！");
  loadGames();
}

async function resetToolPath(key) {
  const res = await api("/api/tools/config", { tools: { [key]: null } });
  if (!res.ok) return toast(res.message || "重置失败", 4000);
  renderToolsHealth(res.tools || {});
  toast("已恢复自动探测！");
  loadGames();
}

function fmtBytes(n) {
  const num = Number(n || 0);
  if (num >= 1073741824) return (num / 1073741824).toFixed(2) + " GB";
  if (num >= 1048576) return (num / 1048576).toFixed(1) + " MB";
  return Math.round(num / 1024) + " KB";
}

async function runHardlinkDedupe(preview) {
  const out = $("dedupeResult");
  const btn = $("btnDedupeExec");
  if (!preview) {
    if (!lastDedupePreviewOk) return toast("请先执行预检");
    if (!confirm("确认执行安全 NTFS 硬链接去重？\n硬链接后两路径将共享只读媒体文件内容，后续如需单独修改须先拆分为独立副本。请确认游戏已全部关闭。")) return;
  }
  out.textContent = preview ? "正在逐文件核验 SHA-256（大目录需数秒）..." : "正在原子替换为 NTFS 硬链接...";
  btn.disabled = true;
  const res = await api("/api/tools/dedupe_hardlinks", { preview: Boolean(preview) });
  if (!res.ok) {
    out.textContent = "❌ " + (res.message || "操作失败");
    return toast(res.message || "去重失败", 4500);
  }
  if (preview) {
    const elig = res.eligible_files || 0;
    const est = fmtBytes(res.estimated_bytes);
    const nr = res.not_readonly_bytes || 0;
    lastDedupePreviewOk = elig > 0;
    btn.disabled = !lastDedupePreviewOk;
    out.innerHTML = `预检完成：可安全硬链接 <b>${elig}</b> 个文件，预计释放 <b>${est}</b>` +
      (nr > 0 ? `<br/><span style="color:#fcd34d;">另有 ${fmtBytes(nr)} 哈希一致媒体包因未设 Windows 只读属性已保守跳过（零改动原属性）。</span>` : "");
  } else {
    lastDedupePreviewOk = false;
    out.innerHTML = `✅ 已完成去重：成功硬链接 <b>${res.linked_files || 0}</b> 个文件，实际释放 <b>${fmtBytes(res.released_bytes)}</b>。`;
    toast(`硬链接去重完成，释放 ${fmtBytes(res.released_bytes)}`);
  }
}

async function loadStudyProgressIntoStats() {
  const box = $("vocabGrowthBox");
  if (!box) return;
  const res = await api("/api/study/progress");
  if (!res.ok) {
    box.innerHTML = `<div class="study-sub">暂未能读取 MeguLit 生词统计</div>`;
    return;
  }
  if (!res.available) {
    const tip = res.reason === "empty" ? "MeguLit 词本目前还是空的，进游戏点词收藏就会自动在这里记录成长曲线！"
      : res.reason === "missing" ? "未检测到 MeguLit 词本（安装并玩过日文游戏后自动显示成长统计）"
      : "MeguLit 词本暂不可读，稍后刷新重试";
    box.innerHTML = `<div class="vg-head"><strong>📚 日语生词成长</strong><span class="badge">累计 0 词</span></div><div class="study-sub">${escapeHtml(tip)}</div>`;
    return;
  }
  const days = res.last_7_days || [];
  const maxC = Math.max(1, ...days.map(d => d.count || 0));
  const bars = days.map(d => {
    const h = Math.max(6, Math.round(((d.count || 0) / maxC) * 42));
    return `<div class="vg-bar-col" title="${escapeHtml(d.date)}: ${d.count} 词"><div class="vg-bar" style="height:${h}px"></div><span>${escapeHtml((d.date || "").slice(5))}</span></div>`;
  }).join("");
  const byGame = (res.by_game || []).slice(0, 6).map(x => `<span class="badge">${escapeHtml(x.title)} · ${x.word_count}词</span>`).join(" ");
  box.innerHTML = `
    <div class="vg-head">
      <strong>📚 边玩边学 · 日语成长</strong>
      <div style="display:flex;gap:6px;"><span class="badge pc">累计 ${res.total_words} 词</span><span class="badge jp-badge">今日 +${res.today_words}</span></div>
    </div>
    <div class="vg-chart">${bars}</div>
    ${byGame ? `<div class="vg-games">${byGame}</div>` : ""}
  `;
}

document.getElementById("searchInput").addEventListener("input", renderGrid);
document.getElementById("statusFilter").addEventListener("change", renderGrid);
document.getElementById("sortSelect").addEventListener("change", renderGrid);
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    closeModal("settings"); closeModal("stats");
    closeModal("detailModal");
    closeModal("formModal");
    closeModal("scanModal");
    closeModal("studyCenterModal");
  }
});

// Share the heartbeat with session refresh. No browser timer while hidden.
let pulse, heartbeatVersion=0;
async function heartbeat(){
  const version=++heartbeatVersion;
  clearTimeout(pulse);
  if(document.hidden) return;
  if(allGames.some(g=>g.running)) await refreshSessions();
  else await api("/api/heartbeat",{});
  if(version===heartbeatVersion && !document.hidden) pulse=setTimeout(heartbeat,6000);
}
document.addEventListener("visibilitychange",heartbeat);
pulse=setTimeout(heartbeat,6000);
loadGames();

// Size posters from the actual space below the preview, including OS scaling
// and restored windows. Measure the unscrolled grid origin in the main pane.
(function fitUltrawideRows() {
  const main = document.querySelector(".main");
  const grid = $("gameGrid");
  const wide = matchMedia("(min-width:2000px) and (min-height:800px) and (min-aspect-ratio:21/10)");
  function fit() {
    if (!wide.matches || $("size").value !== "large") return;
    const origin = grid.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop;
    const padding = parseFloat(getComputedStyle(main).paddingBottom);
    const gap = parseFloat(getComputedStyle(grid).rowGap);
    const available = main.clientHeight - origin - padding - gap - 2;
    const width = Math.max(125, Math.floor(available / 3));
    main.style.setProperty("--fit-card", width + "px");
  }
  const observer = new ResizeObserver(fit);
  [main, $("spotlight"), document.querySelector(".section-head")].forEach(el=>observer.observe(el));
  wide.addEventListener("change",fit);
  $("size").addEventListener("input",fit);
  fit();
})();


// ===== V3.0 Study Center (Universal Bilingual Config & Route-A Importer) =====
let studyImportFiles = [];
let studyPreviewReady = false;

function switchStudyTab(tab) {
  document.querySelectorAll(".study-tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  $("studyTabConfig").classList.toggle("active", tab === "config");
  $("studyTabImport").classList.toggle("active", tab === "import");
  $("studyTabGuide").classList.toggle("active", tab === "guide");
}

function applyDefaultJCKeys() {
  $("sc_jp_key").value = "J";
  $("sc_zh_key").value = "C";
  toast("已填入统一推荐键：J 切日文 / C 切中文");
}

async function openStudyCenter(gameId = null, tab = "config") {
  const eligible = (allGames || []).filter(g => g.launch_type !== "ppsspp");
  const opts = eligible.map(g => `<option value="${escapeHtml(g.id)}">${escapeHtml(g.title)}</option>`).join("");
  $("sc_game").innerHTML = opts;
  $("si_game").innerHTML = opts;
  if (gameId && eligible.some(g => g.id === gameId)) {
    $("sc_game").value = gameId;
    $("si_game").value = gameId;
  }
  switchStudyTab(tab);
  $("studyCenterModal").classList.add("open");
  if ($("sc_game").value) {
    await loadStudyConfigForGame($("sc_game").value);
  }
}

async function loadStudyConfigForGame(gameId) {
  if (!gameId) return;
  $("sc_status").textContent = "读取配置中...";
  try {
    const res = await fetch(`/api/study/config?game_id=${encodeURIComponent(gameId)}`).then(r => r.json());
    if (!res.ok) { $("sc_status").textContent = res.message || "读取失败"; return; }
    const cfg = res.config || {};
    $("sc_mode").value = cfg.mode || "native";
    $("sc_source").value = cfg.source || "ocr";
    $("sc_jp_key").value = cfg.jp_key || "";
    $("sc_zh_key").value = cfg.zh_key || "";
    $("sc_clip_lang").value = cfg.clipboard_lang || "ja";
    $("sc_debounce").value = cfg.debounce_ms != null ? cfg.debounce_ms : 250;
    $("sc_processes").value = Array.isArray(cfg.processes) ? cfg.processes.join(", ") : "";
    $("sc_status").textContent = "已加载当前游戏配置";
  } catch (e) {
    $("sc_status").textContent = "读取配置异常";
  }
}

async function saveStudyConfig() {
  const gameId = $("sc_game").value;
  if (!gameId) return;
  const procs = $("sc_processes").value.split(/[\n,，]+/).map(s => s.trim()).filter(Boolean);
  const jp = $("sc_jp_key").value.trim().toUpperCase() || null;
  const zh = $("sc_zh_key").value.trim().toUpperCase() || null;
  const config = {
    mode: $("sc_mode").value,
    source: $("sc_source").value,
    jp_key: jp,
    zh_key: zh,
    clipboard_lang: $("sc_clip_lang").value,
    debounce_ms: Number($("sc_debounce").value) || 250,
    processes: procs,
  };
  $("sc_status").textContent = "保存中...";
  try {
    const res = await api("/api/study/config", { game_id: gameId, config });
    if (!res.ok) {
      $("sc_status").textContent = res.message || "保存失败";
      toast(res.message || "保存失败", 4000);
      return;
    }
    $("sc_status").textContent = res.restart_study ? "已保存（如悬浮助手开着请重启一次生效）" : "已保存";
    toast("学习配置已保存！");
    await loadGames();
  } catch (e) {
    $("sc_status").textContent = "保存请求异常";
  }
}

function guessLangFromName(name) {
  const low = name.toLowerCase();
  if (/(^|[._-])(ja|jp|jpn)([._-]|$)/.test(low) || low.includes("日文") || low.includes("原文")) return "ja";
  if (/(^|[._-])(zh|chs|cht|cn)([._-]|$)/.test(low) || low.includes("中文") || low.includes("汉化")) return "zh";
  return "";
}

async function handleStudyFiles(fileList) {
  const arr = Array.from(fileList || []);
  if (!arr.length) return;
  studyImportFiles = [];
  studyPreviewReady = false;
  $("si_commitBtn").disabled = true;
  $("si_report").style.display = "none";
  for (const f of arr) {
    const content = await f.text();
    const isTxt = f.name.toLowerCase().endsWith(".txt");
    studyImportFiles.push({
      name: f.name,
      content,
      lang: isTxt ? (guessLangFromName(f.name) || (studyImportFiles.length === 0 ? "ja" : "zh")) : null,
    });
  }
  renderStudyFileList();
}

function renderStudyFileList() {
  const el = $("si_fileList");
  if (!studyImportFiles.length) { el.innerHTML = ""; return; }
  el.innerHTML = studyImportFiles.map((f, idx) => {
    const langSel = f.name.toLowerCase().endsWith(".txt")
      ? `<select class="pill-select" style="padding:2px 8px;font-size:12px;" onchange="studyImportFiles[${idx}].lang=this.value;studyPreviewReady=false;$('si_commitBtn').disabled=true;">
           <option value="ja" ${f.lang === "ja" ? "selected" : ""}>日文原文 (ja)</option>
           <option value="zh" ${f.lang === "zh" ? "selected" : ""}>中文译文 (zh)</option>
         </select>`
      : `<span class="study-sub">双语对照表</span>`;
    return `<div class="study-file-item"><span>📄 ${escapeHtml(f.name)} (${Math.round(f.content.length / 1024 * 10) / 10} KB)</span>${langSel}</div>`;
  }).join("");
}

function clearStudyImport() {
  studyImportFiles = [];
  studyPreviewReady = false;
  $("si_fileInput").value = "";
  $("si_fileList").innerHTML = "";
  $("si_report").style.display = "none";
  $("si_commitBtn").disabled = true;
}

async function runStudyImport(preview) {
  const gameId = $("si_game").value;
  if (!gameId) return toast("请先选择目标游戏");
  if (!studyImportFiles.length) return toast("请先拖入或选择双语文件");
  const filesPayload = studyImportFiles.map(f => {
    const item = { name: f.name, content: f.content };
    if (f.name.toLowerCase().endsWith(".txt") && f.lang) item.lang = f.lang;
    return item;
  });
  const repEl = $("si_report");
  repEl.style.display = "block";
  repEl.innerHTML = `<div class="study-sub">${preview ? "正在预检对齐..." : "正在原子写入 SQLite 双语库..."}</div>`;
  try {
    const res = await api("/api/study/import", { game_id: gameId, preview, files: filesPayload });
    if (!res.ok) {
      repEl.innerHTML = `<div style="color:#fda4af;">❌ ${escapeHtml(res.message || "导入失败")}</div>`;
      $("si_commitBtn").disabled = true;
      return;
    }
    const r = res.report || {};
    const cov = Math.round((r.coverage || 0) * 1000) / 10;
    const bm = r.by_method || {};
    const issuesHtml = (r.issues || []).length
      ? `<div class="sr-issues"><b>发现问题（最多显示 30 条）：</b><br/>` +
        r.issues.map(it => `• ${escapeHtml(it.reason)} (ja行:${it.ja_row ?? "-"}, zh行:${it.zh_row ?? "-"})`).join("<br/>") + `</div>`
      : "";
    repEl.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <b>${preview ? "🔍 预检对齐报告（未写库）" : "✅ 正式入库完成"}</b>
        <span style="font-weight:700;color:#f9a8d4;">覆盖率 ${cov}% (${r.matched || 0} 条)</span>
      </div>
      <div class="sr-bar-bg"><div class="sr-bar-fill" style="width:${Math.min(100, cov)}%"></div></div>
      <div class="sr-stats">
        <div class="sr-stat">语音 ID 命中<b>${bm.voice || 0}</b></div>
        <div class="sr-stat">场景行号命中<b>${bm.scene_line || 0}</b></div>
        <div class="sr-stat">直导/顺序<b>${(bm.direct || 0) + (bm.scene_order || 0)}</b></div>
        <div class="sr-stat">冲突/未匹配<b>${(r.conflicts || 0)} / ${(r.unmatched_ja || 0) + (r.unmatched_zh || 0)}</b></div>
        ${preview ? "" : `<div class="sr-stat">新增入库<b>${r.inserted || 0}</b></div><div class="sr-stat">已存在跳过<b>${r.duplicates || 0}</b></div>`}
      </div>
      ${issuesHtml}`;
    if (preview && (r.matched || 0) > 0) {
      studyPreviewReady = true;
      $("si_commitBtn").disabled = false;
    } else if (!preview) {
      $("si_commitBtn").disabled = true;
      toast(`导入完成：新增 ${r.inserted || 0} 条对照！`);
    }
  } catch (e) {
    repEl.innerHTML = `<div style="color:#fda4af;">❌ 请求失败</div>`;
  }
}

(function initStudyDropzone() {
  const dz = $("si_dropzone");
  if (!dz) return;
  dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", e => {
    e.preventDefault();
    dz.classList.remove("dragover");
    if (e.dataTransfer?.files?.length) void handleStudyFiles(e.dataTransfer.files);
  });
})();
