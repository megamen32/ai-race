/** Markup shells for the interactive teaching experiments. */
const shell = (id, kind, eyebrow, title, lead, fallback, note) => `<section class="interactive-experiment experiment--${kind}" id="${id}" data-experiment="${kind}" aria-labelledby="${id}-title">
  <header class="experiment-heading"><p class="experiment-eyebrow">${eyebrow}</p><h3 id="${id}-title">${title}</h3><p class="experiment-lead">${lead}</p></header>
  <div data-experiment-canvas><p class="experiment-fallback">${fallback}</p></div>
  <p class="experiment-announcement" data-experiment-status role="status" aria-live="polite" tabindex="-1"></p>
  <p class="experiment-scope">${note}</p>
</section>`;

export function renderResourceExperiment() {
  return shell('resource-experiment', 'resources', 'Опыт 01 / Ресурсы и согласие', 'Запустите девять центров',
    'Четыре улучшения. Каждое добавляет два комплекта одного ресурса. Распределите их и соберите шесть голосов.',
    'На старте: денег на 10 центров, чипов на 8, энергии на 3. Б и В поддерживают проект, но их пяти голосов мало. Интерактивный опыт загрузится при включённом JavaScript.',
    'Учебные условия: улучшения одинаково стоят одну карточку; голоса выбираете вы. После сбора ресурсов и согласия исполнение считается надёжным. Экономическая отдача здесь не рассчитывается.');
}

export function renderControlExperiment() {
  return shell('control-experiment', 'control', 'Опыт 02 / Право остановить решение', 'Передайте ресурс. Проверьте власть.',
    'Единица контроля переходит от одной группы к другой. Посмотрите, кто после этого становится необходим для любого решения.',
    'При 5/3/2 только А имеет вето и при пороге 6, и при пороге 7. Передача А→Б даёт 4/4/2: при пороге 6 вето исчезает, при пороге 7 появляется и у Б.',
    'Десять единиц контроля сохраняются. Передача применяется по вашему выбору; интересы участников и согласие на сам передел этот опыт не определяет.');
}

export function renderReformExperiment() {
  return shell('reform-experiment', 'reform', 'Опыт 03 / Следующий поворот', 'Первую реформу вы провели. А вторую?',
    'Сначала А передаёт единицу Б. Затем уступить нужно Б. Выберите правило на оба проекта и попробуйте пройти оба голосования.',
    'Первый проект меняет 5/3/2 на 4/4/2. Во втором у коалиции А+В шесть голосов: при пороге 6 их хватает, при пороге 7 нужно согласие Б.',
    'Процедурный опыт с ручными голосами и надёжным исполнением. Он показывает изменение прав после передела. Самостоятельные мотивы групп, возврат временных полномочий и скорость окостенения здесь не рассчитаны.');
}
