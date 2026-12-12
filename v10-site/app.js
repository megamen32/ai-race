/* Data-only v10 explorer. No simulation or parameter extrapolation in the UI. */
(function (global) {
  'use strict';
  const FAMILIES = ['D', 'T', 'H'];
  const LABELS = {gdp: 'Ожидаемый конечный ВВП', race: 'Вероятность победы в гонке', p5: '5-й перцентиль ВВП', catastrophe: 'Риск катастрофы'};
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const format = (value, digits = 3) => finite(value) ? value.toLocaleString('ru-RU', {minimumFractionDigits: digits, maximumFractionDigits: digits}) : '—';
  const percent = value => finite(value) ? format(100 * value, 1) + '%' : '—';

  function confirmed(result, simultaneous = false) {
    return ['D', 'T'].every(f => {
      const base = (result.H_minus || {})[f] || {};
      const ci = simultaneous ? (base.simultaneous || {}) : base;
      return finite(ci.lower) && ci.lower > 0;
    });
  }
  function hybridVerdict(result) {
    if (confirmed(result)) return 'H превосходит оба полюса';
    if (['D','T'].some(f => {const ci=(result.H_minus||{})[f]||{};return finite(ci.upper)&&ci.upper<0;})) return 'H уступает хотя бы одному полюсу';
    return 'Превосходство H не подтверждено';
  }
  function score(row, objective) {
    if (objective === 'catastrophe') return finite((row.catastrophe || {}).estimate) ? -row.catastrophe.estimate : null;
    const key = {gdp: 'mean_gdp', race: 'win_probability', p5: 'p5_gdp'}[objective];
    return finite(row[key]) ? row[key] : null;
  }
  function leader(result, objective) {
    const values = FAMILIES.map(f => [f, score((result.regimes || {})[f] || {}, objective)]);
    if (values.some(x => x[1] === null)) return null;
    const maximum = Math.max(...values.map(x => x[1]));
    return values.filter(x => Math.abs(x[1] - maximum) <= 1e-10 * Math.max(1, Math.abs(maximum))).map(x => x[0]).join('/');
  }
  function ruleKind(rule) {
    if (rule.decision === 'leader') {
      const limits = [];
      if (rule.te) limits.push(`смена каждые ${rule.te} лет`);
      if (rule.qr) limits.push(`отзыв при доле ${rule.qr}`);
      return limits.length ? 'Единоличное решение + ' + limits.join(', ') : 'Несменяемый единоличный лидер';
    }
    if (rule.a) return rule.tau ? `Временное делегирование: a=${rule.a}, срок ${rule.tau} лет` : `Бессрочное делегирование: a=${rule.a}`;
    return rule.purge ? 'Голосование с правом чистки' : rule.te ? 'Голосование с плановой сменой' : 'Голосование без плановой смены';
  }
  function interval(ci, objective) {
    if (!ci || !['estimate', 'lower', 'upper'].every(k => finite(ci[k]))) return 'Нет интервала';
    const rate = objective === 'race' || objective === 'catastrophe';
    const m = rate ? 100 : 1;
    const signed = x => (x > 0 ? '+' : '') + format(x * m);
    return `${signed(ci.estimate)} [${signed(ci.lower)}; ${signed(ci.upper)}]${rate ? ' п. п.' : ' ед.'}`;
  }
  const API = {confirmed, hybridVerdict, score, leader, ruleKind, interval};
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  global.V10 = API;
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  const element = (tag, text, cls) => {const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node;};
  let data, selectedId;
  function empty(node, message) {node.replaceChildren(element('div', message, 'empty'));}
  function table(headers, rows) {
    const wrapper = element('div', undefined, 'table-scroll');
    const root = element('table', undefined, 'data');
    const head = element('thead'); const heading = element('tr');
    headers.forEach(text => heading.append(element('th', text)));head.append(heading);root.append(head);
    const body = element('tbody');
    rows.forEach(values => {const row = element('tr'); values.forEach(value => {const cell = element('td');cell.append(value instanceof Node ? value : document.createTextNode(String(value)));row.append(cell);});body.append(row);});
    root.append(body);wrapper.append(root);return wrapper;
  }
  function familyBadge(f) {return element('span', f, 'family-label ' + f);}
  function card(label, value, note) {
    const node = element('div', undefined, 'card');
    node.append(element('div', label, 'label'), element('div', value, 'value'), element('div', note, 'note'));return node;
  }
  function selectOptions(id, values, desired, suffix) {
    const select = $(id);select.replaceChildren();
    values.forEach(value => {const option = element('option', String(value) + (suffix || ''));option.value = String(value);select.append(option);});
    select.disabled = !values.length;if (values.includes(desired)) select.value = String(desired);
  }
  function initialise() {
    if (data.schema_version !== 1 || !Array.isArray(data.cases)) throw new Error('Неподдерживаемая структура данных');
    const count = data.cases.length;
    $('status').textContent = count ? `Загружено ${count}${finite(data.expected_cells) ? ' из ' + data.expected_cells : ''} точек. Данные не пересчитываются в браузере.` : 'Завершённые расчёты ещё не загружены.';
    const notices = Array.isArray(data.prominent_notices) ? data.prominent_notices : [data.sensitivity_notice,data.assumption_stress_notice].filter(Boolean);
    if (notices.length) {$('sensitivity-notice').replaceChildren(...notices.map(message=>element('p',message)));$('sensitivity-notice').hidden = false;}
    (data.warnings || []).forEach(message => $('warnings').append(element('aside', message, 'notice')));
    document.querySelectorAll('[data-link]').forEach(node => {const href = (data.links || {})[node.dataset.link];if (href) node.href = href;});
    if (data.generated_at) $('updated').textContent = 'Данные собраны ' + new Intl.DateTimeFormat('ru-RU', {timeZone: 'Europe/Moscow', dateStyle: 'medium', timeStyle: 'short'}).format(new Date(data.generated_at)) + ' МСК';
    const baseline = data.cases.find(c => c.id === data.baseline_id);
    const hWins = data.cases.filter(c => confirmed(c.objectives.gdp || {})).length;
    const simultaneous = data.cases.filter(c => confirmed(c.objectives.gdp || {}, true)).length;
    const baseH = baseline && (baseline.objectives.gdp || {}).regimes.H;
    $('overview').replaceChildren(
      card('Точек карты', String(count), finite(data.expected_cells) ? 'предусмотрено ' + data.expected_cells : 'загруженные результаты'),
      card('H лучше D и T', count ? `${hWins}/${count}` : '—', 'поточечные парные интервалы'),
      card('С поправкой на карту', count ? `${simultaneous}/${count}` : '—', 'Bonferroni; цель — средний ВВП'),
      card('Базовый H', baseH ? (baseH.rule.decision === 'leader' ? 'Лидер' : baseH.rule.a ? 'Делегирование' : 'Голосование') : '—', baseH ? ruleKind(baseH.rule) : 'сценарий ещё не загружен')
    );
    const unique = key => [...new Set(data.cases.map(c => c.config[key]))].sort((a,b) => a-b);
    selectOptions('horizon', unique('horizon'), 12, ' лет');selectOptions('sigma', unique('sigma'), .15);
    selectedId = data.baseline_id;
    ['objective','horizon','sigma'].forEach(id => $(id).addEventListener('change', paint));
    paint();paintAblations();paintAssumptionStress();paintSupportingChecks();
  }
  function paint() {
    const objective = $('objective').value, horizon = Number($('horizon').value), sigma = Number($('sigma').value);
    const slice = data.cases.filter(c => c.config.horizon === horizon && c.config.sigma === sigma);
    if (!slice.length) {empty($('matrix'), 'Для этих параметров нет завершённых результатов.');empty($('detail'), 'Выберите рассчитанную точку карты.');return;}
    if (!slice.some(c => c.id === selectedId)) selectedId = slice[0].id;
    const lambdas = [...new Set(data.cases.map(c => c.config.course_rate))].sort((a,b) => a-b);
    const betas = [...new Set(data.cases.map(c => c.config.beta))].sort((a,b) => a-b);
    const root = element('table', undefined, 'matrix');
    root.setAttribute('aria-label', 'Карта численных лидеров: столбцы интенсивность смены курса, строки саботаж');
    const heading = element('tr');heading.append(element('th', 'β / λ'));
    lambdas.forEach(value => heading.append(element('th', String(value))));root.append(heading);
    betas.forEach(beta => {
      const row = element('tr');row.append(element('th', String(beta)));
      lambdas.forEach(lambda => {
        const cell = element('td');const scenario = slice.find(c => c.config.beta === beta && c.config.course_rate === lambda);
        if (!scenario || !scenario.objectives[objective]) {cell.append(element('div', '—', 'empty'));row.append(cell);return;}
        const result = scenario.objectives[objective], winner = leader(result, objective);
        const badge = confirmed(result, true) ? '**' : confirmed(result) ? '*' : '';
        const button = element('button', (winner || '—') + badge, FAMILIES.includes(winner) ? winner : 'missing');
        button.type = 'button';button.setAttribute('aria-pressed', String(scenario.id === selectedId));
        button.setAttribute('aria-label', `λ ${lambda}, β ${beta}, численный лидер ${winner || 'не определён'}${badge ? ', преимущество H подтверждено' : ''}`);
        button.append(element('small', scenario.paths.final ? `n = ${scenario.paths.final}` : 'финальная выборка'));
        button.addEventListener('click', () => {selectedId = scenario.id;paint();});cell.append(button);row.append(cell);
      });root.append(row);
    });
    $('matrix').replaceChildren(root);
    paintDetail(slice.find(c => c.id === selectedId), objective);
  }
  function paintDetail(scenario, objective) {
    const target = $('detail');target.replaceChildren();
    const result = scenario.objectives[objective];if (!result) {empty(target,'Цель ещё не рассчитана.');return;}
    const cfg = scenario.config;
    const heading = element('div', undefined, 'scenario-heading');
    heading.append(element('strong', `λ ${cfg.course_rate} · β ${cfg.beta} · σ ${cfg.sigma}`),element('span', `Окно ${cfg.horizon} лет`, 'tag'),element('span', LABELS[objective], 'tag'));target.append(heading);
    const found = confirmed(result), corrected = confirmed(result,true);
    const verdict = found ? 'H превзошёл оба полюса: нижние границы обеих парных разниц положительны.' : 'Преимущество H над обоими полюсами не подтверждено на этой финальной выборке.';
    target.append(element('div', verdict + (objective === 'p5' ? ' Для P5 показаны поточечные bootstrap-интервалы.' : corrected ? ' Вывод сохраняется после поправки на карту.' : ' Подтверждения с поправкой на карту нет.'), 'verdict' + (found ? '' : ' uncertain')));
    const rows = FAMILIES.map(f => {
      const r = result.regimes[f];return [familyBadge(f), format(r.mean_gdp), format(r.p5_gdp), percent(r.win_probability), percent((r.catastrophe||{}).estimate),format(r.W),percent(r.capture)];
    });
    target.append(table(['Класс','Средний ВВП','P5 ВВП','Победа в гонке','Катастрофа','W','Захват'],rows));
    const comparisons = ['D','T'].map(f => {
      const ci = (result.H_minus || {})[f] || {};
      return [objective === 'catastrophe' ? `Риск ${f} − риск H` : `H − ${f}`,interval(ci,objective),objective === 'p5' ? 'Не рассчитывался' : interval(ci.simultaneous,objective)];
    });
    target.append(table(['Парная разница','Оценка [95% ДИ]','Интервал с поправкой на карту'], comparisons));
    const rules = element('div', undefined, 'rule-grid');
    FAMILIES.forEach(f => {const r=result.regimes[f],box=element('article',undefined,'rule '+f);box.append(familyBadge(f),element('p',ruleKind(r.rule)),element('div',r.details || JSON.stringify(r.rule),'detail'));rules.append(box);});target.append(rules);
    const h = result.regimes.H;
    if (h.rule.decision === 'leader') target.append(element('p','Найденный H использует единоличное решение со сменой или отзывом. В основном ядре обычная смена и обычный отзыв автоматические; их оспаривание проверяется отдельно. Этот результат не является доказательством преимущества временного делегирования.','footnote'));
    const s = scenario.search || {};
    target.append(element('p', `Проверено правил: ${s.searched ?? '—'} из ${s.catalog ?? '—'}. Траектории: поиск ${scenario.paths.search ?? '—'}, проверка ${scenario.paths.validation ?? '—'}, финал ${scenario.paths.final ?? '—'}. Численный лидер: ${leader(result,objective) || '—'}. Финалисты после просмотра этой выборки не менялись.`, 'footnote'));
    const link=element('a','Открыть исходный result.json ↗','source-link');link.href=data.links.repository+'/blob/main/'+scenario.source;target.append(link);
  }
  function paintAblations() {
    if (!data.ablations.length) {empty($('ablations'),'Контрольные расчёты ещё не загружены.');return;}
    const rows = data.ablations.map(c => {const r=c.objectives.gdp || {};return [c.id,leader(r,'gdp') || '—',interval((r.H_minus||{}).D,'gdp'),interval((r.H_minus||{}).T,'gdp')];});
    $('ablations').replaceChildren(table(['Контрольный опыт','Численный лидер','H − D, 95% ДИ','H − T, 95% ДИ'],rows));
  }
  function paintAssumptionStress() {
    const target=$('assumption-stress');if(!target)return;
    const stress=data.assumption_stress||{},cases=stress.cases||[];
    if(!cases.length){empty(target,'Результаты альтернативной обычной смены власти/отзыва и α=1 ещё не загружены. Устойчивость к этим допущениям не установлена.');return;}
    const rows=cases.map(c=>{const r=c.objectives.gdp||{},a=element('a',c.label||c.id);a.href=data.links.repository+'/blob/main/'+c.source;return [a,hybridVerdict(r),leader(r,'gdp')||'—',interval((r.H_minus||{}).D,'gdp'),interval((r.H_minus||{}).T,'gdp'),c.provenance_verified?'Проверен':'Не подтверждён'];});
    target.replaceChildren(table(['Отдельный вариант','Вердикт H по ВВП','Лидер','H − D, 95% ДИ','H − T, 95% ДИ','Манифест'],rows));
    if((stress.missing_variants||[]).length)target.append(element('p','Не загружены: '+stress.missing_variants.join(', ')+'.','notice'));
    target.append(element('p','Интервалы в этом разделе поточечные. Неподтверждённое преимущество не означает доказанного поражения. Правила в каждом опыте ищутся повторно; это не оценка эффекта при неизменном θ.','footnote'));
  }
  function paintSupportingChecks() {
    const target=$('supporting-checks');if(!target)return;
    const checks=Object.values(data.supporting_checks||{});
    if(!checks.length){empty(target,'Связанные проверки ещё не загружены.');return;}
    const labels={pending:'Ожидается',partial:'Частично',reported:'Результат загружен',passed:'Пройдена',failed_or_incomplete:'Не пройдена / не завершена'};
    const rows=checks.map(c=>{const link=element('a',c.label);link.href=c.url;return [link,labels[c.status]||c.status,c.summary];});
    target.replaceChildren(table(['Проверка','Статус','Область результата'],rows));
    if(data.fixed_turn_crossing_status&&$('turn-crossing-status'))$('turn-crossing-status').textContent=data.fixed_turn_crossing_status;
  }
  fetch('./data.json').then(response => {if (!response.ok) throw new Error(`HTTP ${response.status}`);return response.json();}).then(value => {data=value;initialise();}).catch(error => {
    $('status').textContent='Не удалось загрузить данные: '+error.message+'.';
    empty($('matrix'),'Числа не подставлены. Исходные расчёты доступны по ссылкам выше.');
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);
