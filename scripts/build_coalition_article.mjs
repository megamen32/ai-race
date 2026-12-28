// Renderer for the article as published on Habr. The historical v9 scene map
// lives unchanged in build_article_site.mjs; both branches share its copy/version stage.
import {escapeHTML as esc, number} from '../article-site/coalition-article-view.mjs';

export const COALITION_MARKER = '<!-- ai-race:coalition-v10 -->';
export const ARTICLE_MODEL = 'v10-published';
const markerNames = ['resources', 'will-measure', 'thresholds', 'turns', 'width', 'countries'];
const chapterNames = ['Кассандра', 'Розетки', 'Директор', 'Воля', 'Пробирка', 'Четыре хода', 'Отказ', 'Порог',
  'Один срок', 'Этажи', 'Окостенение', 'Шесть способов', 'Тиран и ИИ', 'Россия', 'Главный тест'];
const appendixTitles = {'На чьих плечах': 'shoulders', 'Откуда цифры': 'sources'};
const familyLabels = {D: 'Голосование', T: 'Вертикаль', H: 'Сменяемый диктатор'};

// The frozen-rival width run behind the published chart (1024 paths per point,
// rivals fixed at six groups). Values as published in the article; GDP in thousands.
const widthRun = {
  widths: [2, 3, 4, 6, 8, 12, 20],
  D: [114.2, 113.0, 114.3, 114.8, 113.8, 114.0, 114.0],
  T: [106.0, 104.3, 105.3, 106.2, 103.4, 101.1, 98.8],
  oracle: ['76%', '93%', '95%', '99%', 'почти 100%', '100%', '100%'],
};

const ru = (value, digits = 1) => number(value, digits);
const groupsWord = n => n % 10 === 1 && n % 100 !== 11 ? 'группа'
  : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? 'группы' : 'групп';
const bar = (family, label, value, max, note) => `<div class="pub-bar" data-family="${family}"><span>${label}</span>
  <i style="--w:${(value / max * 100).toFixed(2)}%" aria-hidden="true"></i><b>${note}</b></div>`;

export function renderWillFigure() {
  const cells = states => `<div class="pub-cells" aria-hidden="true">${states.map(state => `<i data-state="${state}"></i>`).join('')}</div>`;
  const row = (name, detail, states, value) => `<div class="pub-will-row"><p><strong>${name}</strong><span>${detail}</span></p>${cells(states)}<output>W = ${value}</output></div>`;
  const fill = (on, idle, none) => [...Array(on).fill('on'), ...Array(idle).fill('idle'), ...Array(none).fill('none')];
  return `<section class="widget pub-figure" id="will-figure" aria-labelledby="will-title"><p class="fig-kicker">Как считается W · иллюстрация</p>
  <h3 id="will-title">W считает только тот ресурс, который заработал в срок</h3>
  <div class="pub-will" role="img" aria-label="План: десять работающих центров. Первая страна построила десять и запустила три, W = 0,3. Вторая построила шесть и запустила шесть, W = 0,6.">
  ${row('Первая страна', 'построила 10, запустила 3', fill(3, 7, 0), '0,3')}
  ${row('Вторая страна', 'построила 6, запустила 6', fill(6, 0, 4), '0,6')}</div>
  <p class="pub-legend"><span data-state="on">работает</span><span data-state="idle">построен, но без электричества</span><span data-state="none">не строили</span></p>
  <p class="caption">План — десять работающих центров. В числитель W попадает только то, что заработало.</p></section>`;
}

export function renderThresholdFigure() {
  const branch = (title, steps, chosen) => `<div class="pub-branch"${chosen ? ' data-chosen' : ''}><strong>${title}</strong><ol>${steps.map(step => `<li>${step}</li>`).join('')}</ol>${chosen ? '<p class="pub-chosen">Так решила модель</p>' : ''}</div>`;
  const column = (quorum, yes, no) => `<div class="pub-threshold"><h4>Порог ${quorum} из 10</h4><p>Первая (4) за, третья (2) против · Решает вторая (4)</p>${yes}${no}</div>`;
  return `<section class="widget pub-figure" id="thresholds-figure" aria-labelledby="thresholds-title"><p class="fig-kicker">Все исходы для порогов 6 и 7 · расклад 4/4/2</p>
  <h3 id="thresholds-title">Порог в семь голосов пропускает проект, порог в шесть его останавливает</h3>
  <div class="pub-thresholds">
  ${column(6,
    branch('Вторая за', ['8 голосов, проходит', 'Завтра 5, 4 и 1', 'Первой и третьей хватит: 5 + 1 = 6', 'Вторая уже не нужна'], false),
    branch('Вторая против', ['4 голоса, не проходит', 'Проект стоит', 'Остаётся 4, 4 и 2'], true))}
  ${column(7,
    branch('Вторая за', ['8 голосов, проходит', 'Отступные третьей', 'Завтра 5, 4 и 1', '5 + 1 = 6, мало: вторая всё ещё нужна'], true),
    branch('Вторая против', ['4 голоса, не проходит', 'Проект стоит', 'Остаётся 4, 4 и 2'], false))}
  </div><p class="caption">Выигрыш второй от проекта с компенсацией против паузы: −0,13 при пороге 6 и +0,03 при пороге 7. Третья против при любом пороге. Прогон модели v7, расклад 4/4/2, горизонт 6 лет.</p></section>`;
}

export function renderTurnsFigure(turns, sourceNote = '') {
  const counts = [...new Set(turns.map(row => row.turns))].sort((a, b) => a - b);
  if (counts.join(',') !== '5,10' || turns.length !== 6) throw new Error('Review the turns figure: expected D/T/H at five and ten turns.');
  const max = Math.max(...turns.map(row => row.gdp));
  return `<section class="widget pub-figure" id="turns-figure" aria-labelledby="turns-title"><p class="fig-kicker">Смены курса · ВВП и воля W по режимам</p>
  <h3 id="turns-title">Сменяемый диктатор впереди и при пяти, и при десяти сменах курса</h3>
  <div class="pub-bars">${counts.map(count => `<div class="pub-bar-group"><h4>${count} смен курса за 60 лет</h4>${['T', 'D', 'H'].map(family => {
    const row = turns.find(item => item.turns === count && item.family === family);
    if (!row) throw new Error(`Missing turns result ${count}/${family}`);
    return bar(family, familyLabels[family], row.gdp, max, `${ru(row.gdp / 1000)} тыс. · W ${ru(row.W, 2)}`);
  }).join('')}</div>`).join('')}</div>
  <p class="caption">ВВП страны через 60 лет, тыс. модельных единиц; W — доля планов, доведённых до дела.</p>${sourceNote}</section>`;
}

export function renderWidthFigure() {
  const max = Math.max(...widthRun.D, ...widthRun.T);
  return `<section class="widget pub-figure" id="width-figure" aria-labelledby="width-title"><p class="fig-kicker">Ширина власти · прогон с замороженными соперниками, 1024 траектории на точку</p>
  <h3 id="width-title">Вертикаль теряет 7% при двадцати группах, голосованию ширина почти безразлична</h3>
  <div class="pub-bars pub-bars--width">${widthRun.widths.map((n, i) => `<div class="pub-bar-group"><h4>${n} ${groupsWord(n)} у власти <small>хоть одна слушает ИИ: ${widthRun.oracle[i]}</small></h4>
  ${bar('D', familyLabels.D, widthRun.D[i], max, `${ru(widthRun.D[i])} тыс.`)}${bar('T', familyLabels.T, widthRun.T[i], max, `${ru(widthRun.T[i])} тыс.`)}</div>`).join('')}</div>
  <p class="caption">ВВП страны через 60 лет, тыс. модельных единиц; соперники заморожены на шести группах, 1024 траектории на точку.</p></section>`;
}

export function buildCoalitionArticle({sourceText, marked, base, revision, visuals: supplied = {}, turns = []}) {
  if (!sourceText.includes(COALITION_MARKER)) throw new Error('Missing article version marker.');
  const title = sourceText.match(/^#\s+(.+)$/m)?.[1];
  if (!title) throw new Error('The article needs its own H1.');
  const parsed = marked.lexer(sourceText, {gfm: true});
  const chapters = [], intro = [], appendix = [];
  let current = null, inAppendix = false;
  for (const token of parsed) {
    if (token.type === 'space' || token.type === 'heading' && token.depth === 1) continue;
    if (token.type === 'html' && token.raw.trim() === COALITION_MARKER) continue;
    if (token.type === 'heading' && token.depth === 2 && Object.hasOwn(appendixTitles, token.text)) inAppendix = true;
    if (inAppendix) {appendix.push(token); continue;}
    if (token.type === 'heading' && token.depth === 2) {
      current = {title: token.text.replace(/^\d+\.\s*/, ''), tokens: []};
      chapters.push(current); continue;
    }
    (current ? current.tokens : intro).push(token);
  }
  if (chapters.length !== chapterNames.length) throw new Error(`Review the article structure: expected ${chapterNames.length} chapters, found ${chapters.length}.`);
  if (appendix.filter(token => token.type === 'heading' && token.depth === 2).length !== Object.keys(appendixTitles).length) throw new Error('Review the article end matter: expected its two closing sections.');
  const links = html => html.replace(/href="((?:docs|benchmarks|versions)\/[^"#]*)(#[^"]*)?"/g,
    (_, file, hash = '') => `href="${esc(base + file + hash)}"`);
  const render = tokens => links(marked.parser(tokens, {gfm: true}))
    .replace(/<table>/g, '<div class="table-scroll"><table>').replace(/<\/table>/g, '</table></div>');
  const sourceLink = (filename, label) => `<p class="source-note"><a href="${esc(base + filename)}">${label}</a></p>`;
  const visuals = {
    'will-measure': renderWillFigure(),
    thresholds: renderThresholdFigure(),
    turns: renderTurnsFigure(turns, sourceLink('docs/v10-results.md', 'Расчёт v10: повороты и интервалы')),
    width: renderWidthFigure(),
    resources: supplied.resources,
    countries: supplied.countries,
  };
  for (const name of markerNames) if (typeof visuals[name] !== 'string' || !visuals[name]) throw new Error('Missing article figure: ' + name);
  const used = new Set();
  const prose = tokens => {
    let output = '', run = [];
    const flush = () => {if (run.length) {output += `<div class="coalition-prose">${render(run)}</div>`;run = [];}};
    for (let index = 0; index < tokens.length; index++) {
      const token = tokens[index];
      const raw = token.type === 'html' ? token.raw.trim() : '';
      const collapse = raw.match(/^<!-- collapse:([a-z-]+) -->$/);
      if (collapse) {
        const summary = tokens[index + 1];
        if (summary?.type !== 'paragraph') throw new Error('A collapsed block needs a one-line summary: ' + collapse[1]);
        const tables = [];
        while (tokens[index + 2 + tables.length]?.type === 'table') tables.push(tokens[index + 2 + tables.length]);
        if (!tables.length) throw new Error('A collapsed block needs at least one table: ' + collapse[1]);
        flush();
        output += `<div class="coalition-prose"><details class="pub-details" id="${collapse[1]}"><summary>${esc(summary.text)}</summary>${render(tables)}</details></div>`;
        index += 1 + tables.length; continue;
      }
      const marker = raw.match(/^<!-- interactive:([a-z-]+) -->$/);
      if (!marker) {run.push(token);continue;}
      const name = marker[1];
      if (!markerNames.includes(name) || used.has(name)) throw new Error('Unknown or repeated article marker: ' + name);
      used.add(name);flush();
      output += `<div class="coalition-visual" data-meaningful-figure="${name}">${visuals[name]}</div>`;
    }
    flush();return output;
  };
  const nav = chapters.map((chapter, i) => ({id: 'section-' + (i + 1), text: chapter.title, short: chapterNames[i]}));
  const body = chapters.map((chapter, i) => `<section class="chapter" data-chapter="${i + 1}"><header class="chapter-head">
    <span class="chapter-number" aria-hidden="true">${String(i + 1).padStart(2, '0')}</span><div><h2 id="section-${i + 1}">${esc(chapter.title)}</h2></div></header>${prose(chapter.tokens)}</section>`).join('');
  if (markerNames.some(name => !used.has(name))) throw new Error('A required article figure has no marker.');
  let appendixHTML = render(appendix);
  for (const [heading, id] of Object.entries(appendixTitles)) appendixHTML = appendixHTML.replace(`<h2>${heading}</h2>`, `<h2 id="${id}">${heading}</h2>`);
  const hero = supplied.hero ?? '';
  const html = `<!doctype html>
<html lang="ru" data-article-model="${ARTICLE_MODEL}"><head><script data-site-id="10">if(location.hostname==="megamen32.github.io"){
// Keep only the referring origin; the original referrer may contain private data.
(() => {
  try {
    const siteId = document.currentScript.dataset.siteId;
    if (!/^\\d+$/.test(siteId)) return;
    const origin = document.referrer ? new URL(document.referrer).origin : '';
    Object.defineProperty(document, 'referrer', {configurable: true, get: () => origin === 'null' ? '' : origin});
    const script = document.createElement('script');
    script.src = "https://rybbit.bezrabotnyi.com/api/script.js?siteId=" + siteId;
    script.async = false;
    document.head.appendChild(script);
  } catch {
    // Fail closed rather than send an unsanitized referrer.
  }
})();

}</script>
<script>
// Only known campaign labels are sent; arbitrary query parameters stay in the browser.
window.addEventListener('load', () => {
  const query = new URLSearchParams(window.location.search);
  const allowed = {
    source: ['github', 'telegram', 'newsletter', 'search', 'google', 'bing', 'youtube', 'reddit', 'twitter', 'x', 'vk', 'habr',
      'AI_Battle', 'Codex-Chrome-Extension', 'LastHumanCommit', 'SmartNotesNotify', 'WhisperServer',
      'abyss-frontiers-octobox-prototype', 'agent-herder', 'ai-race', 'autopost_telegram_vk_max',
      'babel-ru-github-pages', 'bookstream', 'car-vs-taxi', 'chatgpt-multi', 'contribution-ledger',
      'docbench', 'fluentity', 'focus-group', 'fpg-grants-analytics', 'gender_simulation',
      'git-private2public', 'glm53', 'gptadmin_opensource', 'noticeplace', 'peewee-sqlite-jsonfield',
      'tg-convert', 'tg-format-bot-vercel', 'topology-of-the-space-of-all-texts', 'universal-userio'],
    medium: ['oss', 'social', 'referral', 'email', 'organic'],
    campaign: ['install', 'release', 'docs'],
  };
  const properties = Object.fromEntries(Object.entries(allowed).flatMap(([key, values]) => {
    const value = query.get('utm_' + key);
    return values.includes(value) ? [[key, value]] : [];
  }));
  if (Object.keys(properties).length) window.rybbit?.event('campaign', properties);
});

</script><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark">
<meta name="description" content="Когда ИИ станет умнее людей, гонку выигрывает тот, кто способен исполнить его совет. Демократия, тирания и гибриды в открытой модели борьбы группировок за власть."><title>${esc(title)}</title>
<link rel="stylesheet" href="site.css?v=${revision}"><link rel="stylesheet" href="figures.css?v=${revision}"><link rel="stylesheet" href="experiments.css?v=${revision}"><link rel="stylesheet" href="coalition-article.css?v=${revision}">
<script src="site.js?v=${revision}" defer></script><script type="module" src="experiments.js?v=${revision}"></script></head><body>
<a href="#article" class="skip">К статье</a><header class="topbar"><div class="topbar-inner"><a class="brand" href="#"><span class="dot"></span>AI RACE<span class="brand-caption"> / ИССЛЕДОВАНИЕ</span></a><nav class="toplinks" aria-label="Ресурсы"><a href="lab/">Лаборатория</a><a href="v10/coalition/">Новая математика</a><a href="v10/recursive/">Этажи · F</a><a href="v9.html#reform-experiment">Две реформы · v9</a><a class="desktop" href="v10/">Исходная v10</a><a href="#sources">Источники</a><a href="https://github.com/megamen32/ai-race">Код ↗</a></nav></div><div class="read-progress" aria-hidden="true"></div></header>
<header class="hero"><div class="hero-copy"><p class="eyebrow">Интеллект · ресурсы · власть</p><h1>${esc(title)}</h1><div class="hero-meta"><span>Модель v10 · 7 264 варианта правил</span><span>60 лет в эксперименте</span></div><a class="hero-start" href="#section-1">Пройти путь от ИИ до власти <span aria-hidden="true">↓</span></a></div>${hero}</header>
<nav class="toc chapter-nav" aria-label="Оглавление"><details class="toc-details" id="toc-details" open><summary class="toc-mobile-summary">Оглавление · ${nav.length} разделов</summary><ol>${nav.map((item, i) => `<li><a href="#${item.id}" title="${esc(item.text)}"><span class="nav-number">${String(i + 1).padStart(2, '0')}</span><span>${item.short}</span></a></li>`).join('')}</ol></details></nav>
<main class="article" id="article"><div class="coalition-intro">${render(intro)}</div>${body}<div class="coalition-article-appendix">${appendixHTML}</div></main>
<footer class="endnote"><p>AI Race. Открытое исследование политических и экономических механизмов.</p><p><a href="${esc(base + 'article.md')}">Текст статьи</a> · <a href="v10/coalition/">Результаты и параметры</a> · <a href="v10/recursive/">Рекурсивный эксперимент · F</a> · <a href="v9.html">Исправленная статья v9</a> · <a href="${esc(base + 'docs/archive/article-v9-447d102.md')}">Исторический архив v9</a></p></footer></body></html>`;
  return {html, nav, widgets: used.size, scenes: chapters.length, model: ARTICLE_MODEL};
}
