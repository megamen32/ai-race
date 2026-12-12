import {
  bottleneck, transferControl, vetoPlayers, weightedDecision,
  localVeto, budgetFlow, frontier,
} from './math.mjs';
import {
  resourceChart, vetoChart, frontierChart, thresholdChart,
  intervalChart, financeChart, riskWaffle,
} from './charts.mjs';

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const number = (value, digits = 2) => new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: digits,
}).format(value);
const signed = (value, digits = 3) => (value > 0 ? '+' : '') + number(value, digits);
const groups = ['A', 'B', 'C'];
const state = {
  perspective: 'country', quorum: 6, votes: [false, true, true],
  influence: 1, exactInfluence: false, finance: 'executed',
  research: 1.5, thresholdHorizon: 6, horizon: 12, fee: 0,
  risk: 'all', metric: 'blockedPositive',
};
let data;
let vetoPlot;
let initialized = false;
let loading = false;

function element(tag, className, content) {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (content !== undefined) result.textContent = content;
  return result;
}

function setPressed(selector, attribute, value) {
  for (const button of all(selector)) {
    button.setAttribute('aria-pressed', String(button.dataset[attribute] === String(value)));
  }
}

function listen(id, event, handler) {
  $(id).addEventListener(event, handler);
}

function selectedCell() {
  return data.sharedRules.cells.find(cell =>
    cell.n === 3 && cell.horizon === state.horizon && cell.fee === state.fee);
}

function hero() {
  const game = localVeto(data, 1);
  const mode = data.veto.public_best_mode;
  const country = state.perspective === 'country';
  const gain = country ? game.nationalGains[mode] : game.privateGains[mode][0];
  $('hero-number').textContent = signed(gain);
  $('hero-number').classList.toggle('negative', !country);
  $('hero-number-label').textContent = country
    ? 'бюджета проекта: расчётная выгода страны'
    : 'бюджета проекта: личная оценка с учётом власти';
  $('hero-caption').textContent = country
    ? 'Стране выгодно выполнить проект. Но голоса принадлежат конкретным держателям ресурсов.'
    : 'Компенсация уже учтена. В этом расчёте потеря будущего влияния для держателя всё равно дороже.';
  const bar = $('hero-scale-bar');
  const width = Math.abs(gain) / 0.72 * 75;
  bar.style.width = width + '%';
  bar.style.left = (country ? 20 : 20 - width) + '%';
  bar.style.background = country ? 'var(--lime)' : 'var(--pink)';
  setPressed('[data-perspective]', 'perspective', state.perspective);
}

function resources() {
  const values = Object.fromEntries(['money', 'chips', 'power'].map(id => [id, Number($(id).value)]));
  const result = bottleneck(values.money, values.chips, values.power);
  for (const [id, value] of Object.entries(values)) $(id + '-value').textContent = number(value, 0);
  $('resource-title-capacity').textContent = number(result.capacity, 0);
  $('resource-title-budget').textContent = number(values.money, 0);
  const labels = {money: 'деньги', chips: 'чипы', power: 'электричество'};
  const binding = result.limiting.map(id => labels[id]).join(', ');
  $('resource-summary').textContent = 'Работает ' + result.capacity +
    ' из 20 возможных центров. Ограничение: ' + binding + '.';
  $('more-money').disabled = values.money >= 20;
  $('fix-bottleneck').disabled = result.capacity >= 20;
  resourceChart($('resource-chart'), {...values, capacity: result.capacity});
}

function control() {
  const a = Number($('control-a').value);
  $('control-b').max = String(9 - a);
  const b = Math.min(Number($('control-b').value), 9 - a);
  $('control-b').value = String(b);
  const units = [a, b, 10 - a - b];
  units.forEach((value, i) => { $('control-' + groups[i].toLowerCase() + '-value').textContent = value; });
  const veto = vetoPlayers(units, state.quorum);
  const buttons = all('#coalition-groups button');
  buttons.forEach((button, i) => {
    button.setAttribute('aria-pressed', String(state.votes[i]));
    button.setAttribute('aria-label', 'Группа ' + groups[i] + ', ' + units[i] +
      ' голосов, ' + (state.votes[i] ? 'за проект' : 'против проекта'));
    button.querySelector('.group-count').textContent = units[i];
    button.querySelector('.vote-label').textContent = state.votes[i] ? 'За проект ✓' : 'Против ×';
    button.querySelector('.veto-badge').hidden = !veto.includes(i);
  });
  const decision = weightedDecision(units, state.votes.map(yes => yes ? 0 : 3), state.quorum);
  const support = units.reduce((sum, weight, i) => sum + (state.votes[i] ? weight : 0), 0);
  const meter = $('coalition-meter');
  meter.querySelector('.fill').style.width = (support * 10) + '%';
  meter.querySelector('.fill').style.background = decision.outcome === 0 ? 'var(--lime)' : 'var(--pink)';
  meter.querySelector('.threshold').style.left = 'calc(' + state.quorum * 10 + '% - 2px)';
  meter.querySelector('.threshold-label').style.left = Math.min(state.quorum * 10, 91) + '%';
  meter.querySelector('.threshold-label').textContent = 'Нужно ' + state.quorum;
  $('coalition-result').textContent = support + ' голосов за из 10. ' +
    (decision.outcome === 0 ? 'Коалиция может принять проект.' : 'Проект остановлен. Не хватает ' +
      (state.quorum - support) + ' голосов.');
  const donor = Number($('donor').value);
  let recipient = Number($('recipient').value);
  if (donor === recipient) {
    recipient = (donor + 1) % 3;
    $('recipient').value = String(recipient);
  }
  const transfer = transferControl(units, donor, recipient);
  $('hhi-before').textContent = number(transfer.beforeHhi, 2);
  $('hhi-after').textContent = number(transfer.afterHhi, 2);
  $('veto-rights').textContent = (veto.length
    ? 'Без согласия ' + (veto.length === 1 ? 'группы ' : 'групп ') + veto.map(i => groups[i]).join(', ') +
      ' решения не проходят.'
    : 'Единоличного вето нет. Чтобы остановить проект, нужна коалиция.') + ' ' +
    (transfer.changed
      ? 'Передача одной единицы: ' + units.join('/') + ' → ' + transfer.units.join('/') + '.'
      : 'Передача недоступна: у каждой группы должна остаться хотя бы одна единица.');
  setPressed('[data-quorum]', 'quorum', state.quorum);
}

function veto() {
  const game = localVeto(data, state.influence);
  const mode = data.veto.public_best_mode;
  const publicGain = game.nationalGains[mode];
  const privateGain = game.privateGains[mode][0];
  const atZero = localVeto(data, 0).privateGains[mode][0];
  const atOne = localVeto(data, 1).privateGains[mode][0];
  $('veto-formula').textContent = 'выигрыш ≈ ' + number(atZero, 3) +
    (atOne >= atZero ? ' + ' : ' − ') + number(Math.abs(atOne - atZero), 3) + ' × цена влияния';
  $('influence-value').textContent = number(game.lambda, state.exactInfluence ? 6 : 3) +
    (state.exactInfluence ? '… · точная граница' : '');
  $('influence').setAttribute('aria-valuetext', number(game.lambda, 6) +
    (state.exactInfluence ? ', точная граница отказа' : ''));
  $('public-gain').textContent = signed(publicGain);
  $('private-gain').textContent = signed(privateGain);
  $('private-gain').classList.toggle('negative', privateGain < 0);
  $('private-gain').classList.toggle('positive', privateGain >= 0);
  const paused = game.outcome === 3;
  const decision = $('veto-decision');
  decision.replaceChildren(
    element('span', 'decision-kicker', 'Решение игры'),
    element('strong', paused ? 'negative' : 'positive', paused ? 'Проект остановлен' : 'Проект принят'),
    element('span', '', paused
      ? 'Группа A сохраняет контроль. Остальным не хватает голосов.'
      : state.exactInfluence
        ? 'Для группы A исходы равноценны. По правилу модели выбирается исполнение с компенсацией.'
        : 'Проходит вариант с компенсацией. Выгода перевешивает потерю влияния.'),
  );
  $('veto-ballot-detail').textContent = 'Голоса по порядку: ' +
    game.votes.map((vote, i) => groups[i] + ': ' + data.metadata.modeLabels[vote].toLowerCase()).join('; ') + '.';
  vetoPlot = vetoChart($('veto-chart'), {
    lambda: game.lambda, threshold: game.threshold.decimal,
    publicGain, privateIntercept: atZero, privateSlope: atOne - atZero,
  });
}

function finance() {
  const ids = ['gdp', 'fund-share', 'credit', 'debt-service', 'compensation'];
  const values = Object.fromEntries(ids.map(id => [id, Number($(id).value)]));
  ids.forEach(id => { $(id + '-value').textContent = number(values[id], 1) + (id === 'gdp' ? '' : '%'); });
  const flow = budgetFlow({
    gdp: values.gdp, fundShare: values['fund-share'] / 100,
    creditRatio: values.credit / 100, debtServiceRatio: values['debt-service'] / 100,
    overheadRatio: 0.05, compensationRatio: values.compensation / 100, outcome: state.finance,
  });
  $('budget-available').textContent = number(flow.B, 1);
  $('budget-investment').textContent = number(flow.J, 1);
  $('finance-summary').textContent = state.finance === 'executed'
    ? 'До работы дошло ' + number(100 * flow.J / flow.B, 1) + '% доступного фонда. Компенсация перераспределяет деньги между участниками.'
    : state.finance === 'failed'
      ? 'Вложений нет. На исполнение и компенсацию ушло ' + number(flow.overhead + flow.compensation, 1) +
        ', осталось ' + number(flow.refund, 1) + '. Новый кредит не выдан.'
      : 'Проект отложен. Платежи по старому долгу сохраняются. Остаток ' + number(flow.refund, 1) +
        ' возвращается в экономику.';
  setPressed('[data-finance]', 'finance', state.finance);
  financeChart($('finance-chart'), flow);
}

function technology() {
  const result = frontier(state.research, data.technology.jumps);
  $('research-value').textContent = number(state.research, 3);
  $('frontier-summary').textContent = 'Интеллект: ' + number(result.intelligence, 2) +
    '. Доступная производительность: ×' + number(result.productivity, 2) + '. ' +
    (result.nextThreshold
      ? 'До следующего скачка нужно ещё ' + number(result.nextThreshold.remaining, 3) + ' исследований.'
      : 'Все три заданных порога пройдены.');
  $('next-milestone').disabled = result.nextThreshold === null;
  frontierChart($('frontier-chart'), {researchScaled: state.research, jumps: data.technology.jumps});
}

function threshold() {
  const rows = data.threshold.rows.filter(row =>
    row.horizon === state.thresholdHorizon && row.offset === -1);
  const withValue = rows.find(row => row.environment === 'base').value;
  const withoutValue = rows.find(row => row.environment === 'no_jumps').value;
  thresholdChart($('threshold-chart'), {withValue, withoutValue, horizon: state.thresholdHorizon});
  $('threshold-explanation').textContent = 'Чистая ценность проекта за ' + state.thresholdHorizon +
    ' лет, в годовых фондах: ' + signed(withoutValue, 2) + ' без скачков и ' + signed(withValue, 2) +
    ' со скачками. ' + (withoutValue < 0
      ? 'Технологический порог меняет знак отдачи.'
      : 'Более длинное окно позволяет учесть больше будущей отдачи.');
  setPressed('[data-horizon]', 'horizon', state.thresholdHorizon);
}

function constitutionText(rule) {
  const authority = rule.authority > 0
    ? 'при центральном исполнении ' + number(rule.authority * 100, 0) + '% влияния закрепляют за координатором, остальное делят между всеми по долям контроля'
    : 'добавочного влияния координатору нет';
  return rule.requiredVotes + ' голосов из 10; ' + authority + '.';
}

function results() {
  const cell = selectedCell();
  $('selected-regime').textContent = state.horizon + ' ЛЕТ / ' +
    (state.fee === 0 ? 'БЕСПЛАТНАЯ СМЕНА' : 'ЦЕНА СМЕНЫ ' + number(state.fee * 100, 0) + '%');
  $('rule-gain').replaceChildren(
    document.createTextNode(signed(cell.gainPercent, cell.noise ? 3 : 2)), element('span', '', '%'),
  );
  $('rule-gain-meaning').textContent = cell.selectedConstant
    ? 'поиск выбрал постоянное правило'
    : 'к конечному суммарному ВВП, относительно лучшего постоянного правила';
  const rule = cell.bestRule;
  const description = $('selected-rule');
  if (cell.selectedConstant) {
    description.replaceChildren(
      element('strong', '', 'Одно правило для всех проектов'),
      element('span', '', constitutionText(rule.off)),
    );
  } else {
    const condition = rule.feature === 'donor_largest'
      ? 'Когда уступает крупнейший держатель'
      : rule.feature === 'hhi_reduces'
        ? 'Когда контроль становится менее сосредоточенным'
        : rule.label;
    description.replaceChildren(
      element('strong', '', condition),
      element('span', '', constitutionText(rule.on)),
      element('span', 'rule-detail', 'Для остальных проектов: ' + constitutionText(rule.off)),
    );
  }
  if (rule.on.authority > 0 || rule.off.authority > 0) {
    description.append(element('span', 'rule-detail',
      'Координатор представляет одну из крупнейших групп. Веса при голосовании не меняются. Добавка действует один период; затем правило применяется заново.'));
  }
  $('rule-confidence').textContent = cell.selectedConstant
    ? 'При этих параметрах в заданном классе не выбрана более выгодная адаптация.'
    : 'Примерный 95% интервал: ' + signed(cell.ciPercent[0], 3) + '% … ' +
      signed(cell.ciPercent[1], 3) + '%. ' + (cell.noise
        ? 'Он включает ноль: выигрыш неотличим от случайного шума.'
        : 'Проверка на 4 096 новых историях после выбора правила.');
  all('[data-cell]').forEach(button => button.setAttribute('aria-pressed',
    String(button.dataset.cell === state.horizon + ':' + state.fee)));
  intervalChart($('interval-chart'), cell);
}

function risk() {
  const riskData = data.risk;
  $('risk-mean').replaceChildren(
    document.createTextNode(signed(riskData.meanGainPercent, 2)), element('span', '', '%'),
  );
  const category = state.risk === 'all' ? 'negative' : state.risk;
  const count = riskData.counts[category];
  const words = {negative: 'историй закончились с меньшим ВВП', positive: 'историй закончились с большим ВВП', unchanged: 'историй дали тот же результат'};
  $('risk-detail').replaceChildren(
    element('strong', category === 'positive' ? 'positive' : category === 'negative' ? 'negative' : '',
      number(count, 0) + ' / ' + number(riskData.paths, 0)),
    element('span', '', words[category] + '. Это ' + number(100 * count / riskData.paths, 1) + '% всех пар.'),
  );
  setPressed('[data-risk]', 'risk', state.risk);
  riskWaffle($('risk-waffle'), riskData.counts, state.risk);
}

function metrics() {
  const metric = data.execution.metrics.find(item => item.id === state.metric);
  $('metric-name').textContent = metric.label;
  $('metric-value').replaceChildren(document.createTextNode(number(metric.percent, 1)), element('span', '', '%'));
  $('metric-ratio').textContent = number(metric.numerator, state.metric === 'fundInvested' ? 1 : 0) +
    ' / ' + number(metric.denominator, state.metric === 'fundInvested' ? 1 : 0);
  $('metric-meter').replaceChildren(element('span'));
  $('metric-meter').firstElementChild.style.width = metric.percent + '%';
  const descriptions = {
    blockedPositive: 'Из всех годовых решений с выгодным предложением в стольких выбрана пауза. Это измерение политического отказа.',
    largestExecuted: 'Из всех проектов, требующих уступки крупнейшего держателя, столько действительно исполнено. Остальные остановлены голосованием или сорваны при исполнении.',
    fundInvested: 'Доля всех доступных средств, которая превратилась в продуктивные вложения. В знаменателе учтены выданные кредиты и платежи по старому долгу.',
  };
  $('metric-description').textContent = descriptions[state.metric];
  $('metric-context').textContent = '60 лет × 4 096 историй. Первая модельная страна, начальные параметры США. ' +
    'Окно оценки 6 лет, бесплатная смена правила. ' +
    (state.metric === 'fundInvested' ? 'Суммы за 60 лет в среднем на одну историю, млрд постоянных долларов 2025 года. Процент равен отношению этих сумм.' : 'Группы и доли контроля условные.');
  setPressed('[data-metric]', 'metric', state.metric);
}

function createControls() {
  const coalition = $('coalition-groups');
  groups.forEach((name, i) => {
    const button = element('button', 'coalition-group');
    button.type = 'button';
    button.dataset.group = String(i);
    const title = element('span', 'group-name');
    title.append(document.createTextNode('Группа ' + name), element('span', 'veto-badge', 'ВЕТО'));
    button.append(title, element('span', 'group-count'), element('span', 'vote-label'));
    button.addEventListener('click', () => { state.votes[i] = !state.votes[i]; control(); });
    coalition.append(button);
  });
  $('coalition-meter').append(element('div', 'fill'), element('div', 'threshold'), element('span', 'threshold-label'));
  const grid = $('rule-heatmap');
  grid.append(element('span', 'heat-label', 'Лет'));
  data.sharedRules.fees.forEach(fee => grid.append(element('span', 'heat-label', number(fee * 100, 0) + '%')));
  data.sharedRules.horizons.forEach(horizon => {
    grid.append(element('span', 'heat-row-label', String(horizon)));
    data.sharedRules.fees.forEach(fee => {
      const cell = data.sharedRules.cells.find(item => item.n === 3 && item.horizon === horizon && item.fee === fee);
      const button = element('button', 'heat-cell');
      button.type = 'button';
      button.dataset.cell = horizon + ':' + fee;
      button.style.background = 'rgba(144, 105, 227, ' + (0.12 + Math.max(0, cell.gainPercent) / 9.1 * 0.53) + ')';
      button.append(element('strong', '', signed(cell.gainPercent, cell.noise ? 3 : 2) + '%'),
        element('small', '', cell.selectedConstant ? 'постоянное' : cell.noise ? 'в пределах шума' : 'адаптивное'));
      button.setAttribute('aria-label', horizon + ' лет, цена смены ' + fee * 100 + ' процентов, выигрыш ' +
        number(cell.gainPercent, 3) + ' процента' + (cell.noise ? ', в пределах шума' : ''));
      button.addEventListener('click', () => { state.horizon = horizon; state.fee = fee; results(); });
      grid.append(button);
    });
  });
  data.execution.metrics.forEach(metric => {
    const button = element('button');
    button.type = 'button';
    button.dataset.metric = metric.id;
    button.append(element('span', '', metric.label), element('span', '', number(metric.percent, 1) + '%'));
    button.addEventListener('click', () => { state.metric = metric.id; metrics(); });
    $('metric-selector').append(button);
  });
}

function connectControls() {
  all('[data-perspective]').forEach(button => button.addEventListener('click', () => {
    state.perspective = button.dataset.perspective; hero();
  }));
  ['money', 'chips', 'power'].forEach(id => listen(id, 'input', resources));
  listen('more-money', 'click', () => { $('money').value = Math.min(20, Number($('money').value) + 3); resources(); });
  listen('fix-bottleneck', 'click', () => {
    const values = ['money', 'chips', 'power'].map(id => Number($(id).value));
    const minimum = Math.min(...values);
    const next = Math.min(20, ...values.filter(value => value > minimum), minimum + 3);
    ['money', 'chips', 'power'].forEach((id, i) => { if (values[i] === minimum) $(id).value = next; });
    resources();
  });
  ['control-a', 'control-b'].forEach(id => listen(id, 'input', control));
  ['donor', 'recipient'].forEach(id => listen(id, 'change', control));
  all('[data-quorum]').forEach(button => button.addEventListener('click', () => {
    state.quorum = Number(button.dataset.quorum); control();
  }));
  listen('influence', 'input', () => {
    state.influence = Number($('influence').value); state.exactInfluence = false; veto();
  });
  listen('exact-threshold', 'click', () => {
    state.influence = localVeto(data, 0).threshold;
    state.exactInfluence = true;
    $('influence').value = String(state.influence.decimal);
    veto();
  });
  listen('veto-chart', 'click', event => {
    if (!vetoPlot) return;
    const rect = $('veto-chart').getBoundingClientRect();
    const plot = vetoPlot.plot || vetoPlot;
    const x = event.clientX - rect.left;
    state.influence = Math.round(Math.max(0, Math.min(2, 2 * (x - plot.left) / (plot.right - plot.left))) * 1000) / 1000;
    state.exactInfluence = false;
    $('influence').value = state.influence;
    veto();
  });
  ['gdp', 'fund-share', 'credit', 'debt-service', 'compensation'].forEach(id => listen(id, 'input', finance));
  all('[data-finance]').forEach(button => button.addEventListener('click', () => {
    state.finance = button.dataset.finance; finance();
  }));
  listen('research', 'input', () => { state.research = Number($('research').value); technology(); });
  listen('next-milestone', 'click', () => {
    const next = frontier(state.research, data.technology.jumps).nextThreshold;
    if (next) { state.research = next.researchScaled; $('research').value = state.research; technology(); }
  });
  all('[data-horizon]').forEach(button => button.addEventListener('click', () => {
    state.thresholdHorizon = Number(button.dataset.horizon); threshold();
  }));
  all('[data-risk]').forEach(button => button.addEventListener('click', () => {
    state.risk = button.dataset.risk; risk();
  }));
}

function render() {
  hero(); resources(); control(); veto(); finance(); technology(); threshold(); results(); risk(); metrics();
}

function researchContext() {
  const study = data.metadata.researchSource;
  if (study) {
    all('a[href]').forEach(link => {
      link.href = link.href.replace('benchmarks/solver/project-valued-20261212/', study + '/');
    });
  }
  if (data.metadata.numericalVersion === 'stable-political-decisions') {
    all('[data-research-note]').forEach(note => {
      const link = element('a', '', 'Исправление и проверка воспроизводимости');
      link.href = 'https://github.com/megamen32/ai-race/blob/main/docs/numerical-stability.md';
      note.replaceChildren(document.createTextNode('Политическая игра пересчитана точной арифметикой. ' +
        'Правила заново выбраны на обучающих историях и проверены на независимых. '), link);
    });
  }
  const rows = data.equilibrium.classes;
  const constant = rows.find(row => row.id === 'constant');
  const flexible = rows.filter(row => row.id !== 'constant');
  $('equilibrium-status').textContent = 'Для постоянных правил подтверждено ' +
    constant.confirmed + ' из ' + constant.cases + ' случаев; для расширенных классов — ' +
    flexible.reduce((sum, row) => sum + row.confirmed, 0) + ' из ' +
    flexible.reduce((sum, row) => sum + row.cases, 0) + '.';
}

async function load() {
  if (loading) return;
  loading = true;
  try {
    const response = await fetch(new URL('./data/research.json', import.meta.url));
    if (!response.ok) throw new Error('Research data HTTP ' + response.status);
    data = await response.json();
    researchContext();
    if (!initialized) { createControls(); connectControls(); initialized = true; }
    render();
    document.documentElement.dataset.ready = 'true';
    $('data-error').hidden = true;
  } catch (error) {
    $('data-error').hidden = false;
    console.error('Cannot initialize research site:', error);
  } finally { loading = false; }
}

listen('reload', 'click', load);
let resizeFrame;
window.addEventListener('resize', () => {
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(() => { if (data && initialized) render(); });
});
function readingProgress() {
  const remaining = document.documentElement.scrollHeight - window.innerHeight;
  $('reading-progress').style.width = Math.max(0, Math.min(100, 100 * window.scrollY / remaining)) + '%';
}
window.addEventListener('scroll', readingProgress, {passive: true});
const sectionObserver = new IntersectionObserver(entries => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    all('.topbar nav a').forEach(link => {
      if (link.hash === '#' + entry.target.id) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
  }
}, {rootMargin: '-15% 0px -65% 0px'});
all('section.chapter').forEach(section => sectionObserver.observe(section));
load();
