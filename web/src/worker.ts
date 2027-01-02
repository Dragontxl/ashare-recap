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
  AGNES_API_KEY?: string;
  AGNES_BASE_URL?: string;
  AGNES_MODEL?: string;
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
      'User-Agent': 'ashare-recap-admin',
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

/** Agnes LLM（管理页预览/辅助选段；最终校验以 CI 端 apply_edit.py 为准） */
async function agnesChat(env: Env, messages: any[], maxTokens = 1600): Promise<string> {
  const key = env.AGNES_API_KEY;
  if (!key) throw new Error('AGNES_API_KEY 未配置（Worker secrets），可改用手写文本或 CI 端生成');
  const base = (env.AGNES_BASE_URL || 'https://api.agnes-ai.cn/v1').replace(/\/+$/, '');
  const res = await fetch(base + '/chat/completions', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: env.AGNES_MODEL || 'agnes-3.0-flash',
      messages,
      stream: false,
      max_tokens: maxTokens,
      temperature: 0.3,
      response_format: { type: 'json_object' },
    }),
  });
  if (!res.ok) {
    const t = await res.text().catch(() => '');
    throw new Error(`LLM 调用失败 HTTP ${res.status}: ${t.slice(0, 200)}`);
  }
  const j: any = await res.json();
  return j?.choices?.[0]?.message?.content || '';
}

function parseJsonLoose(text: string): any {
  let s = (text || '').trim();
  if (s.startsWith('```')) s = s.replace(/^```[a-zA-Z]*\s*/, '').replace(/\s*```\s*$/, '');
  try {
    return JSON.parse(s);
  } catch {
    const a = s.indexOf('{');
    const b = s.lastIndexOf('}');
    if (a >= 0 && b > a) return JSON.parse(s.slice(a, b + 1));
    throw new Error('LLM 输出无法解析为 JSON');
  }
}

const EDIT_FORBIDDEN = '明日、有望、或将、建议、可博弈、可关注、需回避、可介入、逢低、低吸、止损、操作建议、策略建议、布局、配置、建仓、加仓、减仓';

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
  // 日期越新越靠上（降序）
  const dates = Object.keys(groups).sort().reverse();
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
  const published = [];
  for (const d of [...(indexJson?.dates || [])].sort().reverse()) {
    let bili: any = null;
    try {
      const bo = await c.env.ASHARE.get(`${PREFIX}/${d}/bili_upload.json`);
      if (bo) bili = JSON.parse(await bo.text());
    } catch {
      bili = null;
    }
    published.push({
      date: d,
      video: `https://ashare.ldragon.xyz/${PREFIX}/${d}/a_share_recap.mp4`,
      articleHtml: `https://ashare.ldragon.xyz/${PREFIX}/${d}/article.html`,
      bili,
    });
  }
  return json({
    ok: true,
    index: indexJson,
    dates,
    groups,
    runs,
    published,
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
  for (const k of ['date', 'gate_only', 'publish', 'bili_upload', 'edit_key']) {
    if (body?.[k] !== undefined && body?.[k] !== null) {
      inputs[k] = String(body[k]);
    }
  }
  const res = await github(c.env, '/actions/workflows/daily-recap.yml/dispatches', {
    method: 'POST',
    body: JSON.stringify({ ref: 'main', inputs }),
  });
  const ok = res.status === 204;
  return json({ ok, status: res.status, inputs, message: res.body?.message || '' }, ok ? 200 : 502);
});

// ---------------- 片段修改重跑 ----------------

function workPrefix(date: string): string {
  return `combine-work/${date}`;
}

app.get('/api/segments/:date', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const date = c.req.param('date');
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  const obj = await c.env.ASHARE.get(`${PREFIX}/${date}/video_props.json`);
  if (!obj) return json({ ok: false, error: 'not found（该日期尚未发布）' }, 404);
  let props: any = {};
  try {
    props = JSON.parse(await obj.text());
  } catch {
    return json({ ok: false, error: 'video_props 解析失败' }, 500);
  }
  const fps = props.fps || 30;
  const segments = (props.segments || []).map((s: any, i: number) => ({
    index: typeof s.index === 'number' ? s.index : i,
    module: s.module || '',
    localIndex: s.module === 'card' ? 0 : (s.localIndex ?? null),
    cardKey: s.cardKey || undefined,
    kind: s.kind || '',
    chapter: s.chapter || '',
    title: s.title || '',
    narration: s.narration || '',
    startSec: +(((s.voiceStart || 0) / fps).toFixed(2)),
    durationSec: +(((s.durationFrames || s.audioFrames || 0) / fps).toFixed(2)),
  }));
  let workReady = false;
  try {
    workReady = !!(await c.env.ASHARE.head(`${workPrefix(date)}/clips/manifest.json`));
  } catch {
    workReady = false;
  }
  return json({
    ok: true,
    date,
    title: props.title || '',
    durationSec: +(((props.durationInFrames || 0) / fps).toFixed(1)),
    chapters: props.chapters || [],
    segments,
    workReady,
  });
});

app.post('/api/edit/suggest', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const body: any = await c.req.json().catch(() => ({}));
  const date = String(body?.date || '');
  const mode = String(body?.mode || 'rewrite');
  const instruction = String(body?.instruction || '').trim();
  const segs = Array.isArray(body?.segments) ? body.segments : [];
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  if (!instruction) return json({ ok: false, error: '请填写修改要求' }, 400);
  if (!segs.length) return json({ ok: false, error: '没有可用的片段' }, 400);
  try {
    if (mode === 'select') {
      const sys = '你是A股复盘视频的编辑助理。根据管理员的修改要求，从给定片段列表中选出需要修改的片段（可多选，只选真正相关的）。只输出严格 JSON：{"picks":[{"module":"pqjy","localIndex":0,"reason":"..."}]}。';
      const list = segs.map((s: any) => ({
        module: s.module, localIndex: s.localIndex, title: s.title, kind: s.kind,
        narration: String(s.narration || '').slice(0, 180),
      }));
      const content = await agnesChat(c.env, [
        { role: 'system', content: sys },
        { role: 'user', content: `修改要求：${instruction}\n片段列表：\n${JSON.stringify(list, null, 2)}` },
      ]);
      const obj = parseJsonLoose(content);
      const picks = Array.isArray(obj.picks) ? obj.picks : [];
      return json({
        ok: true, mode: 'select',
        picks: picks.map((p: any) => ({
          module: String(p.module || ''), localIndex: p.localIndex ?? null, reason: String(p.reason || ''),
        })),
      });
    }
    const sys = '你是A股复盘的文字编辑。按管理员要求改写给定段落的解说词：保留全部数字、股票名、板块名、时间点与揭示触发词；删除口语词与语气词；禁止投资建议/预测措辞（禁用词：' + EDIT_FORBIDDEN + '）。只输出严格 JSON：{"edits":[{"module":"...","localIndex":0,"narration":"..."}]}。';
    const list = segs.map((s: any) => ({
      module: s.module, localIndex: s.localIndex, title: s.title, kind: s.kind, narration: s.narration,
    }));
    const content = await agnesChat(c.env, [
      { role: 'system', content: sys },
      { role: 'user', content: `修改要求：${instruction}\n待修改片段（只改这些段，其余不动）：\n${JSON.stringify(list, null, 2)}` },
    ]);
    const obj = parseJsonLoose(content);
    const edits = Array.isArray(obj.edits) ? obj.edits : [];
    const drafts = edits
      .map((e: any) => ({ module: String(e.module || ''), localIndex: e.localIndex ?? null, narration: String(e.narration || '') }))
      .filter((e: any) => e.narration);
    return json({ ok: true, mode: 'rewrite', drafts });
  } catch (e: any) {
    return json({ ok: false, error: String(e?.message || e) }, 502);
  }
});

app.post('/api/edit/rerun', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const body: any = await c.req.json().catch(() => ({}));
  const date = String(body?.date || '');
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  const rawEdits = Array.isArray(body?.edits) ? body.edits : [];
  const edits = rawEdits.map((e: any) => {
    const out: any = { module: String(e.module || ''), localIndex: Number(e.localIndex ?? 0) };
    if (e.cardKey) out.cardKey = String(e.cardKey);
    if (e.mode === 'llm') {
      out.mode = 'llm';
      out.instruction = String(e.instruction || '');
    } else {
      out.mode = 'text';
      out.text = String(e.text || '');
    }
    return out;
  }).filter((e: any) => e.module && (e.mode === 'llm' ? e.instruction.trim() : e.text.trim()));
  if (!edits.length) return json({ ok: false, error: '没有有效的修改（请勾选片段并填写修改稿或要求）' }, 400);
  const editId = 'e' + Date.now().toString(36) + Math.random().toString(16).slice(2, 6);
  const edit = {
    date, editId, createdAt: new Date().toISOString(), actor: 'admin',
    force: !!body?.force, instruction: String(body?.instruction || ''), edits,
  };
  await c.env.ASHARE.put(`${workPrefix(date)}/edits/${editId}.json`, JSON.stringify(edit, null, 2), {
    httpMetadata: { contentType: 'application/json' },
  });
  const res = await github(c.env, '/actions/workflows/daily-recap.yml/dispatches', {
    method: 'POST',
    body: JSON.stringify({ ref: 'main', inputs: { date, edit_key: editId, publish: 'true' } }),
  });
  const ok = res.status === 204;
  return json({ ok, status: res.status, editId, edits: edits.length }, ok ? 200 : 502);
});

app.get('/api/edits/:date', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const date = c.req.param('date');
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  const list = await c.env.ASHARE.list({ prefix: `${workPrefix(date)}/edits/`, limit: 200 });
  const items: any[] = [];
  for (const obj of list.objects) {
    if (!obj.key.endsWith('.json') || obj.key.endsWith('.report.json')) continue;
    try {
      const reqObj = await c.env.ASHARE.get(obj.key);
      if (!reqObj) continue;
      const req = JSON.parse(await reqObj.text());
      const repObj = await c.env.ASHARE.get(obj.key.replace(/\.json$/, '.report.json'));
      let report: any = null;
      if (repObj) {
        try {
          report = JSON.parse(await repObj.text());
        } catch {
          report = null;
        }
      }
      items.push({
        editId: req.editId || obj.key.split('/').pop()?.replace(/\.json$/, ''),
        createdAt: req.createdAt || '',
        instruction: req.instruction || '',
        force: !!req.force,
        edits: (req.edits || []).map((e: any) => ({ module: e.module, localIndex: e.localIndex, mode: e.mode })),
        report,
      });
    } catch {
      /* skip broken */
    }
  }
  items.sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)));
  return json({ ok: true, edits: items.slice(0, 20) });
});

// 手动上传到 B站（触发 upload-bilibili.yml）
app.post('/api/bili/upload', async (c) => {
  if (!auth(c, c.env)) return json({ ok: false, error: 'unauthorized' }, 401);
  const body: any = await c.req.json().catch(() => ({}));
  const date = String(body?.date || '');
  if (!/^\d{8}$/.test(date)) return json({ ok: false, error: 'bad date' }, 400);
  const inputs: Record<string, string> = { date, visibility: 'public' };
  if (body?.title) inputs.title = String(body.title);
  const res = await github(c.env, '/actions/workflows/upload-bilibili.yml/dispatches', {
    method: 'POST',
    body: JSON.stringify({ ref: 'main', inputs }),
  });
  const ok = res.status === 204;
  return json({ ok, status: res.status, date, message: res.body?.message || '' }, ok ? 200 : 502);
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
textarea{background:#241209;color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:7px 9px;font-size:13px;font-family:inherit;resize:vertical}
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
      <label><input type="checkbox" id="biliUpload"> 自动上传B站</label>
      <button id="dispatchBtn">触发运行</button>
      <span class="err" id="dispatchMsg"></span>
    </div>
  </div>

  <div class="card">
    <div class="sub">片段修改重跑（只改被选中片段，其余片段复用；可 LLM 辅助生成修改稿）</div>
    <div class="row">
      <select id="editDate"></select>
      <button class="ghost sm" id="loadSegBtn">加载片段</button>
      <span class="err" id="editMsg"></span>
    </div>
    <div id="segWrap" class="hidden" style="margin-top:12px">
      <div class="row" style="margin-bottom:8px">
        <input id="editInstruction" placeholder="修改要求（如：把涨停家数改为XX、语气更客观…）" style="flex:1;min-width:260px">
        <button class="ghost sm" id="suggestBtn">LLM 生成修改稿</button>
        <button class="ghost sm" id="selectBtn">LLM 帮我选段</button>
      </div>
      <div class="row" style="margin-bottom:8px">
        <label><input type="checkbox" id="editForce"> 强制通过事实/触发词校验</label>
        <button id="rerunBtn">提交重跑</button>
        <span class="sub" id="editWorkHint" style="margin:0"></span>
      </div>
      <div id="segTableWrap" style="max-height:60vh;overflow:auto"></div>
    </div>
    <div id="editHistory" style="margin-top:10px"></div>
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
    $('#editDate').innerHTML=dates.map(d=>\`<option value="\${d}">\${d}</option>\`).join('');
    $('#published').innerHTML=(o.published||[]).map(p=>{
      const bl=p.bili?(p.bili.url?('<a href="'+escHtml(p.bili.url)+'" target="_blank">B站 '+escHtml(p.bili.bvid||'')+'</a>'):'<span class="tag tmp">B站上传失败</span>'):'';
      return \`
      <div class="item">
        <span class="tag">\${p.date}</span>
        <a href="\${p.video}" target="_blank">播放视频</a>
        <button class="ghost sm" onclick="downloadVideo('\${p.date}')">下载视频</button>
        <a href="\${p.articleHtml}" target="_blank">文字版</a>
        \${bl}
        <button class="ghost sm" onclick="uploadBili('\${p.date}')">上传到B站</button>
        <span class="tag mono">\${p.video}</span>
      </div>\`;
    }).join('')||'<div class="sub">暂无发布</div>';
  }catch(e){}
}
async function dispatch(){
  const body={};
  const d=$('#date').value.trim();if(d)body.date=d;
  if($('#gateOnly').checked)body.gate_only='true';
  if($('#biliUpload').checked)body.bili_upload='true';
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
async function downloadVideo(date){
  try{
    const r=await fetch('/api/stream/'+date,{headers:{'Authorization':'Bearer '+token}});
    if(!r.ok){alert('下载失败 HTTP '+r.status);return;}
    const blob=await r.blob();
    const url=URL.createObjectURL(blob);
    const a=document.createElement('a');
    a.href=url;a.download='a_share_recap_'+date+'.mp4';
    document.body.appendChild(a);a.click();a.remove();
    setTimeout(function(){URL.revokeObjectURL(url);},10000);
  }catch(e){alert('下载失败');}
}
async function uploadBili(date){
  if(!confirm('确认将该日期视频上传到B站？（标题「'+date+'」自动生成，封面为视频第5秒帧，简介由 LLM 总结）'))return;
  const r=await api('/api/bili/upload',{method:'POST',body:JSON.stringify({date:date})});
  if(r.ok){alert('已触发B站上传任务');load();}
  else alert('触发失败：'+(r.error||r.status)+(r.message?('\\n'+r.message):''));
}
async function retention(){
  if(!confirm('确认只保留最新两个交易日？将删除其余日期。'))return;
  const r=await api('/api/retention',{method:'POST'});
  alert('已清理，删除：'+(r.deleted||[]).join(', ')||'无');
  load();
}
let segData=[];
function escHtml(x){return String(x==null?'':x).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
async function loadSegments(){
  const d=$('#editDate').value;
  if(!d){$('#editMsg').textContent='请先选择日期';return;}
  $('#editMsg').textContent='加载中…';
  const r=await api('/api/segments/'+d);
  if(!r.ok){$('#editMsg').textContent=r.error||'加载失败';return;}
  segData=r.segments||[];
  $('#editMsg').textContent='';
  $('#editWorkHint').textContent=r.workReady?'':'（该日期尚无复用工作区，首次修改需先完整生成一次）';
  $('#segWrap').classList.remove('hidden');
  renderSegTable();
  loadEditHistory(d);
}
function renderSegTable(){
  const rows=segData.map(function(s,i){
    const key=s.module+(s.module==='card'?'':'#'+s.localIndex);
    const meta='<div class="mono">'+escHtml(key)+'</div><div class="sub" style="margin:0">'+escHtml(s.chapter||'')+' · '+escHtml(s.kind||'')+'</div>';
    const title='<div>'+escHtml(s.title||'')+'</div><div class="sub" style="margin:0">'+s.durationSec+'s</div>';
    const nar='<textarea class="segText" data-i="'+i+'" rows="2" style="width:100%;min-height:44px">'+escHtml(s.narration)+'</textarea>';
    return '<tr><td><input type="checkbox" class="segChk" data-i="'+i+'"></td><td>'+meta+'</td><td>'+title+'</td><td>'+nar+'</td></tr>';
  }).join('');
  $('#segTableWrap').innerHTML='<table class="segTable"><thead><tr><th></th><th>片段</th><th>章节/标题</th><th>解说词（可编辑）</th></tr></thead><tbody>'+rows+'</tbody></table>';
}
function checkedSegs(){
  const out=[];
  document.querySelectorAll('.segChk:checked').forEach(function(cb){out.push(+cb.dataset.i);});
  return out;
}
async function llmSuggest(){
  const d=$('#editDate').value, ins=$('#editInstruction').value.trim();
  if(!ins){$('#editMsg').textContent='请先填写修改要求';return;}
  const idx=checkedSegs();
  if(!idx.length){$('#editMsg').textContent='请先勾选要修改的片段';return;}
  const segs=idx.map(function(i){const s=segData[i];return {module:s.module,localIndex:s.localIndex,cardKey:s.cardKey,title:s.title,kind:s.kind,chapter:s.chapter,narration:s.narration};});
  $('#editMsg').textContent='LLM 生成中…';
  const r=await api('/api/edit/suggest',{method:'POST',body:JSON.stringify({date:d,mode:'rewrite',instruction:ins,segments:segs})});
  if(!r.ok){$('#editMsg').textContent=r.error||'生成失败';return;}
  let n=0;
  (r.drafts||[]).forEach(function(dr){
    const i=segData.findIndex(function(s){return s.module===dr.module && (s.module==='card'||s.localIndex===dr.localIndex);});
    if(i>=0){const ta=document.querySelector('.segText[data-i="'+i+'"]');if(ta)ta.value=dr.narration;const cb=document.querySelector('.segChk[data-i="'+i+'"]');if(cb)cb.checked=true;n++;}
  });
  $('#editMsg').textContent=n?('已生成 '+n+' 段草稿，可继续编辑后提交'):'LLM 未返回可用草稿';
}
async function llmSelect(){
  const d=$('#editDate').value, ins=$('#editInstruction').value.trim();
  if(!ins){$('#editMsg').textContent='请先填写修改要求';return;}
  $('#editMsg').textContent='LLM 选段中…';
  const segs=segData.map(function(s){return {module:s.module,localIndex:s.localIndex,title:s.title,kind:s.kind,chapter:s.chapter,narration:s.narration};});
  const r=await api('/api/edit/suggest',{method:'POST',body:JSON.stringify({date:d,mode:'select',instruction:ins,segments:segs})});
  if(!r.ok){$('#editMsg').textContent=r.error||'选段失败';return;}
  document.querySelectorAll('.segChk').forEach(function(cb){cb.checked=false;});
  let n=0;
  (r.picks||[]).forEach(function(p){
    const i=segData.findIndex(function(s){return s.module===p.module && (s.module==='card'||s.localIndex===p.localIndex);});
    if(i>=0){const cb=document.querySelector('.segChk[data-i="'+i+'"]');if(cb){cb.checked=true;n++;}}
  });
  $('#editMsg').textContent=n?('已选中 '+n+' 段，请填写/生成修改稿后提交'):'LLM 未选中任何片段';
}
async function submitEdit(){
  const d=$('#editDate').value, ins=$('#editInstruction').value.trim();
  const idx=checkedSegs();
  const edits=[];
  idx.forEach(function(i){
    const s=segData[i];
    const ta=document.querySelector('.segText[data-i="'+i+'"]');
    const val=ta?ta.value.trim():'';
    const e={module:s.module,localIndex:s.localIndex};
    if(s.module==='card'&&s.cardKey)e.cardKey=s.cardKey;
    if(val && val!==String(s.narration||'').trim()){e.mode='text';e.text=val;}
    else if(ins){e.mode='llm';e.instruction=ins;}
    edits.push(e);
  });
  if(!edits.length){$('#editMsg').textContent='请勾选片段并填写修改稿或修改要求';return;}
  if(!confirm('确认提交片段修改重跑？将只重渲被修改的片段，其余复用。'))return;
  $('#editMsg').textContent='提交中…';
  const r=await api('/api/edit/rerun',{method:'POST',body:JSON.stringify({date:d,instruction:ins,force:$('#editForce').checked,edits:edits})});
  if(r.ok){$('#editMsg').textContent='已触发重跑（'+r.editId+'）';loadEditHistory(d);load();}
  else $('#editMsg').textContent=r.error||('提交失败（'+r.status+'）');
}
async function loadEditHistory(d){
  try{
    const r=await api('/api/edits/'+d);
    if(!r.ok||!r.edits||!r.edits.length){$('#editHistory').innerHTML='';return;}
    const rows=r.edits.map(function(e){
      const rep=e.report;
      const st=rep?('<span class="status-ok">完成</span> · 重渲 '+escHtml((rep.renderedClips||[]).join(',')||'-')+' · 复用 '+((rep.reusedClips||[]).length)):'<span class="tag tmp">处理中/未完成</span>';
      const segsTxt=(e.edits||[]).map(function(x){return x.module+(x.module==='card'?'':'#'+x.localIndex);}).join(', ');
      return '<div class="item"><span class="tag mono">'+escHtml(e.editId)+'</span><span class="sub" style="margin:0">'+escHtml(segsTxt)+'</span><span>'+st+'</span><span class="sub" style="margin:0">'+escHtml(e.createdAt)+'</span></div>';
    }).join('');
    $('#editHistory').innerHTML='<div class="sub">修改历史</div>'+rows;
  }catch(err){}
}
$('#loadSegBtn').onclick=loadSegments;
$('#suggestBtn').onclick=llmSuggest;
$('#selectBtn').onclick=llmSelect;
$('#rerunBtn').onclick=submitEdit;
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
