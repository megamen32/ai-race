// Shared, deterministic markup for the article's saved-result comparisons.
export const families = ['D', 'T', 'H'];
export const objectives = {
  gdp: 'Средний конечный выпуск', race: 'Первое место в гонке',
  p5: 'Нижний пятый процентиль', catastrophe: 'Риск катастрофы',
};
const names = {USA: 'США', EU: 'ЕС', RUS: 'Россия', CHN: 'Китай'};
export const escapeHTML = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
export const number = (value, digits = 3) => Number(value).toLocaleString('ru-RU', {
  minimumFractionDigits: 0, maximumFractionDigits: digits,
});
const signed = (value, digits = 2) => (value > 0 ? '+' : '') + number(value, digits);
const familyName = {D: 'Коалиция и сменяемость', T: 'Постоянный центр', H: 'Смешанное правило'};
const finite = value => typeof value === 'number' && Number.isFinite(value);

export function articleData(source) {
  if (source.schema !== 'ai-race.coalition-web.v1' || source.source !== 'v10_coalition') {
    throw new Error('Article requires the revised coalition data, never legacy results.');
  }
  const baseline = source.cells.find(cell => cell.id === source.baseline);
  if (!baseline || !source.completed || source.completed !== source.cells.length) {
    throw new Error('Missing or inconsistent completed coalition baseline.');
  }
  for (const objective of Object.keys(objectives)) {
    const row = baseline.objectives[objective];
    for (const family of families) {
      const regime = row?.regimes?.[family];
      if (!regime || !['growth', 'mean_gdp', 'p5_gdp', 'W', 'win_probability'].every(k => finite(regime[k]))
          || !finite(regime.catastrophe?.upper) || !regime.rule) throw new Error('Incomplete coalition objective: ' + objective);
    }
    for (const opponent of ['D', 'T']) {
      if (!['estimate', 'lower', 'upper'].every(k => finite(row.H_minus?.[opponent]?.[k]))) {
        throw new Error('Missing paired comparison for ' + objective);
      }
    }
  }
  const primary = source.countries.cases.find(row => row.case.primary);
  if (!primary) throw new Error('Missing predefined primary country comparison.');
  const eligible = primary.comparisons.filter(row => row.suite === 'main' && row.a !== row.b);
  const pairs = eligible.filter(row => row.compensation_enabled).map(on => {
    const off = eligible.find(row => row.a === on.a && row.b === on.b && !row.compensation_enabled);
    if (!off) throw new Error('Missing compensation-off pair: ' + on.a + '/' + on.b);
    for (const row of [on, off]) {
      if (![row.a_summary?.mean_growth_multiple, row.b_summary?.mean_growth_multiple,
        row.a_summary?.mean_W, row.b_summary?.mean_W].every(finite)
        || !['estimate', 'lower', 'upper'].every(k => finite(row.a_minus_b?.gdp?.simultaneous?.[k]))) {
        throw new Error('Incomplete country pair: ' + on.a + '/' + on.b);
      }
    }
    return {id: on.a + '-' + on.b, a: on.a, b: on.b, on, off};
  });
  if (pairs.length !== 6 || new Set(pairs.map(row => row.id)).size !== 6) {
    throw new Error('Expected the six distinct primary country pairs.');
  }
  return {
    schema: 'ai-race.coalition-article.v1', catalog: source.catalog,
    completed: source.completed, expected: source.expected, baseline,
    map: Object.fromEntries(Object.keys(objectives).map(objective => [objective, {
      pointwise: source.cells.filter(cell => cell.objectives[objective].hybrid_wins_pointwise).length,
      familywise: objective === 'p5' ? null : source.cells.filter(cell => cell.objectives[objective].hybrid_wins_familywise).length,
    }])),
    confirmedGDP: source.cells.map(cell => ({id: cell.id, confirmed: cell.objectives.gdp.hybrid_wins_familywise})),
    countries: {pairs, case: primary.case, paths: source.countries.paths,
      family_size: source.countries.family_size, result_sha256: primary.result_sha256},
    sensitivity: source.sensitivity_notice || null,
  };
}

export function ruleText(rule) {
  const normal = 'Поддержка ' + number(rule.s * 100, 0) + '%';
  const elections = rule.te ? 'голосование раз в ' + rule.te + ' лет' : 'плановых голосований нет';
  const emergency = !rule.se ? 'чрезвычайного порога нет'
    : 'чрезвычайный порог ' + number(rule.se * 100, 0) + '%: ' + (rule.tau ? rule.tau + ' лет' : 'бессрочно');
  const recall = rule.r ? 'отзыв при ' + number(rule.r * 100, 0) + '%' : 'досрочного отзыва голосованием нет';
  return [normal, elections, emergency, recall, rule.purge ? 'чистка разрешена' : 'чистки запрещены'].join('; ');
}

export function summaryMarkup(data, objective = 'gdp') {
  if (!Object.hasOwn(objectives, objective)) throw new Error('Unknown article objective.');
  const row = data.baseline.objectives[objective];
  const field = {gdp: 'growth', race: 'win_probability', p5: 'p5_gdp', catastrophe: 'catastrophe'}[objective];
  const value = family => objective === 'catastrophe' ? row.regimes[family].catastrophe.estimate : row.regimes[family][field];
  const fmt = amount => objective === 'gdp' ? '×' + number(amount)
    : ['race', 'catastrophe'].includes(objective) ? number(amount * 100, 2) + '%' : number(amount, 1);
  const max = Math.max(0, ...families.map(value));
  const cards = families.map(family => {
    const regime = row.regimes[family];
    return `<article class="ca-regime" data-family="${family}"><header><span class="ca-family">${family}</span><span>${familyName[family]}</span></header>
      <p class="ca-value" data-summary-value="${family}">${fmt(value(family))}</p>
      <div class="ca-track" aria-hidden="true"><span style="width:${max ? value(family) / max * 100 : 0}%"></span></div>
      <p class="ca-rule">${escapeHTML(ruleText(regime.rule))}</p>
      ${objective === 'catastrophe' ? `<p class="ca-small">Верхняя граница Уилсона: ${number(regime.catastrophe.upper * 100, 3)}%</p>` : ''}</article>`;
  }).join('');
  const probability = objective === 'race' || objective === 'catastrophe';
  const ci = interval => {
    const scale = probability ? 100 : 1;
    if (objective === 'catastrophe' && interval.lower === interval.upper) {
      return `Наблюдаемая разность ${signed(interval.estimate * scale)} п. п. Парный t-интервал вырожден: неопределённость редкого риска не оценена.`;
    }
    return `${signed(interval.estimate * scale)} [${signed(interval.lower * scale)}; ${signed(interval.upper * scale)}] ${probability ? 'п. п.' : 'модельных ед.'}`;
  };
  const win = row.hybrid_wins_pointwise;
  const count = data.map[objective];
  const mapText = count.familywise === null
    ? `${count.pointwise} из ${data.completed} точек имеют положительные поточечные интервалы; для P5 одновременная поправка не вычислялась.`
    : `${count.familywise} из ${data.completed} точек: преимущество H над обоими полюсами после поправки на карту этой цели.`;
  const meaning = objective === 'gdp' ? 'Выпуск последнего года относительно старта; разности ниже в единицах выпуска.'
    : objective === 'race' ? 'Вероятность первым достичь общего порога ИИ. Одновременный финиш делит выигрыш.'
    : objective === 'p5' ? 'Пятый процентиль выпуска. Здесь выбирались свои правила, не просто показан хвост GDP-финалистов.'
    : 'Меньше лучше. Отсутствие событий в выборке не означает отсутствие риска.';
  return `<p class="ca-measure">${meaning}</p><div class="ca-regimes">${cards}</div>
    <div class="ca-intervals"><p><b>${objective === 'catastrophe' ? 'Снижение риска H против D' : 'H − D'}</b><span>${ci(row.H_minus.D)}</span></p>
    <p><b>${objective === 'catastrophe' ? 'Снижение риска H против T' : 'H − T'}</b><span>${ci(row.H_minus.T)}</span></p></div>
    <p class="ca-verdict" data-summary-verdict>${win ? 'В базовой точке H выше обоих полюсов по парным 95%-ным интервалам.' : 'В базовой точке преимущество H над обоими полюсами не установлено.'}</p>
    <p class="ca-small">${mapText} ${data.baseline.paths.final} независимых финальных траекторий в базовой точке.</p>`;
}

export function countryOptions(data) {
  return data.countries.pairs.map(row => `<option value="${escapeHTML(row.id)}">${names[row.a]} / ${names[row.b]}</option>`).join('');
}

export function countryMarkup(data, pairId = data.countries.pairs[0].id, compensation = 'on') {
  const pair = data.countries.pairs.find(row => row.id === pairId);
  if (!pair || !['on', 'off'].includes(compensation)) throw new Error('Unknown saved country comparison.');
  const row = pair[compensation], a = row.a_summary, b = row.b_summary;
  const max = Math.max(a.mean_growth_multiple, b.mean_growth_multiple);
  const bars = [[pair.a, a], [pair.b, b]].map(([id, value]) => `<div class="ca-country-row" data-country="${id}">
    <div class="ca-country-label"><b>${names[id]}</b><span data-country-growth>×${number(value.mean_growth_multiple)}</span></div>
    <div class="ca-track"><span style="width:${value.mean_growth_multiple / max * 100}%"></span></div>
    <p class="ca-small">Исполнение W: ${number(value.mean_W)}</p></div>`).join('');
  const interval = row.a_minus_b.gdp.simultaneous;
  const verdict = interval.lower > 0 ? names[pair.a] + ' выше в этой паре.'
    : interval.upper < 0 ? names[pair.b] + ' выше в этой паре.' : 'Знак различия не установлен.';
  return `<p class="ca-measure">Одинаковый старт. Выпуск последнего года относительно старта.</p>
    <div class="ca-country-bars">${bars}</div><p class="ca-country-ci" data-country-interval><b>${names[pair.a]} − ${names[pair.b]}</b>
    ${signed(interval.estimate)} [${signed(interval.lower)}; ${signed(interval.upper)}] модельных единиц.</p>
    <p class="ca-verdict" data-country-verdict>${verdict} Одновременный 95%-ный интервал.</p>
    <p class="ca-small">Компенсация ${compensation === 'on' ? 'доступна' : 'отключена'} у обеих сторон. Общий переключатель меняет и выплаты, и ответ соперника. Это сравнение заданных правил при общих ресурсах.</p>`;
}
