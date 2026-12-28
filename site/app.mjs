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
const exactGainText = (exact, approximate) => {
  const numerator = BigInt(exact.numerator);
  const denominator = BigInt(exact.denominator);
  if (numerator === 0n) return '0';
  const magnitude = numerator < 0n ? -numerator : numerator;
  if (magnitude * 1000n < denominator) return numerator < 0n ? '−0,000…' : '+0,000…';
  return signed(approximate);
};
const groups = ['A', 'B', 'C'];
const state = {
  quorum: 6, votes: [false, true, true], controlHistory: [],
  resourceHistory: [],
  influence: 1, exactInfluence: false, firstAction: null, finance: 'executed',
  research: 1.5, thresholdHorizon: 6, thresholdOffset: -1,
  thresholdPins: [], horizon: 12, fee: 0, rulePins: [], vetoPin: null,
  risk: 'all',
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
  $('hero-public').textContent = signed(game.nationalGains[mode]);
  $('hero-private').textContent = signed(game.privateGains[mode][0]);
  $('hero-caption').textContent = 'Один проект, два расчёта. Компенсация уже учтена: при цене влияния 1 потеря будущей власти для A всё равно дороже.';
}

const years = value => value === 24 ? '24 года' : value + ' лет';
const vetoNames = units => {
  const players = vetoPlayers(units, state.quorum);
  return players.length ? players.map(i => groups[i]).join(' и ') : 'Ни у кого';
};

function currentUnits() {
  const a = Number($('control-a').value);
  const b = Math.min(Number($('control-b').value), 9 - a);
  return [a, b, 10 - a - b];
}

function setUnits(units) {
  $('control-a').value = units[0];
  $('control-b').max = 9 - units[0];
  $('control-b').value = units[1];
}

function coalitions(units, quorum) {
  return Array.from({length: 7}, (_, index) => index + 1).filter(mask => {
    const sum = units.reduce((value, weight, player) => value + ((mask & (1 << player)) ? weight : 0), 0);
    return sum >= quorum && units.every((weight, player) => !(mask & (1 << player)) || sum - weight < quorum);
  }).map(mask => groups.filter((_, player) => mask & (1 << player)).join(' + '));
}

function controlCard(title, units, className = '') {
  const card = element('div', 'control-state-card ' + className);
  card.append(element('p', 'micro-label', title), element('strong', 'control-units', units.join(' / ')));
  const strip = element('div', 'unit-strip');
  strip.setAttribute('aria-label', groups.map((group, i) => group + ': ' + units[i]).join(', '));
  units.forEach((value, i) => {
    for (let n = 0; n < value; n++) strip.append(element('i', 'group-' + groups[i].toLowerCase()));
  });
  const veto = vetoNames(units);
  card.append(strip, element('p', 'rights-label', 'Вето: ' + veto),
    element('p', 'coalition-list', 'Достаточные коалиции: ' + coalitions(units, state.quorum).join(' · ')));
  return card;
}

function resources() {
  const values = Object.fromEntries(['money', 'chips', 'power'].map(id => [id, Number($(id).value)]));
  const result = bottleneck(values.money, values.chips, values.power);
  for (const [id, value] of Object.entries(values)) $(id + '-value').textContent = number(value, 0);
  $('resource-title-capacity').textContent = number(result.capacity, 0);
  $('resource-title-budget').textContent = number(values.money, 0);
  const labels = {money: 'деньги', chips: 'чипы', power: 'электричество'};
  const binding = result.limiting.map(id => labels[id]).join(', ');
  const spent = values.money - 10 + values.chips - 8 + values.power - 3;
  const remaining = 4 - spent;
  $('resource-summary').textContent = result.capacity >= 6
    ? 'Цель достигнута: ' + result.capacity + ' центров вместо 3. Осталось жетонов: ' + remaining + '.'
    : 'Работает ' + result.capacity + ' вместо 3. Ограничение: ' + binding + '. ' +
      (remaining ? 'Осталось ' + remaining + ' жетонов. Цель: 6 центров.' : 'Жетоны закончились. Отмените шаг и перераспределите вложение.');
  $('resource-remaining').textContent = remaining;
  ['more-money', 'more-chips', 'fix-bottleneck'].forEach(id => { $(id).disabled = remaining === 0; });
  $('resource-undo').disabled = state.resourceHistory.length === 0;
  $('resource-action-note').textContent = state.resourceHistory.length
    ? 'Потрачено ' + spent + ' из 4. Добавлено: деньги +' + (values.money - 10) + ', чипы +' + (values.chips - 8) +
      ', энергия +' + (values.power - 3) + '. Мощность выросла на ' + (result.capacity - 3) + '.'
    : 'Каждый жетон добавляет один комплект выбранного ресурса. Начало: 10 / 8 / 3.';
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
  const recipient = Number($('recipient').value);
  const transfer = transferControl(units, donor, recipient);
  $('hhi-before').textContent = number(transfer.beforeHhi, 2);
  $('hhi-after').textContent = number(transfer.afterHhi, 2);
  $('veto-rights').textContent = (veto.length
    ? 'Без согласия ' + (veto.length === 1 ? 'группы ' : 'групп ') + veto.map(i => groups[i]).join(', ') +
      ' решения не проходят.'
    : 'Единоличного вето нет. Чтобы остановить проект, нужна коалиция.') + ' ' +
    (transfer.changed
      ? 'Передача одной единицы: ' + units.join('/') + ' → ' + transfer.units.join('/') + '.'
      : donor === recipient ? 'Для передачи нужны разные группы.'
        : 'Передача недоступна: у каждой группы должна остаться хотя бы одна единица.');
  const beforeVeto = vetoPlayers(units, state.quorum);
  const afterVeto = vetoPlayers(transfer.units, state.quorum);
  const gained = afterVeto.filter(player => !beforeVeto.includes(player));
  const lost = beforeVeto.filter(player => !afterVeto.includes(player));
  const effect = donor === recipient ? 'Выберите разные группы.'
    : !transfer.changed ? 'У отдающей группы должна остаться хотя бы одна единица.'
    : gained.length ? 'Новое право вето получает ' + gained.map(i => groups[i]).join(', ') + '.'
    : lost.length ? 'Право вето теряет ' + lost.map(i => groups[i]).join(', ') + '.'
    : 'Веса меняются. Состав обладателей вето остаётся прежним.';
  $('transfer-effect').textContent = effect;
  $('control-transfer-preview').replaceChildren(controlCard('Сейчас', units),
    controlCard('После передачи ' + groups[donor] + ' → ' + groups[recipient], transfer.units, 'preview-state'));
  $('control-baseline').textContent = 'Начальная раскладка 5 / 3 / 2. При пороге ' + state.quorum +
    ' вето: ' + vetoNames([5, 3, 2]) + '. После ваших действий: ' + units.join(' / ') + '.';
  $('apply-transfer').disabled = donor === recipient || !transfer.changed || decision.outcome !== 0;
  $('apply-transfer').textContent = decision.outcome === 0 ? 'Исполнить принятый передел' : 'Сначала соберите коалицию';
  $('undo-transfer').disabled = state.controlHistory.length === 0;
  $('control-history').replaceChildren(...state.controlHistory.map((step, index) =>
    element('li', '', (index + 1) + '. ' + groups[step.donor] + ' → ' + groups[step.recipient] + ': ' +
      step.units.join('/') + ' → ' + step.after.join('/') + ' · порог ' + step.quorum)));
  $('control-history-label').hidden = state.controlHistory.length === 0;
  setPressed('[data-quorum]', 'quorum', state.quorum);
}

function veto() {
  const optimum = localVeto(data, state.influence);
  const game = state.firstAction === null ? optimum : localVeto(data, state.influence, {firstAction: state.firstAction});
  const mode = data.veto.public_best_mode;
  const publicGain = game.nationalGains[mode];
  const privateGain = game.privateGains[mode][0];
  const atZero = localVeto(data, 0).privateGains[mode][0];
  const atOne = localVeto(data, 1).privateGains[mode][0];
  const vetoFormula = $('veto-formula');
  if (vetoFormula) vetoFormula.textContent = 'выигрыш ≈ ' + number(atZero, 3) +
    (atOne >= atZero ? ' + ' : ' − ') + number(Math.abs(atOne - atZero), 3) + ' × цена влияния';
  $('influence-value').textContent = number(game.lambda, state.exactInfluence ? 6 : 3) +
    (state.exactInfluence ? '… · точная граница' : '');
  $('influence').setAttribute('aria-valuetext', number(game.lambda, 6) +
    (state.exactInfluence ? ', точная граница отказа' : ''));
  $('public-gain').textContent = signed(publicGain);
  const privateExact = game.exactPrivateGains[mode][0];
  $('private-gain').textContent = exactGainText(privateExact, privateGain);
  $('private-gain').classList.toggle('negative', BigInt(privateExact.numerator) < 0n);
  $('private-gain').classList.toggle('positive', BigInt(privateExact.numerator) >= 0n);
  const paused = game.outcome === 3;
  const decision = $('veto-decision');
  decision.replaceChildren(
    element('span', 'decision-kicker', 'Решение игры'),
    element('strong', paused ? 'negative' : 'positive', paused ? 'Проект остановлен' : data.metadata.modeLabels[game.outcome]),
    element('span', '', state.firstAction !== null
      ? 'Первый голос выбрали вы. Остальные группы учитывают продолжение игры.'
      : paused ? 'Группа A сохраняет контроль. Остальным не хватает голосов.'
        : state.exactInfluence ? 'Для группы A исходы равноценны. По правилу модели выбирается исполнение с компенсацией.'
          : 'Показан исход при самостоятельном стратегическом выборе всех групп.'),
  );
  $('veto-ballot-detail').textContent = 'Голоса по порядку: ' +
    game.votes.map((vote, i) => groups[i] + ': ' + data.metadata.modeLabels[vote].toLowerCase()).join('; ') + '.';
  const order = game.speakingOrder || data.veto.speaking_order || data.veto.speakingOrder || [0, 1, 2];
  $('veto-vote-trace').replaceChildren(...order.map((player, index) => {
    const step = element('div', 'vote-step');
    step.dataset.player = String(player);
    step.append(element('span', 'micro-label', 'Ход ' + (index + 1) + ' · ' + (state.firstAction !== null && index === 0 ? 'ваш голос' : 'выбор группы')),
      element('strong', '', 'Группа ' + groups[player]),
      element('span', 'vote-action', data.metadata.modeLabels[game.votes[player]]),
      element('small', '', data.veto.control[player] + ' голосов'));
    return step;
  }));
  const player = optimum.firstPlayer ?? order[0];
  const chosenGain = game.privateGains[game.outcome][player];
  const optimalGain = optimum.privateGains[optimum.outcome][player];
  const chosenExact = game.exactPrivateGains[game.outcome][player];
  const optimalExact = optimum.exactPrivateGains[optimum.outcome][player];
  const lossNumerator = BigInt(optimalExact.numerator) * BigInt(chosenExact.denominator)
    - BigInt(chosenExact.numerator) * BigInt(optimalExact.denominator);
  const lossDenominator = BigInt(optimalExact.denominator) * BigInt(chosenExact.denominator);
  const lossText = lossNumerator > 0n
    ? lossNumerator * 1000n < lossDenominator ? 'Потеря меньше 0,001 бюджета проекта.'
      : 'Цена отклонения: ' + number(Number(lossNumerator) / Number(lossDenominator), 3) + ' бюджета проекта.'
    : lossNumerator === 0n ? 'Ваш ход достигает того же выигрыша для A.' : 'Ваш ход даёт другой выигрыш для A.';
  $('veto-choice-result').textContent = state.firstAction === null
    ? 'Самостоятельный выбор A: ' + data.metadata.modeLabels[optimum.votes[player]].toLowerCase() +
      '. Выберите первый голос и проверьте ответ остальных.'
    : 'Выигрыш A при вашем ходе: ' + exactGainText(chosenExact, chosenGain) + '. При оптимальном ходе: ' + exactGainText(optimalExact, optimalGain) +
      '. ' + lossText;
  all('[data-first-action]').forEach(button => button.setAttribute('aria-pressed',
    String(state.firstAction !== null && Number(button.dataset.firstAction) === state.firstAction)));
  $('veto-optimal').setAttribute('aria-pressed', String(state.firstAction === null));
  const money = optimum.moneyGains || localVeto(data, 0).privateGains;
  const tbody = $('veto-payoffs');
  tbody.replaceChildren(...game.privateGains.map((gains, outcome) => {
    const row = element('tr', outcome === game.outcome ? 'selected-outcome' : '');
    const head = element('th', '', data.metadata.modeLabels[outcome]);
    head.scope = 'row';
    if (outcome === game.outcome) head.append(element('small', 'outcome-badge', 'Итог голосования'));
    row.append(head);
    gains.forEach((gain, player) => {
      const field = element('td');
      const controlPart = gain - money[outcome][player];
      const exact = game.exactPrivateGains[outcome][player];
      const numerator = BigInt(exact.numerator);
      field.append(element('strong', numerator < 0n ? 'negative' : numerator > 0n ? 'positive' : '', exactGainText(exact, gain)),
        element('small', '', 'Деньги ' + signed(money[outcome][player]) + ' · контроль ' + signed(controlPart)));
      row.append(field);
    });
    row.append(element('td', game.nationalGains[outcome] < 0 ? 'negative' : 'positive', signed(game.nationalGains[outcome])));
    return row;
  }));
  const pin = $('veto-pinned');
  pin.hidden = state.vetoPin === null;
  if (state.vetoPin !== null) {
    const saved = state.vetoPin.firstAction === null ? localVeto(data, state.vetoPin.influence)
      : localVeto(data, state.vetoPin.influence, {firstAction: state.vetoPin.firstAction});
    pin.replaceChildren(element('p', 'micro-label', 'Закреплённый случай'),
      element('strong', '', 'Цена влияния ' + number(saved.lambda, 6) + ': ' + data.metadata.modeLabels[saved.outcome]),
      element('p', '', 'A: ' + exactGainText(saved.exactPrivateGains[saved.outcome][player], saved.privateGains[saved.outcome][player]) +
        ' · сейчас: ' + exactGainText(chosenExact, chosenGain)),
      element('p', 'panel-caption', 'Голоса: ' + saved.votes.map((vote, i) => groups[i] + ' → ' + data.metadata.modeLabels[vote]).join('; ')));
  }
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
  $('finance-branches').replaceChildren(...[
    ['executed', 'Исполнили'], ['failed', 'Согласились, сорвали'], ['pause', 'Пауза'],
  ].map(([outcome, title]) => {
    const branch = budgetFlow({gdp: values.gdp, fundShare: values['fund-share'] / 100,
      creditRatio: values.credit / 100, debtServiceRatio: values['debt-service'] / 100,
      overheadRatio: 0.05, compensationRatio: values.compensation / 100, outcome});
    const card = element('div', 'finance-branch' + (outcome === state.finance ? ' active-branch' : ''));
    card.append(element('h4', '', title), element('strong', 'positive', number(branch.J, 1)),
      element('p', '', 'Продуктивные вложения'),
      element('p', 'panel-caption', 'Кредит ' + number(branch.credit, 1) + ' · расходы ' + number(branch.overhead, 1) +
        ' · компенсация ' + number(branch.compensation, 1) + ' · возврат ' + number(branch.refund, 1)));
    return card;
  }));
}

function technology() {
  const result = frontier(state.research, data.technology.jumps);
  $('research').value = String(state.research);
  $('research-value').textContent = number(state.research, 3);
  $('research').setAttribute('aria-valuetext', number(state.research, 6) + ' в единицах масштаба исследований');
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
    row.horizon === state.thresholdHorizon && row.offset === state.thresholdOffset);
  const withValue = rows.find(row => row.environment === 'base').value;
  const withoutValue = rows.find(row => row.environment === 'no_jumps').value;
  thresholdChart($('threshold-chart'), {withValue, withoutValue, horizon: state.thresholdHorizon});
  $('threshold-explanation').textContent = 'Чистая ценность проекта за ' + years(state.thresholdHorizon) +
    ', в годовых фондах: ' + signed(withoutValue, 2) + ' без скачков и ' + signed(withValue, 2) +
    ' со скачками. ' + (withoutValue < 0 && withValue >= 0
      ? 'Наличие технологического скачка меняет знак отдачи.'
      : withoutValue >= 0 && withValue >= 0 ? 'Оба варианта дают положительную отдачу.'
        : 'Знак и величина отдачи относятся к этому сохранённому случаю.');
  $('threshold-distance').textContent = 'До первого порога: ' + number(-state.thresholdOffset, 6) +
    ' модельных единиц исследований. Запас: ' + number(rows[0].research, 6) + '.';
  $('threshold-offset').value = String(state.thresholdOffset);
  $('threshold-pin').disabled = state.thresholdPins.some(pin => pin.horizon === state.thresholdHorizon && pin.offset === state.thresholdOffset)
    || state.thresholdPins.length >= 2;
  const table = $('threshold-all-cases');
  table.replaceChildren(...data.threshold.offsets.map(offset => {
    const same = data.threshold.rows.filter(row => row.horizon === state.thresholdHorizon && row.offset === offset);
    const withRow = same.find(row => row.environment === 'base');
    const withoutRow = same.find(row => row.environment === 'no_jumps');
    const tr = element('tr', offset === state.thresholdOffset ? 'selected-outcome' : '');
    const name = element('th', '', number(-offset, 6)); name.scope = 'row';
    tr.append(name, element('td', withRow.value >= 0 ? 'positive' : 'negative', signed(withRow.value, 3)),
      element('td', withoutRow.value >= 0 ? 'positive' : 'negative', signed(withoutRow.value, 3)));
    return tr;
  }));
  $('threshold-pins').replaceChildren(...state.thresholdPins.map((pin, index) => {
    const rows = data.threshold.rows.filter(row => row.horizon === pin.horizon && row.offset === pin.offset);
    const withValue = rows.find(row => row.environment === 'base').value;
    const withoutValue = rows.find(row => row.environment === 'no_jumps').value;
    const card = element('article', 'comparison-case');
    card.append(element('p', 'micro-label', 'Случай ' + (index + 1)),
      element('h4', '', years(pin.horizon) + ' · до порога ' + number(-pin.offset, 6)),
      element('p', 'comparison-main', 'Со скачками ' + signed(withValue, 3)),
      element('p', '', 'Без скачков ' + signed(withoutValue, 3)));
    const remove = element('button', 'text-button', 'Убрать случай ' + (index + 1)); remove.type = 'button';
    remove.addEventListener('click', () => { state.thresholdPins.splice(index, 1); threshold(); });
    card.append(remove); return card;
  }));
  $('threshold-compare-hint').textContent = state.thresholdPins.length === 2
    ? 'Оба случая остаются на экране. Можно сравнить горизонт при одинаковом расстоянии или расстояние при одинаковом горизонте.'
    : 'Закрепите до двух рассчитанных случаев, чтобы сравнить их при неизменных ресурсах.';
  setPressed('[data-horizon]', 'horizon', state.thresholdHorizon);
}

function constitutionText(rule) {
  const authority = rule.authority > 0
    ? 'при центральном исполнении ' + number(rule.authority * 100, 0) + '% влияния закрепляют за координатором, остальное делят между всеми по долям контроля'
    : 'добавочного влияния координатору нет';
  return rule.requiredVotes + ' голосов из 10; ' + authority + '.';
}

function appendRule(container, cell) {
  const rule = cell.bestRule;
  const condition = rule.feature === 'donor_largest' ? 'Уступает крупнейший держатель'
    : rule.feature === 'hhi_reduces' ? 'Контроль рассредоточивается' : rule.label;
  if (cell.selectedConstant) container.append(element('p', '', 'Постоянное правило: ' + constitutionText(rule.off)));
  else container.append(element('p', '', condition + ': ' + constitutionText(rule.on)),
    element('p', 'panel-caption', 'Иначе: ' + constitutionText(rule.off)));
  container.append(element('p', 'comparison-baseline', 'Постоянный эталон: ' + constitutionText(cell.constantRule.off)));
}

function ruleComparisons() {
  const id = state.horizon + ':' + state.fee;
  $('pin-rule').disabled = state.rulePins.includes(id) || state.rulePins.length >= 2;
  $('rule-comparisons').replaceChildren(...state.rulePins.map((key, index) => {
    const [horizon, fee] = key.split(':').map(Number);
    const cell = data.sharedRules.cells.find(item => item.n === 3 && item.horizon === horizon && item.fee === fee);
    const card = element('article', 'comparison-case');
    card.append(element('p', 'micro-label', 'Режим ' + (index + 1)),
      element('h4', '', years(horizon) + ' · цена ' + number(fee * 100, 0) + '%'),
      element('strong', 'comparison-main', signed(cell.gainPercent, 3) + '%'),
      element('p', 'panel-caption', '95% интервал: ' + signed(cell.ciPercent[0], 3) + '% … ' + signed(cell.ciPercent[1], 3) + '%'),
      element('p', '', 'Конечный ВВП: ' + number(cell.candidateMean, 0) + ' · эталон ' + number(cell.baselineMean, 0)),
      element('p', 'panel-caption', data.sharedRules.unit));
    appendRule(card, cell);
    const remove = element('button', 'text-button', 'Убрать режим ' + (index + 1)); remove.type = 'button';
    remove.addEventListener('click', () => { state.rulePins.splice(index, 1); ruleComparisons(); });
    card.append(remove); return card;
  }));
  $('rule-compare-hint').textContent = state.rulePins.length === 2
    ? 'Сравнивайте условия, выбранные правила и их эталоны. В каждой клетке проведён новый поиск: это не эффект одной цены при неизменном правиле.'
    : 'Закрепите два режима из матрицы. У каждого останутся видны правило, постоянный эталон и неопределённость.';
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
  $('selected-baseline').textContent = 'Постоянный эталон: ' + constitutionText(cell.constantRule.off) +
    ' Конечный ВВП ' + number(cell.baselineMean, 0) + '; выбранный вариант ' + number(cell.candidateMean, 0) +
    ' ' + data.sharedRules.unit + '.';
  ruleComparisons();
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
  $('risk-counts').replaceChildren(...[
    ['negative', 'Хуже'], ['positive', 'Лучше'], ['unchanged', 'Без изменений'],
  ].map(([category, label]) => {
    const item = element('div', 'risk-count');
    item.append(element('span', category, label), element('strong', '', number(riskData.counts[category], 0)),
      element('small', '', number(100 * riskData.counts[category] / riskData.paths, 1) + '%'));
    return item;
  }));
}

function metrics() {
  const descriptions = {
    blockedPositive: 'Из всех годовых решений с выгодным предложением в стольких выбрана пауза. Это измерение политического отказа.',
    largestExecuted: 'Из всех проектов, требующих уступки крупнейшего держателя, столько действительно исполнено. Остальные остановлены голосованием или сорваны при исполнении.',
    fundInvested: 'Доля всех доступных средств, которая превратилась в продуктивные вложения. В знаменателе учтены выданные кредиты и платежи по старому долгу.',
  };
  $('metric-cards').replaceChildren(...data.execution.metrics.map(metric => {
    const card = element('article', 'metric-complete');
    const digits = metric.id === 'fundInvested' ? 1 : 0;
    card.append(element('h3', '', metric.label), element('strong', 'large-result', number(metric.percent, 1) + '%'),
      element('p', 'metric-ratio', number(metric.numerator, digits) + ' / ' + number(metric.denominator, digits)),
      element('p', '', descriptions[metric.id]),
      element('p', 'panel-caption', 'Считаем: ' + metric.numeratorMeaning + '. Делим на: ' + metric.denominatorMeaning + '.'),
      element('p', 'panel-caption', metric.unit));
    return card;
  }));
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
  [0, 1, 2, 3].forEach(action => {
    const button = element('button', 'first-action'); button.type = 'button';
    button.dataset.firstAction = String(action);
    button.append(element('span', 'micro-label', 'Голос A'), element('strong', '', data.metadata.modeLabels[action]));
    button.addEventListener('click', () => { state.firstAction = action; veto(); });
    $('veto-first-actions').append(button);
  });
  data.threshold.offsets.forEach(offset => {
    const option = element('option', '', number(-offset, 6) + ' до порога');
    option.value = String(offset); $('threshold-offset').append(option);
  });
}

function connectControls() {
  const addResource = id => {
    const values = ['money', 'chips', 'power'].map(key => Number($(key).value));
    if (values.reduce((sum, value) => sum + value, 0) - 21 >= 4) return;
    state.resourceHistory.push(values);
    $(id).value = Number($(id).value) + 1; resources();
  };
  listen('more-money', 'click', () => addResource('money'));
  listen('more-chips', 'click', () => addResource('chips'));
  listen('fix-bottleneck', 'click', () => addResource('power'));
  listen('resource-undo', 'click', () => {
    const values = state.resourceHistory.pop(); if (!values) return;
    ['money', 'chips', 'power'].forEach((id, i) => { $(id).value = values[i]; }); resources();
  });
  listen('resource-reset', 'click', () => {
    ['money', 'chips', 'power'].forEach((id, i) => { $(id).value = [10, 8, 3][i]; });
    state.resourceHistory = []; resources();
  });
  ['control-a', 'control-b'].forEach(id => listen(id, 'input', () => {
    state.controlHistory = [];
    $('control-notice').textContent = 'Новая начальная раскладка. История предыдущих передач очищена.';
    control();
  }));
  ['donor', 'recipient'].forEach(id => listen(id, 'change', control));
  all('[data-quorum]').forEach(button => button.addEventListener('click', () => {
    state.quorum = Number(button.dataset.quorum); control();
  }));
  listen('apply-transfer', 'click', () => {
    const units = currentUnits();
    const donor = Number($('donor').value), recipient = Number($('recipient').value);
    const transfer = transferControl(units, donor, recipient);
    const decision = weightedDecision(units, state.votes.map(yes => yes ? 0 : 3), state.quorum);
    if (!transfer.changed || decision.outcome !== 0) return;
    state.controlHistory.push({units: [...units], votes: [...state.votes], quorum: state.quorum,
      donor, recipient, after: [...transfer.units]});
    setUnits(transfer.units);
    $('control-notice').textContent = 'Передача исполнена: ' + groups[donor] + ' → ' + groups[recipient] +
      '. Следующий проект использует новые веса ' + transfer.units.join(' / ') + '.';
    control();
  });
  listen('undo-transfer', 'click', () => {
    const previous = state.controlHistory.pop(); if (!previous) return;
    setUnits(previous.units); state.votes = [...previous.votes]; state.quorum = previous.quorum;
    $('donor').value = previous.donor; $('recipient').value = previous.recipient;
    $('control-notice').textContent = 'Последняя передача отменена. Восстановлены ' + previous.units.join(' / ') +
      ', голоса и порог ' + previous.quorum + '.';
    control();
  });
  listen('reset-control', 'click', () => {
    setUnits([5, 3, 2]); state.votes = [false, true, true]; state.quorum = 6; state.controlHistory = [];
    $('donor').value = '0'; $('recipient').value = '1';
    $('control-notice').textContent = 'Начало восстановлено: 5 / 3 / 2, порог 6.'; control();
  });
  listen('influence', 'input', () => {
    state.influence = Number($('influence').value); state.exactInfluence = false; veto();
  });
  listen('exact-threshold', 'click', () => {
    state.influence = localVeto(data, 0).threshold;
    state.exactInfluence = true;
    $('influence').value = String(state.influence.decimal);
    veto();
  });
  listen('veto-optimal', 'click', () => { state.firstAction = null; veto(); });
  listen('veto-pin', 'click', () => {
    state.vetoPin = {influence: typeof state.influence === 'object' ? {...state.influence} : state.influence,
      firstAction: state.firstAction}; veto();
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
  listen('threshold-offset', 'change', () => { state.thresholdOffset = Number($('threshold-offset').value); threshold(); });
  listen('threshold-pin', 'click', () => {
    if (state.thresholdPins.length < 2 && !state.thresholdPins.some(pin => pin.horizon === state.thresholdHorizon && pin.offset === state.thresholdOffset)) {
      state.thresholdPins.push({horizon: state.thresholdHorizon, offset: state.thresholdOffset}); threshold();
    }
  });
  listen('pin-rule', 'click', () => {
    const key = state.horizon + ':' + state.fee;
    if (state.rulePins.length < 2 && !state.rulePins.includes(key)) state.rulePins.push(key);
    ruleComparisons();
  });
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
  const equilibriumStatus = $('equilibrium-status');
  if (equilibriumStatus) equilibriumStatus.textContent = 'Для постоянных правил подтверждено ' +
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
