"""Screenshot a Google Flights search (runs in GitHub Actions)."""
import glob, json, os, re, subprocess, sys, time
from playwright.sync_api import sync_playwright

def request_for(out):
    name = os.path.basename(out)
    for path in glob.glob("screenshot-requests/*.json"):
        with open(path) as f:
            job = json.load(f)
        if job.get("filename") == name:
            return job
    return {}

def fill_place(page, label_patterns, value):
    for pat in label_patterns:
        try:
            box = page.get_by_placeholder(re.compile(pat)).first
            box.click(timeout=4000)
            page.keyboard.type(value, delay=90)
            page.wait_for_timeout(2500)
            try:
                page.get_by_role("option", name=re.compile(value)).first.click(timeout=4000)
            except Exception:
                page.locator("li", has_text=value).first.click(timeout=4000)
            page.wait_for_timeout(1500)
            return True
        except Exception:
            continue
    return False

def shoot(url, out):
    job = request_for(out)
    xvfb = subprocess.Popen(["Xvfb", ":99", "-screen", "0", "1280x1800x24"]) if not os.environ.get("DISPLAY") else None
    if xvfb: os.environ["DISPLAY"] = ":99"; time.sleep(2)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=False, args=['--disable-blink-features=AutomationControlled','--no-sandbox'])
        ctx = b.new_context(extra_http_headers={"Accept-Language":"es-CO,es;q=0.9"},viewport={"width": 900, "height": 1600},
                            locale="es-CO", timezone_id="America/Bogota",
                            user_agent=("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"))
        page = ctx.new_page()
        page.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(8000)
        for label in ["Aceptar todo", "Accept all", "Rechazar todo", "Reject all", "Rechazar todas", "Aceptar", "Accept"]:
            try:
                page.get_by_role("button", name=label).click(timeout=1500)
                page.wait_for_timeout(2000)
                break
            except Exception:
                pass
        if job.get("origin"):
            fill_place(page, ["Desde dónde", "Where from"], job["origin"])
        if job.get("destination"):
            fill_place(page, ["A dónde", "Where to"], job["destination"])
        try:
            page.get_by_role("button", name=re.compile("Buscar|Search")).first.click(timeout=5000)
        except Exception:
            pass
        for _ in range(8):
            page.wait_for_timeout(5000)
            text = page.inner_text("body")
            if re.search(r"COP\s?[0-9]|[0-9]{1,3}(\.[0-9]{3}){2}", text):
                break
            if "se ha producido un error" in text or "Something went wrong" in text:
                try:
                    page.get_by_role("button", name=re.compile("Volver a cargar|Reload")).first.click(timeout=4000)
                except Exception:
                    page.reload(wait_until="domcontentloaded", timeout=60000)
        page.screenshot(path=out)
        b.close()
    return out

if __name__ == "__main__":
    print(shoot(sys.argv[1], sys.argv[2]))
