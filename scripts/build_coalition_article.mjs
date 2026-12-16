// A narrow renderer for the revised article. The historical scene map lives
// unchanged in build_article_site.mjs; both branches share its copy/version stage.
import {articleData, summaryMarkup, countryMarkup, countryOptions, objectives,
  escapeHTML as esc, number} from '../article-site/coalition-article-view.mjs';

export const COALITION_MARKER = '<!-- ai-race:coalition-v10 -->';
const markerNames = ['resources', 'coalition-summary', 'countries'];
const chapterNames = ['Ресурсы', 'Лидер', 'Четыре системы', 'Гибрид', 'Условия', 'Сравнение', 'Поворот', 'Узкая цель', 'Этажи', 'Главный тест'];

export function buildCoalitionArticle({sourceText, marked, data: source, base, revision, renderResourceExperiment}) {
  if (!sourceText.includes(COALITION_MARKER)) throw new Error('Missing coalition article version marker.');
  const data = articleData(source);
  const title = sourceText.match(/^#\s+(.+)$/m)?.[1];
  if (!title) throw new Error('The coalition article needs its own H1.');
  const parsed = marked.lexer(sourceText, {gfm: true});
  const chapters = [], intro = [], appendix = [];
  let current = null, inAppendix = false;
  for (const token of parsed) {
    if (token.type === 'space' || token.type === 'heading' && token.depth === 1) continue;
    if (token.type === 'html' && token.raw.trim() === COALITION_MARKER) continue;
    if (token.type === 'heading' && token.depth === 2) {
      current = {title: token.text.replace(/^\d+\.\s*/, ''), tokens: []};
      chapters.push(current); continue;
    }
    if (token.type === 'heading' && token.depth === 3 && token.text === 'Что именно посчитано') inAppendix = true;
    if (inAppendix) appendix.push(token);
    else (current ? current.tokens : intro).push(token);
  }
  if (chapters.length < 7 || chapters.length > 10) throw new Error('Review coalition article structure: expected 7–10 chapters.');
  const links = html => html.replace(/href="((?:docs|benchmarks|versions)\/[^"#]*)(#[^"]*)?"/g,
    (_, file, hash = '') => `href="${esc(base + file + hash)}"`);
  const render = tokens => links(marked.parser(tokens, {gfm: true}))
    .replace(/<table>/g, '<div class="table-scroll"><table>').replace(/<\/table>/g, '</table></div>');
  const sourceLink = (filename, label) => `<p class="source-note"><a href="${esc(base + filename)}">${label}</a> · <a href="v10/coalition/">Все параметры и результаты</a></p>`;
  const summary = `<section class="widget coalition-widget" id="coalition-summary" aria-labelledby="article-summary-title">
    <p class="fig-kicker">Независимая финальная выборка</p><h3 id="article-summary-title">Цель меняет выбранное правило</h3>
    <div class="ca-controls"><label for="article-objective">Что сравнивать<select id="article-objective" disabled>${Object.entries(objectives).map(([id, label]) => `<option value="${id}">${label}</option>`).join('')}</select></label></div>
    <div id="article-summary-result" aria-live="polite">${summaryMarkup(data)}</div>
    ${sourceLink('docs/v10-coalition-results.md', 'Правила, интервалы и область поиска')}</section>`;
  const countries = `<section class="widget coalition-widget" id="coalition-countries" aria-labelledby="article-country-title">
    <p class="fig-kicker">Шесть пар при одинаковых ресурсах</p><h3 id="article-country-title">Что меняет возможность компенсации?</h3>
    <div class="ca-controls"><label for="article-country-pair">Пара шаблонов<select id="article-country-pair" disabled>${countryOptions(data)}</select></label>
    <label for="article-compensation">Компенсация у обеих сторон<select id="article-compensation" disabled><option value="on">Разрешена</option><option value="off">Отключена</option></select></label></div>
    <div id="article-country-result" aria-live="polite">${countryMarkup(data)}</div>
    ${sourceLink('docs/v10-country-protocol.md', 'Заранее заданные условия сравнения')}</section>`;
  const visuals = {resources: renderResourceExperiment(), 'coalition-summary': summary, countries};
  const used = new Set();
  const prose = tokens => {
    let output = '', run = [];
    const flush = () => {if (run.length) {output += `<div class="coalition-prose">${render(run)}</div>`;run = [];}};
    for (const token of tokens) {
      const marker = token.type === 'html' && token.raw.trim().match(/^<!-- interactive:([a-z-]+) -->$/);
      if (!marker) {run.push(token);continue;}
      const name = marker[1];
      if (!Object.hasOwn(visuals, name) || used.has(name)) throw new Error('Unknown or repeated coalition article marker: ' + name);
      used.add(name);flush();
      output += `<div class="coalition-visual" data-meaningful-figure="${name}">${visuals[name]}</div>`;
    }
    flush();return output;
  };
  const nav = chapters.map((chapter, i) => ({id: 'section-' + (i + 1), text: chapter.title, short: chapterNames[i]}));
  const body = chapters.map((chapter, i) => `<section class="chapter" data-chapter="${i + 1}"><header class="chapter-head">
    <span class="chapter-number" aria-hidden="true">${String(i + 1).padStart(2, '0')}</span><div><h2 id="section-${i + 1}">${esc(chapter.title)}</h2></div></header>${prose(chapter.tokens)}</section>`).join('');
  if (markerNames.some(name => !used.has(name))) throw new Error('A required coalition article figure has no marker.');
  const appendixHTML = render(appendix)
    .replace('<h3>Что именно посчитано</h3>', '<h3 id="computed">Что именно посчитано</h3>')
    .replace('<h3>Источники и воспроизводимость</h3>', '<h3 id="sources">Источники и воспроизводимость</h3>');
  const confirmed = data.map.gdp.familywise;
  const hero = `<figure class="coalition-hero-signal" aria-labelledby="coalition-map-caption"><p class="eyebrow">Преимущество после проверки</p>
    <strong>${confirmed} / ${data.completed}</strong><div class="ca-dots" aria-hidden="true">${data.confirmedGDP.map(row => `<i data-confirmed="${row.confirmed}" title="${esc(row.id)}"></i>`).join('')}</div>
    <figcaption id="coalition-map-caption">В этих условиях выбранный H превысил D и T по выпуску после поправки на карту. Серые клетки не устанавливают его преимущество.</figcaption></figure>`;
  const safeData = JSON.stringify(data).replaceAll('<', '\\u003c');
  const html = `<!doctype html>
<html lang="ru" data-article-model="v10-coalition"><head><script data-site-id="10">if(location.hostname==="megamen32.github.io"){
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
<meta name="description" content="Кто способен выполнить совет ИИ, когда он требует переделить власть? Лидер, коалиции и четыре политических конструкции в проверяемой модели."><title>${esc(title)}</title>
<link rel="stylesheet" href="site.css?v=${revision}"><link rel="stylesheet" href="figures.css?v=${revision}"><link rel="stylesheet" href="experiments.css?v=${revision}"><link rel="stylesheet" href="coalition-article.css?v=${revision}">
<script id="coalition-article-data" type="application/json">${safeData}</script><script src="site.js?v=${revision}" defer></script><script type="module" src="experiments.js?v=${revision}"></script><script type="module" src="coalition-article.js?v=${revision}"></script></head><body>
<a href="#article" class="skip">К статье</a><header class="topbar"><div class="topbar-inner"><a class="brand" href="#"><span class="dot"></span>AI RACE<span class="brand-caption"> / ИССЛЕДОВАНИЕ</span></a><nav class="toplinks" aria-label="Ресурсы"><a href="lab/">Лаборатория</a><a href="v10/coalition/">Новая математика</a><a href="v10/recursive/">Этажи · F</a><a href="v9.html#reform-experiment">Две реформы · v9</a><a class="desktop" href="v10/">Исходная v10</a><a href="#sources">Источники</a><a href="https://github.com/megamen32/ai-race">Код ↗</a></nav></div><div class="read-progress" aria-hidden="true"></div></header>
<header class="hero"><div class="hero-copy"><p class="eyebrow">Интеллект · ресурсы · власть</p><h1>${esc(title)}</h1><div class="hero-meta"><span>Лидер и коалиции · v10</span><span>${number(data.catalog, 0)} правил · 60 лет</span></div><a class="hero-start" href="#section-1">Пройти путь от ИИ до власти <span aria-hidden="true">↓</span></a></div>${hero}</header>
<nav class="toc chapter-nav" aria-label="Оглавление"><details class="toc-details" id="toc-details" open><summary class="toc-mobile-summary">Оглавление · ${nav.length} разделов</summary><ol>${nav.map((item, i) => `<li><a href="#${item.id}" title="${esc(item.text)}"><span class="nav-number">${String(i + 1).padStart(2, '0')}</span><span>${item.short}</span></a></li>`).join('')}</ol></details></nav>
<main class="article" id="article">${data.sensitivity ? `<aside class="coalition-limit">${esc(data.sensitivity)}</aside>` : ''}<div class="coalition-intro">${render(intro)}</div><p id="article-data-status" role="status" hidden></p>${body}<div class="coalition-article-appendix">${appendixHTML}</div></main>
<footer class="endnote"><p>AI Race. Открытое исследование политических и экономических механизмов.</p><p><a href="${esc(base + 'article.md')}">Текст статьи</a> · <a href="v10/coalition/">Результаты и параметры</a> · <a href="v10/recursive/">Рекурсивный эксперимент · F</a> · <a href="v9.html">Исправленная статья v9</a> · <a href="${esc(base + 'docs/archive/article-v9-447d102.md')}">Исторический архив v9</a></p></footer></body></html>`;
  return {html, nav, widgets: 3, scenes: 3, model: 'v10-coalition'};
}
