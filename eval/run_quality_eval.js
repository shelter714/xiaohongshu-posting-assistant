#!/usr/bin/env node
/**
 * 质量评测输出脚本（v0.2）
 * 用法：
 *   node eval/run_quality_eval.js --mode template
 *   node eval/run_quality_eval.js --mode model --endpoint http://127.0.0.1:8787 --out eval/quality/outputs_model.jsonl
 *
 * 说明：本脚本只负责“生成输出 + 客观检查（结构、素材词覆盖、耗时）”，
 * 相关性/真实性/个性化/可用性/表达质量需要人工按 eval/QUALITY_EVAL.md 打分，不能用自动检查替代。
 */
const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');

const ROOT = path.resolve(__dirname, '..');
const HTML = path.join(ROOT, '小红书素人发帖助手.html');

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : def;
}

function loadCore() {
  const html = fs.readFileSync(HTML, 'utf8');
  const start = html.indexOf('/* CORE_START */');
  const end = html.indexOf('/* CORE_END */');
  if (start < 0 || end < 0) throw new Error('找不到 CORE_START / CORE_END 标记');
  const code = html.slice(start + '/* CORE_START */'.length, end);
  const fn = new Function(code + '\nreturn Core;');
  return fn();
}

function checkStructure(res) {
  const t = res.topics || [];
  const counts = { search: 0, save: 0, comment: 0 };
  t.forEach(x => { if (counts[x.type] != null) counts[x.type]++; });
  const p = res.pack || {};
  return {
    topicsCountOk: t.length === 10,
    topicsTypeOk: counts.search === 4 && counts.save === 3 && counts.comment === 3,
    topicsTextOk: t.every(x => x.title && x.why && x.title.length <= 60),
    titlesOk: Array.isArray(p.titles) && p.titles.length === 3 && p.titles.every(Boolean),
    coversOk: Array.isArray(p.covers) && p.covers.length === 3 && p.covers.every(Boolean),
    openingOk: Array.isArray(p.opening) && p.opening.length === 3 && p.opening.every(Boolean),
    bodyOk: typeof p.body === 'string' && p.body.length >= 120,
    tagsOk: Array.isArray(p.tags) && p.tags.length >= 3
  };
}

function materialCoverage(mustUse, res) {
  const p = res.pack || {};
  const text = [res.topic && res.topic.title, p.titles, p.covers, p.opening, p.body, p.tags, res.topic && res.topic.why].flat().join('\n');
  const hits = (mustUse || []).filter(w => text.includes(w));
  return { hits, missing: (mustUse || []).filter(w => !text.includes(w)), rate: mustUse && mustUse.length ? hits.length / mustUse.length : 1 };
}

function postJson(endpoint, body, timeoutMs = 90000) {
  return new Promise((resolve, reject) => {
    const url = new URL('/api/generate', endpoint);
    const lib = url.protocol === 'https:' ? https : http;
    const data = Buffer.from(JSON.stringify(body), 'utf8');
    const req = lib.request(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Content-Length': data.length } }, resp => {
      let raw = '';
      resp.on('data', c => raw += c);
      resp.on('end', () => {
        try {
          const obj = JSON.parse(raw || '{}');
          if (resp.statusCode < 200 || resp.statusCode >= 300 || !obj.ok) reject(new Error(obj.message || obj.error || ('HTTP ' + resp.statusCode)));
          else resolve(obj);
        } catch (e) { reject(new Error('无法解析服务响应')); }
      });
    });
    req.setTimeout(timeoutMs, () => req.destroy(new Error('请求超时')));
    req.on('error', reject);
    req.write(data); req.end();
  });
}

async function genModel(endpoint, input) {
  const t0 = Date.now();
  const topicRes = await postJson(endpoint, { task: 'topics', input });
  const td = topicRes.data || {};
  if (!Array.isArray(td.topics) || td.topics.length < 10) throw new Error('模型选题数量不足 10 个');
  const topic = Object.assign({ id: 't1', index: 0, type: td.topics[0].type || 'search', typeLabel: '模型推荐' }, td.topics[0]);
  const packRes = await postJson(endpoint, { task: 'pack', input, topic, style: input.style, goal: input.goal });
  const pd = packRes.data || {};
  if (!Array.isArray(pd.titles) || !Array.isArray(pd.covers) || !Array.isArray(pd.opening) || !pd.body) throw new Error('模型创作包字段不完整');
  return {
    topics: td.topics.slice(0, 10), insight: td.insight || '', topic,
    pack: { titles: pd.titles.slice(0, 3), covers: pd.covers.slice(0, 3), opening: pd.opening.slice(0, 3), body: String(pd.body), tags: Array.isArray(pd.tags) ? pd.tags.slice(0, 8) : [] },
    latencyMs: Date.now() - t0
  };
}

function genTemplate(Core, input) {
  const t0 = Date.now();
  const tr = Core.generateTopicsV2(input);
  const topic = tr.topics[0];
  const pack = Core.generatePackV2(tr.input, topic, 0);
  return { topics: tr.topics, insight: tr.insight, topic, pack, latencyMs: Date.now() - t0 };
}

async function main() {
  const mode = arg('mode', 'template');
  const tasksPath = path.join(ROOT, arg('tasks', 'eval/quality/tasks_24.jsonl'));
  const outPath = path.join(ROOT, arg('out', mode === 'model' ? 'eval/quality/outputs_model.jsonl' : 'eval/quality/outputs_template.jsonl'));
  const reportPath = path.join(ROOT, arg('report', 'eval/quality/report_' + mode + '.json'));
  const endpoint = arg('endpoint', 'http://127.0.0.1:8787');
  const Core = loadCore();
  const tasks = fs.readFileSync(tasksPath, 'utf8').split('\n').filter(Boolean).map(JSON.parse);
  const rows = [];
  let okCount = 0;
  for (const task of tasks) {
    let res, error = null;
    try {
      res = mode === 'model' ? await genModel(endpoint, task.input) : genTemplate(Core, task.input);
    } catch (e) {
      error = e.message || String(e);
    }
    if (!res) {
      rows.push({ id: task.id, group: task.group, mode, error, failed: true });
      continue;
    }
    const structure = checkStructure(res);
    const coverage = materialCoverage(task.mustUse, res);
    const structurePass = Object.values(structure).every(Boolean);
    if (structurePass && !error) okCount++;
    rows.push({
      id: task.id, group: task.group, mode, latencyMs: res.latencyMs, structure, structurePass,
      materialCoverage: coverage, input: task.input, mustUse: task.mustUse, topic: res.topic, pack: res.pack, insight: res.insight || ''
    });
  }
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, rows.map(r => JSON.stringify(r)).join('\n') + '\n', 'utf8');
  const valid = rows.filter(r => !r.failed);
  const lat = valid.map(r => r.latencyMs).sort((a, b) => a - b);
  const cov = valid.map(r => r.materialCoverage.rate);
  const summary = {
    mode, generatedAt: new Date().toISOString(), tasksTotal: tasks.length,
    generated: valid.length, failed: rows.length - valid.length,
    structurePass: okCount,
    avgMaterialCoverage: cov.length ? +(cov.reduce((a, b) => a + b, 0) / cov.length).toFixed(4) : null,
    avgLatencyMs: lat.length ? Math.round(lat.reduce((a, b) => a + b, 0) / lat.length) : null,
    p50LatencyMs: lat.length ? lat[Math.floor((lat.length - 1) * 0.5)] : null,
    note: '仅客观检查结构与素材词覆盖；相关性/真实性/个性化/可用性/表达质量需人工评分，见 eval/QUALITY_EVAL.md。'
  };
  fs.writeFileSync(reportPath, JSON.stringify(summary, null, 2), 'utf8');
  console.log(JSON.stringify(summary, null, 2));
  console.log('outputs:', outPath);
  if (mode === 'model' && summary.failed > 0) process.exitCode = 2;
}

main().catch(e => { console.error(e); process.exit(1); });