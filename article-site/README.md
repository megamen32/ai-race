# Article and research laboratory

`article.md` is the authoritative prose: the text as published on Habr. `scripts/build_coalition_article.mjs` renders its fifteen chapters and end matter ("На чьих плечах", "Откуда цифры"); `<!-- interactive:NAME -->` markers place the resource experiment, the W and threshold diagrams, the turns and width charts and the country multipliers next to the paragraphs they illustrate, and `<!-- collapse:programmes -->` folds the 37-programme tables under their published title. Unknown, repeated or missing markers and an unexpected chapter count stop the build. `scripts/build_article_site.mjs` keeps the historical v9 scene map for `v9.html`.

`scripts/article_figures.mjs` supplies explanatory diagrams with `article-site/figures.css`; `figures.js` remains an empty compatibility asset. `scripts/article_experiments.mjs`, `article-site/experiments.js` and `site/coalition-state.mjs` implement finite resources, applied control transfers and two sequential reforms with saved attempts. Their manual votes and assumed reliable execution are labelled explicitly.

The exact veto game, saved rule comparisons and country figures read published JSON through `scripts/article_chart_data.mjs`. `article-site/research.js` and `research-view.mjs` share browser and initial-render markup. A reader ballot constrains only the first speaker; the remaining speakers use the existing exact backward induction. Saved comparisons preserve their own rule, baseline and uncertainty. No additional dependencies are required.

The existing laboratory in `site/` keeps its tested mathematics and data export. The build copies it to `_site/lab/`, adds a return link, and versions all local module, stylesheet and JSON URLs with the publication SHA, including nested imports. Source modules remain Node-importable and the research JSON is preserved byte for byte.

## Build

Use Node.js 22 or later. CI uses Node.js 24.

```bash
npm ci --prefix article-site --ignore-scripts
npm run --prefix article-site build
python3 -m http.server 8000 --bind 127.0.0.1 --directory _site
```

Open `http://127.0.0.1:8000/` for the article and `http://127.0.0.1:8000/lab/` for the laboratory. Only the generated `_site/` folder is published. Dependencies, QA receipts, and research source files remain outside it.

## Browser verification

Pass an existing Chromium executable. The check creates a new temporary profile, exercises native clicks and Enter activation, verifies consequences and saved comparisons on both pages at 1440, 390 and 360 px, and saves a JSON receipt and screenshots. On failure it also saves the current DOM and input properties. It does not use a personal browser profile or download a browser.

```bash
npm run --prefix article-site check:browser -- --browser /path/to/chromium
node scripts/check_article_site.mjs --browser /path/to/chromium --url https://megamen32.github.io/ai-race/ --out out/article-live-qa
```

Laboratory checks and the data-export contract remain documented in [docs/site.md](../docs/site.md).

## Scope of the results

Chart sources are linked next to each figure and pinned to the study commit. The v9 rule comparison optimizes a common rule; it does not establish an equilibrium among independent countries. Country multipliers are conditional economic scenarios, not forecasts or political-system rankings. Persistent control changes are represented; resistance to returning temporary authority and the rate of institutional ossification are not yet computed.


## Maintaining scientific updates

Keep `article_chart_data.mjs` as the boundary for published numerical values and the selected `winningRule`. The rule comes directly from the saved default cell, including its trigger, vote thresholds, and temporary authority; new research should update the canonical data and provenance rather than hardcode presentation values.

When `article.md` changes, reconcile the explicit scene map in `build_article_site.mjs` with every revised paragraph and table. Preserve its unplaced/duplicate block checks and verify the resulting text/figure layout at normal browser zoom. The independent laboratory remains in `site/` and is copied into the published `/lab/` path.
