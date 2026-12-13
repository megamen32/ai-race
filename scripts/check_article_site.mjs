#!/usr/bin/env node
// Acceptance checks for the generated article and its laboratory.
// Node 22+ and an installed Chromium are required; nothing is downloaded.
// A local build is served over loopback HTTP so ES modules and JSON use the
// same origin rules as the published site. --url instead checks that deployment.
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import http from 'node:http';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const arg = (name, fallback) => {
  const index = process.argv.indexOf(name);
  return index < 0 ? fallback : process.argv[index + 1];
};
const binary = arg('--browser', process.env.CHROME_BIN);
if (!binary) throw new Error('Pass --browser with the installed Chromium executable path.');
const site = path.resolve(arg('--site', path.join(root, '_site')));
const suppliedUrl = arg('--url', null);
const output = path.resolve(arg('--out', path.join(root, '_site-qa')));
await fs.mkdir(output, {recursive: true});
const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'ai-race-qa-'));
let server;
let browser;
let browserClosed;
let socket;
let session;
let articleUrl;
let id = 0;
let stderr = '';
const stderrLimit = 1024 * 1024;
let stderrTruncated = false;
let startupError;
const pending = new Map();
const errors = [];
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const receipt = {status: 'running', checks: [], captures: [], page_errors: errors};

function loopbackDevTools(candidate) {
  try {
    const url = new URL(candidate);
    return url.protocol === 'ws:' && ['127.0.0.1', '[::1]'].includes(url.hostname) && url.port &&
      !url.username && !url.password && !url.search && !url.hash &&
      /^\/devtools\/browser\/[A-Za-z0-9-]+$/.test(url.pathname) ? url.href : null;
  } catch { return null; }
}

async function serveBuild() {
  const types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
    '.woff2': 'font/woff2'};
  server = http.createServer(async (request, response) => {
    try {
      if (!['GET', 'HEAD'].includes(request.method)) { response.writeHead(405); response.end(); return; }
      const pathname = decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname);
      let filename = path.resolve(site, '.' + pathname);
      if (filename !== site && !filename.startsWith(site + path.sep)) { response.writeHead(403); response.end(); return; }
      if ((await fs.stat(filename)).isDirectory()) filename = path.join(filename, 'index.html');
      const content = await fs.readFile(filename);
      response.writeHead(200, {'Content-Type': types[path.extname(filename)] || 'application/octet-stream', 'Cache-Control': 'no-store'});
      response.end(request.method === 'HEAD' ? undefined : content);
    } catch { response.writeHead(404); response.end('Not found'); }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return new URL('http://127.0.0.1:' + server.address().port + '/');
}

const call = (method, params = {}, sessionId = session) => new Promise((resolve, reject) => {
  const sequence = ++id;
  const timer = setTimeout(() => { pending.delete(sequence); reject(new Error('CDP timeout: ' + method)); }, 15000);
  pending.set(sequence, {resolve: value => { clearTimeout(timer); resolve(value); },
    reject: error => { clearTimeout(timer); reject(error); }});
  socket.send(JSON.stringify({id: sequence, method, params, ...(sessionId ? {sessionId} : {})}));
});
const evaluate = async expression => {
  const result = await call('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text + ': ' + JSON.stringify(result.exceptionDetails.exception));
  return result.result.value;
};
const settled = () => evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))');
const txt = selector => evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent ?? ''`);
const check = (condition, label, checks) => {
  if (!condition) throw new Error(label);
  checks.push(label);
};
async function waitFor(expression, label) {
  for (let attempt = 0; attempt < 160; attempt++) {
    try { if (await evaluate(expression)) return; } catch { /* Navigation can temporarily remove the execution context. */ }
    await sleep(50);
  }
  throw new Error(label);
}
const legacyArticleReady = `document.readyState === 'complete' &&
  !!document.querySelector('#resource-experiment .resource-cards') &&
  !!document.querySelector('#control-experiment .control-workbench') &&
  !!document.querySelector('#reform-experiment .reform-timeline') &&
  !!document.querySelector('#veto-experiment [data-game-result]')`;
const coalitionArticleReady = `document.readyState === 'complete' &&
  document.documentElement.dataset.articleModel === 'v10-coalition' &&
  document.documentElement.dataset.articleResultsReady === 'true' &&
  !!document.querySelector('#resource-experiment .resource-cards') &&
  document.querySelectorAll('#coalition-summary .ca-regime').length === 3 &&
  document.querySelectorAll('#coalition-countries .ca-country-row').length === 2`;
const articleReady = `((${legacyArticleReady}) || (${coalitionArticleReady}))`;
const labReady = `document.readyState === 'complete' && document.documentElement.dataset.ready === 'true' &&
  document.querySelectorAll('#veto-first-actions button').length === 4`;

async function click(selector) {
  const point = await evaluate(`(() => {
    const element = document.querySelector(${JSON.stringify(selector)});
    if (!element) throw new Error('Missing click target: ' + ${JSON.stringify(selector)});
    if (element.disabled) throw new Error('Disabled click target: ' + ${JSON.stringify(selector)});
    element.scrollIntoView({behavior: 'instant', block: 'center'});
    const rect = element.getBoundingClientRect();
    if (!rect.width || !rect.height) throw new Error('Hidden click target: ' + ${JSON.stringify(selector)});
    return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2};
  })()`);
  await call('Input.dispatchMouseEvent', {type: 'mousePressed', button: 'left', clickCount: 1, ...point});
  await call('Input.dispatchMouseEvent', {type: 'mouseReleased', button: 'left', clickCount: 1, ...point});
  await settled();
}
async function key(selector, key, code, number) {
  await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus()`);
  // Chromium needs Enter's text payload for its normal button activation path.
  // Keep the native key sequence; a DOM click would bypass the keyboard check.
  const textPayload = key === 'Enter' ? {text: '\r', unmodifiedText: '\r'} : {};
  await call('Input.dispatchKeyEvent', {type: 'keyDown', key, code, windowsVirtualKeyCode: number, nativeVirtualKeyCode: number, ...textPayload});
  await call('Input.dispatchKeyEvent', {type: 'keyUp', key, code, windowsVirtualKeyCode: number, nativeVirtualKeyCode: number});
  await settled();
}
async function select(selector, value) {
  await evaluate(`(() => {
    const element = document.querySelector(${JSON.stringify(selector)});
    if (![...element.options].some(option => option.value === ${JSON.stringify(String(value))})) throw new Error('Unknown option');
    element.value = ${JSON.stringify(String(value))};
    element.dispatchEvent(new Event('input', {bubbles: true}));
    element.dispatchEvent(new Event('change', {bubbles: true}));
  })()`);
  await settled();
}
async function navigate(width, height, page = 'article') {
  await call('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: false});
  const url = page === 'article' ? new URL(articleUrl) : new URL(page === 'v9' ? 'v9.html' : 'lab/', articleUrl);
  url.searchParams.set('qa', String(Date.now()));
  await call('Page.navigate', {url: url.href});
  await waitFor(`location.href === ${JSON.stringify(url.href)} && (${page === 'lab' ? labReady : articleReady})`, page + ' did not initialize at ' + width + ' pixels.');
  await evaluate("document.documentElement.style.setProperty('scroll-behavior', 'auto', 'important')");
}
async function screenshot(name, selector = null) {
  if (selector) await evaluate(`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({behavior: 'instant', block: 'start'})`);
  else await evaluate("window.scrollTo({top: 0, behavior: 'instant'})");
  await settled();
  const bounds = selector ? await evaluate(`(() => {
    const rect = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();
    return {top: rect.top, bottom: rect.bottom, width: rect.width};
  })()`) : null;
  const visibleHeight = await evaluate('innerHeight');
  if (bounds && !(bounds.top < visibleHeight && bounds.bottom > 0)) throw new Error('Capture target is outside viewport: ' + selector);
  const image = await call('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
  await fs.writeFile(path.join(output, name + '.png'), Buffer.from(image.data, 'base64'));
  return {name, bounds};
}
async function layout(checks) {
  check(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'no horizontal page overflow', checks);
  check(await evaluate(`Array.from(document.querySelectorAll('.interactive-experiment, .widget, .visual-panel, .comparison-grid, .table-scroll')).every(element => {
    const rect = element.getBoundingClientRect(); return rect.width === 0 || (rect.left >= -1 && rect.right <= innerWidth + 1);
  })`), 'experiment panels stay inside viewport; wide tables scroll internally', checks);
}

async function failureSnapshot() {
  return evaluate(`(() => {
    const active = document.activeElement;
    const panelIds = ['resource-experiment', 'coalition-summary', 'coalition-countries', 'control-experiment', 'reform-experiment',
      'veto-experiment', 'rules-figure', 'resources', 'control', 'veto', 'finance',
      'technology', 'results', 'risk', 'metrics'];
    return {
      url: location.href,
      title: document.title,
      readyState: document.readyState,
      viewport: {width: innerWidth, height: innerHeight, scrollX, scrollY},
      activeElement: active ? {tag: active.tagName, id: active.id, html: active.outerHTML} : null,
      statuses: Array.from(document.querySelectorAll('[role="status"], [data-experiment-status], [data-game-status]'),
        element => ({id: element.id, text: element.textContent})),
      controls: Array.from(document.querySelectorAll('button, input, select'), element => ({
        tag: element.tagName, id: element.id, type: element.type,
        text: element.textContent, value: element.value, checked: element.checked,
        disabled: element.disabled, pressed: element.getAttribute('aria-pressed'),
        dataset: {...element.dataset}
      })),
      panels: panelIds.flatMap(id => {
        const element = document.getElementById(id);
        return element ? [{id, html: element.outerHTML}] : [];
      })
    };
  })()`);
}

async function articleScenarios(width, height, page = 'article') {
  const checks = [];
  await navigate(width, height, page);
  if (await evaluate("document.documentElement.dataset.articleModel === 'v10-coalition'")) {
    return coalitionArticleScenarios(width, height);
  }
  check(await evaluate("document.querySelectorAll('.article h2').length === 7 && document.querySelectorAll('.scene[data-scene]').length === 20"), 'seven chapters and twenty illustrated scenes', checks);
  check(await evaluate("document.querySelectorAll('.toc a').length === 7 && !!document.querySelector('#source-8')"), 'navigation and citation anchors', checks);
  check(await evaluate(`document.getElementById('toc-details').open === ${width > 760}`), 'responsive contents default', checks);
  if (width <= 760) await click('.toc-mobile-summary');
  await click('.toc a[href="#section-2"]');
  check(await evaluate("location.hash === '#section-2'"), 'contents follows a real chapter anchor', checks);
  if (width <= 760) check(await evaluate("!document.getElementById('toc-details').open"), 'mobile contents closes after chapter selection', checks);

  const resource = '#resource-experiment ';
  await click(resource + '[data-action="upgrade"][data-resource="0"]');
  check((await txt(resource + '[data-experiment-status]')).includes('Мощность осталась 3'), 'irrelevant resource consumes a limited upgrade without increasing capacity', checks);
  await click(resource + '[data-action="undo"]');
  for (let count = 0; count < 3; count++) await click(resource + '[data-action="upgrade"][data-resource="2"]');
  await click(resource + '[data-action="upgrade"][data-resource="1"]');
  check(await evaluate(`document.querySelectorAll('${resource}.experiment-two-checks [data-pass="true"]').length === 1`), 'physical capacity alone does not provide consent', checks);
  await click(resource + '[data-action="launch"]');
  check((await txt(resource + '[data-experiment-status]')).includes('Запуск остановлен'), 'launch fails with resources but insufficient votes', checks);
  await click(resource + '[data-action="support"][data-player="0"]');
  await click(resource + '[data-action="launch"]');
  check((await txt(resource + '[data-experiment-status]')).includes('Запуск состоялся'), 'limited allocation and coalition jointly launch the project', checks);

  const control = '#control-experiment ';
  await key(control + '[data-action="apply"]', 'Enter', 'Enter', 13);
  check((await txt(control + '[data-experiment-status]')).includes('4/4/2'), 'keyboard action applies actual redistribution', checks);
  check((await txt(control + '.experiment-state:not(.is-preview) .experiment-veto strong')) === 'Ни у кого', 'quorum six removes the sole veto after redistribution', checks);
  await click(control + '[data-action="quorum"][data-value="7"]');
  check((await txt(control + '.experiment-state:not(.is-preview) .experiment-veto strong')).includes('А и Б'), 'same redistribution under quorum seven creates a second veto holder', checks);
  await click(control + '[data-action="undo"]');
  check((await txt(control + '[data-experiment-status]')).includes('5/3/2'), 'undo restores control allocation', checks);

  const reform = '#reform-experiment ';
  await click(reform + '[data-action="vote"]');
  check((await txt(reform + '[data-experiment-status]')).includes('4/4/2'), 'first reform becomes the second project state', checks);
  check(await evaluate(`Array.from(document.querySelectorAll('${reform}[data-action="quorum"]')).every(button => button.disabled)`), 'rule is locked during the two-project attempt', checks);
  await click(reform + '[data-action="vote"]');
  check((await txt(reform + '[data-experiment-status]')).includes('4/3/3'), 'second reform executes with six votes under quorum six', checks);
  await click(reform + '[data-action="save"]');
  await click(reform + '[data-action="vote"]');
  await click(reform + '[data-action="vote"]');
  const stopped = await txt(reform + '[data-experiment-status]');
  check(stopped.includes('остановлен') && stopped.includes('4/4/2'), 'same second coalition fails under quorum seven and retains prior control', checks);
  await click(reform + '[data-action="save"]');
  check(await evaluate(`document.querySelectorAll('${reform}.reform-saved').length === 2`), 'two attempts remain available for comparison', checks);

  const veto = '#veto-experiment ';
  await click(veto + '[data-first-action="1"]');
  check(await evaluate(`document.querySelectorAll('${veto}.ballot-step').length === 3 && !!document.querySelector('${veto}.choice-cost.negative')`), 'chosen first vote receives strategic replies and exposes a personal cost', checks);
  await click(veto + '[data-first-action="3"]');
  check(await evaluate(`document.querySelectorAll('${veto}[data-game-history] li').length === 2`), 'strategic attempts retain their outcomes', checks);
  await click(veto + '[data-exact-boundary]');
  check(await evaluate(`!document.querySelector('${veto}.choice-cost.negative')`), 'exact indifference is distinguished from a loss', checks);
  check(await evaluate(`document.querySelectorAll('${veto}.payoff-table tbody tr').length === 4`), 'all four strategic alternatives remain inspectable', checks);

  await click('#rules-figure [data-horizon="6"][data-cost="10"]');
  await click('#rules-figure [data-pin-rule]');
  check(await evaluate("document.querySelectorAll('#rules-figure [data-pinned-case]').length === 2 && document.querySelectorAll('#rules-figure .rule-baseline').length === 2"), 'saved regimes retain both constant comparators', checks);
  await click('#rules-figure [data-horizon="24"][data-cost="0"]');
  await click('#rules-figure [data-pin-rule]');
  check(await evaluate("document.querySelectorAll('#rules-figure [data-pinned-case]').length === 2 && !!document.querySelector('#rules-figure [data-pinned-case=\"24:0\"] .rule-ci')"), 'third saved regime replaces oldest without losing uncertainty', checks);
  check(await evaluate("document.querySelectorAll('#countries-figure .country-number').length === 3 && Array.from(document.querySelectorAll('#countries-figure .country-number')).every(e => e.textContent.includes('×') && e.textContent.includes('%')) && !document.querySelector('[data-country-mode]')"), 'country multiplier and percentage are visible together', checks);
  await layout(checks);
  receipt.checks.push({page: 'article', width, height, checks});
  if (width === 1440 || width === 390) {
    receipt.captures.push(await screenshot('article-' + width));
    receipt.captures.push(await screenshot('reform-' + width, '#reform-experiment'));
    receipt.captures.push(await screenshot('veto-' + width, '#veto-experiment'));
    receipt.captures.push(await screenshot('rules-' + width, '#rules-figure'));
  }

  // Exercise the actual public link instead of assuming the laboratory path.
  await click('.toplinks a[href="lab/"]');
  await waitFor(labReady, 'Article link did not open the initialized laboratory.');
  check(await evaluate("location.pathname.endsWith('/lab/') && !!document.querySelector('[data-article-link]')"), 'article opens laboratory with a return link', checks);
}

async function coalitionArticleScenarios(width, height) {
  const checks = [];
  check(await evaluate("document.querySelectorAll('.article h2').length === 10 && document.querySelectorAll('.toc a').length === 10"), 'all ten revised chapters and navigation anchors are present', checks);
  check(await evaluate("!!document.querySelector('#section-9') && document.querySelector('#section-9').textContent.includes('Кто согласует') && !!document.querySelector('a[href=\"v10/recursive/\"]')"), 'recursive section and its result link are present', checks);
  check(await evaluate("!!document.querySelector('#computed') && !!document.querySelector('#sources') && !document.querySelector('#rules-figure') && !document.querySelector('#veto-experiment')"), 'revised article exposes methods and sources without presenting old v9 games as new evidence', checks);
  check(await evaluate(`document.getElementById('toc-details').open === ${width > 760}`), 'revised contents default follows viewport', checks);
  if (width <= 760) await click('.toc-mobile-summary');
  await click('.toc a[href="#section-4"]');
  check(await evaluate("location.hash === '#section-4'"), 'revised contents follows its real chapter anchor', checks);
  if (width <= 760) check(await evaluate("!document.getElementById('toc-details').open"), 'revised mobile contents closes after selection', checks);

  const resource = '#resource-experiment ';
  await click(resource + '[data-action="upgrade"][data-resource="0"]');
  check((await txt(resource + '[data-experiment-status]')).includes('Мощность осталась 3'), 'irrelevant resource still consumes a limited upgrade', checks);
  await click(resource + '[data-action="undo"]');
  for (let count = 0; count < 3; count++) await click(resource + '[data-action="upgrade"][data-resource="2"]');
  await click(resource + '[data-action="upgrade"][data-resource="1"]');
  await click(resource + '[data-action="launch"]');
  check((await txt(resource + '[data-experiment-status]')).includes('Запуск остановлен'), 'reused physical demonstration distinguishes capacity and consent', checks);
  await click(resource + '[data-action="support"][data-player="0"]');
  await key(resource + '[data-action="launch"]', 'Enter', 'Enter', 13);
  check((await txt(resource + '[data-experiment-status]')).includes('Запуск состоялся'), 'keyboard launch requires both resource allocation and support', checks);

  check((await txt('#article-summary-result')).includes('бессрочно'), 'baseline winning emergency term is explicitly indefinite', checks);
  await select('#article-objective', 'race');
  check((await txt('#article-summary-result')).includes('первым достичь общего порога'), 'objective selector changes the displayed outcome and its definition', checks);
  check(await evaluate(`(() => {
    const data=JSON.parse(document.getElementById('coalition-article-data').textContent);
    const expected=(data.baseline.objectives.race.regimes.H.win_probability*100).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
    return document.querySelector('[data-summary-value="H"]').textContent===expected;
  })()`), 'race view reads its own frozen finalist rather than GDP results', checks);
  await select('#article-objective', 'catastrophe');
  check((await txt('#article-summary-result')).includes('Верхняя граница Уилсона') && (await txt('#article-summary-result')).includes('не означает отсутствие риска'), 'risk view keeps nonzero uncertainty visible', checks);
  await select('#article-objective', 'gdp');

  const pairOptions = await evaluate("Array.from(document.querySelector('#article-country-pair').options, x=>x.value)");
  check(pairOptions.length === 6, 'all six predefined country pairs are available', checks);
  await select('#article-country-pair', pairOptions.at(-1));
  const compensated = await txt('#article-country-result');
  await select('#article-compensation', 'off');
  check((await txt('#article-country-result')) !== compensated && (await txt('#article-country-result')).includes('отключена у обеих сторон'), 'compensation control switches both participants and changes saved economic outcomes', checks);
  check((await txt('#article-country-result')).includes('Одновременный 95%-ный интервал'), 'country comparison preserves simultaneous uncertainty', checks);
  check(await evaluate(`Array.from(document.querySelectorAll('.coalition-prose a, .coalition-intro a, .coalition-article-appendix a')).every(a=>!String(a.getAttribute('href')).startsWith('docs/')) &&
    !!document.querySelector('a[href*="github.com/megamen32/ai-race/blob/"][href$="docs/v10-coalition-model.md"]')`), 'Markdown source links resolve to the repository instead of missing Pages files', checks);
  await layout(checks);
  receipt.checks.push({page: 'coalition-article', width, height, checks});
  if (width === 1440 || width === 390) {
    receipt.captures.push(await screenshot('article-' + width));
    receipt.captures.push(await screenshot('coalition-summary-' + width, '#coalition-summary'));
    receipt.captures.push(await screenshot('coalition-countries-' + width, '#coalition-countries'));
  }
  await click('.toplinks a[href="lab/"]');
  await waitFor(labReady, 'Revised article link did not open the initialized laboratory.');
  check(await evaluate("location.pathname.endsWith('/lab/') && !!document.querySelector('[data-article-link]')"), 'revised article opens the preserved laboratory with its return link', checks);
}

async function labScenarios(width, height) {
  const checks = [];
  await evaluate("document.documentElement.style.setProperty('scroll-behavior', 'auto', 'important')");
  check(await evaluate("document.querySelectorAll('section.chapter').length === 8 && document.getElementById('data-error').hidden"), 'all eight laboratory sections initialize', checks);
  for (let count = 0; count < 4; count++) await click('#more-money');
  check(await txt('#resource-remaining') === '0' && await txt('#resource-title-capacity') === '3', 'four ineffective investments exhaust the finite resource budget', checks);
  check(await evaluate("document.getElementById('more-money').disabled && document.getElementById('fix-bottleneck').disabled"), 'resources cannot be increased after budget exhaustion', checks);
  await click('#resource-reset');
  for (let count = 0; count < 3; count++) await click('#fix-bottleneck');
  check(await txt('#resource-title-capacity') === '6' && await txt('#resource-remaining') === '1', 'targeted investments achieve capacity goal with a remaining token', checks);
  await click('#resource-undo');
  check(await txt('#resource-title-capacity') === '5', 'resource undo restores previous capacity and cost', checks);

  check(await evaluate("document.getElementById('apply-transfer').disabled"), 'control transfer requires a supporting coalition', checks);
  await click('#coalition-groups [data-group="0"]');
  await click('#apply-transfer');
  check(await evaluate("document.getElementById('control-a').value === '4' && document.getElementById('control-b').value === '4'"), 'laboratory applies the control transfer', checks);
  check((await txt('#control-transfer-preview .control-state-card:first-child .rights-label')).includes('Ни у кого'), 'new control state updates veto rights', checks);
  await click('[data-quorum="7"]');
  check((await txt('#control-transfer-preview .control-state-card:first-child .rights-label')).includes('A и B'), 'quorum changes expose both necessary holders', checks);
  await click('#undo-transfer');
  check(await evaluate("document.getElementById('control-a').value === '5' && document.getElementById('control-b').value === '3' && !!document.querySelector('[data-quorum=\"6\"][aria-pressed=\"true\"]')"), 'undo restores allocation and the rule used for that transfer', checks);

  await click('#veto-first-actions [data-first-action="1"]');
  check((await txt('#veto-choice-result')).includes('Цена отклонения'), 'forced first vote compares personal outcome with optimum', checks);
  await click('#veto-pin');
  await click('#veto-first-actions [data-first-action="3"]');
  check(await evaluate("!document.getElementById('veto-pinned').hidden && document.querySelectorAll('#veto-vote-trace .vote-step').length === 3 && document.querySelectorAll('#veto-payoffs tr').length === 4"), 'saved strategic case survives another choice; ballots and all payoffs are visible', checks);
  await click('#exact-threshold');
  check((await txt('#veto-choice-result')).includes('того же выигрыша'), 'rational boundary reports exact equal utility', checks);
  // Use the nearest lower legal slider step, not a hard-coded archived threshold.
  // This is a genuine small loss which the three-decimal display must not call zero.
  await evaluate(`(() => {
    const slider = document.getElementById('influence');
    const boundary = Number.parseFloat(slider.getAttribute('aria-valuetext').replace(',', '.'));
    slider.value = String(Math.max(0, Math.floor((boundary - 0.00001) * 1000) / 1000));
    slider.dispatchEvent(new Event('input', {bubbles: true}));
  })()`);
  check((await txt('#veto-choice-result')).includes('Потеря меньше 0,001') && !(await txt('#veto-choice-result')).includes('того же выигрыша'), 'nonzero loss near the boundary is never labelled equality or zero cost', checks);
  check(await evaluate("document.querySelector('#veto-payoffs tr:nth-child(2) td strong').classList.contains('positive')"), 'small exact positive payoff keeps its sign styling', checks);

  check(await evaluate("document.querySelectorAll('#finance-branches .finance-branch').length === 3"), 'same budget exposes all three accounting outcomes together', checks);
  await click('[data-finance="failed"]');
  check(await txt('#budget-investment') === '0', 'failed execution yields no productive investment', checks);
  await click('#next-milestone');
  check(await evaluate("Math.abs(Number(document.getElementById('research').value) - Math.expm1(1)) < 1e-12 && document.getElementById('research').getAttribute('step') === 'any'"), 'exact research milestone matches the native input without step rounding', checks);
  check(await evaluate("document.getElementById('threshold-offset').options.length === 7 && document.querySelectorAll('#threshold-all-cases tr').length === 7"), 'all seven saved threshold states are exposed', checks);
  const offsets = await evaluate("Array.from(document.getElementById('threshold-offset').options, option => option.value)");
  await select('#threshold-offset', offsets[0]); await click('#threshold-pin');
  await select('#threshold-offset', offsets.at(-1)); await click('#threshold-pin');
  check(await evaluate("document.querySelectorAll('#threshold-pins .comparison-case').length === 2"), 'two saved threshold cases remain side by side', checks);

  await click('#pin-rule');
  await click('[data-cell="6:0.1"]'); await click('#pin-rule');
  check(await evaluate("document.querySelectorAll('#rule-comparisons .comparison-case').length === 2 && document.querySelectorAll('#rule-comparisons .comparison-baseline').length === 2"), 'laboratory retains two regimes with separate constant baselines', checks);
  check(await evaluate("document.querySelectorAll('#metric-cards .metric-complete').length === 3 && Array.from(document.querySelectorAll('#metric-cards .metric-ratio')).every(e => e.textContent.includes('/'))"), 'all three metrics show their denominators without a selector', checks);
  check(await evaluate("document.querySelectorAll('#risk-counts .risk-count').length === 3 && !document.querySelector('[data-risk]')"), 'aggregate risk frequencies remain visible together', checks);
  await layout(checks);
  receipt.checks.push({page: 'laboratory', width, height, checks});
  if (width === 1440 || width === 390) {
    receipt.captures.push(await screenshot('lab-control-' + width, '#control'));
    receipt.captures.push(await screenshot('lab-game-' + width, '#veto'));
    receipt.captures.push(await screenshot('lab-comparison-' + width, '#results'));
  }
  await click('[data-article-link]');
  await waitFor(articleReady, 'Laboratory return link did not open the article.');
  check(await evaluate("!!document.querySelector('#article') && !location.pathname.endsWith('/lab/')"), 'laboratory returns to the article through its actual navigation', checks);
}

try {
  articleUrl = suppliedUrl ? new URL(suppliedUrl) : await serveBuild();
  if (!articleUrl.pathname.endsWith('/') && !articleUrl.pathname.endsWith('.html')) articleUrl.pathname += '/';
  receipt.url = suppliedUrl || 'loopback HTTP build';
  browser = spawn(binary, ['--headless', '--no-sandbox', '--disable-dev-shm-usage', '--no-first-run',
    '--no-default-browser-check', '--disable-background-networking', '--remote-debugging-address=127.0.0.1',
    '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank'], {stdio: ['ignore', 'ignore', 'pipe']});
  // Subscribe before any shutdown request. "close" also waits for stdio to finish.
  browserClosed = new Promise(resolve => browser.once('close', resolve));
  browser.stderr.on('data', chunk => {
    stderr += chunk.toString();
    if (stderr.length > stderrLimit) { stderr = stderr.slice(-stderrLimit); stderrTruncated = true; }
  });
  browser.once('error', error => { startupError = error; });
  const startupStarted = Date.now();
  const startupDeadline = startupStarted + 30000;
  let endpoint;
  while (Date.now() < startupDeadline) {
    if (startupError) throw startupError;
    if (browser.exitCode !== null || browser.signalCode !== null)
      throw new Error('Chromium exited before exposing DevTools: ' + (browser.signalCode || browser.exitCode));
    endpoint = loopbackDevTools(stderr.match(/DevTools listening on (ws:\/\/\S+)/)?.[1]);
    if (endpoint) { receipt.browser_startup_source = 'stderr'; break; }
    try {
      const [port, route] = (await fs.readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).trim().split(/\r?\n/);
      endpoint = loopbackDevTools('ws://127.0.0.1:' + port + route);
    } catch { /* The private profile file may not exist yet or may still be incomplete. */ }
    if (endpoint) { receipt.browser_startup_source = 'profile-file'; break; }
    await sleep(Math.max(0, Math.min(100, startupDeadline - Date.now())));
  }
  receipt.browser_startup_ms = Date.now() - startupStarted;
  if (!endpoint) throw new Error('Chromium did not expose its isolated loopback DevTools endpoint within 30 seconds; see browser-stderr.log.');
  socket = new WebSocket(endpoint);
  await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, {once: true}); socket.addEventListener('error', reject, {once: true}); });
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const request = pending.get(message.id);
      if (request) { pending.delete(message.id); message.error ? request.reject(new Error(JSON.stringify(message.error))) : request.resolve(message.result); }
    }
    if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  });
  const target = await call('Target.createTarget', {url: 'about:blank'}, null);
  session = (await call('Target.attachToTarget', {targetId: target.targetId, flatten: true}, null)).sessionId;
  await call('Page.enable'); await call('Runtime.enable');
  for (const [width, height] of [[1440, 1000], [390, 844], [360, 844]]) {
    await articleScenarios(width, height);
    await articleScenarios(width, height, 'v9');
    await labScenarios(width, height);
  }
  if (errors.length) throw new Error(errors.join('\n'));
  receipt.status = 'passed';
} catch (error) {
  receipt.status = 'failed'; receipt.error = String(error); process.exitCode = 1;
  // Preserve the original failing assertion and capture the live DOM before cleanup.
  // Input properties are included because outerHTML alone omits current field values.
  if (socket && session) {
    try {
      await fs.writeFile(path.join(output, 'failure-dom.json'), JSON.stringify(await failureSnapshot(), null, 2));
      receipt.failure_snapshot = 'failure-dom.json';
    } catch (snapshotError) {
      receipt.failure_snapshot_error = String(snapshotError);
    }
  }
} finally {
  receipt.test_status = receipt.status;
  const cleanup = async action => {
    try { await action(); }
    catch (error) {
      (receipt.cleanup_errors ||= []).push(String(error));
      receipt.status = 'failed'; process.exitCode = 1;
    }
  };
  const waitForClose = async milliseconds => {
    let timer;
    try {
      return await Promise.race([browserClosed.then(() => true),
        new Promise(resolve => { timer = setTimeout(() => resolve(false), milliseconds); })]);
    } finally { clearTimeout(timer); }
  };
  let browserStopped = !browser;
  await cleanup(async () => {
    if (!browser) return;
    // Completion is the process close event, not the CDP acknowledgement.
    try {
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({id: ++id, method: 'Browser.close'}));
      else if (browser.exitCode === null && browser.signalCode === null) browser.kill('SIGTERM');
    } catch { browser.kill('SIGTERM'); }
    if (!(await waitForClose(3000))) {
      browser.kill('SIGTERM');
      if (!(await waitForClose(3000))) {
        browser.kill('SIGKILL');
        if (!(await waitForClose(3000))) throw new Error('Chromium did not close after SIGKILL; profile retained at ' + profile);
      }
    }
    browserStopped = true;
  });
  await cleanup(async () => { if (socket) socket.close(); });
  await cleanup(async () => { if (server) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); } });
  if (browserStopped) await cleanup(() => fs.rm(profile, {recursive: true, force: true, maxRetries: 5, retryDelay: 200}));
  if (receipt.status === 'failed') await cleanup(async () => {
    await fs.writeFile(path.join(output, 'browser-stderr.log'),
      (stderrTruncated ? '[Earlier stderr omitted; retained the last ' + stderrLimit + ' characters.]\n' : '') + stderr);
    receipt.browser_stderr = {file: 'browser-stderr.log', truncated: stderrTruncated, character_limit: stderrLimit};
  });
  await fs.writeFile(path.join(output, 'qa.json'), JSON.stringify(receipt, null, 2));
}
console.log(JSON.stringify(receipt));
