/* Responsive, dependency-free renderers. Call again after a container resize.
 * Data and interaction state belong to app.mjs; these functions only draw.
 */
const SVG_NS = 'http://www.w3.org/2000/svg';
let serial = 0;
const FALLBACK = Object.freeze({
  bg: '#101117', panel: '#181a23', text: '#f0f0f5', muted: '#a9abbc',
  line: '#2c2f40', lime: '#c6ff6b', purple: '#aa8aff', pink: '#ff8e9a',
});

export const VETO_MARGINS = Object.freeze({ left: 43, right: 15, top: 53, bottom: 52 });

function finite(value, name, nonnegative = false) {
  if (typeof value !== 'number' || !Number.isFinite(value) || (nonnegative && value < 0)) {
    throw new RangeError(`${name} must be a finite ${nonnegative ? 'nonnegative ' : ''}number`);
  }
  return value;
}

function palette(el) {
  const styles = typeof getComputedStyle === 'function' ? getComputedStyle(el) : null;
  return Object.fromEntries(Object.entries(FALLBACK).map(([name, fallback]) =>
    [name, styles?.getPropertyValue(`--${name}`).trim() || fallback]));
}

function measuredWidth(el) {
  const value = el.clientWidth || el.getBoundingClientRect?.().width || 360;
  return Math.max(1, Math.round(value));
}

function node(tag, attrs = {}, parent, content) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value !== undefined && value !== null) element.setAttribute(name, String(value));
  }
  if (content !== undefined) element.textContent = String(content);
  parent?.appendChild(element);
  return element;
}

function label(svg, x, y, content, color, size = 12, anchor = 'start', weight = 400) {
  return node('text', { x, y, 'text-anchor': anchor,
    style: `fill:${color};font-size:${Math.max(11, size)}px;font-family:inherit;font-weight:${weight};` }, svg, content);
}

function line(svg, x1, y1, x2, y2, color, width = 1, dash = undefined, opacity = 1) {
  return node('line', { x1, y1, x2, y2, stroke: color, 'stroke-width': width,
    'stroke-dasharray': dash, opacity, 'vector-effect': 'non-scaling-stroke' }, svg);
}

function circle(svg, cx, cy, r, color, outline = undefined) {
  return node('circle', { cx, cy, r, fill: color, stroke: outline, 'stroke-width': outline ? 2 : undefined }, svg);
}

function frame(el, height, title, description) {
  const width = measuredWidth(el), colors = palette(el);
  const id = `research-chart-${++serial}`;
  const svg = node('svg', { xmlns: SVG_NS, width, height, viewBox: `0 0 ${width} ${height}`,
    role: 'img', 'aria-labelledby': `${id}-title ${id}-desc`, focusable: 'false' });
  node('title', { id: `${id}-title` }, svg, title);
  node('desc', { id: `${id}-desc` }, svg, description);
  el.replaceChildren(svg);
  return { svg, width, height, colors };
}

function plotBox(width, height, margins) {
  const left = margins.left, right = Math.max(left + 1, width - margins.right);
  const top = margins.top, bottom = height - margins.bottom;
  return { left, right, top, bottom, width: right - left, height: bottom - top };
}

function scale(from, to, start, end) {
  const span = to - from || 1;
  return value => start + (value - from) / span * (end - start);
}

function fmt(value, digits = 2, signed = false, trim = false) {
  let text = Math.abs(value).toFixed(digits);
  if (trim && digits) text = text.replace(/\.?0+$/, '');
  return `${value < 0 ? '−' : signed && value > 0 ? '+' : ''}${text.replace('.', ',')}`;
}

function niceRange(minimum, maximum, intervals = 3) {
  if (minimum === maximum) {
    const pad = Math.abs(minimum) * .2 || 1;
    minimum -= pad; maximum += pad;
  }
  const raw = (maximum - minimum) / intervals;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5, 10].find(v => v * power >= raw) || 10) * power;
  const low = Math.floor(minimum / step) * step;
  const high = Math.ceil(maximum / step) * step;
  const ticks = [];
  for (let i = 0; i <= Math.round((high - low) / step); i++) ticks.push(low + i * step);
  return { low, high, ticks, step };
}

function cartesian(svg, box, x, y, xTicks, yTicks, colors, xDigits = 0, yDigits = 1) {
  for (const tick of yTicks) {
    const py = y(tick);
    line(svg, box.left, py, box.right, py, tick === 0 ? colors.muted : colors.line, tick === 0 ? 1.1 : 1);
    label(svg, box.left - 9, py + 4, fmt(tick, yDigits, false, true), colors.muted, 11, 'end');
  }
  for (const tick of xTicks) {
    label(svg, x(tick), box.bottom + 18, fmt(tick, xDigits, false, true), colors.muted, 11, 'middle');
  }
}

function path(svg, points, color, width = 2.7, dash = undefined) {
  return node('path', { d: points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(3)},${y.toFixed(3)}`).join(' '),
    fill: 'none', stroke: color, 'stroke-width': width, 'stroke-linecap': 'round',
    'stroke-linejoin': 'round', 'stroke-dasharray': dash, 'vector-effect': 'non-scaling-stroke' }, svg);
}

/** Resource units are complete, otherwise identical centres. */
export function resourceChart(el, { money, chips, power, capacity }) {
  const values = [money, chips, power];
  [...values, capacity].forEach((value, i) => finite(value, `resource ${i}`, true));
  if ([...values, capacity].some(v => v > 20) || capacity > Math.min(...values)) {
    throw new RangeError('Resource chart expects values in 0..20 and a feasible capacity');
  }
  const result = frame(el, 260, 'Мощность ограничена самым редким ресурсом',
    `Деньги: ${money}; чипы: ${chips}; электричество: ${power}. Работать могут ${capacity} центров.`);
  const { svg, width, colors: c } = result;
  const left = 7, right = width - 7, x = scale(0, 20, left, right);
  ['Деньги', 'Чипы', 'Электричество'].forEach((name, i) => {
    const top = 29 + i * 58;
    label(svg, left, top - 8, name, c.text, 12);
    label(svg, right, top - 8, fmt(values[i], 1, false, true), c.text, 13, 'end', 600);
    node('rect', { x: left, y: top, width: right - left, height: 22, rx: 4, fill: c.line }, svg);
    node('rect', { x: left, y: top, width: x(values[i]) - left, height: 22, rx: 4,
      fill: c.purple, opacity: .6 }, svg);
    node('rect', { x: left, y: top, width: x(capacity) - left, height: 22, rx: 4, fill: c.lime }, svg);
  });
  line(svg, x(capacity), 25, x(capacity), 183, c.lime, 1.2, '3 4');
  [0, 10, 20].forEach(v => label(svg, x(v), 211, String(v), c.muted, 11,
    v === 0 ? 'start' : v === 20 ? 'end' : 'middle'));
  label(svg, left, 246, `Работает: ${fmt(capacity, 1, false, true)} из 20`, c.lime, 13, 'start', 600);
  return result;
}

/** Coordinates returned in plot are SVG/CSS pixels, not margin sizes. */
export function vetoChart(el, { lambda, threshold, publicGain, privateIntercept, privateSlope }) {
  Object.entries({ lambda, threshold, publicGain, privateIntercept, privateSlope }).forEach(([k, v]) => finite(v, k));
  const selected = Math.min(2, Math.max(0, lambda));
  const privateValue = privateIntercept + privateSlope * selected;
  const result = frame(el, 320, 'Общественная выгода и частный отказ',
    `При λ=${fmt(selected, 3)} общественная ценность ${fmt(publicGain, 3)}, ` +
    `полезность держателя ${fmt(privateValue, 3)}. Порог отказа λ=${fmt(threshold, 6)}. ` +
    'Денежный эквивалент полезности при фиксированном прогнозе, в годовых фондах.');
  const { svg, width, height, colors: c } = result;
  const box = plotBox(width, height, VETO_MARGINS);
  const extrema = [0, publicGain, privateIntercept, privateIntercept + 2 * privateSlope];
  const span = Math.max(...extrema) - Math.min(...extrema) || 1;
  const range = niceRange(Math.min(...extrema) - span * .08, Math.max(...extrema) + span * .12, 4);
  const x = scale(0, 2, box.left, box.right), y = scale(range.low, range.high, box.bottom, box.top);
  circle(svg, box.left, 13, 3.5, c.lime);
  label(svg, box.left + 10, 17, 'Обществу', c.lime, 12);
  circle(svg, box.left + 112, 13, 3.5, c.purple);
  label(svg, box.left + 122, 17, 'Держателю', c.purple, 12);
  label(svg, box.left, 38, 'Денежный эквивалент, годовые фонды', c.muted, 11);
  cartesian(svg, box, x, y, [0, 1, 2], range.ticks, c, 0, 1);
  if (threshold >= 0 && threshold <= 2) {
    node('rect', { x: x(threshold), y: box.top, width: box.right - x(threshold), height: box.height,
      fill: c.pink, opacity: .035 }, svg);
    line(svg, x(threshold), box.top, x(threshold), box.bottom, c.muted, 1.2, '3 5');
  }
  line(svg, box.left, y(publicGain), box.right, y(publicGain), c.lime, 2.7);
  line(svg, box.left, y(privateIntercept), box.right, y(privateIntercept + 2 * privateSlope), c.purple, 2.7);
  line(svg, x(selected), box.top, x(selected), box.bottom, c.purple, 1.2, undefined, .7);
  if (threshold >= 0 && threshold <= 2) circle(svg, x(threshold), y(0), 4, c.bg, c.muted);
  circle(svg, x(selected), y(privateValue), 5, privateValue < 0 ? c.pink : c.purple);
  label(svg, box.right - 4, y(publicGain) - 9, fmt(publicGain, 3, true), c.lime, 12, 'end', 600);
  const placeRight = selected < 1.25;
  label(svg, x(selected) + (placeRight ? 10 : -10), y(privateValue) - 10,
    fmt(privateValue, 3, true), privateValue < 0 ? c.pink : c.purple, 12, placeRight ? 'start' : 'end', 600);
  label(svg, box.right, box.bottom + 36, 'λ', c.muted, 12, 'end');
  label(svg, box.left, height - 8, `Граница отказа λ = ${fmt(threshold, 3)}`, c.muted, 11);
  return { ...result, plot: box, xDomain: [0, 2], yDomain: [range.low, range.high] };
}

/** researchScaled = accumulated research / model research scale. */
export function frontierChart(el, { researchScaled, jumps }) {
  finite(researchScaled, 'researchScaled', true);
  if (!Array.isArray(jumps)) throw new TypeError('jumps must be an array');
  jumps.forEach((v, i) => finite(v, `jump ${i}`, true));
  const selectedI = Math.log1p(researchScaled);
  const smooth = value => 1 + .1 * Math.log1p(value);
  const frontier = value => smooth(value) + jumps.reduce((total, jump, i) =>
    total + (Math.log1p(value) >= i + 1 ? jump : 0), 0);
  const productivity = frontier(researchScaled);
  const result = frame(el, 300, 'Технологический потенциал до внедрения',
    `Исследования в единицах масштаба: ${fmt(researchScaled, 3)}. ` +
    `Интеллект I=${fmt(selectedI, 3)}. Доступная производительность ${fmt(productivity, 3)}. ` +
    'Показаны плавный рост и добавочные скачки на заданных порогах.');
  const { svg, width, height, colors: c } = result;
  const box = plotBox(width, height, { left: 37, right: 13, top: 51, bottom: 45 });
  const maximum = Math.max(22, researchScaled);
  const ymax = Math.max(1.5, frontier(maximum) * 1.13);
  const range = niceRange(0, ymax, 3);
  const x = scale(0, maximum, box.left, box.right), y = scale(0, range.high, box.bottom, box.top);
  label(svg, 0, 13, 'Производительность', c.muted, 11);
  label(svg, width - 2, 13, `I = ${fmt(selectedI, 3)}`, c.text, 12, 'end');
  line(svg, box.left, 33, box.left + 14, 33, c.lime, 2.5);
  label(svg, box.left + 20, 37, 'Со скачками', c.lime, 11);
  line(svg, box.left + 112, 33, box.left + 126, 33, c.purple, 2.5, '4 3');
  label(svg, box.left + 132, 37, 'Плавный рост', c.purple, 11);
  const xticks = maximum === 22 ? [0, 10, 20] : [0, maximum / 2, maximum];
  cartesian(svg, box, x, y, xticks, range.ticks, c, maximum === 22 ? 0 : 1, 1);
  const samples = Array.from({ length: 181 }, (_, i) => maximum * i / 180);
  path(svg, samples.map(v => [x(v), y(smooth(v))]), c.purple, 2.3, '5 4');
  const milestones = jumps.map((_, i) => ({ index: i, value: Math.expm1(i + 1) })).filter(m => m.value <= maximum);
  const locations = [...new Set([...samples, ...milestones.map(m => m.value)])].sort((a, b) => a - b);
  const stepped = [];
  for (const value of locations) {
    const milestone = milestones.find(m => m.value === value);
    if (milestone) {
      const before = smooth(value) + jumps.slice(0, milestone.index).reduce((a, b) => a + b, 0);
      stepped.push([x(value), y(before)], [x(value), y(before + jumps[milestone.index])]);
    } else stepped.push([x(value), y(frontier(value))]);
  }
  path(svg, stepped, c.lime);
  line(svg, x(researchScaled), box.top, x(researchScaled), box.bottom, c.muted, 1, '3 4');
  circle(svg, x(researchScaled), y(productivity), 4.5, c.lime);
  const rightSide = x(researchScaled) < box.right - 52;
  label(svg, x(researchScaled) + (rightSide ? 8 : -8), y(productivity) + 18,
    fmt(productivity, 2), c.lime, 12, rightSide ? 'start' : 'end', 600);
  label(svg, (box.left + box.right) / 2, height - 5, 'Исследования / масштаб', c.muted, 11, 'middle');
  return { ...result, plot: box, selectedI, productivity };
}

export function thresholdChart(el, { withValue, withoutValue, horizon }) {
  [withValue, withoutValue, horizon].forEach((v, i) => finite(v, `threshold value ${i}`));
  const years = horizon % 10 >= 2 && horizon % 10 <= 4 && !(horizon % 100 >= 12 && horizon % 100 <= 14) ? 'года' : 'лет';
  const result = frame(el, 285, 'Ценность одного проекта около порога',
    `Окно оценки ${horizon} ${years}. Со скачками ${fmt(withValue, 3)} фонда, ` +
    `без скачков ${fmt(withoutValue, 3)} фонда. Учитываются расходы и вероятность исполнения.`);
  const { svg, width, height, colors: c } = result;
  const box = plotBox(width, height, { left: 41, right: 13, top: 35, bottom: 53 });
  const low = Math.min(0, withValue, withoutValue), high = Math.max(0, withValue, withoutValue);
  const span = high - low || 1;
  const range = niceRange(low < 0 ? low - .18 * span : 0, high + .13 * span, 3);
  const y = scale(range.low, range.high, box.bottom, box.top);
  label(svg, 0, 14, 'Чистая ценность, годовые фонды', c.muted, 11);
  for (const tick of range.ticks) {
    line(svg, box.left, y(tick), box.right, y(tick), tick === 0 ? c.muted : c.line, tick === 0 ? 1.2 : 1);
    label(svg, box.left - 8, y(tick) + 4, fmt(tick, range.step < 1 ? 1 : 0, false, true), c.muted, 11, 'end');
  }
  [withValue, withoutValue].forEach((value, i) => {
    const center = box.left + box.width * (.25 + i * .5), barWidth = Math.min(66, box.width * .26);
    const color = value < 0 ? c.pink : i === 0 ? c.purple : c.lime;
    node('rect', { x: center - barWidth / 2, y: Math.min(y(0), y(value)),
      width: barWidth, height: Math.max(.8, Math.abs(y(0) - y(value))), fill: color, rx: 2 }, svg);
    label(svg, center, value >= 0 ? y(value) - 9 : y(value) + 17,
      fmt(value, 2, true), color, 14, 'middle', 600);
    label(svg, center, box.bottom + 21, i === 0 ? 'Со скачками' : 'Без скачков', c.text, 11, 'middle');
  });
  label(svg, (box.left + box.right) / 2, height - 6, `Оценка на ${horizon} ${years}`, c.muted, 11, 'middle');
  return { ...result, plot: box };
}

export function intervalChart(el, cell) {
  const [low, high] = cell.ciPercent;
  [low, high, cell.gainPercent].forEach((v, i) => finite(v, `interval value ${i}`));
  if (low > high) throw new RangeError('Interval bounds are reversed');
  const result = frame(el, 240, 'Неопределённость разницы конечного ВВП',
    `Разница ${fmt(cell.gainPercent, 3)} процента. Приближённый интервал ` +
    `от ${fmt(low, 3)} до ${fmt(high, 3)} процента; ноль означает отсутствие разницы.`);
  const { svg, width, colors: c } = result;
  const minimum = Math.min(0, low), maximum = Math.max(0, high);
  const span = maximum - minimum || .1;
  const domain = [minimum - .12 * span, maximum + .12 * span];
  const left = 19, right = width - 19, centerY = 99, x = scale(...domain, left, right);
  const color = cell.noise || cell.gainPercent === 0 ? c.muted : cell.gainPercent < 0 ? c.pink : c.lime;
  label(svg, 0, 15, 'Интервал разницы ВВП, %', c.muted, 11);
  line(svg, left, 145, right, 145, c.line);
  line(svg, x(0), 42, x(0), 145, c.muted, 1.1, '3 4');
  line(svg, x(low), centerY, x(high), centerY, color, 3.5);
  [low, high].forEach(v => line(svg, x(v), centerY - 9, x(v), centerY + 9, color, 1.5));
  circle(svg, x(cell.gainPercent), centerY, 5, color);
  const digits = Math.max(Math.abs(low), Math.abs(high)) < .1 ? 3 : 2;
  const meanX = Math.min(right - 25, Math.max(left + 25, x(cell.gainPercent)));
  label(svg, meanX, 76, `${fmt(cell.gainPercent, digits, true)}%`, color, 13, 'middle', 600);
  const ticks = minimum < 0 && maximum > 0 ? [minimum, 0, maximum] :
    minimum === 0 && maximum === 0 ? [0] : [minimum, (minimum + maximum) / 2, maximum];
  ticks.forEach((tick, i) => label(svg, x(tick), 164, fmt(tick, digits, false, true), c.muted, 11,
    i === 0 ? 'start' : i === ticks.length - 1 ? 'end' : 'middle'));
  label(svg, 0, 199, `От ${fmt(low, digits, true)}%`, c.muted, 12);
  label(svg, width, 199, `До ${fmt(high, digits, true)}%`, c.muted, 12, 'end');
  label(svg, 0, 228, 'Ноль: нет отличия от постоянного правила', c.muted, 11);
  return result;
}

/** Draw the supplied accounting identity; never invent a missing cash flow. */
export function financeChart(el, flow) {
  const keys = ['B0', 'credit', 'debtService', 'B', 'overhead', 'compensation', 'J', 'refund'];
  keys.forEach(key => finite(flow[key], key, true));
  const { B0, credit, debtService, B, overhead, compensation, J, refund } = flow;
  const epsilon = 1e-8 * Math.max(1, B0 + credit, B);
  if (Math.abs(B0 + credit - debtService - B) > epsilon ||
      Math.abs(overhead + compensation + J + refund - B) > epsilon) {
    throw new RangeError('The supplied finance flow does not balance');
  }
  const result = frame(el, 305, 'Из чего складывается бюджет и куда он направлен',
    `Исходный фонд ${fmt(B0)}, кредит ${fmt(credit)}, обслуживание долга ${fmt(debtService)}. ` +
    `Доступно ${fmt(B)}. Расходы ${fmt(overhead)}, компенсации ${fmt(compensation)}, ` +
    `вложения ${fmt(J)}, возврат ${fmt(refund)}. Все величины в условных денежных единицах.`);
  const { svg, width, colors: c } = result;
  const thirds = [width / 6, width / 2, width * 5 / 6];
  [['Фонд', B0, c.purple], ['Кредит', credit, c.lime], ['Долги', debtService, c.pink]].forEach(([name, value, color], i) => {
    label(svg, thirds[i], 22, name, c.muted, 11, 'middle');
    label(svg, thirds[i], 49, fmt(value, 1, false, true), color, 18, 'middle', 600);
  });
  label(svg, width / 3, 49, '+', c.muted, 16, 'middle');
  label(svg, width * 2 / 3, 49, '−', c.muted, 16, 'middle');
  line(svg, 8, 66, width - 8, 66, c.line);
  label(svg, width / 2, 94, `Доступно: ${fmt(B, 1, false, true)}`, c.text, 15, 'middle', 600);
  label(svg, width / 2, 121, '↓', c.muted, 18, 'middle');
  const left = 5, fullWidth = width - 10, y = 137, barHeight = 29;
  node('rect', { x: left, y, width: fullWidth, height: barHeight, rx: 3, fill: c.line }, svg);
  const parts = [
    { name: 'Расходы', value: overhead, color: c.purple },
    { name: 'Компенсации', value: compensation, color: c.pink },
    { name: 'Вложения', value: J, color: c.lime },
    { name: 'Возврат', value: refund, color: c.muted },
  ];
  let start = left;
  for (const part of parts) {
    const length = B > 0 ? fullWidth * part.value / B : 0;
    node('rect', { x: start, y, width: length, height: barHeight, fill: part.color }, svg);
    if (length >= 45) label(svg, start + length / 2, y + 19,
      fmt(part.value, 1, false, true), c.bg, 11, 'middle', 600);
    start += length;
  }
  label(svg, left, 185, '0', c.muted, 11);
  label(svg, width - left, 185, fmt(B, 1, false, true), c.muted, 11, 'end');
  parts.forEach((part, i) => {
    const px = i % 2 === 0 ? 5 : width / 2 + 5, py = 213 + Math.floor(i / 2) * 43;
    node('rect', { x: px, y: py - 8, width: 7, height: 7, fill: part.color, rx: 1 }, svg);
    label(svg, px + 13, py, part.name, c.muted, 11);
    label(svg, px + 13, py + 18, fmt(part.value, 1, false, true), part.color, 14, 'start', 600);
  });
  label(svg, width - 2, 301, 'Условные денежные единицы', c.muted, 11, 'end');
  return result;
}

/** Categories are sorted, not chronological. One cell equals one saved path. */
export function riskWaffle(canvas, counts, highlight = 'all') {
  const categories = ['negative', 'positive', 'unchanged'];
  if (!['all', ...categories].includes(highlight)) throw new RangeError('Unknown waffle highlight');
  categories.forEach(name => {
    if (!Number.isInteger(counts[name]) || counts[name] < 0) throw new RangeError('Waffle counts must be nonnegative integers');
  });
  const total = categories.reduce((sum, name) => sum + counts[name], 0);
  if (total !== 64 * 64) throw new RangeError('The 64 by 64 waffle requires exactly 4096 paths');
  const width = measuredWidth(canvas), colors = palette(canvas);
  const styles = typeof getComputedStyle === 'function' ? getComputedStyle(canvas) : null;
  const ratioText = styles?.aspectRatio || '1.2';
  const ratioParts = ratioText.split('/').map(v => Number(v.trim()));
  const ratio = ratioParts.every(v => Number.isFinite(v) && v > 0) ? ratioParts[0] / (ratioParts[1] || 1) : 1.2;
  const height = Math.round(width / ratio);
  const dpr = Number.isFinite(globalThis.devicePixelRatio) && globalThis.devicePixelRatio > 0 ? globalThis.devicePixelRatio : 1;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  canvas.style.height = `${height}px`;
  const description = `4096 парных историй: хуже ${counts.negative}, лучше ${counts.positive}, ` +
    `без изменений ${counts.unchanged}. Клетки сгруппированы по исходу.`;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', description);
  canvas.textContent = description;
  const ctx = canvas.getContext('2d');
  if (!ctx) return { width, height, total, columns: 64, rows: 64 };
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.globalAlpha = 1;
  ctx.fillStyle = colors.bg;
  ctx.fillRect(0, 0, width, height);
  const stepX = width / 64, stepY = height / 64, gap = Math.min(1.3, stepX * .23, stepY * .23);
  const fills = { negative: colors.pink, positive: colors.lime, unchanged: colors.muted };
  let cell = 0;
  for (const category of categories) {
    ctx.fillStyle = fills[category];
    ctx.globalAlpha = highlight === 'all' || highlight === category ? 1 : .13;
    for (let i = 0; i < counts[category]; i++, cell++) {
      ctx.fillRect((cell % 64) * stepX + gap / 2, Math.floor(cell / 64) * stepY + gap / 2,
        stepX - gap, stepY - gap);
    }
  }
  ctx.globalAlpha = 1;
  return { width, height, total, columns: 64, rows: 64 };
}
