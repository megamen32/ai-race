// Bounded explanatory controls. These are not country simulations.
(() => {
  const all = (root, selector) => Array.from(root.querySelectorAll(selector));
  const show = (root, selector, attribute, value) => {
    all(root, selector).forEach(node => {
      if (node.getAttribute(attribute) === value) node.removeAttribute('hidden');
      else node.setAttribute('hidden', '');
    });
  };
  document.querySelectorAll('[data-explain-gates]').forEach(root => {
    const update = () => {
      const resources = all(root, '[data-explain-resource]');
      const ready = resources.every(node => node.checked);
      const missing = resources.filter(node => !node.checked).map(node => ({money:'денег',chips:'чипов',energy:'энергии'})[node.dataset.explainResource]);
      const resourceOutput = root.querySelector('[data-explain-resource-result]');
      resourceOutput.textContent = ready ? 'Комплект ресурсов собран' : 'Не хватает: ' + missing.join(', ');
      resourceOutput.dataset.state = ready ? 'ready' : 'blocked';
      const votes = all(root, '[data-explain-vote]').reduce((sum,node) => sum + (node.checked ? Number(node.dataset.explainVote) : 0), 0);
      const quorum = Number(root.querySelector('[data-explain-quorum]').value);
      const voteOutput = root.querySelector('[data-explain-vote-result]');
      voteOutput.textContent = votes + ' из 10: ' + (votes >= quorum ? 'решение принято' : 'порог ' + quorum + ' не достигнут');
      voteOutput.dataset.state = votes >= quorum ? 'ready' : 'blocked';
    };
    root.addEventListener('change', update);
    update();
  });
  document.querySelectorAll('[data-explain-topologies]').forEach(root => {
    const update = () => {
      const value = root.querySelector('input:checked').value;
      show(root, '[data-explain-layout]', 'data-explain-layout', value);
      root.querySelector('[data-explain-topology-note]').textContent = value === 'horizontal' ? 'Группы согласуют действия между собой.' : 'Группа А координирует исполнение. В этом рисунке ресурсные группы сохраняются.';
    };
    root.addEventListener('change', update);
    update();
  });
  document.querySelectorAll('[data-explain-capability]').forEach(root => {
    const update = () => {
      const value = Number(root.querySelector('[data-explain-research]').value);
      const x = 70 + 3.5 * value;
      const y = 146 - 29 * Math.log1p((x - 70) / 11);
      const step = x < 210 ? 0 : x < 330 ? 1 : 2;
      const dot = root.querySelector('[data-explain-capability-dot]');
      const stepDot = root.querySelector('[data-explain-capability-step]');
      dot.setAttribute('cx', x.toFixed(2));
      dot.setAttribute('cy', y.toFixed(2));
      stepDot.setAttribute('cx', x.toFixed(2));
      stepDot.setAttribute('cy', String(280 - step * 40));
      root.querySelector('[data-explain-capability-note]').textContent = [
        'Возможности растут, первый условный порог ещё впереди.',
        'На схеме пройден первый из двух порогов.',
        'На схеме пройдены оба условных порога.'
      ][step];
    };
    root.addEventListener('input', update);
    update();
  });
  document.querySelectorAll('[data-explain-rewiring]').forEach(root => {
    const notes = {
      appointments:'Назначение меняет представителей, сохраняя различие между тремя группами.',
      resources:'Передача контроля меняет, какая группа распоряжается ресурсом и как оценивает следующий проект.',
      rules:'Изменение правил меняет, чьё согласие нужно для решения и как можно организовать исполнение.'
    };
    const update = () => {
      const value = root.querySelector('input:checked').value;
      show(root, '[data-explain-change]', 'data-explain-change', value);
      root.querySelector('[data-explain-rewiring-note]').textContent = notes[value];
    };
    root.addEventListener('change', update);
    update();
  });
  document.querySelectorAll('[data-explain-reform]').forEach(root => {
    const notes = [
      'Шаг 1. У проекта есть отдающая группа А и получатель Б.',
      'Шаг 2. Б получил ресурс. Следующие решения он оценивает уже из другого положения.',
      'Шаг 3. Новый проект требует уступки Б. Его сопротивление возможно, но полный цикл здесь не рассчитан.'
    ];
    const update = () => {
      const value = root.querySelector('[data-explain-reform-slider]').value;
      show(root, '[data-explain-reform-stage]', 'data-explain-reform-stage', value);
      root.querySelector('[data-explain-reform-note]').textContent = notes[Number(value)];
    };
    root.addEventListener('input', update);
    update();
  });
})();
