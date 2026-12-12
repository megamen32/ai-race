// Explanatory scenes. Numerical experiment widgets remain in the main renderer.
// The interactions below illustrate definitions and explicitly named hypotheses.
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const text = (x, y, value, cls = '', anchor = 'middle') => '<text x="' + x + '" y="' + y + '" class="explain-label ' + cls + '" text-anchor="' + anchor + '">' + esc(value) + '</text>';
const circle = (x, y, r, cls = '') => '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" class="explain-circle ' + cls + '"/>';
const svg = (key, title, description, body, box = '0 0 480 320') => '<svg class="explain-svg" viewBox="' + box + '" role="img" aria-labelledby="explain-' + key + '-title explain-' + key + '-desc"><title id="explain-' + key + '-title">' + esc(title) + '</title><desc id="explain-' + key + '-desc">' + esc(description) + '</desc><defs><marker id="explain-' + key + '-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/></marker></defs>' + body + '</svg>';
const path = (key, d, cls = '', arrow = true) => '<path d="' + d + '" class="explain-path ' + cls + '"' + (arrow ? ' marker-end="url(#explain-' + key + '-arrow)"' : '') + '/>';
const figure = (key, kicker, body, caption) => '<figure class="explain-figure explain-figure--' + key + '" id="explain-' + key + '"><div class="explain-kicker">' + kicker + '</div>' + body + '<figcaption>' + caption + '</figcaption></figure>';
const groupNode = (x, y, letter, cls = '') => circle(x, y, 35, cls) + text(x, y + 7, letter, 'explain-node-letter');
const controlledNode = (x, y, letter, units, cls) => circle(x,y,40,cls) + text(x,y-2,letter,'explain-node-letter') + Array.from({length:units},(_,i) => circle(x+(i-(units-1)/2)*13,y+20,4,cls.replace('explain-','explain-solid-'))).join('');

const strategyDrawing = svg('strategy', 'Мощность, цель и исполнение отвечают на разные вопросы', 'Три разных звена: вычислительная мощность расширяет поиск; целевая функция задаёт, что считать успехом; исполнение превращает выбранный план в изменение страны.',
  path('strategy', 'M126 107 H189') + path('strategy', 'M285 107 H348') +
  '<rect x="52" y="71" width="70" height="70" rx="14" class="explain-chip"/>' +
  [64, 86, 108].map(x => '<path d="M' + x + ' 57 V71 M' + x + ' 141 V155" class="explain-path"/>').join('') +
  '<path d="M38 85 H52 M38 107 H52 M38 129 H52 M122 85 H136 M122 129 H136" class="explain-path"/>' +
  '<path d="M71 105 H103 M87 89 V121" class="explain-path explain-green"/>' +
  circle(239, 107, 39, 'explain-purple') + circle(239, 107, 24, 'explain-purple') + circle(239, 107, 7, 'explain-solid-purple') +
  '<path d="M364 80 V135 H427 M364 112 L387 88 L407 109 L426 74" class="explain-path explain-green"/>' +
  '<path d="M410 75 H427 V92" class="explain-path explain-green"/>' +
  text(87, 190, 'Мощность') + text(239, 190, 'Цель') + text(396, 190, 'Исполнение') +
  text(87, 218, 'объём поиска', 'explain-small') + text(239, 218, 'критерий', 'explain-small') + text(396, 218, 'действие', 'explain-small') +
  '<path d="M66 248 H418" class="explain-path explain-faint"/>' +
  text(240, 280, 'У каждого звена свой предел', 'explain-subtitle'), '0 0 480 310');

const strategicValues = '<div class="explain-value-dimensions" aria-label="Примеры разных критериев стратегической ценности"><span>Доход</span><span>Безопасность</span><span>Самостоятельность</span></div><p class="explain-inset-note">Возможные цели государства. Без числовых весов.</p>';
const ownershipInset = '<div class="explain-ownership"><h4>Владеть и распоряжаться: разные величины</h4><div class="explain-ownership-row"><span>Личные акции</span><strong>100 млн</strong><div class="explain-ownership-track"><i style="width:1%"></i></div></div><div class="explain-ownership-row"><span>Инвестиции под управлением</span><strong>10 млрд</strong><div class="explain-ownership-track"><i style="width:100%"></i></div></div><p>Условный пример из текста. Для модели влияния важен контролируемый ресурс.</p></div>';
const gatesBody = '<div class="explain-gates" data-explain-gates>' +
  '<fieldset class="explain-control-group"><legend>Ресурсы: нужны все три</legend><div class="explain-token-row">' +
  [['money', 'Деньги'], ['chips', 'Чипы'], ['energy', 'Энергия']].map(([key, label]) => '<label class="explain-token"><input type="checkbox" data-explain-resource="' + key + '" checked><span class="explain-token-icon" aria-hidden="true">' + ({money:'₽', chips:'▦', energy:'ϟ'})[key] + '</span><span>' + label + '</span></label>').join('') +
  '</div><div class="explain-gate-result"><span class="explain-logic-symbol" aria-hidden="true">∧</span><output data-explain-resource-result aria-live="polite">Комплект ресурсов собран</output></div></fieldset>' +
  '<fieldset class="explain-control-group"><legend>Голоса: нужна достаточная сумма</legend><div class="explain-token-row">' +
  [['А',5], ['Б',3], ['В',2]].map(([letter,weight], i) => '<label class="explain-token"><input type="checkbox" data-explain-vote="' + weight + '"' + (i < 2 ? ' checked' : '') + '><span class="explain-vote-weight">' + weight + '</span><span>Группа ' + letter + '</span></label>').join('') +
  '</div><label class="explain-select-label">Порог <select data-explain-quorum aria-label="Необходимая сумма голосов"><option value="6">6 из 10</option><option value="7">7 из 10</option><option value="10">10 из 10</option></select></label>' +
  '<div class="explain-gate-result"><span class="explain-logic-symbol" aria-hidden="true">Σ</span><output data-explain-vote-result aria-live="polite">8 из 10: решение принято</output></div></fieldset></div>' + ownershipInset;

const feedbackDrawing = svg('feedback', 'Исполнение проекта меняет следующий политический выбор', 'Ресурсы позволяют предложить проект. Согласие открывает путь к исполнению. Успешное продуктивное исполнение перераспределяет контроль. Новые доли влияют на последующие голосования.',
  text(267,22,'Конкуренты: спрос на ресурсы','explain-small') + path('feedback','M265 36 Q180 21 94 52','explain-cyan explain-dashed') + '<g transform="translate(0 56)">' +
  path('feedback', 'M129 75 H337') + path('feedback', 'M380 112 V228') +
  path('feedback', 'M337 265 H134', 'explain-green') + path('feedback', 'M90 228 V116') +
  circle(90, 75, 38) + '<path d="M68 92 V75 H79 V92 M86 92 V63 H97 V92 M104 92 V53 H115 V92" class="explain-path explain-green"/>' +
  circle(380, 75, 38) + '<path d="M362 76 L374 88 L400 60" class="explain-path explain-purple"/>' +
  circle(380, 265, 38) + '<path d="M360 281 L393 248 M374 246 A12 12 0 0 0 395 263" class="explain-path explain-green"/>' +
  circle(90, 265, 38) + circle(75, 260, 11, 'explain-solid-purple') + circle(104, 255, 8, 'explain-solid-green') + circle(101, 280, 5, 'explain-solid-cyan') +
  text(90, 24, 'Экономика') + text(380, 24, 'Согласие') + text(237,55,'Правила и коалиции','explain-small') +
  text(380, 326, 'Исполнение') + text(90, 326, 'Контроль') +
  text(240, 244, 'при успехе', 'explain-small') +
  text(242, 138, 'Сегодняшний проект', 'explain-small') + text(242, 166, 'меняет завтрашний торг', 'explain-small') + '</g>',
  '0 0 480 410');

const metricIcon = (key, body) => svg('metric-' + key, 'Условный знак метрики', 'Схема определения, без числовой оценки.', body, '0 0 120 76');
const metricRows = [
  ['blocked', 'Исполняют ли полезное?', 'Заблокированные выгодные предложения / все выгодные предложения', metricIcon('blocked', circle(28,38,19,'explain-purple') + circle(89,38,19,'explain-green') + '<path d="M76 25 L102 51 M102 25 L76 51" class="explain-path explain-purple"/>')],
  ['strong', 'Можно ли подвинуть сильных?', 'Доля исполненных проектов, где крупнейшие держатели уступили контроль', metricIcon('strong', circle(28,38,23,'explain-purple') + circle(96,38,13,'explain-green') + path('metric-strong','M55 38 H76','explain-green'))],
  ['investment', 'Сколько дошло до дела?', 'Продуктивные вложения / доступный фонд', metricIcon('investment', '<path d="M15 22 H108 M15 55 H76" class="explain-path explain-heavy explain-purple"/><path d="M15 55 H76" class="explain-path explain-heavy explain-green"/>')],
  ['control', 'Кому достался контроль?', 'Доли держателей и их концентрация после проекта', metricIcon('control', circle(28,39,23,'explain-solid-purple') + circle(76,29,17,'explain-solid-green') + circle(92,59,11,'explain-solid-cyan'))],
  ['regret', 'Выгодно ли выйти из правил?', 'Лучший выигрыш при одностороннем изменении стратегии минус текущий', metricIcon('regret', '<path d="M18 57 H105" class="explain-path explain-faint"/><path d="M28 52 V37 M92 52 V17" class="explain-path explain-green"/>' + path('metric-regret','M35 32 L82 16','explain-purple'))]
];
const dashboardBody = '<div class="explain-metrics">' + metricRows.map(([key,title,meaning,icon]) => '<div class="explain-metric explain-metric--' + key + '">' + icon + '<div><h4>' + title + '</h4><p>' + meaning + '</p></div></div>').join('') + '</div>';

const topologyBody = '<div data-explain-topologies><fieldset class="explain-switch"><legend>Один набор групп, два маршрута</legend><label><input type="radio" name="explain-topology" value="horizontal" checked>Горизонтальный</label><label><input type="radio" name="explain-topology" value="vertical">Вертикальный</label></fieldset>' +
  svg('topologies', 'Два маршрута координации одних и тех же групп', 'В горизонтальном маршруте три группы связаны взаимным согласованием. В вертикальном выбранная группа А координирует исполнение через две направленные связи. Состав групп не меняется.',
  '<g data-explain-layout="horizontal">' + path('topologies','M148 215 L222 95','explain-purple',false) + path('topologies','M258 95 L332 215','explain-purple',false) + path('topologies','M315 245 H165','explain-purple',false) + groupNode(130,245,'Б','explain-green') + groupNode(240,65,'А','explain-purple') + groupNode(350,245,'В','explain-cyan') + text(240,169,'Взаимное', 'explain-small') + text(240,195,'согласование','explain-small') + '</g>' +
  '<g data-explain-layout="vertical" hidden>' + path('topologies','M224 97 L149 216','explain-green') + path('topologies','M256 97 L331 216','explain-green') + groupNode(130,245,'Б','explain-green') + groupNode(240,65,'А','explain-purple') + groupNode(350,245,'В','explain-cyan') + circle(240,65,46,'explain-purple explain-dashed') + text(240,166,'Координатор А','explain-small') + text(240,192,'ведёт исполнение','explain-small') + '</g>', '0 0 480 300') +
  '<p class="explain-live" data-explain-topology-note aria-live="polite">Группы согласуют действия между собой.</p></div>';

const capabilityCurve = Array.from({length:71}, (_,i) => {const x=70+i*5; return (i?'L':'M') + x + ' ' + (146-29*Math.log1p((x-70)/11)).toFixed(2);}).join(' ');
const capabilityBody = '<div data-explain-capability>' + svg('capability','Исследования, возможности и технологические пороги','Верхняя кривая показывает заданный в модели логарифмический рост возможностей. Нижняя ступенчатая линия отдельно показывает условный пороговый вклад в продуктивность. Масштаб схематический и не соответствует стране или числу лет.',
  text(70,23,'Возможности ИИ','explain-small','start') +
  '<path d="M70 35 V150 H427 M70 185 V284 H427" class="explain-path explain-axis"/>' +
  '<path d="' + capabilityCurve + '" class="explain-path explain-purple explain-curve"/>' +
  '<path d="M210 37 V283 M330 37 V283" class="explain-path explain-faint explain-dashed"/>' +
  text(70,178,'Пороговая прибавка','explain-small','start') +
  '<path d="M70 280 H210 V240 H330 V200 H420" class="explain-path explain-green explain-curve"/>' +
  '<circle cx="245" cy="' + (146-29*Math.log1p(175/11)).toFixed(2) + '" r="8" class="explain-solid-purple" data-explain-capability-dot/>' +
  '<circle cx="245" cy="240" r="8" class="explain-solid-green" data-explain-capability-step/>' +
  text(245,317,'Накопленные исследования','explain-small'), '0 0 480 338') +
  '<label class="explain-range-label">Исследований: от меньшего к большему<input type="range" min="0" max="100" value="50" step="1" data-explain-research aria-label="Условный запас исследований"></label>' +
  '<output class="explain-live" data-explain-capability-note aria-live="polite">На схеме пройден первый из двух порогов.</output>' +
  '<div class="explain-adoption"><span>Новые возможности</span><span class="explain-plus">+</span><span>Ресурсы внедрения</span><span class="explain-plus">→</span><strong>Изменение выпуска</strong></div></div>';

const couplingDrawing = svg('coupling','Страны конкурируют на общем рынке чипов','Три страны формируют спрос на общий рынок чипов. При ограниченном предложении изменение спроса одной страны меняет условия для остальных. Круги не показывают реальные размеры экономик.',
  circle(85,65,45,'explain-purple') + circle(240,65,45,'explain-green') + circle(395,65,45,'explain-cyan') +
  text(85,72,'США') + text(240,72,'Китай') + text(395,72,'Россия') +
  path('coupling','M85 114 Q85 193 190 220','explain-purple') +
  path('coupling','M240 114 V198','explain-green') +
  path('coupling','M395 114 Q395 193 290 220','explain-cyan') +
  text(240,154,'Спрос','explain-small') +
  '<ellipse cx="240" cy="245" rx="102" ry="48" class="explain-market"/>' +
  '<rect x="201" y="224" width="23" height="23" rx="4" class="explain-chip"/><rect x="229" y="224" width="23" height="23" rx="4" class="explain-chip"/><rect x="257" y="224" width="23" height="23" rx="4" class="explain-chip"/>' +
  text(240,274,'Общий рынок','explain-small') +
  text(240,327,'Предложение ограничено','explain-small'), '0 0 480 350');

const rewiringBody = '<div data-explain-rewiring><fieldset class="explain-switch"><legend>Что меняет руководитель</legend><label><input type="radio" name="explain-rewire" value="appointments" checked>Людей</label><label><input type="radio" name="explain-rewire" value="resources">Ресурсы</label><label><input type="radio" name="explain-rewire" value="rules">Правила</label></fieldset>' +
  svg('rewiring','Три рычага воздействия на систему групп','Иллюстрация различает замену представителей группы, перераспределение контроля над ресурсами и изменение связей согласования. Это постановка вопросов о лидерстве, а не рассчитанный эффект конкретного правителя.',
  path('rewiring','M124 221 L221 88','explain-faint',false) + path('rewiring','M260 89 L357 221','explain-faint',false) + path('rewiring','M139 245 H341','explain-faint',false) +
  groupNode(104,245,'А','explain-purple') + groupNode(240,65,'Б','explain-green') + groupNode(376,245,'В','explain-cyan') +
  '<g data-explain-change="appointments">' + circle(104,245,48,'explain-purple explain-dashed') + '<circle cx="240" cy="174" r="13" class="explain-circle explain-purple"/><path d="M215 210 Q240 181 265 210" class="explain-path explain-purple"/>' + path('rewiring','M206 188 Q159 175 128 204','explain-purple') + text(240,310,'Кто представляет группу','explain-small') + '</g>' +
  '<g data-explain-change="resources" hidden>' + path('rewiring','M128 212 Q150 126 213 87','explain-green') + circle(164,139,14,'explain-solid-green') + text(290,182,'Передача','explain-small') + text(290,207,'контроля','explain-small') + text(240,310,'Кто распоряжается ресурсом','explain-small') + '</g>' +
  '<g data-explain-change="rules" hidden>' + path('rewiring','M140 245 H337','explain-purple') + '<path d="M218 215 V273 M260 215 V273" class="explain-path explain-green"/>' + text(240,180,'Согласование','explain-small') + text(240,310,'Чьё согласие требуется','explain-small') + '</g>', '0 0 480 340') +
  '<p class="explain-live" data-explain-rewiring-note aria-live="polite">Назначение меняет представителей, сохраняя различие между тремя группами.</p></div>';

const reformBody = '<div data-explain-reform><div class="explain-hypothesis">Полный цикл ещё не рассчитан</div>' +
  svg('reform','Получатель ресурса может стать противником следующего передела','Три сохраняющиеся группы А, Б и В. Вначале предложение передаёт контроль от А к Б. После исполнения Б становится получателем ресурса. Следующий проект требует уступки уже от Б. Возможное сопротивление этому следующему шагу является гипотезой, не новым результатом расчёта.',
  '<g data-explain-reform-stage="0">' + controlledNode(111,172,'А',5,'explain-purple') + controlledNode(348,100,'Б',3,'explain-green') + controlledNode(348,255,'В',2,'explain-cyan') + path('reform','M156 154 Q248 112 302 104','explain-green') + text(240,30,'Первый передел','explain-subtitle') + text(208,250,'А уступает Б','explain-small') + '</g>' +
  '<g data-explain-reform-stage="1" hidden>' + controlledNode(111,172,'А',4,'explain-purple') + controlledNode(348,100,'Б',4,'explain-green') + controlledNode(348,255,'В',2,'explain-cyan') + circle(348,100,51,'explain-green explain-dashed') + text(240,23,'После исполнения','explain-subtitle') + text(190,253,'Б получил ресурс','explain-small') + '</g>' +
  '<g data-explain-reform-stage="2" hidden>' + controlledNode(111,172,'А',4,'explain-purple') + controlledNode(348,100,'Б',4,'explain-green') + controlledNode(348,255,'В',2,'explain-cyan') + path('reform','M348 147 V209','explain-cyan explain-dashed') + circle(348,179,17,'explain-purple explain-question') + text(348,187,'?','explain-node-letter') + text(240,23,'Следующий передел','explain-subtitle') + text(177,239,'Теперь уступить','explain-small') + text(177,267,'предлагают Б','explain-small') + '</g>', '0 0 480 315') +
  '<p class="explain-inset-note">Точки: единицы контроля. Во всех трёх шагах их десять.</p>' +
  '<label class="explain-range-label">Проследить смену интересов<input type="range" min="0" max="2" step="1" value="0" data-explain-reform-slider aria-label="Стадия условного передела ресурсов"></label>' +
  '<output class="explain-live" data-explain-reform-note aria-live="polite">Шаг 1. У проекта есть отдающая группа А и получатель Б.</output></div>';

export function renderDelegationFigure({trigger, otherwise, donorLargest, coordinationOnly} = {}) {
  if (trigger !== 'donor_largest' || coordinationOnly !== true) {
    throw new Error('Review the delegation explanation for a changed trigger or experiment scope.');
  }
  for (const branch of [otherwise, donorLargest]) {
    if (!branch || !Number.isInteger(branch.quorum) || branch.quorum < 1 || branch.quorum > 10 ||
        !Number.isFinite(branch.delegation) || branch.delegation < 0 || branch.delegation > 1) {
      throw new Error('Delegation diagram requires source-derived vote counts and authority values.');
    }
  }
  const amount = value => String(value).replace('.', ',');
  const branch = (x, settings, color) =>
    Array.from({length:10},(_,i) => circle(x+(i-4.5)*16,148,5,i<settings.quorum?'explain-solid-green':'explain-muted-circle')).join('') +
    text(x,184,settings.quorum + ' из 10','explain-subtitle') +
    circle(x,249,27,color) +
    (settings.delegation > 0
      ? circle(x,249,39,color + ' explain-dashed') + '<path d="M' + (x-10) + ' 249 H' + (x+10) + ' M' + x + ' 239 V259" class="explain-path ' + color + '"/>'
      : '<path d="M' + (x-13) + ' 249 H' + (x+13) + '" class="explain-path"/>') +
    text(x,310,'Делегирование: ' + amount(settings.delegation),'explain-small');
  const description = 'Донор среди крупнейших: нужно ' + donorLargest.quorum + ' из десяти единиц контроля, параметр временного делегирования ' + amount(donorLargest.delegation) + '. В остальных проектах: ' + otherwise.quorum + ' из десяти, делегирование ' + amount(otherwise.delegation) + '. Полномочия относятся к центральному исполнению; долей собственности они не являются.';
  const drawing = svg('delegation','Правило голосования и делегирования из сохранённого расчёта',description,
    text(240,32,'Донор среди крупнейших?','explain-small') +
    path('delegation','M214 49 Q128 65 122 106','explain-purple') +
    path('delegation','M266 49 Q352 65 358 106') +
    text(103,78,'Да','explain-small') + text(376,78,'Нет','explain-small') +
    branch(122,donorLargest,'explain-purple') + branch(358,otherwise,''),
    '0 0 480 336');
  return figure('delegation','Логика найденного общего правила',drawing,
    '<strong>Правило задаёт порог голосования и временные полномочия.</strong> Параметр делегирования относится к центральному исполнению, а не к собственности. При нескольких крупнейших держателях донор и координатор могут различаться. Это результат сравнения общих правил; устойчивость самостоятельных стратегий проверяется отдельно.');
}

export const figures = Object.freeze({
  strategy: figure('strategy','Три разных вопроса',strategyDrawing + strategicValues,'<strong>Больше вычислений не задаёт цель и не исполняет решение.</strong> Мощность поиска, критерий успеха и возможность провести план различаются. Выручка описывает лишь одну сторону стратегической ценности.'),
  gates: figure('gates','Два разных условия',gatesBody,'<strong>Ресурсы собираются по принципу «нужно всё», голоса по правилу достаточной суммы.</strong> Переключите условия в примере. Принятое решение ещё должно пройти исполнение.'),
  feedback: figure('feedback','Обратная связь',feedbackDrawing,'<strong>Экономика, правила и интересы групп соединены одной петлёй.</strong> Успешное продуктивное исполнение перераспределяет контроль и меняет следующий торг. Международный спрос тем временем влияет на доступность ресурсов.'),
  dashboard: figure('dashboard','Что выходит из расчёта',dashboardBody,'<strong>Пять разных измерений политической воли.</strong> Они различают отказ от полезного проекта, уступку сильных, использование фонда, распределение контроля и устойчивость соглашения. Условные знаки здесь не содержат числовых результатов.'),
  topologies: figure('topologies','Связи, по которым идёт решение',topologyBody,'<strong>Меняется маршрут координации, состав групп остаётся тем же.</strong> Это две схемы связей. Выборы, подотчётность и возможность сменить власть требуют отдельного описания политического устройства.'),
  capability: figure('capability','ИИ внутри экономической модели',capabilityBody,'<strong>Исследования наращивают возможности, а технологический порог меняет отдачу внедрения.</strong> Кривая возможностей и пороговая прибавка показаны отдельно. Масштаб условный; для изменения выпуска нужны ещё и ресурсы внедрения.'),
  coupling: figure('coupling','Внутреннее решение, внешние последствия',couplingDrawing,'<strong>Соперники покупают ресурсы на общем рынке.</strong> При ограниченном предложении дополнительный спрос одной страны меняет условия для остальных. Размеры кругов не обозначают размеры реальных экономик.'),
  rewiring: figure('rewiring','Рычаги руководителя',rewiringBody,'<strong>Сменить людей, перераспределить ресурс и изменить право голоса означают разные вмешательства.</strong> Схема помогает разделить роль руководителя и устройство системы. Их эффекты нужно проверять отдельно.'),
  reform: figure('reform','Почему одного поворота может не хватить',reformBody,'<strong>Получатель прошлого передела может сопротивляться следующему.</strong> Группы А, Б и В сохраняются, меняется их положение. Рисунок иллюстрирует возможный механизм окостенения; полный цикл реформ пока не рассчитан.')
});
