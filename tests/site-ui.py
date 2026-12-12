#!/usr/bin/env python3
"""Optional real-browser acceptance check; requires the Playwright Python package.

python tests/site-ui.py --browser /path/to/chromium
python tests/site-ui.py --url https://megamen32.github.io/ai-race/

Without --url, serve the site under /ai-race/, as on GitHub Pages.
Screenshots and the report go to ignored out/site-qa/.
"""
import argparse
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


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

            open_page()
            check("Six SVG charts and a canvas", page.locator(".chart svg").count() == 6 and page.locator("canvas").count() == 1)
            check("No load error", not page.locator("#data-error").is_visible())
            page.screenshot(path=str(output / "desktop.png"))
            page.locator('[data-perspective="holder"]').click()
            check("Holder loses while country gains", "0,068" in value("hero-number") and "negative" in page.locator("#hero-number").get_attribute("class"))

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
            check("Low price of influence allows project", "Проект принят" in value("veto-decision"))
            slider("influence", 1)
            check("High price of influence stops project", "Проект остановлен" in value("veto-decision"))
            page.locator("#exact-threshold").click()
            check("Exact rational boundary is handled", value("private-gain") == "0" and "Проект принят" in value("veto-decision"))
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

            page.locator("#next-milestone").click()
            check("First technology milestone", "×1,35" in value("frontier-summary"))
            page.locator("#next-milestone").click()
            check("Second technology milestone", "×1,95" in value("frontier-summary"))
            page.locator("#next-milestone").click()
            check("Third technology milestone", "×3,05" in value("frontier-summary") and page.locator("#next-milestone").is_disabled())
            page.locator('[data-horizon="24"]').click()
            check("Forecast horizon selects saved result", "+8,84" in value("threshold-explanation"))

            check("Nine saved three-country regimes", page.locator("[data-cell]").count() == 9)
            page.locator('[data-cell="24:0"]').click()
            check("Noise is identified", "включает ноль" in value("rule-confidence"))
            page.locator('[data-cell="12:0.1"]').click()
            check("Constant regime is identified", "постоянное" in value("rule-gain-meaning"))
            page.locator('[data-cell="12:0"]').click()
            check("Default reported advantage", "+2,07" in value("rule-gain"))
            page.locator('[data-risk="positive"]').click()
            check("Risk counts are saved paired paths", "975" in value("risk-detail"))
            page.locator('[data-metric="fundInvested"]').click()
            check("Investment metric uses available fund", "39,8" in value("metric-value") and "среднем на одну историю" in value("metric-context"))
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
    report = {"status": "PASS", "url": url, "checks": checks, "errors": errors}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "PASS", "checks": len(checks), "screenshots": str(output), "errors": errors}))


if __name__ == "__main__":
    main()
