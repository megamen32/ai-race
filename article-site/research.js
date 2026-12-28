import { localVeto } from './lab/math.mjs';
import { vetoResultMarkup, ruleComparisonMarkup, num, sign, modeNames } from './research-view.mjs';

const data = JSON.parse(document.getElementById('article-chart-data').textContent);
const game = document.getElementById('veto-experiment');
if (game) {
  let lambda = data.veto.reference;
  let firstAction = null;
  let history = [];
  const input = game.querySelector('#influence-price');
  const resultElement = game.querySelector('[data-game-result]');
  const status = game.querySelector('[data-game-status]');
  const render = ({ record = false } = {}) => {
    const optimal = localVeto(data.vetoGame, lambda);
    const result = localVeto(data.vetoGame, lambda, { firstAction });
    game.querySelectorAll('[data-first-action]').forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.firstAction) === firstAction)));
    game.querySelector('[data-game-lambda]').textContent = typeof lambda === 'object' ? `${num(result.lambda, 6)}… · точная граница` : num(result.lambda, 2);
    input.setCustomValidity('');
    input.value = String(result.lambda);
    input.setAttribute('aria-valuetext', typeof lambda === 'object' ? `${num(result.lambda, 6)}. Точная граница равенства.` : num(result.lambda, 2));
    resultElement.innerHTML = vetoResultMarkup(result, optimal, firstAction !== null);
    const privateGain = result.privateGains[result.outcome][result.firstPlayer];
    status.textContent = `${firstAction === null ? 'Все выбирают по своим интересам.' : `Ваш первый голос: ${modeNames[firstAction]}.`} Итог: ${modeNames[result.outcome]}. Выигрыш А ${sign(privateGain)}, страны ${sign(result.nationalGain)}.`;
    if (record && firstAction !== null) {
      history.unshift({ lambda: result.lambda, action: firstAction, outcome: result.outcome, gain: privateGain });
      history = history.slice(0, 4);
    }
    game.querySelector('[data-game-history]').innerHTML = history.map(item => `<li><span>λ ${num(item.lambda, 3)} · ваш голос: ${modeNames[item.action]}</span><strong>${modeNames[item.outcome]}</strong><small>Выигрыш А ${sign(item.gain)}</small></li>`).join('');
    game.querySelector('[data-history-wrap]').hidden = history.length === 0;
  };
  game.addEventListener('click', event => {
    const action = event.target.closest('[data-first-action]');
    if (action) { firstAction = Number(action.dataset.firstAction); render({ record: true }); return; }
    const preset = event.target.closest('[data-preference]');
    if (preset) { lambda = Number(preset.dataset.preference); render(); return; }
    if (event.target.closest('[data-exact-boundary]')) { lambda = localVeto(data.vetoGame, 1).threshold; render(); return; }
    if (event.target.closest('[data-reset-game]')) { lambda = data.veto.reference; firstAction = null; history = []; render(); }
  });
  input.addEventListener('change', () => {
    const value = input.valueAsNumber;
    if (!Number.isFinite(value) || value < 0 || value > 2) { input.setCustomValidity('Введите число от 0 до 2.'); input.reportValidity(); return; }
    input.setCustomValidity(''); lambda = value; render();
  });
  render();
}

const rules = document.getElementById('rules-figure');
if (rules) {
  const buttons = [...rules.querySelectorAll('[data-rule-gain]')];
  let selected = data.cells.find(cell => cell.horizon === data.defaultHorizon && cell.fee === data.defaultFee);
  let cases = [selected];
  const key = cell => `${cell.horizon}:${cell.fee}`;
  const render = () => {
    buttons.forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.horizon) === selected.horizon && Number(button.dataset.cost) === selected.fee * 100)));
    rules.querySelector('[data-rule-output]').textContent = selected.label;
    rules.querySelector('[data-rule-note]').textContent = selected.note;
    rules.querySelector('[data-pin-rule]').disabled = cases.some(cell => key(cell) === key(selected));
    rules.querySelector('[data-rule-comparison]').innerHTML = ruleComparisonMarkup(cases);
    rules.querySelector('[data-comparison-count]').textContent = `${cases.length} из 2 режимов закреплено`;
  };
  rules.addEventListener('click', event => {
    const button = event.target.closest('[data-rule-gain]');
    if (button) { selected = data.cells.find(cell => cell.horizon === Number(button.dataset.horizon) && cell.fee * 100 === Number(button.dataset.cost)); render(); return; }
    if (event.target.closest('[data-pin-rule]')) {
      if (!cases.some(cell => key(cell) === key(selected))) cases = [...cases.slice(-1), selected];
      render(); return;
    }
    const remove = event.target.closest('[data-remove-case]');
    if (remove) { cases = cases.filter(cell => key(cell) !== remove.dataset.removeCase); render(); rules.querySelector('[data-pin-rule]').focus(); }
  });
  render();
}
