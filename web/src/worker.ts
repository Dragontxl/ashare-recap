/**
 * A股合并复盘 — 后台管理页 Worker
 *
 * Hono + R2（combine/ 前缀）+ 静态单页（内联）。
 * 仅管理员 admin / PLATFORM_TOKEN 可访问 /api/*；视频与文字版直链公开（R2 公共桶）。
 *
 * Secrets（wrangler secret put）:
 *   GITHUB_PAT        GitHub fine-grained PAT（仅本仓库 Actions: read/write）
 *   PLATFORM_TOKEN    后台登录口令（默认 admin123，由 bootstrap_github.py 写入）
 */
import { Hono } from 'hono';
import { timingSafeEqual } from 'node:crypto';

type Env = {
  ASHARE: R2Bucket;
  PLATFORM_USER?: string;
  PLATFORM_TOKEN?: string;
  GITHUB_OWNER?: string;
  GITHUB_REPO?: string;
  GITHUB_PAT?: string;
};

const app = new Hono<{ Bindings: Env }>();
const PREFIX = 'combine';

function constTimeEq(a: string, b: string): boolean {
  try {
    const ba = Buffer.from(a);
    const bb = Buffer.from(b);
    if (ba.length !== bb.length) return false;
    return timingSafeEqual(ba, bb);
  } catch {
    return false;
  }
}

function auth(c: any, env: Env): boolean {
  const header = c.req.header('Authorization') || '';
  const m = header.match(/^Bearer\s+(.+)$/);
  if (!m) return false;
  const token = env.PLATFORM_TOKEN || 'admin123';
  return constTimeEq(m[1], token);
}

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
  });
}

/** GitHub API 辅助 */
async function github(env: Env, path: string, init?: RequestInit): Promise<any> {
  const token = env.GITHUB_PAT;
  if (!token) return { __error: 'GITHUB_PAT 未配置' };
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER || 'Dragontxl'}/${env.GITHUB_REPO || 'ashare-recap'}${path}`;
  const res = await fetch(url, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/vnd.github+json',
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  });
  const text = await res.text();
  let body: any = {};
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    body = { raw: text };
  }
  return { status: res.status, body };
}

/** 列举 combine/ 下对象，按日期分组 */
async function listObjects(env: Env): Promise<Record<string, any[]>> {
  const grouped: Record<string, any[]> = {};
  let cursor: string | undefined;
  do {
    const list = await env.ASHARE.list({ prefix: `${PREFIX}/`, cursor, limit: 1000 });
    for (const obj of list.objects) {
      const parts = obj.key.split('/');
      if (parts.length >= 3 && parts[0] === PREFIX && /^\d{8}$/.test(parts[1])) {
        const name = parts.slice(2).join('/');
        (grouped[parts[1]] ||= []).push({
          key: obj.key,
          name,
          size: obj.size,
          etag: obj.etag,
          uploaded: obj.uploaded?.toISOString?.(),
        });
      }
    }
    cursor = list.truncated ? list.cursor : undefined;
  } while (cursor);
  return grouped;
}

// ---------------- 公开 ----------------

app.get('/', (c) => new Response(INDEX_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } }));

app.post('/api/login', async (c) => {
  const env = c.env;
  const body: any = await c.req.json().catch(() => ({}));
  const user = env.PLATFORM_USER || 'admin';
  const token = env.PLATFORM_TOKEN || 'admin123';
  if (body?.username === user && constTimeEq(String(body?.token || ''), token)) {
    return json({ ok: true, user });
  }
  // 简单延迟，缓解暴力尝试
  await new Promise((r) => setTimeout(r, 800));
  return json({ ok: false, error: '用户名或口令错误' }, 401);
});

app.get('/api/health', (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  return json({ ok: true, service: 'ashare-recap-admin', time: new Date().toISOString() });
});

// ---------------- 需登录 ----------------

app.get('/api/overview', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const index = await c.env.ASHARE.get(`${PREFIX}/index.json`);
  let indexJson: any = null;
  if (index) {
    try {
      indexJson = JSON.parse(await index.text());
    } catch {
      indexJson = null;
    }
  }
  const groups = await listObjects(c.env);
  const dates = Object.keys(groups).sort();
  const g = await github(c.env, '/actions/workflows/daily-recap.yml/runs?per_page=10');
  const runs = g?.body?.workflow_runs?.map((r: any) => ({
    id: r.id,
    status: r.status,
    conclusion: r.conclusion,
    displayTitle: r.display_title,
    runNumber: r.run_number,
    createdAt: r.created_at,
    updatedAt: r.updated_at,
    htmlUrl: r.html_url,
  })) || [];
  return json({
    ok: true,
    index: indexJson,
    dates,
    groups,
    runs,
    published: (indexJson?.dates || []).map((d: string) => ({
      date: d,
      video: `https://ashare.ldragon.xyz/${PREFIX}/${d}/a_share_recap.mp4`,
      articleHtml: `https://ashare.ldragon.xyz/${PREFIX}/${d}/article.html`,
    })),
  });
});

app.get('/api/objects', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  return json({ ok: true, groups: await listObjects(c.env) });
});

app.post('/api/dispatch', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const body: any = await c.req.json().catch(() => ({}));
  // 白名单 input
  const inputs: Record<string, string> = {};
  for (const k of ['date', 'gate_only', 'publish']) {
    if (body?.[k] !== undefined && body?.[k] !== null) {
      inputs[k] = String(body[k]);
    }
  }
  const res = await github(c.env, '/actions/workflows/daily-recap.yml/dispatches', {
    method: 'POST',
    body: JSON.stringify({ ref: 'main', inputs }),
  });
  const ok = res.status === 204;
  return json({ ok, status: res.status, inputs }, ok ? 200 : 502);
});

app.get('/api/runs', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const g = await github(c.env, '/actions/workflows/daily-recap.yml/runs?per_page=10');
  return json({ ok: true, runs: g?.body?.workflow_runs || [], status: g?.status });
});

app.post('/api/retention', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const groups = await listObjects(c.env);
  const dates = Object.keys(groups).sort();
  const keep = dates.slice(-2);
  const deleted: string[] = [];
  for (const d of dates) {
    if (keep.includes(d)) continue;
    for (const obj of groups[d]) {
      await c.env.ASHARE.delete(obj.key);
    }
    deleted.push(d);
  }
  // 重建 index.json
  const idx = { generatedAt: new Date().toISOString(), dates: keep, latest: keep[keep.length - 1] || null };
  await c.env.ASHARE.put(`${PREFIX}/index.json`, JSON.stringify(idx), {
    httpMetadata: { contentType: 'application/json' },
  });
  return json({ ok: true, kept: keep, deleted });
});

app.get('/api/reports/:date/:name', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const { date, name } = c.req.param();
  if (!/^\d{8}$/.test(date) || !/^[\w.-]+$/.test(name)) return json({ ok: false, error: 'bad params' }, 400);
  const key = `${PREFIX}/${date}/${name}`;
  const obj = await c.env.ASHARE.get(key);
  if (!obj) return json({ ok: false, error: 'not found' }, 404);
  const text = await obj.text();
  let parsed: any = text;
  try {
    parsed = JSON.parse(text);
  } catch {
    /* keep raw */
  }
  return json({ ok: true, key, data: parsed });
});

app.get('/api/article/:date', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const date = c.req.param('date');
  const fmt = (c.req.query('format') || 'html').toLowerCase();
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  if (!['html', 'md', 'txt'].includes(fmt)) return json({ ok: false, error: 'bad format' }, 400);
  const key = `${PREFIX}/${date}/article.${fmt}`;
  const obj = await c.env.ASHARE.get(key);
  if (!obj) return json({ ok: false, error: 'not found' }, 404);
  const mime = fmt === 'html' ? 'text/html' : fmt === 'md' ? 'text/markdown' : 'text/plain';
  return new Response(await obj.text(), {
    headers: { 'Content-Type': `${mime}; charset=utf-8`, 'Cache-Control': 'no-cache' },
  });
});

app.get('/api/stream/:date', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const date = c.req.param('date');
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  const key = `${PREFIX}/${date}/a_share_recap.mp4`;
  const obj = await c.env.ASHARE.get(key, { range: c.req.header('Range') || undefined });
  if (!obj) return json({ ok: false, error: 'not found' }, 404);
  const headers: Record<string, string> = {
    'Content-Type': 'video/mp4',
    'Accept-Ranges': 'bytes',
    'Cache-Control': 'public, max-age=3600',
  };
  if (obj.range) {
    headers['Content-Range'] = `bytes ${obj.range.offset}-${obj.range.offset + obj.range.length - 1}/${obj.size}`;
    headers['Content-Length'] = String(obj.range.length);
  } else {
    headers['Content-Length'] = String(obj.size);
  }
  return new Response(obj.body as any, { status: obj.range ? 206 : 200, headers });
});

app.get('/api/sitemap', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const groups = await listObjects(c.env);
  const dates = Object.keys(groups).sort();
  return json({
    ok: true,
    sitemap: dates.map((d) => ({
      date: d,
      video: `https://ashare.ldragon.xyz/${PREFIX}/${d}/a_share_recap.mp4`,
      articleHtml: `https://ashare.ldragon.xyz/${PREFIX}/${d}/article.html`,
      articleMd: `https://ashare.ldragon.xyz/${PREFIX}/${d}/article.md`,
    })),
  });
});

app.all('*', () => new Response('Not Found', { status: 404 }));

export default app;

const INDEX_HTML = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A股复盘管理台</title>
<style>
:root{--bg:#0c0604;--panel:#170d08;--line:#2c1a10;--fg:#f5e9df;--dim:#a98d7c;--accent:#fb923c;--ok:#4ade80;--bad:#f87171}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--fg);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;padding:24px;line-height:1.6}
h1{font-size:22px;margin-bottom:4px}
.sub{color:var(--dim);font-size:13px;margin-bottom:20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:16px}
.row{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
input,select,button{background:#241209;color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:9px 12px;font-size:14px}
button{background:linear-gradient(90deg,#ea580c,#c2410c);border:none;cursor:pointer;font-weight:600}
button:hover{filter:brightness(1.1)}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--fg)}
button.sm{padding:5px 10px;font-size:12px}
label{font-size:13px;color:var(--dim);display:flex;align-items:center;gap:6px}
.hidden{display:none}
#login{max-width:380px;margin:8vh auto}
.err{color:var(--bad);font-size:13px;min-height:20px}
.item{display:flex;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--line)}
.item:last-child{border-bottom:none}
.tag{font-size:12px;padding:2px 8px;border-radius:20px;background:#2c1a10;color:var(--dim)}
.tag.tmp{background:#3b2a08;color:#fbbf24}
a{color:var(--accent);text-decoration:none}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line)}
th{color:var(--dim);font-weight:600}
.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
#article{white-space:pre-wrap;max-height:70vh;overflow:auto;background:#1a0d08;border:1px solid var(--line);border-radius:8px;padding:16px;font-size:15px}
.status-ok{color:var(--ok)}.status-bad{color:var(--bad)}
</style>
</head>
<body>
<div id="login" class="card hidden">
  <h1>A股复盘管理台</h1>
  <div class="sub">仅管理员可登录；视频与文字版直链公开可访问</div>
  <div class="row" style="flex-direction:column;align-items:stretch;gap:10px">
    <input id="u" placeholder="用户名" value="admin" autocomplete="username">
    <input id="p" type="password" placeholder="口令" autocomplete="current-password">
    <div class="err" id="loginErr"></div>
    <button id="loginBtn">登录</button>
  </div>
</div>

<div id="app" class="hidden">
  <div class="row" style="justify-content:space-between">
    <div>
      <h1>A股复盘管理台</h1>
      <div class="sub">最近两个交易日保留 · 历史回补临时保留（下次运行自动清理）</div>
    </div>
    <button class="ghost sm" id="logout">退出</button>
  </div>

  <div class="card">
    <div class="sub">触发运行（仅 workflow_dispatch）</div>
    <div class="row">
      <input id="date" placeholder="YYYYMMDD（留空=今天）" style="width:180px">
      <label><input type="checkbox" id="gateOnly"> 仅交易日判定/预检</label>
      <label><input type="checkbox" id="doPublish"> 上传 R2</label>
      <button id="dispatchBtn">触发运行</button>
      <span class="err" id="dispatchMsg"></span>
    </div>
  </div>

  <div class="card">
    <div class="sub">最近运行记录</div>
    <table id="runsTable"><thead><tr><th>#</th><th>状态</th><th>结论</th><th>标题</th><th>开始</th><th></th></tr></thead><tbody></tbody></table>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between">
      <div class="sub">已发布视频（combine/）</div>
      <div>
        <button class="ghost sm" id="retentionBtn">立即清理（保留最新两日）</button>
        <button class="ghost sm" id="refreshBtn">刷新</button>
      </div>
    </div>
    <div id="published"></div>
  </div>

  <div class="card">
    <div class="sub">文字版阅读</div>
    <div class="row">
      <select id="articleDate"></select>
      <select id="articleFmt"><option value="html">HTML</option><option value="md">Markdown</option><option value="txt">纯文本</option></select>
      <button class="ghost sm" id="readBtn">阅读</button>
      <button class="ghost sm" id="copyBtn">复制全文</button>
      <a id="dlLink" class="sm" download>下载</a>
    </div>
    <div id="article" class="hidden"></div>
  </div>
</div>

<script>
const $=(s)=>document.querySelector(s);
const tokenKey='ashare_token';
let token=localStorage.getItem(tokenKey)||'';
async function api(path,opts={}){
  const h={'Content-Type':'application/json',...(opts.headers||{})};
  if(token)h['Authorization']='Bearer '+token;
  const r=await fetch(path,{...opts,headers:h});
  if(r.status===401){showLogin();throw new Error('unauthorized');}
  return r.json();
}
function showLogin(){$('#login').classList.remove('hidden');$('#app').classList.add('hidden');}
function showApp(){$('#login').classList.add('hidden');$('#app').classList.remove('hidden');}
async function doLogin(){
  const username=$('#u').value.trim(),pass=$('#p').value;
  const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username,token:pass})});
  const j=await r.json();
  if(j.ok){token=pass;localStorage.setItem(tokenKey,token);showApp();load();}
  else $('#loginErr').textContent=j.error||'登录失败';
}
function fmt(iso){if(!iso)return '-';const d=new Date(iso);return isNaN(d)?iso:d.toLocaleString('zh-CN',{hour12:false});}
function runRow(r){
  const status=r.status==='completed'?(r.conclusion==='success'?'<span class="status-ok">成功</span>':r.conclusion==='skipped'?'跳过':\`<span class="status-bad">\${r.conclusion||''}</span>\`):\`进行中（\${r.status}）\`;
  return \`<tr><td>\${r.run_number}</td><td>\${status}</td><td>\${r.conclusion||'-'}</td><td>\${r.display_title||'-'}</td><td>\${fmt(r.created_at)}</td><td><a href="\${r.html_url}" target="_blank">日志</a></td></tr>\`;
}
async function load(){
  try{
    const o=await api('/api/overview');
    $('#runsTable tbody').innerHTML=(o.runs||[]).map(runRow).join('');
    const dates=o.dates||[];
    $('#articleDate').innerHTML=dates.map(d=>\`<option value="\${d}">\${d}</option>\`).join('');
    $('#published').innerHTML=(o.published||[]).map(p=>\`
      <div class="item">
        <span class="tag">\${p.date}</span>
        <a href="\${p.video}" target="_blank">播放视频</a>
        <a href="\${p.articleHtml}" target="_blank">文字版</a>
        <span class="tag mono">\${p.video}</span>
      </div>\`).join('')||'<div class="sub">暂无发布</div>';
  }catch(e){}
}
async function dispatch(){
  const body={};
  const d=$('#date').value.trim();if(d)body.date=d;
  if($('#gateOnly').checked)body.gate_only='true';
  if($('#doPublish').checked)body.publish='true';
  const r=await api('/api/dispatch',{method:'POST',body:JSON.stringify(body)});
  $('#dispatchMsg').textContent=r.ok?'已触发':'触发失败（'+r.status+'）';
  setTimeout(()=>{$('#dispatchMsg').textContent='';},4000);
}
async function readArticle(){
  const d=$('#articleDate').value,f=$('#articleFmt').value;
  const r=await fetch('/api/article/'+d+'?format='+f,{headers:{'Authorization':'Bearer '+token}});
  const txt=await r.text();
  $('#article').classList.remove('hidden');
  $('#article').textContent=f==='html'?txt:txt;
  $('#dlLink').href='/api/article/'+d+'?format='+f;
  $('#dlLink').setAttribute('download','article.'+f);
  $('#dlLink').textContent='下载';
}
async function copyArticle(){
  const d=$('#articleDate').value,f=$('#articleFmt').value;
  const r=await fetch('/api/article/'+d+'?format='+f,{headers:{'Authorization':'Bearer '+token}});
  const txt=await r.text();
  try{await navigator.clipboard.writeText(txt);alert('已复制');}catch(e){alert('复制失败');}
}
async function retention(){
  if(!confirm('确认只保留最新两个交易日？将删除其余日期。'))return;
  const r=await api('/api/retention',{method:'POST'});
  alert('已清理，删除：'+(r.deleted||[]).join(', ')||'无');
  load();
}
$('#loginBtn').onclick=doLogin;
$('#p').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin();});
$('#dispatchBtn').onclick=dispatch;
$('#readBtn').onclick=readArticle;
$('#copyBtn').onclick=copyArticle;
$('#retentionBtn').onclick=retention;
$('#refreshBtn').onclick=load;
$('#logout').onclick=()=>{token='';localStorage.removeItem(tokenKey);showLogin();};
(async()=>{if(token){try{await api('/api/health');showApp();load();}catch(e){showLogin();}}else showLogin();})();
</script>
</body>
</html>`;
