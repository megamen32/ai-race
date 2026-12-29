# План v10 и границы результата

Задание: новые режимы, вся расчётная математика, отдельная ветка и PR для ручного слияния владельцем. База: `447d102`; ветка: `feat/v10-regime-search`. Старые версии и архивы сохраняются.

1. A: операционные D/T/H, каталог 7 264 канонических правил, текущая игра предложений и личные полезности. Полный поиск на конечной поисковой выборке в базовой точке.
2. B: непрерывная укоренённость, переменный курс, отдельные права решения, спорный возврат, 5 и 10 фиксированных перестроек. Карта λ × β × σ × горизонт.
3. C: чистка как добровольно выбранное действие с двумя пересчитанными ветвями, потерей выпуска, компетентности и информационным страхом. Полная сетка m × χ × ξ, контроль одинаковой информации, цены полномочий и нормировки влияния.
4. D: матрицы выбранных D/T/H для каждой точки карты, отдельный расширенный поиск односторонних отклонений в базовой точке. Равновесие ограниченной игры не выдаётся за глобальное равновесие.
5. E: аналитические пороги W при физических ограничениях, независимые случайные выборки, специализация и общий выпуск как разные цели; перенос временных рядов исполнения в отдельный стресс-сценарий.

У всех сравнений отдельные search/validation/final, общие случайные числа внутри сравнения и зафиксированные до final кандидаты. Название «найденный» сохраняется там, где полного поиска по заданному классу нет.

Дополнительные проверки: исторический v9 на исходном коде и runtime; независимые тестовые копии ядра; другая версия NumPy; воспроизводимая страница и фигуры. Исторический replay не доказывает аналитическую вложенность нового политического процесса в v9.

Эмпирическое измерение национальных W выделено в отдельную калибровку. Конечные отношения факт/цель не заменяют отсутствующие годовые планы.

Рабочая копия: `/home/roomhacker/worktrees/ai-race/v10-regime-search-20261212` на server-44. Временная сборка и виртуальные окружения: `out/`. Внешние серверные LLM-агенты не используются. Публикация результата: PR; слияние выполняет владелец.

## Продолжение F от 13 декабря 2026

Новое задание: `docs/v10-f-assignment-20261213.md`, дословная копия приложенной версии (4). Фактическая база нового расчёта: `a5a36afa8c7f3a60197a9d0d7ee02e0312b1c333`, merge PR #12. Ветка: `feat/v10-f-width-recursion-20261213`. Рабочая копия: `/home/roomhacker/worktrees/ai-race/v10-f-width-20261213` на server-44.

1. **F0:** зафиксировать источник, окружение и уже законченные результаты A–E; сохранить старые ядра без изменений. Данные WDI и Forbes, их контрольные суммы, полные знаменатели и индивидуальные остатки находятся в `data/v10_f/`.
2. **Первый новый расчёт: ширина одного уровня.** Отдельное ядро `versions/v10_width` расширяет физический и политический процесс v10. Общее число участников, включая действующего лидера: 2, 3, 4, 6, 8, 12, 20. Полный ресурс одинаков. Доверие, автономный бюджет и подражание заданы отдельно от класса режима. Протокол: `docs/v10-width-protocol.md`; исполняемый поиск: `scripts/run_v10_width_study.py`.
3. **Малый стенд:** независимая аналитика, бухгалтерские инварианты, воспроизведение старого интерфейса и сравнение точных/приближённых политических примитивов. Превышение ошибки приближения над эффектом запрещает вывод о подтверждённом победителе, но не мешает измерять сходимость.
4. **F2–F3 после проверки ширины:** реальный Forbes, 50/80/90% явного представления с политически активным остатком, шесть стран в номинале и ППС, перенос прежних политик и новый поиск. Нынешний синтетический прогон ширины не является выполнением этого пункта.
5. **F4 после F2–F3:** физическая глубина 1–4, смешанные классы и межветвевые сделки при неизменных конечных активах. Размер вычислительного блока не создаёт политическую глубину.

Наличие внутреннего оптимума ширины — проверяемая гипотеза. При монотонности, плато или максимуме на краю сетки результат описывается именно так. Лучший проверенный n выбирается на validation; независимый final служит оценкой этого выбора.

## Independent width confirmation, 13 December 2026

The completed 196-case width pilot is preserved at `out/v10-width-20261213` (engine 0561a0a9). This task continues the existing width worktree and branch; no new worktree or server LLM is used. The attached revision (5) exactly matches `docs/v10-f-assignment-20261213.md` by SHA-256.

The scoped perfect-incumbent extension is commit 648578e; default behavior replays the pilot bit-for-bit on the actual 60-year path. `scripts/confirm_v10_width.py` freezes 42 cases / 112 GDP policies and 472 comparisons from pilot validation, then uses a new seed and 1024 paths. Five cohorts cover baseline, no imitation, matched autonomy zero/half, and fixed incumbent share; a sixth intervention changes only the focal T incumbent trust. Selected policies also receive joint precision refinement on 128 paths. GDP is the sole primary outcome; finite refinement is not a rigorous exact-game error bound.

Owner: this continuation session. Working copy remains `/home/roomhacker/worktrees/ai-race/v10-f-width-20261213`; unique results will be preserved under `versions/v10_width/results`, with raw run data at `out/v10-width-confirmation-20261213`. Submit a separate PR after full numerical execution, report validation and CI; merge remains manual by the repository owner.

## Width confirmation completion, 13 December 2026

The full run completed successfully at 2026-12-13 17:26:17 UTC (20:26:17 Moscow): 42 primary cases, 112 frozen policies, 1024 fresh paths each, and 18 joint-precision audit cases on 128 paths. The original 196-case pilot is preserved. Computation used engine commit a96ea34447cafef7de775a87e6a7e7f4b9bf1fb7. The owned transient systemd service exited with status 0 and was stopped.

Published evidence: `docs/v10-width-results.md`, `docs/figures/v10-width/`, and `versions/v10_width/results/`, including raw confirmation/audit paths, frozen inputs, runtime completion, 48 passing width tests, source-compatibility evidence and independent recomputation of all 472 primary intervals. The largest independent interval discrepancy is 1.0732037480920553e-10.

Findings: after measured finite refinement the baseline D/T/H candidate sets all retain n = 6, 8, 12, 20. The focal fully trusting T incumbent has the interior candidate set {8, 12}; no unique width or exact-large-game convergence is certified. Baseline D-T separation largely disappears with equal autonomous budget fractions, and removing imitation leaves the separately selected baseline gap almost unchanged. These are conditional synthetic-model findings for frozen best-found policies.

A separate PR is the delivery target. The working copy, original pilot and completed full run remain preserved until review/merge; they contain the scientific source data. No additional worktrees were created. Merge remains manual by the repository owner.


## v11: шаг 2, отдельный вычислительный протокол

Шаг 1 согласован в новом задании. Шаг 2 оформлен в [v11-computation-protocol.md](v11-computation-protocol.md); литературный поиск в [v11-related-work.md](v11-related-work.md). Исправлены persistent-incumbent override и полнота экспорта PR17. Каталог, входные миры и power-preflight воспроизводимы; экономических прогонов v11 ещё нет. Следующий этап: физический журнал z/активов, информационные состояния и динамический решатель, затем ворота G1–G3. Повторное согласование шага 1 не требуется.
