#!/usr/bin/env node
'use strict';

/**
 * 小红书素人发帖助手 · 离线结构评测（v0.1）
 *
 * 只验证原型内置的规则/模板生成逻辑能稳定产出符合结构的选题与创作包，
 * 以及启发式风险词检查能命中预设词；不评测大模型生成质量，不代表真实用户效果。
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const args = process.argv.slice(2);
function argValue(name, fallback) {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}
const dataPath = path.resolve(argValue('--data', path.join(__dirname, 'cases.jsonl')));
const outPath = path.resolve(argValue('--out', path.join(__dirname, 'report_v01.json')));
const label = argValue('--label', 'v0.1-structure-eval');

const htmlPath = path.join(__dirname, '..', '小红书素人发帖助手.html');
const html = fs.readFileSync(htmlPath, 'utf8');
const match = html.match(/\/\* CORE_START \*\/([\s\S]*?)\/\* CORE_END \*\//);
if (!match) throw new Error('未在 HTML 中找到 CORE_START / CORE_END 逻辑块');
const sandbox = { console };
vm.createContext(sandbox);
vm.runInContext(match[1] + '\nthis.__Core = Core;', sandbox);
const Core = sandbox.__Core;

const cases = fs.readFileSync(dataPath, 'utf8').split(/\r?\n/).filter(Boolean).map((line, i) => {
  try { return JSON.parse(line); } catch (e) { throw new Error('JSONL 第 ' + (i + 1) + ' 行解析失败: ' + e.message); }
});

const PLACEHOLDER = /\{tag\}|undefined|NaN/;
const generationCases = cases.filter(c => c.group === 'generation');
const edgeCases = cases.filter(c => c.group === 'edge');
const riskCases = cases.filter(c => c.group === 'risk');
const genAll = generationCases.concat(edgeCases);

let topicsPass = 0;
let packsChecked = 0;
let packsPass = 0;
let packsClean = 0;
const failures = [];
const caseResults = [];

genAll.forEach(c => {
  const res = {};
  let topics = [];
  try {
    const result = Core.generateTopics({ track: c.track, persona: c.persona, fans: c.fans, notes: c.notes, hint: c.hint });
    topics = result.topics;
    const types = new Set(topics.map(t => t.type));
    const titles = topics.map(t => t.title);
    const unique = new Set(titles).size === titles.length;
    const noPlaceholder = titles.every(t => t && !PLACEHOLDER.test(t));
    const typeOk = types.has('search') && types.has('save') && types.has('comment');
    const ok = topics.length === 10 && typeOk && unique && noPlaceholder;
    res.topicCount = topics.length;
    res.topicTypeDistribution = {
      search: topics.filter(t => t.type === 'search').length,
      save: topics.filter(t => t.type === 'save').length,
      comment: topics.filter(t => t.type === 'comment').length
    };
    res.topicStructurePass = ok;
    if (ok) topicsPass++; else failures.push({ id: c.id, stage: 'topics', reason: '选题结构检查未通过' });
    let localPackPass = 0, localPackClean = 0;
    topics.forEach(topic => {
      packsChecked++;
      const pack = Core.generatePack({ track: c.track, persona: c.persona, fans: c.fans, notes: c.notes, hint: c.hint }, topic, 0);
      const titleSet = new Set(pack.titles);
      const structureOk = pack.titles.length === 3 && titleSet.size === 3 && pack.titles.every(t => t && !PLACEHOLDER.test(t)) &&
        pack.covers.length === 3 && pack.covers.every(t => t && !PLACEHOLDER.test(t)) &&
        pack.opening.length === 3 && pack.opening.every(t => t && !PLACEHOLDER.test(t)) &&
        pack.sections.length >= 3 && pack.sections.every(s => s.heading && s.lines.length > 0) &&
        pack.tags.length >= 5 && pack.tags.every(t => t.startsWith('#')) &&
        !PLACEHOLDER.test(pack.draftBody);
      const risk = Core.checkRisk(pack.titles[0] + '\n' + pack.draftBody);
      const clean = risk.items.length === 0;
      if (structureOk) { packsPass++; localPackPass++; } else failures.push({ id: c.id, stage: 'pack', topic: topic.title, reason: '创作包结构检查未通过' });
      if (clean) { packsClean++; localPackClean++; } else failures.push({ id: c.id, stage: 'pack-risk', topic: topic.title, reason: '生成初稿触发风险词：' + risk.items.map(x => x.word).join('、') });
    });
    res.packsChecked = topics.length;
    res.packsPass = localPackPass;
    res.packsClean = localPackClean;
  } catch (e) {
    failures.push({ id: c.id, stage: 'exception', reason: e.message });
    res.error = e.message;
  }
  caseResults.push({ id: c.id, group: c.group, track: c.track, ...res });
});

const positiveRisk = riskCases.filter(c => (c.mustFlag || []).length > 0);
const negativeRisk = riskCases.filter(c => (c.mustFlag || []).length === 0);
let expectedRiskWords = 0, detectedRiskWords = 0;
let negativeClean = 0;
const riskResults = [];
riskCases.forEach(c => {
  const risk = Core.checkRisk(c.riskText);
  const flagged = risk.items.map(x => x.word);
  if ((c.mustFlag || []).length === 0) {
    const clean = flagged.length === 0;
    if (clean) negativeClean++; else failures.push({ id: c.id, stage: 'risk-negative', reason: '正常文本误报：' + flagged.join('、') });
    riskResults.push({ id: c.id, group: 'risk-negative', pass: clean, flagged: flagged, score: risk.score, level: risk.level });
  } else {
    expectedRiskWords += c.mustFlag.length;
    const found = c.mustFlag.filter(w => flagged.includes(w));
    detectedRiskWords += found.length;
    const missing = c.mustFlag.filter(w => !flagged.includes(w));
    const pass = missing.length === 0;
    if (!pass) failures.push({ id: c.id, stage: 'risk-positive', reason: '漏检：' + missing.join('、') });
    riskResults.push({ id: c.id, group: 'risk-positive', pass: pass, found: found, missing: missing, flagged: flagged, score: risk.score, level: risk.level });
  }
});

const report = {
  label: label,
  generatedAt: new Date().toISOString(),
  dataFile: path.basename(dataPath),
  prototype: path.basename(htmlPath),
  mode: 'offline-rule-prototype',
  scopeNote: '本报告只验证原型内置规则/模板的选题与创作包结构完整性、启发式风险词命中情况；不调用真实大模型或小红书接口，不评测内容质量、真实用户采纳率或平台流量表现。',
  summary: {
    totalCases: cases.length,
    generationCases: generationCases.length,
    edgeCases: edgeCases.length,
    riskCases: riskCases.length,
    topicStructurePass: topicsPass,
    topicStructureTotal: genAll.length,
    topicStructureAccuracy: genAll.length ? topicsPass / genAll.length : 0,
    packsChecked: packsChecked,
    packStructurePass: packsPass,
    packStructureCompleteness: packsChecked ? packsPass / packsChecked : 0,
    packsWithoutFlaggedRiskWord: packsClean,
    packsWithFlaggedRiskWord: packsChecked - packsClean,
    riskPositiveCases: positiveRisk.length,
    riskWordRecall: expectedRiskWords ? detectedRiskWords / expectedRiskWords : 1,
    riskWordsDetected: detectedRiskWords,
    riskWordsExpected: expectedRiskWords,
    riskNegativeCases: negativeRisk.length,
    riskNegativeNoFalsePositive: negativeClean,
    failureCount: failures.length
  },
  failures: failures,
  generationCases: caseResults,
  riskCases: riskResults
};

fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n', 'utf8');
console.log(JSON.stringify(report.summary, null, 2));
console.log('failures:', failures.length);
if (failures.length) console.log(JSON.stringify(failures.slice(0, 10), null, 2));
console.log('report:', outPath);