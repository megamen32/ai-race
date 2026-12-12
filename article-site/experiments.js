import {
  GROUPS, INITIAL_CONTROL, QUORUMS, RESOURCE_INITIAL, RESOURCE_TARGET, RESOURCE_CREDITS,
  REFORM_PROJECTS, coalitionSummary, supportDecision, createResourceState, resourceSummary,
  upgradeResource, setResourceSupport, attemptResourceLaunch, undoResource,
  createControlState, applyControlTransfer, undoControlTransfer,
  createReformState, setReformQuorum, setReformSupport, voteReform, undoReform, reformAttemptSummary,
} from './lab/coalition-state.mjs';
import { transferControl } from './lab/math.mjs';

const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const ru = (n, digits = 0) => n.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const names = players => players.length ? players.map(i => GROUPS[i]).join(' и ') : 'Ни у кого';
const signature = units => units.join('/');
const tokens = units => `<div class="experiment-units" role="img" aria-label="Контроль: ${units.map((n, i) => `${GROUPS[i]} ${n}`).join(', ')}">${units.flatMap((n, i) => Array.from({ length: n }, () => `<span class="experiment-unit group-${i}" aria-hidden="true">${GROUPS[i]}</span>`)).join('')}</div>`;
const quorumButtons = (quorum, locked = false) => `<div class="experiment-quorums" role="group" aria-label="Порог принятия решения">${QUORUMS.map(q => `<button type="button" data-action="quorum" data-value="${q}" data-focus="quorum-${q}" aria-pressed="${q === quorum}" ${locked ? 'disabled' : ''}>${q === 10 ? 'Все 10' : `${q} из 10`}</button>`).join('')}</div>`;
const supportButtons = (units, support, disabled = false) => `<div class="experiment-voters" role="group" aria-label="Поддержка проекта, голоса выбираете вы">${units.map((weight, i) => `<button type="button" class="experiment-voter group-${i}" data-action="support" data-player="${i}" data-focus="support-${i}" aria-pressed="${support[i]}" aria-label="Группа ${GROUPS[i]}, ${weight} голосов, ${support[i] ? 'за проект' : 'против проекта'}" ${disabled ? 'disabled' : ''}><span class="voter-person">${GROUPS[i]}</span><span class="voter-weight">${weight}<small>голосов</small></span><span class="voter-choice">${support[i] ? 'За ✓' : 'Против ×'}</span></button>`).join('')}</div>`;
const button = (action, text, disabled = false, cls = '') => `<button type="button" class="experiment-button ${cls}" data-action="${action}" data-focus="${action}" ${disabled ? 'disabled' : ''}>${text}</button>`;
const coalitions = summary => `<div class="experiment-coalitions">${summary.minimal.map(c => `<span>${c.players.map(i => GROUPS[i]).join('+')} <b>${c.votes}</b></span>`).join('')}</div>`;

function stateCard(units, quorum, title, extra = '') {
  const summary = coalitionSummary(units, quorum);
  return `<div class="experiment-state ${extra}"><h4>${title}</h4>${tokens(units)}<div class="experiment-group-counts">${units.map((n, i) => `<span class="group-${i}">${GROUPS[i]} <b>${n}</b></span>`).join('')}</div><div class="experiment-veto"><span>Кто имеет вето</span><strong>${names(summary.veto)}</strong></div><p class="experiment-mini-label">Минимальные коалиции</p>${coalitions(summary)}<p class="experiment-hhi">Концентрация <b>${ru(summary.hhi, 2)}</b></p></div>`;
}

function renderInto(root, html, message, focusKey) {
  root.querySelector('[data-experiment-canvas]').innerHTML = html;
  const live = root.querySelector('[data-experiment-status]');
  live.textContent = message;
  if (focusKey) {
    const target = [...root.querySelectorAll('[data-focus]')].find(el => el.dataset.focus === focusKey && !el.disabled);
    (target || live).focus({ preventScroll: true });
  }
}

function initResource(root) {
  let state = createResourceState();
  const labels = ['Деньги', 'Чипы', 'Энергия'];
  const prepositions = ['денег', 'чипов', 'энергии'];
  const glyphs = ['₽', '▦', 'ϟ'];
  let lastMessage = 'У вас четыре улучшения. Пока ресурсов хватает на три центра, а голосов пять из шести.';

  const render = focusKey => {
    const result = resourceSummary(state);
    const failures = [!result.hasResources ? `ресурсы только на ${result.capacity} из ${RESOURCE_TARGET} центров` : '', !result.passes ? `голосов ${result.votes}, нужно 6` : ''].filter(Boolean);
    const status = state.launched ? 'Девять центров запущены' : result.canLaunch ? 'Оба условия выполнены' : 'Проект пока не готов';
    const detail = state.launched ? 'Ресурсы и согласие собраны. Это результат вашей последовательности действий.' : result.canLaunch ? 'Проверьте решение кнопкой запуска.' : failures.join('; ') + '.';
    const html = `<div class="resource-workbench">
      <div class="resource-allocation">
        <div class="experiment-step-label"><span>1</span><h4>Куда направить улучшения?</h4></div>
        <div class="resource-credit-line"><span>Осталось <b>${state.credits} из ${RESOURCE_CREDITS}</b></span><span class="resource-credits" aria-hidden="true">${Array.from({ length: RESOURCE_CREDITS }, (_, i) => `<i class="${i < state.credits ? 'available' : 'spent'}"></i>`).join('')}</span></div>
        <div class="resource-cards">${state.capacities.map((value, i) => `<div class="resource-card ${value === result.capacity ? 'is-limiting' : ''}"><div class="resource-card-name"><span aria-hidden="true">${glyphs[i]}</span><h5>${labels[i]}</h5></div><div class="resource-card-value"><strong>${value}</strong><span>было ${RESOURCE_INITIAL[i]}</span></div><div class="resource-supply" aria-hidden="true">${Array.from({ length: 18 }, (_, n) => `<i class="${n < result.capacity ? 'productive' : n < value ? 'available' : ''}"></i>`).join('')}</div><p class="resource-card-note">${value === result.capacity ? 'Сейчас ограничивает мощность' : `Запас сверх мощности: ${value - result.capacity}`}</p><button type="button" class="experiment-button" data-action="upgrade" data-resource="${i}" data-focus="upgrade-${i}" aria-label="Добавить ${prepositions[i]} на два центра за одно улучшение" ${!state.credits || state.launched ? 'disabled' : ''}>+2 <small>за 1 улучшение</small></button></div>`).join('')}</div>
        <div class="resource-capacity"><span>Обеспеченная мощность</span><div><span class="resource-before">3</span><span aria-hidden="true">→</span><strong>${result.capacity}</strong><span class="resource-target">цель ${RESOURCE_TARGET}</span></div></div>
      </div>
      <div class="resource-consent">
        <div class="experiment-step-label"><span>2</span><h4>Кто поддержит запуск?</h4></div>
        <p class="experiment-instruction">Нажмите на группу, чтобы изменить её голос. Нужно 6 из 10.</p>
        ${supportButtons(INITIAL_CONTROL, state.support, state.launched)}
        <div class="experiment-two-checks"><div data-pass="${result.hasResources}"><span>${result.hasResources ? '✓' : '×'}</span><b>Ресурсы</b><em>${result.capacity} / ${RESOURCE_TARGET}</em></div><div data-pass="${result.passes}"><span>${result.passes ? '✓' : '×'}</span><b>Согласие</b><em>${result.votes} / 6</em></div></div>
        <div class="experiment-result ${state.launched ? 'is-success' : ''}"><strong>${status}</strong><p>${esc(detail)}</p></div>
        <div class="experiment-actions">${button('launch', state.launched ? 'Запуск состоялся ✓' : 'Проверить и запустить', state.launched, 'is-primary')}${button('undo', 'Отменить действие', !state.history.length)}${button('reset', 'Начать заново')}</div>
      </div>
    </div>`;
    renderInto(root, html, lastMessage, focusKey);
  };

  root.addEventListener('click', event => {
    const target = event.target.closest('button[data-action]');
    if (!target || target.disabled) return;
    const action = target.dataset.action;
    if (action === 'upgrade') {
      const before = resourceSummary(state).capacity;
      const resource = Number(target.dataset.resource);
      state = upgradeResource(state, resource);
      const after = resourceSummary(state).capacity;
      lastMessage = `${labels[resource]}: ${state.capacities[resource]}. ${after === before ? `Мощность осталась ${after}. Улучшение потрачено на ресурс, который не устранил ограничение.` : `Мощность выросла с ${before} до ${after}.`} Осталось улучшений: ${state.credits}.`;
    } else if (action === 'support') {
      const player = Number(target.dataset.player);
      state = setResourceSupport(state, player, !state.support[player]);
      const result = resourceSummary(state);
      lastMessage = `Группа ${GROUPS[player]} ${state.support[player] ? 'поддерживает' : 'не поддерживает'} запуск. Голосов ${result.votes} из необходимых 6.`;
    } else if (action === 'launch') {
      state = attemptResourceLaunch(state);
      const a = state.lastAttempt;
      lastMessage = a.success ? 'Запуск состоялся: ресурсов хватает на девять центров, голосов достаточно.' : `Запуск остановлен. ${a.hasResources ? 'Ресурсы собраны.' : `Ресурсов хватает на ${a.capacity} из девяти центров.`} ${a.passes ? 'Согласие получено.' : `Голосов ${a.votes}, нужно шесть.`}`;
    } else if (action === 'undo') {
      state = undoResource(state);
      lastMessage = `Последнее действие отменено. Мощность ${resourceSummary(state).capacity}, осталось улучшений ${state.credits}.`;
    } else if (action === 'reset') {
      state = createResourceState();
      lastMessage = 'Исходные условия восстановлены: 10, 8 и 3 комплекта, четыре улучшения, пять голосов за.';
    } else return;
    render(target.dataset.focus);
  });
  render();
}

function initControl(root) {
  let state = createControlState();
  let donor = 0, recipient = 1;
  let message = 'Проверьте передачу А → Б при пороге 6, затем при пороге 7.';
  const render = focusKey => {
    const transfer = transferControl(state.units, donor, recipient);
    const before = coalitionSummary(state.units, state.quorum);
    const after = coalitionSummary(transfer.units, state.quorum);
    const added = after.veto.filter(x => !before.veto.includes(x));
    const removed = before.veto.filter(x => !after.veto.includes(x));
    const consequence = !transfer.changed ? donor === recipient ? 'Выберите разные группы.' : `У ${GROUPS[donor]} осталась одна единица. В этом опыте группа не может исчезнуть.` : added.length ? `Появится новое вето: ${names(added)}. Без этой группы уже нельзя будет принять решение.` : removed.length ? `Вето потеряет ${names(removed)}. Следующее решение можно будет принять без этой группы.` : 'Состав обладателей вето не изменится. Сравните доступные коалиции.';
    const options = selected => GROUPS.map((name, i) => `<option value="${i}" ${selected === i ? 'selected' : ''}>Группа ${name} · ${state.units[i]}</option>`).join('');
    const html = `<div class="control-workbench">
      <div class="control-setup"><div><p class="experiment-mini-label">Порог решения</p>${quorumButtons(state.quorum)}</div><div class="control-transfer"><label>Отдаёт<select data-action="donor" data-focus="donor" aria-label="Группа, отдающая единицу контроля">${options(donor)}</select></label><span aria-hidden="true">→</span><label>Получает<select data-action="recipient" data-focus="recipient" aria-label="Группа, получающая единицу контроля">${options(recipient)}</select></label></div></div>
      <div class="control-comparison">${stateCard(state.units, state.quorum, 'Сейчас')}<div class="control-transfer-arrow" aria-hidden="true">→<small>1 единица</small></div>${stateCard(transfer.units, state.quorum, `После ${GROUPS[donor]} → ${GROUPS[recipient]}`, 'is-preview')}</div>
      <div class="experiment-result ${removed.length && transfer.changed ? 'is-success' : ''}"><strong>${esc(consequence)}</strong><p>Минимальная коалиция: если убрать из неё любую группу, голосов уже не хватит.</p></div>
      <div class="experiment-actions">${button('apply', 'Передать единицу', !transfer.changed, 'is-primary')}${button('undo', 'Отменить передачу', !state.history.length)}${button('reset', 'Вернуть 5 / 3 / 2')}</div>
      <div class="control-memory"><p class="experiment-mini-label">Применённые передачи</p>${state.history.length ? `<ol>${state.history.map(entry => `<li><span class="history-route">${GROUPS[entry.donor]} → ${GROUPS[entry.recipient]}</span><span>${signature(entry.before)} → <b>${signature(entry.after)}</b></span><small>Порог ${entry.quorum}. Вето: ${names(coalitionSummary(entry.before, entry.quorum).veto)} → ${names(coalitionSummary(entry.after, entry.quorum).veto)}</small></li>`).join('')}</ol>` : '<p>Пока ни одной. Предпросмотр выше ещё не меняет систему.</p>'}</div>
    </div>`;
    renderInto(root, html, message, focusKey);
  };
  root.addEventListener('change', event => {
    const target = event.target.closest('select[data-action]');
    if (!target) return;
    if (target.dataset.action === 'donor') donor = Number(target.value); else recipient = Number(target.value);
    message = `Предпросмотр передачи ${GROUPS[donor]} → ${GROUPS[recipient]}. Текущие доли ${signature(state.units)}.`;
    render(target.dataset.focus);
  });
  root.addEventListener('click', event => {
    const target = event.target.closest('button[data-action]');
    if (!target || target.disabled) return;
    const action = target.dataset.action;
    if (action === 'quorum') {
      state = { ...state, quorum: Number(target.dataset.value) };
      message = `Нужно ${state.quorum} голосов. Сейчас вето: ${names(coalitionSummary(state.units, state.quorum).veto)}.`;
    } else if (action === 'apply') {
      state = applyControlTransfer(state, donor, recipient);
      message = `Единица передана от ${GROUPS[donor]} к ${GROUPS[recipient]}. Теперь контроль ${signature(state.units)}. Вето: ${names(coalitionSummary(state.units, state.quorum).veto)}.`;
    } else if (action === 'undo') {
      state = undoControlTransfer(state);
      message = `Последняя передача отменена. Контроль ${signature(state.units)}.`;
    } else if (action === 'reset') {
      state = createControlState(state.quorum); donor = 0; recipient = 1;
      message = `Исходные доли 5/3/2 восстановлены. Порог ${state.quorum} сохранён.`;
    } else return;
    render(target.dataset.focus);
  });
  render();
}

function reformHistory(history) {
  return `<ol class="reform-history">${history.map((entry, i) => `<li class="${entry.passes ? 'passed' : 'blocked'}"><span class="history-number">${i + 1}</span><div><strong>Проект ${entry.project + 1}: ${GROUPS[entry.donor]} → ${GROUPS[entry.recipient]}</strong><span>${entry.support.map((yes, p) => yes ? GROUPS[p] : '').filter(Boolean).join('+') || 'Никто'}: ${entry.votes} из ${entry.quorum}. ${entry.passes ? 'Принят и исполнен.' : 'Остановлен.'}</span><small>${signature(entry.before.units)} → ${signature(entry.after)}</small></div></li>`).join('')}</ol>`;
}

function savedAttempt(attempt, index) {
  const last = attempt.history.at(-1);
  return `<article class="reform-saved"><header><h5>Попытка ${index + 1}</h5><b>Порог ${attempt.quorum}</b></header><strong class="reform-score">${attempt.completed} из 2 <small>проектов исполнено</small></strong>${tokens(attempt.units)}<p>Итог ${signature(attempt.units)}. Вето: ${names(attempt.veto)}.</p><p class="reform-saved-last">${last ? `Последнее голосование: ${last.votes}/${last.quorum}, ${last.passes ? 'принято' : 'отказ'}.` : 'Голосований не было.'}</p><details><summary>Посмотреть решения</summary>${reformHistory(attempt.history)}</details></article>`;
}

function initReform(root) {
  let state = createReformState();
  let saved = [];
  let message = 'Выберите правило на два проекта. На старте А и Б поддерживают первую передачу.';
  const render = focusKey => {
    const finished = state.stage === REFORM_PROJECTS.length;
    const project = REFORM_PROJECTS[Math.min(state.stage, 1)];
    const vote = supportDecision(state.units, state.support, state.quorum);
    const last = state.history.at(-1);
    const first = state.history.find(entry => entry.project === 0 && entry.passes);
    const second = state.history.find(entry => entry.project === 1 && entry.passes);
    const votingUnits = finished && last ? last.before.units : state.units;
    const timeline = [{ label: 'Старт', units: INITIAL_CONTROL, done: true }, { label: 'После А → Б', units: first?.after || null, done: !!first }, { label: 'После Б → В', units: second?.after || null, done: !!second }];
    const currentVeto = coalitionSummary(state.units, state.quorum).veto;
    const lastResult = !last ? 'Первое решение ещё не принято.' : last.passes ? `Проект ${last.project + 1} исполнен. Доли изменились на ${signature(last.after)}.` : `Проект ${last.project + 1} остановлен: ${last.votes} голосов из ${last.quorum}. Контроль остался ${signature(last.after)}.`;
    const html = `<div class="reform-rule"><div><p class="experiment-mini-label">Одно правило на оба проекта</p>${quorumButtons(state.quorum, state.locked)}</div><p>${state.locked ? 'Правило зафиксировано. Для другого порога сохраните попытку и начните новую.' : 'Порог можно выбрать сейчас. После первого голосования он фиксируется.'}</p></div>
      <div class="reform-timeline">${timeline.map((item, i) => `<div class="reform-moment ${item.done ? 'is-done' : 'is-pending'}"><span class="reform-moment-label">${item.label}</span>${item.units ? tokens(item.units) : '<div class="reform-empty-state" aria-label="Этот проект ещё не исполнен">?</div>'}<strong>${item.units ? signature(item.units) : 'Ещё не исполнен'}</strong></div>${i < timeline.length - 1 ? '<span class="reform-time-arrow" aria-hidden="true">→</span>' : ''}`).join('')}</div>
      <div class="reform-workbench"><div class="reform-decision"><div class="experiment-step-label"><span>${finished ? '✓' : state.stage + 1}</span><h4>${finished ? 'Оба проекта исполнены' : `Проект ${state.stage + 1}: ${GROUPS[project.donor]} уступает ${GROUPS[project.recipient]}`}</h4></div><p class="experiment-instruction">${finished ? 'Последние голоса показаны с весами до второй передачи. Сохраните попытку и сравните с другим правилом.' : state.stage === 0 ? 'Выбираете голоса вы. Для начала А и Б поддерживают первый передел.' : 'Теперь уступить предстоит Б. Для проверки выбрана коалиция А+В; вы можете изменить её.'}</p>${supportButtons(votingUnits, state.support, finished)}<div class="reform-vote-total"><span>${finished ? 'Последняя поддержка' : 'Поддержка сейчас'}</span><strong>${finished && last ? last.votes : vote.votes}<small> / ${state.quorum}</small></strong><span>${finished ? 'Решение принято' : vote.passes ? 'Достаточно для решения' : `Не хватает ${vote.shortfall}`}</span></div><p class="reform-veto-note">${finished ? 'При итоговых долях' : 'При этих долях'} вето: <b>${names(currentVeto)}</b>.</p><div class="experiment-actions">${button('vote', finished ? 'Два проекта исполнены ✓' : `Голосовать по проекту ${state.stage + 1}`, finished, 'is-primary')}${button('undo', 'Отменить голосование', !state.history.length)}</div><div class="experiment-result ${finished ? 'is-success' : ''}"><strong>${lastResult}</strong><p>${state.stage === 1 ? `Первый проект уже изменил условия второго. У А+В теперь ${state.units[0] + state.units[2]} голосов.` : finished ? 'Сравнивайте одинаковые голоса и проекты при разных порогах, чтобы отделить эффект правила.' : 'Принятый проект передаёт ровно одну единицу контроля.'}</p></div></div>
      <div class="reform-memory"><p class="experiment-mini-label">История вашей попытки</p>${state.history.length ? reformHistory(state.history) : '<div class="reform-history-empty"><span aria-hidden="true">↳</span><p>Здесь появятся ваши решения и изменившиеся доли. Следующий проект использует результат предыдущего.</p></div>'}<div class="experiment-actions">${button('save', `Сохранить и попробовать порог ${state.quorum === 6 ? 7 : 6}`, !state.history.length)}${button('reset', 'Сбросить эту попытку')}</div></div></div>
      ${saved.length ? `<div class="reform-comparison"><div class="reform-comparison-heading"><h4>Сравнение ваших попыток</h4>${button('clear', 'Очистить сравнение')}</div><div class="reform-saved-grid">${saved.map(savedAttempt).join('')}</div></div>` : '<p class="reform-compare-prompt">Сохраните результат, повторите те же голоса при другом пороге и сравните: смогла ли Б остановить второй передел?</p>'}`;
    renderInto(root, html, message, focusKey);
  };
  root.addEventListener('click', event => {
    const target = event.target.closest('button[data-action]');
    if (!target || target.disabled) return;
    const action = target.dataset.action;
    if (action === 'quorum') {
      state = setReformQuorum(state, Number(target.dataset.value));
      message = `Выбран порог ${state.quorum} на оба проекта.`;
    } else if (action === 'support') {
      const player = Number(target.dataset.player);
      state = setReformSupport(state, player, !state.support[player]);
      const result = supportDecision(state.units, state.support, state.quorum);
      message = `Группа ${GROUPS[player]} ${state.support[player] ? 'за' : 'против'}. Сейчас ${result.votes} из ${state.quorum} голосов.`;
    } else if (action === 'vote') {
      state = voteReform(state);
      const result = state.history.at(-1);
      message = `Проект ${result.project + 1} ${result.passes ? 'принят и исполнен' : 'остановлен'}. Голосов ${result.votes} из ${result.quorum}. Контроль ${signature(state.units)}. ${state.stage === 1 && result.passes ? 'Во втором проекте выбранная коалиция А+В располагает шестью голосами.' : ''}`;
    } else if (action === 'undo') {
      state = undoReform(state);
      message = `Голосование отменено. Контроль ${signature(state.units)}, исполнено проектов ${state.stage}.`;
    } else if (action === 'save') {
      saved = [...saved, reformAttemptSummary(state)].slice(-3);
      state = createReformState(state.quorum === 6 ? 7 : 6);
      message = `Попытка сохранена для сравнения. Новый старт 5/3/2, порог ${state.quorum}.`;
    } else if (action === 'reset') {
      state = createReformState(state.quorum);
      message = 'Текущая попытка сброшена. Сохранённые сравнения остались.';
    } else if (action === 'clear') {
      saved = [];
      message = 'Сохранённые попытки очищены. Текущее состояние осталось.';
    } else return;
    render(target.dataset.focus);
  });
  render();
}

const initializers = { resources: initResource, control: initControl, reform: initReform };
for (const root of document.querySelectorAll('[data-experiment]')) {
  initializers[root.dataset.experiment]?.(root);
}
