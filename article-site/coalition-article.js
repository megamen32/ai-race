import {summaryMarkup, countryMarkup} from './coalition-article-view.mjs';

const container = document.getElementById('coalition-article-data');
if (container) {
  try {
    const data = JSON.parse(container.textContent);
    if (data.schema !== 'ai-race.coalition-article.v1') throw new Error('Неизвестный формат результатов');
    const objective = document.getElementById('article-objective');
    const pair = document.getElementById('article-country-pair');
    const compensation = document.getElementById('article-compensation');
    const redrawSummary = () => {
      document.getElementById('article-summary-result').innerHTML = summaryMarkup(data, objective.value);
    };
    const redrawCountry = () => {
      document.getElementById('article-country-result').innerHTML = countryMarkup(data, pair.value, compensation.value);
    };
    objective.addEventListener('change', redrawSummary);
    pair.addEventListener('change', redrawCountry);
    compensation.addEventListener('change', redrawCountry);
    for (const control of [objective, pair, compensation]) control.disabled = false;
    document.documentElement.dataset.articleResultsReady = 'true';
  } catch (error) {
    const status = document.getElementById('article-data-status');
    status.hidden = false;
    status.textContent = 'Сохранённые таблицы доступны. Переключение сравнений не запустилось: ' + error.message;
    console.error(error);
  }
}
