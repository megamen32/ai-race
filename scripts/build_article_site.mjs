#!/usr/bin/env node
// Build the static article from the same saved results as the research laboratory.
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
import {readArticleChartData, ru as fmt, signed} from './article_chart_data.mjs';
import {figures,renderDelegationFigure} from './article_figures.mjs';
import {renderResourceExperiment,renderControlExperiment,renderReformExperiment} from './article_experiments.mjs';
import {localVeto} from '../site/math.mjs';
import {vetoResultMarkup,ruleComparisonMarkup} from '../article-site/research-view.mjs';
import {buildCoalitionArticle,COALITION_MARKER} from './build_coalition_article.mjs';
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
const numericalAudit='<p class="caption">Результаты численно стабилизированного v9: правила повторно отобраны и проверены на независимых траекториях. <a href="'+base+'docs/numerical-stability.md">Исправление и проверка воспроизводимости</a>.</p>';
const heroArt=`<div class="hero-art" data-meaningful-figure="thesis" data-figure="thesis"><svg viewBox="0 0 520 420" role="img" aria-labelledby="hero-diagram-title"><title id="hero-diagram-title">ИИ предлагает план; результат зависит от ресурсов, решений людей и исполнения. Исполнение меняет власть для следующего решения.</title><defs><marker id="hero-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="currentColor"/></marker></defs><path class="hero-orbit" d="M120 210C40 110 190 6 340 90S490 310 350 355S105 335 120 210"/><g class="hero-compute">${[0,1,2].map(y=>[0,1,2,3].map(x=>`<rect x="${53+x*22}" y="${126+y*22}" width="13" height="13" rx="2"/>`).join('')).join('')}</g><text class="hero-diagram-label" x="90" y="218" text-anchor="middle">Вычислить</text><path class="hero-flow" d="M158 155H218"/><circle class="hero-hub" cx="276" cy="155" r="48"/><g class="hero-people"><circle cx="276" cy="142" r="9"/><path d="M259 170Q276 147 293 170"/></g><text class="hero-diagram-label" x="276" y="228" text-anchor="middle">Договориться</text><path class="hero-flow" d="M326 155H388"/><g class="hero-build"><rect x="390" y="118" width="28" height="70" rx="3"/><rect x="426" y="142" width="28" height="46" rx="3"/><path d="M396 129H411M396 141H411M396 153H411M396 165H411M432 153H447M432 165H447"/></g><text class="hero-diagram-label" x="419" y="218" text-anchor="middle">Исполнить</text><path class="hero-return" d="M420 249C420 340 190 370 180 270"/><text class="hero-return-label" x="296" y="335" text-anchor="middle">Меняются доли власти</text><circle class="hero-dot" cx="93" cy="302" r="5"/><circle class="hero-dot purple" cx="424" cy="85" r="7"/></svg><p>Следующее решение принимают уже другие по силе участники.</p></div>`;
function renderCountriesFigure(charts,kicker){return `<section class="widget" id="countries-figure" aria-labelledby="countries-title"><p class="fig-kicker">${kicker}</p><h3 id="countries-title">Выпуск через 60 лет относительно старта</h3><div class="country-label-key"><span>Старт каждой страны = 1</span><span>Множитель · прирост</span></div><div class="country-axis" aria-hidden="true"><span>0</span><span>1</span><span>2</span><span>3</span><span>4</span><span>5</span></div><div class="country-bars" role="img" aria-label="Условный профиль v7: ${charts.countries.map(country=>`${country.label} ${fmt(country.multiple,3)}`).join(', ')} начального ВВП">${charts.countries.map(({label:n,multiple:v})=>`<div class="country-row"><span class="country-name">${n}</span><div class="country-track"><div class="country-bar" style="--width:${v/5*100}%"></div><span class="country-baseline"></span></div><span class="country-number"><span data-country-value="${v}">×${fmt(v,3)}</span><small>${signed((v-1)*100,1)}%</small></span></div>`).join('')}</div><p class="caption">Полосы измеряют выпуск в долях начального ВВП. Пунктир отмечает старт. Множитель и процент рядом описывают один результат.</p><p class="caption">Условный профиль v7. Экономические масштабы различаются, политические группы абстрактны и имеют одинаковые предпочтения. Это не прогноз стран и не рейтинг политических режимов.</p>${source(charts.sources.countries,'Условия странового расчёта')}</section>`;}
const sourceText=await fs.readFile(articlePath,'utf8');
let html,nav,articleSummary;
if(sourceText.includes(COALITION_MARKER)){
  const charts=await readArticleChartData(root);
  const v10=JSON.parse(await fs.readFile(path.join(root,'v10-site','data.json'),'utf8'));
  const turns=v10.turns.rows.filter(row=>row.family).map(row=>({turns:row.turns,family:row.family,gdp:row.mean_gdp,W:row.W}));
  const visuals={hero:heroArt,resources:renderResourceExperiment(),countries:renderCountriesFigure(charts,'Разные стартовые масштабы')};
  const rendered=buildCoalitionArticle({sourceText,marked,base,revision,visuals,turns});
  ({html,nav}=rendered);articleSummary={widgets:rendered.widgets,scenes:rendered.scenes,model:rendered.model};
}else{
  if(path.basename(articlePath)==='article-v9-447d102.md')throw new Error('Historical v9 text is preserved as an archive; use docs/article-v9-stable.md for the corrected figures.');
  ({html,nav,articleSummary}=await renderV9Article(sourceText));
}
async function renderV9Article(sourceText){
let html,nav,articleSummary;
const charts=await readArticleChartData(root);
const {veto: vetoData, countries: countryData}=charts;
const winningRule=charts.winningRule;
if(!winningRule||[winningRule.off,winningRule.on].some(branch=>branch.totalVotes!==10))throw new Error('Review delegation diagram: expected saved ten-unit rule.');
const delegation=renderDelegationFigure({trigger:winningRule.feature,otherwise:{quorum:winningRule.off.requiredVotes,delegation:winningRule.off.authority},donorLargest:{quorum:winningRule.on.requiredVotes,delegation:winningRule.on.authority},coordinationOnly:true});
const ruleData=charts.horizons.map(h=>({h,cells:charts.cells.filter(cell=>cell.horizon===h)}));
const defaultCell=charts.cells.find(cell=>cell.horizon===charts.defaultHorizon&&cell.fee===charts.defaultFee);
const maxGain=Math.max(...charts.cells.map(cell=>cell.gainPercent));
const bottleneck=renderResourceExperiment();
const control=renderControlExperiment();
const initialGame=localVeto(charts.vetoGame,vetoData.reference);
if(initialGame.firstPlayer!==0)throw new Error('Review the first-speaker experiment: expected group A.');
const veto=`<section class="widget" id="veto-experiment" aria-labelledby="veto-title">
<p class="fig-kicker">03 / Сыграйте за держателя ресурсов</p><h3 id="veto-title">Вы бы отдали свою власть ради этого проекта?</h3>
<p class="experiment-intro">У группы А пять голосов из десяти. Для решения нужны шесть. Выберите её первый голос. Группы Б и В ответят по своим интересам, учитывая продолжение игры.</p>
<div class="first-ballots" role="group" aria-label="Ваш первый голос за группу А">
<button type="button" data-first-action="0" aria-pressed="false"><strong>Распределённо</strong><small>За исполнение группами</small></button>
<button type="button" data-first-action="1" aria-pressed="false"><strong>С компенсацией</strong><small>За проект с выплатой держателю</small></button>
<button type="button" data-first-action="2" aria-pressed="false"><strong>Через центр</strong><small>За центральное исполнение</small></button>
<button type="button" data-first-action="3" aria-pressed="false"><strong>Пауза</strong><small>Сохранить нынешнее положение</small></button></div>
<div class="preference-panel"><label for="influence-price">Ценность влияния относительно денег</label><input id="influence-price" type="number" min="0" max="2" step="any" value="${vetoData.reference}"><output data-game-lambda for="influence-price">${fmt(vetoData.reference)}</output><button type="button" class="quiet-button" data-preference="0">Только деньги</button><button type="button" class="quiet-button" data-preference="1">Исходный случай</button><button type="button" class="quiet-button" data-exact-boundary>Точная граница</button></div>
<div data-game-result>${vetoResultMarkup(initialGame,initialGame,false)}</div><p class="sr-only" role="status" data-game-status></p>
<section data-history-wrap hidden aria-label="Ваши последние попытки"><h4>Ваши попытки</h4><ol class="game-history" data-game-history></ol></section>
<div class="game-footer"><p>Одна опубликованная игра, фиксированные контроль и прогноз. Ваш ход меняет продолжение голосования. Цена влияния меняет оценки всех групп. Единица выигрыша: бюджет проекта; компенсация уже учтена.</p><button class="quiet-button" type="button" data-reset-game>Сбросить попытки</button></div>
${numericalAudit}${source('benchmarks/solver/project-valued-stable-20261212/local-veto.json')}</section>`;
const rules=`<section class="widget" id="rules-figure" aria-labelledby="rules-title"><p class="fig-kicker">04 / Сравните рассчитанные устройства</p><h3 id="rules-title">При каких условиях меняется победитель?</h3><p class="experiment-intro">Выберите два режима и оставьте их рядом. Сравните не только прибавку, но и правило, которое её дало.</p><div class="rules-explorer-top"><div><p class="matrix-caption">Цена смены правил, доля бюджета проекта</p><div class="matrix" role="group" aria-label="Выбор окна оценки и цены переключения"><div></div>${charts.fees.map(fee=>`<div class="col-label">${fee===0?'Бесплатно':`${fee*100}%`}</div>`).join('')}${ruleData.map(row=>`<div class="row-label">${row.h} лет</div>${row.cells.map(cell=>`<button type="button" data-rule-gain="${cell.gainPercent}" data-horizon="${row.h}" data-cost="${cell.fee*100}" aria-pressed="${cell===defaultCell}" aria-label="Окно ${row.h} лет, стоимость ${cell.fee*100} процентов бюджета: преимущество ${cell.displayGain} процента" style="--cell-bg:rgba(206,255,112,${(.035+(maxGain?cell.gainPercent/maxGain:0)*.22).toFixed(3)})">${cell.gainPercent===0?'0':`+${fmt(cell.gainPercent,cell.noise&&!cell.selectedConstant?3:2)}`}%</button>`).join('')}`).join('')}</div></div><div class="rules-selection"><div class="matrix-detail" aria-live="polite"><output data-rule-output>${defaultCell.label}</output><p data-rule-note>${defaultCell.note}</p></div><button class="research-button" type="button" data-pin-rule disabled>Закрепить для сравнения</button><p class="caption">До двух режимов. Третий заменяет самый ранний. Каждый клик выбирает завершённый расчёт.</p></div></div>
<div class="rule-compare-header"><h4>Условия, правило и его эталон</h4><span role="status" data-comparison-count>1 из 2 режимов закреплено</span></div><div class="rule-comparison" data-rule-comparison>${ruleComparisonMarkup([defaultCell])}</div>
<p class="caption">Экономический прогон всегда длится ${charts.simulationYears} лет. В каждой ячейке заново выбраны лучшие общее условное и постоянное правила. Поэтому разница ячеек не равна эффекту одной цены при неизменном правиле. Временное влияние не меняет веса голосов и возвращается автоматически.</p><details><summary>Числа и границы сравнения</summary><table><thead><tr><th>Окно оценки</th>${charts.fees.map(fee=>`<th>${fee*100}%</th>`).join('')}</tr></thead><tbody>${ruleData.map(r=>`<tr><td>${r.h} лет</td>${r.cells.map(cell=>`<td>${cell.gainPercent>0?'+':''}${fmt(cell.gainPercent,3)}%</td>`).join('')}</tr>`).join('')}</tbody></table><p>Окно оценки отсекает дальние поступления и платежи. Нулевой результат означает, что выбрано постоянное правило. ${charts.cells.filter(cell=>cell.noise&&!cell.selectedConstant).map(cell=>`Отличие ${fmt(cell.gainPercent,cell.digits)}% неотличимо от шума расчёта.`).join('')} Сравнивается общий конечный ВВП, а не устойчивое равновесие самостоятельных стран.</p></details>${numericalAudit}${source('benchmarks/solver/project-valued-stable-20261212/README.md','Результаты v9 и анализ чувствительности')}</section>`;
const countries=renderCountriesFigure(charts,'05 / Разные стартовые масштабы');
const escape=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const title=sourceText.match(/^#\s+(.+)$/m)?.[1]??'Демократия против тирании: гонка ИИ';
const tokens=marked.lexer(sourceText,{gfm:true});
const sections=[],appendix=[];let current=null,inAppendix=false;
for(const token of tokens){
  if(token.type==='space'||token.type==='heading'&&token.depth===1)continue;
  if(token.type==='heading'&&token.depth===2){current={title:token.text,tokens:[],used:new Set()};sections.push(current);continue;}
  if(token.type==='heading'&&token.depth===3)inAppendix=true;
  if(inAppendix)appendix.push(token);else if(current)current.tokens.push(token);
}
if(sections.length!==7)throw new Error('Review the editorial scene map: expected seven article sections.');
const cite=html=>html.replace(/\[([1-8])\](?!\()/g,(_,n)=>`<sup><a href="#source-${n}" aria-label="Источник ${n}">${n}</a></sup>`);
const render=token=>cite(marked.parser([token],{gfm:true}));
const take=(section,indices)=>indices.map(index=>{
  const s=sections[section-1],t=s.tokens[index];
  if(!t||s.used.has(index))throw new Error(`Missing or duplicate prose block ${section}:${index}`);
  s.used.add(index);return render(t);
});
const consume=(section,indices)=>{for(const index of indices){const s=sections[section-1];if(!s.tokens[index]||s.used.has(index))throw new Error(`Duplicate chart source ${section}:${index}`);s.used.add(index);}};
const figure=name=>{if(!figures[name])throw new Error(`Missing explanatory figure: ${name}`);return figures[name].replaceAll('class="explain-token-row"','class="explain-token-row" data-graphic');};
const scene=(id,blocks,visual,{reverse=false,wide=false,kind='diagram',extra=''}={})=>`<div class="scene${reverse?' scene--reverse':''}${wide?' scene--wide':''} ${extra}" data-scene="${id}"><div class="scene-intro">${blocks[0]??''}</div><div class="scene-visual" data-meaningful-figure="${kind}" data-figure="${kind}">${visual}</div><div class="scene-copy">${blocks.slice(1).join('')}</div></div>`;
const widget=(name,html)=>html.replace('class="widget"',`class="widget widget--${name}"`);
const simpleFigure=(name,title,content,note='')=>`<figure class="mechanism-figure" aria-labelledby="${name}-title"><figcaption><p class="figure-label">Механизм</p><h3 id="${name}-title">${title}</h3></figcaption>${content}${note?`<p class="figure-note">${note}</p>`:''}</figure>`;
const rulesLens=simpleFigure('rules-lens','Что именно меняет правило',`<div class="mechanism-ledger"><div><span class="ledger-mark">6/10</span><section><strong>Порог голосования</strong><p>Определяет, без чьих голосов можно обойтись.</p></section></div><div><span class="ledger-mark">А</span><section><strong>Временное исполнение</strong><p>Закрепляет часть влияния за координатором на один период. Веса голосов прежние.</p></section></div><div><span class="ledger-mark">₽</span><section><strong>Компенсация</strong><p>Передаёт деньги держателю, который уступает контроль. Общую выгоду и личную оценку нужно считать отдельно.</p></section></div><div><span class="ledger-mark">↻</span><section><strong>Следующие права</strong><p>Передача 5/3/2 → 4/4/2 меняет, кому понадобится чьё согласие в следующий раз.</p></section></div></div><table class="version-comparison"><tbody><tr><th>v8</th><td>Постоянные правила выигрывали в проверенных случаях.</td></tr><tr><th>v9</th><td>Условные правила выигрывают в части проверенных условий.</td></tr></tbody></table>`,'Постановки различаются несколькими допущениями. Это сравнение результатов, а не отдельная оценка эффекта каждого изменения.');
const agreement=simpleFigure('agreement','Лучшее вместе ≠ устойчивое для каждого',`<div class="agreement-diagram" role="img" aria-label="Максимальный совместный ВВП и отсутствие выгодного одностороннего отклонения являются разными условиями"><div class="agreement-objective"><span class="math-symbol">max Σ</span><strong>Общий ВВП</strong><small>Что оптимизирует поиск</small></div><span class="not-equal">≠</span><div class="agreement-objective purple"><span class="choice-fork"><i></i><i></i><i></i></span><strong>Нет выгодного отклонения</strong><small>Что проверяет равновесие</small></div></div><svg class="mechanism-svg deviation-svg" viewBox="0 0 560 155" role="img" aria-label="При проверке одна страна меняет стратегию, а стратегии двух остальных стран сохраняются"><circle class="diagram-core" cx="93" cy="55" r="26"/><text class="diagram-label" x="93" y="62" text-anchor="middle">1</text><path class="objective-arrow green" d="M63 37A36 36 0 1 1 63 77m0-14v14h14"/><circle class="fixed-country" cx="305" cy="55" r="26"/><circle class="fixed-country" cx="442" cy="55" r="26"/><text class="diagram-label" x="305" y="62" text-anchor="middle">2</text><text class="diagram-label" x="442" y="62" text-anchor="middle">3</text><path class="diagram-link" d="M279 98H468M374 98v10"/><text class="diagram-small" x="93" y="128" text-anchor="middle">Меняет стратегию</text><text class="diagram-small" x="374" y="128" text-anchor="middle">Стратегии фиксированы</text></svg><div class="validation-lines"><p><span class="validation-mark negative">↗</span>Есть выгодное одностороннее отклонение<span>Кандидат не выдержал эту проверку</span></p><p><span class="validation-mark positive">✓</span>Выгодное отклонение не найдено<span>Проверка пройдена в пределах её точности</span></p></div>`,'Сравнение с общим оптимумом и проверка самостоятельного поведения отвечают на разные вопросы.');
const countryScope=simpleFigure('country-scope','Что позволяет сравнить этот прогон',`<table class="scope-table"><thead><tr><th>Вопрос</th><th>Что известно</th></tr></thead><tbody><tr><th>С чего начали?</th><td>Заданы стартовые масштабы экономики США, Китая и России.</td></tr><tr><th>Как выросли?</th><td>Есть рассчитанные множители относительно собственного старта.</td></tr><tr><th>Кто держит власть?</th><td>Группы условные. Реальные держатели ресурсов и их права вето не измерены.</td></tr><tr><th>Какой строй победил?</th><td>Из этого сравнения такой вывод получить нельзя.</td></tr></tbody></table>`,'Для сравнения политических устройств нужны сети контроля, правила решений и надёжность обязательств. Название страны этих данных не добавляет.');
const leaderObjectives=simpleFigure('leader-objectives','Один проект, три вопроса руководителя',`<div class="project-premise"><span>Условный проект из текста</span><strong>Выпуск растёт. Контроль переходит от А к Б.</strong></div><div class="objective-checks"><div class="objective-check"><span>↑</span><section><strong>Станет ли больше выпуска?</strong><p>Да, это условие данного примера.</p></section></div><div class="objective-check"><span>?</span><section><strong>Станет ли страна сильнее соперника?</strong><p>Зависит от того, что делает соперник и какие ресурсы доступны обоим.</p></section></div><div class="objective-check"><span>А→Б</span><section><strong>Укрепится ли опора руководителя?</strong><p>Зависит от того, на какую группу он опирается и какие обязательства сохранятся после передачи.</p></section></div></div>`,'Рациональность объясняет возможный мотив. Связи конкретного руководителя и причины конкретного провала требуют проверки.');
const institutionTest=simpleFigure('next-turn','Что проверять после первого успеха',`<svg class="mechanism-svg next-turn-svg" viewBox="0 0 580 390" role="img" aria-label="В обеих ветвях те же три группы. Вертикаль проверяется на возможность исправить центр, горизонталь на возможность снова договориться. Результат следующего проекта остаётся неизвестным."><path class="diagram-link" d="M290 65V105H140V145M290 105H440V145M140 230V280H290V325M440 230V280H290"/><rect class="diagram-soft" x="130" y="16" width="320" height="50" rx="25"/><text class="diagram-label" x="290" y="48" text-anchor="middle">Первый проект меняет власть</text><g class="test-branch"><circle cx="140" cy="187" r="58"/><circle cx="140" cy="167" r="8"/><path d="M140 176V194M110 206L140 190L170 206"/><circle cx="110" cy="206" r="6"/><circle cx="170" cy="206" r="6"/><text class="diagram-small" x="140" y="269" text-anchor="middle">Можно исправить центр?</text></g><g class="test-branch purple"><circle cx="440" cy="187" r="58"/><path d="M440 161L412 207L468 207Z"/><circle cx="440" cy="161" r="8"/><circle cx="412" cy="207" r="6"/><circle cx="468" cy="207" r="6"/><text class="diagram-small" x="440" y="269" text-anchor="middle">Можно снова договориться?</text></g><rect class="diagram-soft" x="160" y="324" width="260" height="52" rx="26"/><text class="diagram-label" x="290" y="357" text-anchor="middle">Следующий проект пройдёт?</text></svg>`,'Одинаковый состав участников, разные препятствия. Сопротивление возврату полномочий и скорость окостенения ещё предстоит рассчитать.');
const executionChain=`<figure class="inline-mechanism" data-meaningful-figure="execution-chain"><svg viewBox="0 0 450 175" role="img" aria-label="Подпись, бюджетные расходы и работающая мощность являются разными измеряемыми результатами"><g class="execution-doc"><path d="M39 32h50v66H39Z"/><path d="M49 46h29M49 58h25M49 70h15M64 82l6 6 13-16"/></g><path class="execution-link" d="M108 66h48m-8-6 8 6-8 6"/><g class="execution-money"><rect x="192" y="41" width="60" height="42" rx="3"/><path d="M185 51v39h57"/><circle cx="222" cy="62" r="11"/></g><path class="execution-link" d="M275 66h48m-8-6 8 6-8 6"/><g class="execution-power"><path d="M354 88V49h20V31h20v57M354 58h-12v30h64M361 61h6M361 73h6M381 43h6M381 57h6M381 71h6"/></g><text x="64" y="130" text-anchor="middle">Подпись</text><text x="221" y="130" text-anchor="middle">Расходы</text><text x="374" y="130" text-anchor="middle">Мощность</text><text class="execution-caption" x="225" y="164" text-anchor="middle">Каждый переход может не состояться</text></svg></figure>`;
const sceneLists=[];
sceneLists[0]=[
 scene('compute-and-execution',take(1,[0,1,2]),figure('strategy'),{kind:'strategy'}),
 scene('two-power-topologies',take(1,[3,4,5]),figure('topologies'),{reverse:true,kind:'topologies'})
];
consume(2,[7]);
const metricBlocks=take(2,[6,8,9]);metricBlocks[1]=`<div class="metrics-implementation">${metricBlocks[1]}${executionChain}</div>`;
sceneLists[1]=[
 scene('physical-bottleneck',take(2,[0,1]),bottleneck,{kind:'resource-experiment',extra:'scene--experience'}),
 scene('resources-and-permissions',take(2,[2,3]),figure('gates'),{reverse:true,kind:'gates'}),
 scene('ai-capability-and-adoption',take(2,[4]),figure('capability'),{kind:'capability'}),
 scene('power-economy-feedback',take(2,[5]),figure('feedback'),{wide:true,kind:'feedback',extra:'scene--ribbon'}),
 scene('measuring-political-will',metricBlocks,figure('dashboard'),{kind:'dashboard',extra:'scene--metrics'})
];
consume(3,[2,6]);
sceneLists[2]=[
 scene('who-holds-veto',take(3,[0,1]),control,{kind:'control-experiment',extra:'scene--experience'}),
 scene('rational-veto',take(3,[3,4,5,7]),widget('veto',veto),{kind:'veto-game',extra:'scene--experience scene--emphasis'}),
 scene('institutional-settings',take(3,[8,9,10,11]),rulesLens,{kind:'institutional-settings'})
];
consume(4,[5,6]);
sceneLists[3]=[
 scene('countries-share-a-market',take(4,[0,1]),figure('coupling'),{reverse:true,kind:'coupling'}),
 scene('temporary-delegation',take(4,[2,3]),delegation,{kind:'delegation'}),
 scene('cost-and-time-horizon',take(4,[4,7,8]),widget('rules',rules),{kind:'rule-comparison',extra:'scene--experience scene--stage'}),
 scene('joint-gain-and-equilibrium',take(4,[9]),agreement,{kind:'equilibrium',wide:true,extra:'scene--ribbon'})
];
consume(5,[2,3]);
sceneLists[4]=[
 scene('normalized-country-comparison',take(5,[0,1,4,5]),widget('countries',countries),{kind:'country-bars'}),
 scene('what-country-labels-do-not-measure',take(5,[6]),countryScope,{reverse:true,kind:'scope',extra:'scene--compact'})
];
sceneLists[5]=[
 scene('leader-and-coalition',take(6,[0,1]),figure('rewiring'),{reverse:true,kind:'rewiring'}),
 scene('leader-objectives',take(6,[2,3,4]),leaderObjectives,{kind:'objectives'})
];
consume(7,[8]);
sceneLists[6]=[
 scene('reform-changes-the-next-reform',take(7,[0,1,2]),renderReformExperiment(),{kind:'reform-experiment',extra:'scene--experience'}),
 scene('next-institutional-test',take(7,[3,4,5,6]),institutionTest,{reverse:true,kind:'institutional-test'}),
 `<div class="closing-argument">${take(7,[7]).join('')}<div class="closing-state" aria-label="После первого передела 5/3/2 становится 4/4/2; решение о следующем переделе ещё впереди"><b>5 / 3 / 2</b><span>→</span><b>4 / 4 / 2</b><span>→</span><b>?</b><small>Те же люди. Другая сила. Следующее решение.</small></div></div>`
];
sections.forEach((s,i)=>{if(s.used.size!==s.tokens.length)throw new Error(`Unplaced article blocks in section ${i+1}: ${s.tokens.map((_,n)=>n).filter(n=>!s.used.has(n))}`);});
const chapterLabels=['Гонка','Модель','Вето','Соперники','Страны','Лидер','Следующий поворот'];
const chapterTags=['Вычисления ещё не результат','Физика встречается с политикой','Общая выгода и личный интерес','Внутреннее решение имеет внешнюю цену','Разные старты, одинаковые предпочтения','Чью власть усиливает этот ИИ','Успех меняет следующий конфликт'];
nav=sections.map((s,i)=>({id:`section-${i+1}`,text:s.title.replace(/^\d+\.\s*/,''),short:chapterLabels[i]}));
let appendixHTML=appendix.map(render).join('');
appendixHTML=appendixHTML.replace(/<h3>Что именно посчитано<\/h3>([\s\S]*?)(?=<h3>Источники)/,'<details class="method-details" id="computed"><summary>Что именно посчитано</summary>$1</details>');
appendixHTML=appendixHTML.replace(/<h3>Источники и воспроизводимость<\/h3>([\s\S]*)$/,(_,rest)=>{let n=0;return `<section class="source-section" id="sources"><h3>Источники и воспроизводимость</h3>${rest.replace(/<li>/g,()=>`<li id="source-${++n}">`)}</section>`;});
const body=sections.map((s,i)=>`<section class="chapter" data-chapter="${i+1}"><header class="chapter-head"><span class="chapter-number" aria-hidden="true">${String(i+1).padStart(2,'0')}</span><div><p class="chapter-tag">${chapterTags[i]}</p><h2 id="section-${i+1}">${s.title.replace(/^\d+\.\s*/,'')}</h2></div></header>${sceneLists[i].join('')}</section>`).join('');
html=`<!doctype html>
<html lang="ru"><head><script data-site-id="10">if(location.hostname==="megamen32.github.io"){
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

</script><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><meta name="description" content="Как устройство власти, интересы групп и повторные перестройки меняют результат гонки ИИ. Интерактивная статья с проверяемыми расчётами."><title>${escape(title)}</title><link rel="stylesheet" href="site.css?v=${revision}"><link rel="stylesheet" href="figures.css?v=${revision}"><link rel="stylesheet" href="experiments.css?v=${revision}"><link rel="stylesheet" href="research.css?v=${revision}"><script type="application/json" id="article-chart-data">${JSON.stringify(charts).replaceAll('<','\\u003c')}</script><script src="site.js?v=${revision}" defer></script><script src="figures.js?v=${revision}" defer></script><script type="module" src="experiments.js?v=${revision}"></script><script type="module" src="research.js?v=${revision}"></script></head><body>
<a href="#article" class="skip">К статье</a><header class="topbar"><div class="topbar-inner"><a class="brand" href="#"><span class="dot"></span>AI RACE<span class="brand-caption"> / ИССЛЕДОВАНИЕ</span></a><nav class="toplinks" aria-label="Ресурсы"><a href="lab/">Лаборатория</a><a href="v10/">Расчёты v10</a><a href="v10/coalition/" aria-label="Лидер и коалиция">Коалиция</a><a class="desktop" href="#computed">Границы модели</a><a href="#sources">Источники</a><a href="https://github.com/megamen32/ai-race">Код ↗</a></nav></div><div class="read-progress" aria-hidden="true"></div></header>
<header class="hero"><div class="hero-copy"><p class="eyebrow">Интеллект · ресурсы · власть</p><h1>${escape(title).replace('кто выиграет','<span>кто выиграет')}</span></h1><div class="hero-meta"><span>Условные модели v7–v9</span><span>60 лет в эксперименте</span></div><a class="hero-start" href="#section-1">Пройти путь от ИИ до власти <span aria-hidden="true">↓</span></a></div>${heroArt}</header>
<nav class="toc chapter-nav" aria-label="Оглавление"><details class="toc-details" id="toc-details" open><summary class="toc-mobile-summary">Оглавление · ${nav.length} разделов</summary><ol>${nav.map((x,i)=>`<li><a href="#${x.id}" title="${escape(x.text)}"><span class="nav-number">${String(i+1).padStart(2,'0')}</span><span>${x.short}</span></a></li>`).join('')}</ol></details></nav>
<main class="article" id="article">${body}<div class="article-appendix">${appendixHTML}</div></main>
<footer class="endnote"><p>AI Race. Открытое исследование политических и экономических механизмов.</p><p><a href="${base}docs/article-v9-stable.md">Текст статьи v9</a> · <a href="./">Новая модель v10</a> · <a href="lab/">Лаборатория</a> · <a href="https://github.com/megamen32/ai-race/releases">Расчёты и архивы</a></p></footer></body></html>`;
articleSummary={widgets:5,scenes:sceneLists.flat().length,model:'v7-v9-stable'};
return {html,nav,articleSummary};
}
await fs.mkdir(path.dirname(output),{recursive:true});await fs.writeFile(output,html);
if(sourceText.includes(COALITION_MARKER)){
  const corrected=await renderV9Article(await fs.readFile(path.join(root,'docs/article-v9-stable.md'),'utf8'));
  await fs.writeFile(path.join(outputDir,'v9.html'),corrected.html);
}
for(const name of ['site.css','site.js','figures.css','figures.js','experiments.css','experiments.js','research.css','research.js','research-view.mjs','coalition-article.css','coalition-article.js','coalition-article-view.mjs'])await fs.copyFile(path.join(root,'article-site',name),path.join(path.dirname(output),name));
// Build the research laboratory alongside the article, preserving its source data.
const labSource=path.join(root,'site'),labOutput=path.join(outputDir,'lab');
await fs.cp(labSource,labOutput,{recursive:true});
const labIndex=path.join(labOutput,'index.html');
const labHtml=await fs.readFile(labIndex,'utf8');
const labNav='<nav aria-label="Разделы исследования">';
if(!labHtml.includes(labNav))throw new Error('The laboratory navigation changed; review its article return link.');
await fs.writeFile(labIndex,labHtml.replace(labNav,labNav+'<a href="../" data-article-link>Статья</a><a href="../v10/" data-v10-link>Расчёты v10</a>'));
const v10Output=path.join(outputDir,'v10');
await fs.cp(path.join(root,'v10-site'),v10Output,{recursive:true});
// A versioned module entry does not version its relative imports or data URLs.
// Rewrite only copied browser output: source modules must remain Node-importable.
const versionedDependencies=new Map();
function versionLocalAsset(reference,fromFile){
  if(/^(?:[a-z][a-z\d+.-]*:|\/|#)/i.test(reference))return reference;
  const hashAt=reference.indexOf('#'),hash=hashAt<0?'':reference.slice(hashAt);
  const withoutHash=hashAt<0?reference:reference.slice(0,hashAt);
  const queryAt=withoutHash.indexOf('?');
  const pathname=queryAt<0?withoutHash:withoutHash.slice(0,queryAt);
  if(!/\.(?:m?js|css|json)$/i.test(pathname))return reference;
  const target=path.resolve(path.dirname(fromFile),pathname);
  if(!target.startsWith(outputDir+path.sep))throw new Error(`Browser dependency escapes build output: ${reference}`);
  versionedDependencies.set(target,reference);
  const query=new URLSearchParams(queryAt<0?'':withoutHash.slice(queryAt+1));
  query.set('v',revision);
  return `${pathname}?${query}${hash}`;
}
function pinV10EvidenceLink(reference,fromFile){
  if(!fromFile.startsWith(v10Output+path.sep))return reference;
  return reference.replace(/^(https:\/\/github\.com\/megamen32\/ai-race\/(?:blob|tree)\/)main(?=\/|[?#]|$)/,(_,prefix)=>prefix+revision);
}
async function versionBrowserOutput(directory){
  const entries=await fs.readdir(directory,{withFileTypes:true});
  for(const entry of entries){
    const file=path.join(directory,entry.name);
    if(entry.isDirectory()){await versionBrowserOutput(file);continue;}
    if(!entry.isFile()||! /\.(?:html|m?js)$/.test(entry.name))continue;
    const original=await fs.readFile(file,'utf8');
    let built=original;
    if(entry.name.endsWith('.html')){
      // Copied v10 evidence may exist only on the preview revision before merge.
      built=built.replace(/(\b(?:src|href)\s*=\s*)(['"])([^'"\s]+)\2/g,(_,prefix,quote,reference)=>`${prefix}${quote}${versionLocalAsset(pinV10EvidenceLink(reference,file),file)}${quote}`);
    }else{
      // Static import/re-export (including multiline named imports), literal
      // dynamic import, and the actual fetch/new URL forms used by the lab.
      built=built.replace(/(\b(?:import|export)\s+(?:[^;'"`]*?\bfrom\s*)?)(['"])(\.{1,2}\/[^'"\s]+)\2/g,(_,prefix,quote,reference)=>`${prefix}${quote}${versionLocalAsset(reference,file)}${quote}`);
      built=built.replace(/(\b(?:import|fetch)\s*\(\s*)(['"])(\.{1,2}\/[^'"\s]+)\2/g,(_,prefix,quote,reference)=>`${prefix}${quote}${versionLocalAsset(reference,file)}${quote}`);
      built=built.replace(/(\bnew\s+URL\s*\(\s*)(['"])(\.{1,2}\/[^'"\s]+)\2(\s*,\s*import\.meta\.url\s*\))/g,(_,prefix,quote,reference,suffix)=>`${prefix}${quote}${versionLocalAsset(reference,file)}${quote}${suffix}`);
    }
    if(built!==original)await fs.writeFile(file,built);
  }
}
await versionBrowserOutput(outputDir);
for(const [target,reference] of versionedDependencies){
  if(!(await fs.stat(target).catch(()=>null))?.isFile())throw new Error(`Missing browser dependency in build output: ${reference}`);
}
console.log(JSON.stringify({output,lab:labOutput,bytes:Buffer.byteLength(html),sections:nav.length,...articleSummary,versionedDependencies:versionedDependencies.size,article:articlePath}));
