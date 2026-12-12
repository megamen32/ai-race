// Pure rendering shared by the build and the browser. Results stay source-driven.
export const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
export const num = (n, digits = 2) => n.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const sign = (n, digits = 3) => `${n < 0 ? '−' : '+'}${num(Math.abs(n), digits)}`;
export const modeNames = ['Распределённо', 'С компенсацией', 'Через центр', 'Пауза'];
const groupNames = ['А', 'Б', 'В'];

export function vetoResultMarkup(result, optimal, attempted = false) {
  const first = result.firstPlayer;
  const chosen = result.outcome;
  const privateValue = result.privateGains[chosen][first];
  const optimalPrivate = optimal.privateGains[optimal.outcome][first];
  const difference = privateValue - optimalPrivate;
  const actualExact = result.exactPrivateGains[chosen][first];
  const optimalExact = optimal.exactPrivateGains[optimal.outcome][first];
  const hasLoss = BigInt(actualExact.numerator) * BigInt(optimalExact.denominator) < BigInt(optimalExact.numerator) * BigInt(actualExact.denominator);
  const selected = result.forcedFirstAction;
  const chosenPassed = selected === chosen;
  const trace = result.speakingOrder.map((player, index) => `<div class="ballot-step group-${player}"><span class="step-number">${index + 1}</span><b>Группа ${groupNames[player]}</b><strong>${modeNames[result.votes[player]]}</strong><small>${index === 0 && attempted ? 'Ваш ход' : 'Ответ по интересам группы'}</small></div>`).join('');
  const explanation = !attempted
    ? 'Сначала показан исход, когда все три группы выбирают выгодные им ходы. Выберите первый голос и проверьте ответ остальных.'
    : selected === 3
      ? 'Вы выбрали паузу. Остальные отвечают с учётом этого первого голоса.'
      : chosenPassed
        ? 'Ваш вариант получил достаточно голосов. Посмотрите, сколько он стоит самой группе А.'
        : 'Ваш вариант не прошёл. Голос за предложение ещё не означает, что оно станет общим решением.';
  return `<div class="ballot-trace" aria-label="Последовательность голосов">${trace}</div>
    <div class="game-outcome"><div><span class="micro-label">${attempted ? 'После вашего хода' : 'При самостоятельном выборе всех групп'}</span><h4>${modeNames[chosen]}</h4></div><p>${explanation}</p></div>
    <div class="game-score"><div><span>Изменение для страны</span><strong class="${result.nationalGain < 0 ? 'negative' : 'positive'}">${sign(result.nationalGain)}</strong><small>относительно паузы</small></div><div><span>Выигрыш группы ${groupNames[first]}</span><strong class="${privateValue < 0 ? 'negative' : 'positive'}">${sign(privateValue)}</strong><small>деньги и влияние вместе</small></div><div><span>Лучший ответ для группы ${groupNames[first]}</span><strong>${modeNames[optimal.outcome]}</strong><small>её выигрыш ${sign(optimalPrivate)}</small></div></div>
    ${attempted ? `<p class="choice-cost ${hasLoss ? 'negative' : ''}">${hasLoss ? Math.abs(difference) < 0.0005 ? 'Личный результат А ниже оптимального, но потеря меньше 0,001 бюджета проекта.' : `Цена вашего выбора для А: ${sign(difference)} по сравнению с её оптимальным ходом.` : 'Ваш ход не ухудшает личный результат А относительно её оптимального выбора.'}</p>` : ''}
    <div class="payoff-table-wrap"><table class="payoff-table"><caption>Кому что даёт каждый возможный итог</caption><thead><tr><th>Итог</th><th>А</th><th>Б</th><th>В</th><th>Страна</th></tr></thead><tbody>${result.privateGains.map((row, i) => `<tr class="${i === chosen ? 'actual-outcome' : ''}"><th scope="row">${modeNames[i]}${i === chosen ? '<small>Состоялся</small>' : ''}</th>${row.map(gain => `<td class="${gain < 0 ? 'negative' : gain > 0 ? 'positive' : ''}">${sign(gain)}</td>`).join('')}<td>${sign(result.nationalGains[i])}</td></tr>`).join('')}</tbody></table></div>
    <div class="private-balance"><span>Почему ${groupNames[first]} оценивает итог именно так</span><div><b>${sign(result.moneyGains[chosen][first])}</b><small>денежная часть</small></div><span>+</span><div><b>${sign(result.lambda * result.powerGains[chosen][first])}</b><small>ценность изменения контроля</small></div><span>=</span><div><b>${sign(privateValue)}</b><small>личный итог</small></div></div>`;
}

function constitutionMarkup(state) {
  return `<b>${state.requiredVotes}/${state.totalVotes}</b> голосов · ${state.authority === 0 ? 'без добавки координатору' : `<b>${num(state.authority * 100, 0)}%</b> влияния временно закреплено координатору; остаток по долям контроля`}`;
}

export function ruleCardMarkup(cell, { removable = false } = {}) {
  const title = `${cell.horizon} лет · ${cell.fee === 0 ? 'смена бесплатна' : `цена ${num(cell.fee * 100, 0)}%`}`;
  const rule = cell.bestRule;
  const constant = cell.constantRule.off;
  return `<article class="rule-case" data-pinned-case="${cell.horizon}:${cell.fee}"><header><h4>${title}</h4>${removable ? `<button type="button" class="quiet-button" data-remove-case="${cell.horizon}:${cell.fee}" aria-label="Убрать из сравнения: ${title}">Убрать</button>` : ''}</header><div class="rule-case-gain"><strong>${esc(cell.label)}</strong><span>к конечному общему ВВП</span></div><p class="rule-ci">Интервал ${sign(cell.ciPercent[0], 3)}…${sign(cell.ciPercent[1], 3)}%${cell.noise && !cell.selectedConstant ? '<b>Включает ноль: выигрыш неотличим от шума.</b>' : cell.selectedConstant ? '<b>Поиск выбрал постоянное правило.</b>' : ''}</p><dl class="rule-branches"><div><dt>${cell.selectedConstant ? 'Для всех проектов' : `Если ${esc(rule.label.toLocaleLowerCase('ru'))}`}</dt><dd>${constitutionMarkup(rule.on)}</dd></div>${cell.selectedConstant ? '' : `<div><dt>Иначе</dt><dd>${constitutionMarkup(rule.off)}</dd></div>`}</dl><div class="rule-baseline"><span>С чем сравнивали</span><p>Лучшее постоянное: ${constitutionMarkup(constant)}.</p></div><small>${cell.selectionPaths} историй для выбора · ${cell.heldoutPaths} новых для проверки</small></article>`;
}

export function ruleComparisonMarkup(cases) {
  return cases.length ? cases.map(cell => ruleCardMarkup(cell, { removable: true })).join('') + (cases.length === 1 ? '<div class="rule-case-empty"><b>Как меняется выбранное устройство?</b><p>Выберите другую ячейку и закрепите второй режим. Оба останутся перед глазами.</p></div>' : '') : '<div class="rule-case-empty"><b>Сравните два режима</b><p>Закрепляйте выбранные ячейки. У каждого результата свой постоянный эталон.</p></div>';
}
