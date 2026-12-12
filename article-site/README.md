# Article and research laboratory

`article.md` is the authoritative prose. `scripts/build_article_site.mjs` composes it into 21 editorial scenes, alternating text, diagrams, and interactive figures. Every body block is tracked; missing or duplicate prose stops the build. The ossification sequence remains explicitly marked as a hypothesis that has not been fully computed.

`scripts/article_figures.mjs` supplies explanatory diagrams with their own `article-site/figures.css` and `article-site/figures.js` assets. The saved veto, rule-comparison, and country figures continue to read published JSON through `scripts/article_chart_data.mjs`; illustrative resource limits and conceptual controls are labelled separately. The selected common rule is read from the saved default cell, with no fallback quorum or invented delegation value. No additional dependencies are required.

The existing laboratory in `site/` keeps its own tested mathematics and data export. The build copies it to `_site/lab/` without changing the research modules or data. It adds only a return link to the built laboratory page.

## Build

Use Node.js 22 or later. CI uses Node.js 24.

```bash
npm ci --prefix article-site --ignore-scripts
npm run --prefix article-site build
python3 -m http.server 8000 --bind 127.0.0.1 --directory _site
```

Open `http://127.0.0.1:8000/` for the article and `http://127.0.0.1:8000/lab/` for the laboratory. Only the generated `_site/` folder is published. Dependencies, QA receipts, and research source files remain outside it.

## Browser verification

Pass an existing Chromium executable. The check creates a new temporary profile, exercises native clicks and range keyboard controls, checks narrow layouts, and saves a JSON receipt and screenshots. It does not use a personal browser profile or download a browser.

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
