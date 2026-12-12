#!/usr/bin/env node
// Build the static article from the same saved results as the research laboratory.
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
import {readArticleChartData, ru as fmt, signed} from './article_chart_data.mjs';
const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const arg=(name,fallback)=>{const i=process.argv.indexOf(name);return i>=0?process.argv[i+1]:fallback;};
const articlePath=arg('--article',path.join(root,'article.md'));
const output=arg('--output',path.join(root,'_site','index.html'));
const outputDir=path.resolve(path.dirname(output));
if([root,path.join(root,'site'),path.join(root,'article-site'),path.join(root,'v10-site')].includes(outputDir))throw new Error('Build into a separate output directory, such as _site.');
const require=createRequire(path.join(root,'article-site','package.json'));
let marked;
try {({marked}=await import(require.resolve('marked')));}
catch(error){
  const runtime=process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES;
  if(!runtime)throw new Error('Run npm ci --prefix article-site --ignore-scripts before building the article.');
  ({marked}=await import(pathToFileURL(path.join(runtime,'marked','lib','marked.esm.js'))));
}
const revision=/^[a-f0-9]{40}$/.test(process.env.GITHUB_SHA??'')?process.env.GITHUB_SHA:'main';
const base=`https://github.com/megamen32/ai-race/blob/${revision}/`;
const source=(p,label='Исходные данные')=>`<p class="source-note"><a href="${base+p}">${label}</a></p>`;
const numericalAudit='<p class="caption">Это числа сохранённого эксперимента. Перенос расчёта в другое окружение меняет часть значений. <a href="https://github.com/megamen32/ai-race/blob/main/docs/numerical-audit-pr5.md">Проверка точности и воспроизводимости</a>.</p>';
const charts=await readArticleChartData(root);
const {veto: vetoData, countries: countryData}=charts;
const ruleData=charts.horizons.map(h=>({h,cells:charts.cells.filter(cell=>cell.horizon===h)}));
const defaultCell=charts.cells.find(cell=>cell.horizon===charts.defaultHorizon&&cell.fee===charts.defaultFee);
const maxGain=Math.max(...charts.cells.map(cell=>cell.gainPercent));
const vetoGain=lambda=>vetoData.intercept+vetoData.slope*lambda;
const vetoY=lambda=>24+(.5-vetoGain(lambda))/1.2*200;
const vetoX=lambda=>55+lambda/2*530;
const bottleneck=`<section class="widget" id="bottleneck-figure" aria-labelledby="bottleneck-title">
<p class="fig-kicker">01 / Физический предел</p><h3 id="bottleneck-title">Миллиард не заменяет электричество</h3>
<div class="capacity-row"><label for="capacity-money">Деньги</label><input id="capacity-money" data-resource="money" type="range" min="1" max="12" value="10" aria-label="Бюджет в полных комплектах дата-центров"><output data-capacity="money" for="capacity-money">10</output></div>
<div class="capacity-row"><label for="capacity-chips">Чипы</label><input id="capacity-chips" data-resource="chips" type="range" min="1" max="12" value="8" aria-label="Оборудование в полных комплектах дата-центров"><output data-capacity="chips" for="capacity-chips">8</output></div>
<div class="capacity-row"><label for="capacity-power">Электричество</label><input id="capacity-power" data-resource="power" type="range" min="1" max="12" value="3" aria-label="Подключённая мощность в полных комплектах дата-центров"><output data-capacity="power" for="capacity-power">3</output></div>
<div class="capacity-result" aria-live="polite"><output data-running>3</output><span data-running-label>дата-центра можно запустить</span></div>
<p class="caption">Каждый ресурс измерен числом полных комплектов. Работает минимум из трёх величин. Это иллюстрация ограничения, а не данные реальной страны.</p></section>`;
const control=`<section class="widget" id="control-figure" aria-labelledby="control-title">
<p class="fig-kicker">02 / После проекта власть уже другая</p><div class="fig-head"><h3 id="control-title">Кто контролирует ресурсы</h3><div class="segmented" aria-label="Стадия проекта"><button type="button" data-control-state="before" aria-pressed="true">До проекта</button><button type="button" data-control-state="after" aria-pressed="false">После проекта</button></div></div>
<div class="control-stack" role="img" aria-describedby="control-description"><div class="control-piece"><span>5</span>Группа А</div><div class="control-piece"><span>3</span>Группа Б</div><div class="control-piece"><span>2</span>Группа В</div></div>
<p id="control-description" class="sr-only" data-control-description aria-live="polite">До проекта: А = 5, Б = 3, В = 2 единицы контроля.</p>
<div class="metricline"><span>Концентрация контроля: сумма квадратов долей</span><output data-control-index>0,38</output></div>
<p class="caption">Всего 10 единиц контроля. Проект передаёт одну единицу от группы А группе Б. Это изменение влияния, не дохода страны.</p>${source('benchmarks/solver/project-valued-20261212/local-veto.json')}</section>`;
const veto=`<section class="widget" id="veto-figure" aria-labelledby="veto-title">
<p class="fig-kicker">03 / Рациональное вето</p><h3 id="veto-title">Стране выгодно. Решающий участник против.</h3>
<svg class="veto-chart" viewBox="0 0 620 270" role="img" aria-labelledby="veto-svg-title veto-svg-desc"><title id="veto-svg-title">Личный выигрыш и ценность влияния</title><desc id="veto-svg-desc">Личный выигрыш равен ${fmt(vetoData.intercept,5)} минус ${fmt(-vetoData.slope,5)}, умноженные на ценность влияния. Ноль достигается приблизительно при ${fmt(vetoData.threshold,3)}.</desc>
<line class="chart-grid" x1="55" x2="585" y1="24" y2="24"/><line class="chart-zero" x1="55" x2="585" y1="107.333" y2="107.333"/><line class="chart-grid" x1="55" x2="585" y1="190.667" y2="190.667"/>
<text class="chart-axis" x="43" y="28" text-anchor="end">+0,5</text><text class="chart-axis" x="43" y="111" text-anchor="end">0</text><text class="chart-axis" x="43" y="195" text-anchor="end">−0,5</text>
<line class="chart-threshold" x1="${vetoX(vetoData.threshold)}" x2="${vetoX(vetoData.threshold)}" y1="24" y2="224"/><text class="chart-annotation" x="${vetoX(vetoData.threshold)+9}" y="41">Граница отказа ≈ ${fmt(vetoData.threshold,3)}</text>
<path class="chart-line" d="M55 ${vetoY(0)} L585 ${vetoY(2)}"/><circle class="chart-marker" data-veto-point cx="${vetoX(vetoData.reference)}" cy="${vetoY(vetoData.reference)}" r="7"/>
<text class="chart-axis" x="55" y="247" text-anchor="middle">0</text><text class="chart-axis" x="320" y="247" text-anchor="middle">1</text><text class="chart-axis" x="585" y="247" text-anchor="middle">2</text><text class="chart-axis chart-x-title" x="320" y="267" text-anchor="middle">Ценность влияния относительно денег</text></svg>
<div class="slider-row"><label for="influence-price">Насколько участник ценит влияние</label><output data-lambda for="influence-price">${fmt(vetoData.reference,2)}</output></div><input class="veto-slider" id="influence-price" type="range" min="0" max="2" step="0.01" value="${vetoData.reference}"><div class="slider-endpoints"><span>0</span><span>2</span></div>
<div class="decision-row" aria-live="polite"><div><p class="label">Ценность проекта для страны</p><div class="number positive">${signed(vetoData.publicGain,3)}</div></div><div><p class="label">Выигрыш решающего участника</p><div class="number negative" data-gain>${signed(vetoGain(vetoData.reference),3)}</div></div></div>
<p class="decision" data-decision>При этой цене влияния решающий участник выбирает отказ.</p>
<p class="caption">Условные единицы: бюджет проекта. Это одна разобранная локальная игра. Денежная компенсация уже учтена в личном выигрыше.</p>${numericalAudit}${source('benchmarks/solver/project-valued-20261212/local-veto.json')}</section>`;
const rules=`<section class="widget" id="rules-figure" aria-labelledby="rules-title"><p class="fig-kicker">04 / Условия меняют победителя</p><h3 id="rules-title">Преимущество условного общего правила</h3><p class="matrix-caption">Цена смены правил, доля бюджета проекта</p><div class="matrix" role="group" aria-label="Выбор окна оценки и цены переключения"><div></div>${charts.fees.map(fee=>`<div class="col-label">${fee===0?'Бесплатно':`${fee*100}%`}</div>`).join('')}${ruleData.map(row=>`<div class="row-label">${row.h} лет</div>${row.cells.map(cell=>`<button type="button" data-rule-gain="${cell.gainPercent}" data-horizon="${row.h}" data-cost="${cell.fee*100}" aria-pressed="${cell===defaultCell}" aria-label="Окно ${row.h} лет, стоимость ${cell.fee*100} процентов бюджета: преимущество ${cell.displayGain} процента" style="--cell-bg:rgba(206,255,112,${(.035+(maxGain?cell.gainPercent/maxGain:0)*.22).toFixed(3)})">${cell.gainPercent===0?'0':`+${fmt(cell.gainPercent,cell.noise&&!cell.selectedConstant?3:2)}`}%</button>`).join('')}`).join('')}</div><div class="matrix-detail" aria-live="polite"><output data-rule-output>${defaultCell.label}</output><p data-rule-note>${defaultCell.note}</p></div><p class="caption">Экономический прогон всегда длится ${charts.simulationYears} лет. В каждой ячейке заново выбраны лучшие общее условное и постоянное правила. Сравнивается суммарный конечный ВВП, а не устойчивое равновесие самостоятельных стран.</p><details><summary>Числа и границы сравнения</summary><table><thead><tr><th>Окно оценки</th>${charts.fees.map(fee=>`<th>${fee*100}%</th>`).join('')}</tr></thead><tbody>${ruleData.map(r=>`<tr><td>${r.h} лет</td>${r.cells.map(cell=>`<td>${cell.gainPercent>0?'+':''}${fmt(cell.gainPercent,3)}%</td>`).join('')}</tr>`).join('')}</tbody></table><p>Окно оценки отсекает дальние поступления и платежи. Нулевой результат означает, что выбрано постоянное правило. ${charts.cells.filter(cell=>cell.noise&&!cell.selectedConstant).map(cell=>`Отличие ${fmt(cell.gainPercent,cell.digits)}% неотличимо от шума расчёта.`).join(' ')} Ненулевая цена может менять поведение; её нельзя считать бесплатным улучшением.</p></details>${numericalAudit}${source('benchmarks/solver/project-valued-20261212/README.md','Результаты v9 и анализ чувствительности')}</section>`;
const countries=`<section class="widget" id="countries-figure" aria-labelledby="countries-title"><p class="fig-kicker">05 / Разные стартовые масштабы</p><div class="fig-head"><h3 id="countries-title">Выпуск через 60 лет относительно старта</h3><div class="segmented" aria-label="Подписи значений"><button type="button" data-country-mode="multiple" aria-pressed="true">Множитель</button><button type="button" data-country-mode="growth" aria-pressed="false">Прирост</button></div></div><div class="country-axis" aria-hidden="true"><span>0</span><span>1</span><span>2</span><span>3</span><span>4</span><span>5</span></div><div class="country-bars" role="img" aria-label="Условный профиль v7: ${countryData.map(country=>`${country.label} ${fmt(country.multiple,3)}`).join(', ')} начального ВВП">${countryData.map(({label:n,multiple:v})=>`<div class="country-row"><span class="country-name">${n}</span><div class="country-track"><div class="country-bar" style="--width:${v/5*100}%"></div><span class="country-baseline"></span></div><span class="country-number" data-country-value="${v}">×${fmt(v,3)}</span></div>`).join('')}</div><p class="caption" data-country-caption>Начальный ВВП каждой страны принят за 1. Пунктир отмечает стартовый уровень.</p><p class="caption">Условный профиль v7. Экономические масштабы различаются, политические группы абстрактны и имеют одинаковые предпочтения. Это не прогноз стран и не рейтинг их политических режимов.</p>${source(charts.sources.countries,'Условия странового расчёта')}</section>`;
const cycle=`<section class="widget" aria-labelledby="cycle-title"><p class="fig-kicker">06 / Следующий исследовательский вопрос</p><h3 id="cycle-title">Перестройка создаёт новых держателей власти</h3><div class="cycle" role="img" aria-label="Концептуальная последовательность: реформа, новые полномочия, защита нового порядка, следующая перестройка"><div class="cycle-step"><small>01</small>Перестройка ресурсов</div><div class="cycle-step"><small>02</small>Новые доли контроля</div><div class="cycle-step"><small>03</small>Защита нового порядка</div><div class="cycle-step"><small>04</small>Следующая перестройка</div></div><p class="caption">Гипотеза для дальнейшей проверки. Изменение долей контроля уже считается. Сопротивление возврату временных полномочий и скорость окостенения ещё не рассчитаны.</p></section>`;
let sourceText=await fs.readFile(articlePath,'utf8');
const title=sourceText.match(/^#\s+(.+)$/m)?.[1]??'Демократия против тирании: гонка ИИ';
sourceText=sourceText.replace(/^#\s+.+\n+/,'');
// These numbers remain available inside their charts as accessible alternatives.
for(const name of ['rules','countries']){
  const marker=`<!-- interactive:${name} -->`,i=sourceText.indexOf(marker);
  if(i>=0){const before=sourceText.slice(0,i);sourceText=before.replace(/\n(?:\|[^\n]*\n)+\s*$/,'\n')+sourceText.slice(i);}
}
const inserts={control,veto,rules,countries};
for(const [name,markup] of Object.entries(inserts))sourceText=sourceText.replace(`<!-- interactive:${name} -->`,markup);
sourceText=sourceText.replace(/(Денег хватает на десять дата-центров[^\n]+\n)/,`$1\n${bottleneck}\n`);
sourceText=sourceText.replace(/(Вот где начинается окостенение\.[^\n]+\n)/,`$1\n${cycle}\n`);
sourceText=sourceText.replace(/\[([1-8])\](?!\()/g,(_,n)=>`<sup><a href="#source-${n}" aria-label="Источник ${n}">${n}</a></sup>`);
let body=marked.parse(sourceText,{gfm:true});
const nav=[];
body=body.replace(/<h2>([\s\S]*?)<\/h2>/g,(_,text)=>{const id=`section-${nav.length+1}`;nav.push({id,text:text.replace(/^\d+\.\s*/,'')});return `<h2 id="${id}">${text}</h2>`;});
body=body.replace(/<h3>Что именно посчитано<\/h3>([\s\S]*?)(?=<h3>Источники)/,'<details class="method-details" id="computed"><summary>Что именно посчитано</summary>$1</details>');
body=body.replace(/<h3>Источники и воспроизводимость<\/h3>([\s\S]*)$/,(_,rest)=>{let n=0;return `<section class="source-section" id="sources"><h3>Источники и воспроизводимость</h3>${rest.replace(/<li>/g,()=>`<li id="source-${++n}">`)}</section>`;});
body=body.replace(/(<table>[\s\S]*?<\/table>)/g,'<div class="table-scroll">$1</div>');
const escape=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const html=`<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><meta name="description" content="Как устройство власти, интересы групп и повторные перестройки меняют результат гонки ИИ. Интерактивная статья с проверяемыми расчётами."><title>${escape(title)}</title><link rel="stylesheet" href="site.css"><script type="application/json" id="article-chart-data">${JSON.stringify(charts).replaceAll('<','\\u003c')}</script><script src="site.js" defer></script></head><body>
<a href="#article" class="skip">К статье</a><header class="topbar"><div class="topbar-inner"><a class="brand" href="#"><span class="dot"></span>AI RACE<span class="brand-caption"> / ИССЛЕДОВАНИЕ</span></a><nav class="toplinks" aria-label="Ресурсы"><a href="lab/">Лаборатория</a><a href="v10/">Расчёты v10</a><a href="v10/coalition/" aria-label="Лидер и коалиция">Коалиция</a><a class="desktop" href="#computed">Границы модели</a><a href="#sources">Источники</a><a href="https://github.com/megamen32/ai-race">Код ↗</a></nav></div><div class="read-progress" aria-hidden="true"></div></header>
<header class="hero"><p class="eyebrow">Интеллект · ресурсы · власть</p><h1>${escape(title)}</h1><div class="hero-meta"><span>Условные модели v7–v9</span><span>60 лет в эксперименте</span><span>12 декабря 2026</span></div><div class="hero-rule"></div></header>
<div class="layout"><aside class="toc" aria-label="Оглавление"><details class="toc-details" id="toc-details" open><summary class="toc-mobile-summary">Оглавление · ${nav.length} разделов</summary><p class="toc-title">В этой статье</p><ol>${nav.map(x=>`<li><a href="#${x.id}">${x.text}</a></li>`).join('')}</ol><p class="toc-foot">Все графики подписаны.<br>Каждый результат ведёт к исходным данным.</p></details></aside><main class="article" id="article"><aside aria-label="Версии исследования"><p><strong>Архив v7–v9.</strong> Эта статья сохраняет исторические результаты. Исходная спецификация v10, отдельные расчёты и их ограничения: <a href="v10/">Расчёты v10</a>.</p></aside>${body}</main></div>
<footer class="endnote"><p>AI Race. Открытое исследование политических и экономических механизмов.</p><p><a href="https://github.com/megamen32/ai-race/blob/main/article.md">Текст статьи</a> · <a href="https://github.com/megamen32/ai-race/releases">Расчёты и архивы</a></p></footer></body></html>`;
await fs.mkdir(path.dirname(output),{recursive:true});await fs.writeFile(output,html);
if(path.resolve(path.dirname(output))!==path.join(root,'article-site')){
  for(const name of ['site.css','site.js'])await fs.copyFile(path.join(root,'article-site',name),path.join(path.dirname(output),name));
}
// Preserve the tested research laboratory; only its built navigation gets a return link.
const labSource=path.join(root,'site'),labOutput=path.join(outputDir,'lab');
await fs.cp(labSource,labOutput,{recursive:true});
const labIndex=path.join(labOutput,'index.html');
const labHtml=await fs.readFile(labIndex,'utf8');
const labNav='<nav aria-label="Разделы исследования">';
if(!labHtml.includes(labNav))throw new Error('The laboratory navigation changed; review its article return link.');
await fs.writeFile(labIndex,labHtml.replace(labNav,labNav+'<a href="../" data-article-link>Статья</a><a href="../v10/" data-v10-link>Расчёты v10</a>'));
// Copy the separately generated v10 page and its committed data without recalculation.
const v10Output=path.join(outputDir,'v10');
await fs.cp(path.join(root,'v10-site'),v10Output,{recursive:true});
console.log(JSON.stringify({output,lab:labOutput,v10:v10Output,bytes:Buffer.byteLength(html),sections:nav.length,widgets:5,article:articlePath}));

