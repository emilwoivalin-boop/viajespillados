"""Screenshot a Google Flights itinerary page (runs in GitHub Actions)."""
import re, sys
from playwright.sync_api import sync_playwright

def shoot(url, out):
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 900, "height": 1600},
                            locale="es-CO", timezone_id="America/Bogota",
                            user_agent=("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"))
        page = ctx.new_page()
        for attempt in range(2):
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)
            for label in ["Aceptar todo", "Accept all", "Rechazar todo", "Reject all"]:
                try:
                    page.get_by_role("button", name=label).click(timeout=1500)
                    page.wait_for_timeout(3000)
                    break
                except Exception:
                    pass
            text = page.inner_text("body")
            if re.search(r"COP|\\$\\s?[0-9]{3}", text) and "¿Desde dónde" not in text[:2000]:
                break
            page.wait_for_timeout(4000)
        page.screenshot(path=out)
        b.close()
    return out

if __name__ == "__main__":
    print(shoot(sys.argv[1], sys.argv[2]))
