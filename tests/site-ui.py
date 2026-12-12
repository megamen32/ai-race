#!/usr/bin/env python3
"""Optional real-browser acceptance check; requires the Playwright Python package.

python tests/site-ui.py --browser /path/to/chromium
python tests/site-ui.py --url https://megamen32.github.io/ai-race/lab/

Without --url, serve the site under /ai-race/, as on GitHub Pages.
Screenshots and the report go to ignored out/site-qa/.
"""
import argparse
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urljoin
from urllib.request import urlopen

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def numeric_text(text):
    return Decimal(''.join(text.replace('\N{MINUS SIGN}', '-').replace('%', '').split()).replace(',', '.'))


def rounded(value, digits):
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def fraction(value):
    return Fraction(int(value['numerator']), int(value['denominator']))


class PagesHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if not self.path.startswith("/ai-race/"):
            self.send_error(404)
            return
        self.path = self.path[len("/ai-race"):]
        super().do_GET()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Optional Chromium executable")
    parser.add_argument("--url", help="Check a deployed site instead of local files")
    args = parser.parse_args()
    output = ROOT / "out" / "site-qa"
    output.mkdir(parents=True, exist_ok=True)
    server = None
    if args.url:
        url = args.url
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(PagesHandler, directory=ROOT / "site"))
        Thread(target=server.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:" + str(server.server_port) + "/ai-race/"
    # Expected scientific values come from the saved artifact, never from the
    # DOM or an invocation of the browser's own mathematical implementation.
    with urlopen(urljoin(url, 'data/research.json')) as handle:
        research = json.load(handle)
    cells = [cell for cell in research['sharedRules']['cells'] if cell['n'] == 3]
    veto = research['veto']
    errors = []
    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    try:
        with sync_playwright() as playwright:
            options = {"headless": True}
            if args.browser:
                options["executable_path"] = args.browser
            browser = playwright.chromium.launch(**options)
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)

            def open_page():
                response = page.goto(url, wait_until="networkidle")
                check("HTTP 200", response.status == 200)
                page.wait_for_selector('html[data-ready="true"]', timeout=15000)

            def value(id_):
                return page.locator("#" + id_).inner_text()

            def slider(id_, value_):
                page.locator("#" + id_).evaluate(
                    "(element, value) => {element.value = value; element.dispatchEvent(new Event('input', {bubbles:true}));}",
                    str(value_),
                )

            def saved_number(id_, expected, digits):
                return numeric_text(value(id_)) == rounded(expected, digits)

            def formatted(expected, digits):
                # Intl only formats an independently loaded expected number.
                return page.evaluate("([value, digits]) => new Intl.NumberFormat('ru-RU', {maximumFractionDigits: digits}).format(value)",
                                     [expected, digits])

            open_page()
            check("Six SVG charts and a canvas", page.locator(".chart svg").count() == 6 and page.locator("canvas").count() == 1)
            check("No load error", not page.locator("#data-error").is_visible())
            page.screenshot(path=str(output / "desktop.png"))
            page.locator('[data-perspective="holder"]').click()
            mode = veto['public_best_mode']
            money, power = veto['partition']['money'], veto['partition']['power']
            private_gain = float(fraction(money[mode][0])-fraction(money[3][0])
                                 +fraction(power[mode][0])-fraction(power[3][0]))
            check("Holder's displayed loss follows the saved exact coefficients", private_gain < 0
                  and saved_number("hero-number", private_gain, 3)
                  and "negative" in page.locator("#hero-number").get_attribute("class"))

            page.locator("#more-money").click()
            check("Extra money does not remove power bottleneck", value("resource-title-capacity") == "3")
            page.locator("#fix-bottleneck").click()
            check("Binding resource changes capacity", value("resource-title-capacity") == "6")

            check("Five votes cannot meet quorum six", "остановлен" in value("coalition-result"))
            page.locator('[data-group="0"]').click()
            check("Coalition can approve", "принять" in value("coalition-result"))
            page.locator('[data-quorum="10"]').click()
            page.locator('[data-group="2"]').click()
            check("Unanimity gives each group a veto", "остановлен" in value("coalition-result"))
            slider("control-a", 8)
            check("Control total remains ten at extreme", value("control-b-value") == "1" and value("control-c-value") == "1")

            slider("influence", 0)
            check("Zero-influence vote follows the saved game",
                  ("Проект остановлен" in value("veto-decision")) == (veto['vote_at_zero']['outcome'] == 3))
            slider("influence", 1)
            check("Reference-influence vote follows the saved game",
                  ("Проект остановлен" in value("veto-decision")) == (veto['reference_vote']['outcome'] == 3))
            page.locator("#exact-threshold").click()
            threshold = fraction(veto['veto_groups'][0]['weakly_prefers_pause_region']['lower'])
            boundary = next(point for point in veto['partition']['points'] if fraction(point['influence']) == threshold)
            check("Exact rational boundary is handled", value("private-gain") == "0"
                  and ("Проект остановлен" in value("veto-decision")) == (boundary['outcome'] == 3))
            page.locator("#influence").focus()
            page.keyboard.press("Home")
            check("Slider works from keyboard", value("influence-value") == "0")

            page.locator('[data-finance="failed"]').click()
            check("Failed project has no investments or new credit", value("budget-investment") == "0" and value("budget-available") == "80")
            page.locator('[data-finance="pause"]').click()
            check("Pause retains debt service", "80" in value("finance-summary"))
            page.locator('[data-finance="executed"]').click()
            check("Executed budget reconciles", value("budget-investment") == "92,5")
            slider("compensation", 50)
            check("Compensation reduces productive investment", value("budget-investment") == "60")

            jumps = research['technology']['jumps']
            for level in range(1, len(jumps)+1):
                page.locator("#next-milestone").click()
                productivity = 1+.1*level+sum(jumps[:level])
                check("Saved technology milestone " + str(level), "×"+formatted(productivity, 2) in value("frontier-summary"))
            check("Last milestone disables the next button", page.locator("#next-milestone").is_disabled())
            page.locator('[data-horizon="24"]').click()
            threshold_rows = [row for row in research['threshold']['rows'] if row['horizon'] == 24 and row['offset'] == -1]
            check("Forecast horizon selects both saved counterfactual values", len(threshold_rows) == 2
                  and all(formatted(row['value'], 2) in value("threshold-explanation") for row in threshold_rows))

            check("All saved three-country regimes have controls", len(cells) == 9
                  and page.locator("[data-cell]").count() == len(cells))
            for cell in cells:
                key = str(cell['horizon']) + ':' + format(cell['fee'], 'g')
                page.locator('[data-cell="' + key + '"]').click()
                check("Reported advantage follows saved cell " + key,
                      saved_number("rule-gain", cell['gainPercent'], 3 if cell['noise'] else 2))
                check("Constant-rule label follows saved cell " + key,
                      ("постоянное" in value("rule-gain-meaning")) == cell['selectedConstant'])
                check("Noise label follows saved cell " + key,
                      ("включает ноль" in value("rule-confidence")) == (cell['noise'] and not cell['selectedConstant']))
                if not cell['selectedConstant']:
                    check("Confidence interval follows saved cell " + key,
                          all(formatted(endpoint, 3) in value("rule-confidence") for endpoint in cell['ciPercent']))
            page.locator('[data-cell="12:0"]').click()
            page.locator('[data-risk="positive"]').click()
            shown_counts = [numeric_text(part) for part in page.locator('#risk-detail strong').inner_text().split('/')]
            check("Risk counts are saved paired paths", shown_counts == [research['risk']['counts']['positive'], research['risk']['paths']])
            page.locator('[data-metric="fundInvested"]').click()
            investment = next(item for item in research['execution']['metrics'] if item['id'] == 'fundInvested')
            check("Investment metric uses saved available-fund ratio", saved_number("metric-value", investment['percent'], 1)
                  and "среднем на одну историю" in value("metric-context"))
            check("No JavaScript errors during interactions", not errors)

            # Start from clean controls for each layout. Check real DOM bounds,
            # not only screenshot dimensions or a blanket overflow:hidden.
            for width in [360, 390, 768, 1440]:
                page.set_viewport_size({"width": width, "height": 900 if width > 520 else 844})
                open_page()
                overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
                check("No horizontal overflow at " + str(width), not overflow)
                for id_ in ["control", "veto", "finance", "technology", "results", "risk", "metrics"]:
                    page.locator("#" + id_).scroll_into_view_if_needed()
                    check(id_ + " chart fits " + str(width), page.evaluate(
                        "(id) => [...document.querySelectorAll('#' + id + ' svg')].every(e => {const r=e.getBoundingClientRect();return r.left >= -1 && r.right <= innerWidth+1;})",
                        id_,
                    ))
                page.evaluate("scrollTo(0,0)")
                page.screenshot(path=str(output / ("mobile.png" if width == 390 else "viewport-" + str(width) + ".png")))
            page.set_viewport_size({"width": 1440, "height": 1100})
            page.locator("#results").evaluate("(e) => scrollTo(0, e.offsetTop)")
            page.screenshot(path=str(output / "results.png"))
            check("No browser errors in responsive layouts", not errors)
            browser.close()
    finally:
        if server:
            server.shutdown()
    report = {"status": "PASS", "url": url, "checks": checks, "errors": errors,
              "research_source": research['metadata'].get('researchSource', 'benchmarks/solver/project-valued-20261212'),
              "saved_regimes": {"noisy_adaptation": sum(cell['noise'] and not cell['selectedConstant'] for cell in cells),
                                "constant": sum(cell['selectedConstant'] for cell in cells)}}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "PASS", "checks": len(checks), "screenshots": str(output), "errors": errors}))


if __name__ == "__main__":
    main()
