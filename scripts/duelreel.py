#!/usr/bin/env python3
"""
Viajes Pillados – "Mismo precio, dos destinos" Reel (owner's idea, 30 Nov 2026).

When two published offers ("sí" in Ofertas) of the same trip type, both published today or yesterday
(Bogotá), cost within 5% of each other, an EXTRA Reel is posted that day (it never replaces another post):

  "Con unos 960 mil pesos desde Bogotá… ¿Ciudad de México o Guayaquil?"
  split screen → option 1 → option 2 → both price cards + "¿Cuál eliges? Comenta 1 o 2".

Similar destinations are fine; the same destination twice is not a choice and is skipped.
Every offer is used in at most one of these Reels, and at most one is posted per day.
State: reels/duelos.json. The Reel itself is a normal Reel folder reels/duelo-<a>-<b>-<date>/ rendered by
reel.py (voice, subtitles, stick man) and posted with reel.publish (Instagram + TikTok/YouTube page, X, Facebook).
No Claude and no Picsart needed: the pictures are the destination photos of the offers.

Usage: python scripts/duelreel.py check          (print the pair it would use, change nothing)
       python scripts/duelreel.py preview        (make the Reel for today's pair, commit it, don't post, no state)
       python scripts/duelreel.py post           (make it if needed and post it – the scheduled run)
"""
import json, os, re, sys
from datetime import datetime

from PIL import Image, ImageDraw, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import instagram as ig  # noqa: E402

W, H = 1080, 1920
YELLOW, NAVY, WHITE = (255, 198, 49), (20, 34, 59), (255, 255, 255)
STATE = os.path.join(ROOT, "reels", "duelos.json")
MAX_DIFF = 0.05          # owner: "close to the same price"
MAX_AGE = int(os.environ.get("MAX_AGE_DAYS") or 1)   # owner: both posted in the last 2 days = today or yesterday


def today():
    return datetime.now(ig.BOGOTA).strftime("%Y-%m-%d")


def load_state():
    try:
        return json.load(open(STATE))
    except FileNotFoundError:
        return {"duelos": []}


def find_pair(offers, state):
    used = {i for d in state["duelos"] for i in d["offers"]}
    pool = [o for o in offers if ig.approved(o) and o["precio_num"] > 0 and 0 <= ig.age_days(o["publicado"]) <= MAX_AGE
            and o["id"] not in used]
    best = None
    for i, a in enumerate(pool):
        for b in pool[i + 1:]:
            if ig.slug(a["destino"]) == ig.slug(b["destino"]) or ig.slug(a["tipo"]) != ig.slug(b["tipo"]):
                continue
            lo, hi = sorted([a["precio_num"], b["precio_num"]])
            diff = (hi - lo) / lo
            if diff <= MAX_DIFF and (best is None or diff < best[0]):
                best = (diff, a, b)
    if not best:
        return None
    _, a, b = best
    return sorted([a, b], key=lambda o: o["precio_num"])     # option 1 = the cheaper one


# ---------------------------------------------------------------- spoken prices / text
def pesos_words(n):
    """Rounded price the way people say it: 955.598 → "956 mil", 1.072.088 → "un millón 72 mil"."""
    k = round(n / 1000)
    m, r = divmod(k, 1000)
    if m == 0:
        return f"{k} mil"
    head = "un millón" if m == 1 else f"{m} millones"
    return head + (f" {r} mil" if r else "")


def first_tip(o):
    que = ig.tips(o)[0].strip()
    if not que:
        return ""
    t = que.split(",")[0].strip().rstrip(".")
    return t[0].lower() + t[1:] if t else ""


def option_line(n, o):
    ds = ig.trip_dates(o)
    when = ig.dates_long(o)
    parts = [f"Opción {n}: {o['destino']}", f"{o['tipo']}" + (f" {when}" if when else "")]
    if ig.no_days_off(o):
        parts.append("sin pedir días libres")
    elif len(ds) == 2:
        off = ig.days_off(*ds)
        parts.append(f"con {off} día libre" if off == 1 else f"con {off} días libres")
    line = ", ".join(parts) + "."
    tip = first_tip(o)
    if tip:
        line += f" Plan: {tip}."
    return line


def caption(a, b):
    def item(n, o):
        det = ", ".join(x for x in [o["tipo"], f"con {o['aerolinea']}" if o["aerolinea"] else "", o["escalas"],
                                    ig.dates_short(o)] if x)
        badge = " – sin pedir días libres" if ig.no_days_off(o) else ""
        return f"{n}️⃣ {o['destino']}: {ig.cop(o['precio_num'])} ({det}){badge}"
    tags = ig.BASE_TAGS[:3] + [ig.tag(a["destino"]), ig.tag(b["destino"])]
    return "\n".join([
        f"¿{a['destino']} o {b['destino']}? Casi el mismo precio desde Bogotá ✈️", "",
        item(1, a), item(2, b), "",
        "¿Cuál eliges? Comenta 1 o 2 👇 y etiqueta a quien te llevarías.",
        "Los vuelos están en viajespillados.com (link en la bio). Los precios cambian rápido.", "",
        " ".join(dict.fromkeys(tags)),
    ])


# ---------------------------------------------------------------- pictures
def gradient(stops, bottom=False):
    """Same as instagram.gradient, but for the 1080x1920 Reel frame (instagram.py works at post size)."""
    g = Image.new("L", (1, H))
    for y in range(H):
        f = y / (H - 1)
        f = 1 - f if bottom else f
        a = 0.0
        for (f0, a0), (f1, a1) in zip(stops, stops[1:]):
            if f0 <= f <= f1:
                a = a0 + (a1 - a0) * ((f - f0) / (f1 - f0) if f1 > f0 else 0)
                break
        g.putpixel((0, y), int(255 * a))
    return g.resize((W, H))


def photo(o):
    try:
        if o.get("foto"):
            import io, requests
            r = requests.get(re.sub(r"width=\d+", "width=1600", o["foto"]), timeout=60, headers=ig.UA)
            r.raise_for_status()
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
            w, h = im.size
            im = im.crop((int(w * .02), int(h * .02), int(w * .98), int(h * .98)))   # thin borders some photos have
            return ImageOps.fit(im, (W, H), Image.LANCZOS, centering=(0.5, 0.5))
    except Exception as e:
        print(f"Foto de {o['destino']}: {e}")
    return Image.new("RGB", (W, H), NAVY)


def half(img, top):
    """Centre band of a full 1080x1920 photo, for one half of the split screen."""
    hh = H // 2
    band = ImageOps.fit(img, (W, hh), Image.LANCZOS, centering=(0.5, 0.45))
    return band, (0, 0 if top else hh)


def pill(d, cx, cy, text, fnt, fill, color, padx=34, h=None):
    tw = d.textlength(text, font=fnt)
    h = h or fnt.size + 34
    d.rounded_rectangle([cx - tw / 2 - padx, cy - h / 2, cx + tw / 2 + padx, cy + h / 2], radius=h / 2, fill=fill)
    d.text((cx, cy), text, font=fnt, fill=color, anchor="mm")


def label(img, n, name, y):
    d = ImageDraw.Draw(img)
    fn = ig.fit_font(d, name, "Black", 92, W - 260, 52)
    num = ig.font("Black", 64)
    tw = d.textlength(name, font=fn)
    x = W / 2 - (110 + 24 + tw) / 2
    d.ellipse([x, y - 55, x + 110, y + 55], fill=YELLOW)
    d.text((x + 55, y), str(n), font=num, fill=NAVY, anchor="mm")
    ig.draw_text_with_shadow(img, (x + 110 + 24, y), name, fn, "white", anchor="lm")


def credit(img, text, y=H - 26, x=W - 30):
    """Photo credit in small print on the picture (CC BY licence), not in the caption (owner's rule)."""
    if not text:
        return
    d = ImageDraw.Draw(img)
    fc = ig.font("SemiBold", 20)
    t = "Foto: " + text
    while d.textlength(t, font=fc) > W - 80 and len(t) > 12:
        t = t[:-2]
    d.text((x, y), t, font=fc, fill=(255, 255, 255, 200), anchor="rs")


def split_image(a, b, pa, pb, price_text, path, headline=None):
    img = Image.new("RGBA", (W, H), NAVY + (255,))
    for o, p, top in ((a, pa, True), (b, pb, False)):
        band, pos = half(p, top)
        img.paste(band, pos)
    shade = Image.new("RGBA", (W, H), (10, 18, 34, 255))
    img = Image.composite(shade, img, gradient([(0, .62), (.22, 0), (1, 0)]))
    img = Image.composite(shade, img, gradient([(0, .60), (.26, 0), (1, 0)], bottom=True))
    d = ImageDraw.Draw(img)
    d.rectangle([0, H // 2 - 7, W, H // 2 + 7], fill=WHITE)
    label(img, 1, a["destino"], 560)
    label(img, 2, b["destino"], H // 2 + 200)
    d = ImageDraw.Draw(img)
    pill(d, W / 2, H // 2, price_text, ig.font("Black", 70), YELLOW, NAVY, padx=44, h=124)
    credit(img, a.get("credito"), H // 2 - 78)
    credit(img, b.get("credito"))
    if headline:                                   # cover only (the video has the banner and subtitles there)
        ig.draw_text_with_shadow(img, (W // 2, 300), headline, ig.fit_font(d, headline, "Black", 104, W - 100, 60),
                                 "white", anchor="mm")
        ig.draw_text_with_shadow(img, (W // 2, 410), "MISMO PRECIO, DOS DESTINOS", ig.font("ExtraBold", 46), YELLOW,
                                 anchor="mm")
        ig.draw_text_with_shadow(img, (W // 2, H - 250), "Comenta 1 o 2", ig.font("Black", 70), "white", anchor="mm")
    img.convert("RGB").save(path, "JPEG", quality=92)
    return path


def single_image(o, p, n, path):
    img = p.convert("RGBA")
    shade = Image.new("RGBA", (W, H), (10, 18, 34, 255))
    img = Image.composite(shade, img, gradient([(0, .70), (.34, .25), (.5, 0), (1, 0)]))
    d = ImageDraw.Draw(img)
    y = 520
    pill(d, W / 2, y, f"OPCIÓN {n}", ig.font("Black", 48), YELLOW, NAVY); y += 110
    ig.draw_text_with_shadow(img, (W // 2, y), o["destino"], ig.fit_font(d, o["destino"], "Black", 110, W - 180, 60),
                             "white", anchor="mm"); y += 110
    ig.draw_text_with_shadow(img, (W // 2, y), ig.cop(o["precio_num"]), ig.font("Black", 96), YELLOW, anchor="mm")
    y += 100
    sub = " · ".join(x for x in [o["tipo"], o["escalas"], ig.dates_short(o)] if x)
    ig.draw_text_with_shadow(img, (W // 2, y), sub, ig.fit_font(d, sub, "Bold", 46, W - 180, 30), "white", anchor="mm")
    if ig.no_days_off(o):
        y += 90
        pill(ImageDraw.Draw(img), W / 2, y, "SIN PEDIR DÍAS LIBRES", ig.font("Black", 38), WHITE, NAVY)
    credit(img, o.get("credito"))
    img.convert("RGB").save(path, "JPEG", quality=92)
    return path


def final_image(a, b, pa, pb, path):
    img = Image.new("RGBA", (W, H), NAVY + (255,))
    for o, p, top in ((a, pa, True), (b, pb, False)):
        band, pos = half(p, top)
        img.paste(band, pos)
    img.alpha_composite(Image.new("RGBA", (W, H), (10, 18, 34, 150)))
    d = ImageDraw.Draw(img)
    ig.draw_text_with_shadow(img, (W // 2, 330), "¿Cuál eliges?", ig.font("Black", 104), "white", anchor="mm")
    for n, o, y in ((1, a, 640), (2, b, 1010)):
        box = [70, y - 150, W - 70, y + 150]
        ImageDraw.Draw(img).rounded_rectangle(box, radius=40, fill=(255, 255, 255, 236))
        d = ImageDraw.Draw(img)
        d.ellipse([110, y - 55, 220, y + 55], fill=YELLOW)
        d.text((165, y), str(n), font=ig.font("Black", 64), fill=NAVY, anchor="mm")
        d.text((250, y - 62), o["destino"], font=ig.fit_font(d, o["destino"], "Black", 64, W - 370, 38), fill=NAVY,
               anchor="lm")
        d.text((250, y + 8), ig.cop(o["precio_num"]), font=ig.font("Black", 60), fill=(200, 60, 50), anchor="lm")
        sub = " · ".join(x for x in [o["tipo"], o["escalas"], ig.dates_short(o)] if x)
        d.text((250, y + 74), sub, font=ig.fit_font(d, sub, "SemiBold", 36, W - 370, 24), fill=NAVY, anchor="lm")
    d = ImageDraw.Draw(img)
    pill(d, W / 2, 1270, "Comenta 1 o 2", ig.font("Black", 60), YELLOW, NAVY, padx=46)
    credit(img, " · ".join(c for c in dict.fromkeys([a.get("credito"), b.get("credito")]) if c))
    img.convert("RGB").save(path, "JPEG", quality=92)
    return path


# ---------------------------------------------------------------- Reel
def build(a, b):
    rid = f"duelo-{ig.slug(a['destino'])}-{ig.slug(b['destino'])}-{today()}"
    base = os.path.join(ROOT, "reels", rid)
    os.makedirs(os.path.join(base, "img"), exist_ok=True)
    pa, pb = photo(a), photo(b)
    avg = (a["precio_num"] + b["precio_num"]) // 2
    price_text = f"≈ {ig.cop(round(avg, -3))}"
    rel = lambda name: os.path.relpath(os.path.join(base, "img", name), ROOT)
    split_image(a, b, pa, pb, price_text, os.path.join(base, "img", "split.jpg"))
    split_image(a, b, pa, pb, price_text, os.path.join(base, "cover_ig.jpg"), headline=f"¿{a['destino']} o {b['destino']}?"
                if len(a["destino"]) + len(b["destino"]) <= 22 else "¿CUÁL ELIGES?")
    single_image(a, pa, 1, os.path.join(base, "img", "op1.jpg"))
    single_image(b, pb, 2, os.path.join(base, "img", "op2.jpg"))
    final_image(a, b, pa, pb, os.path.join(base, "img", "final.jpg"))
    trip = "ida y vuelta" if ig.slug(a["tipo"]).startswith("ida-y") else "solo ida"
    credits = [c for c in dict.fromkeys([a.get("credito"), b.get("credito")]) if c]
    sb = {
        "id": rid,
        "kind": "duelo",
        "voice": "es-CO-SalomeNeural",
        "rate": "+22%",
        "pad": 0.25,
        "zoom": 0.035,                             # gentle: the names and prices are part of the pictures
        "banner": {"logo": True},
        "caption_margin": 330,
        "scenes": [
            {"text": f"Con unos {pesos_words(avg)} pesos, {trip} desde Bogotá… ¿te vas a {a['destino']} o a "
                     f"{b['destino']}?", "hold": 0.4,
             "media": {"type": "file", "path": rel("split.jpg")},
             "stick": {"action": "shrug", "x0": 0.88, "y": 0.497, "size": 240, "facing": -1}},
            {"text": option_line(1, a), "media": {"type": "file", "path": rel("op1.jpg")},
             "stick": {"action": "point", "x0": 0.22, "y": 0.86, "size": 330, "facing": 1}},
            {"text": option_line(2, b), "media": {"type": "file", "path": rel("op2.jpg")},
             "stick": {"action": "point", "x0": 0.78, "y": 0.86, "size": 330, "facing": -1}},
            {"text": "¿Uno o dos? Comenta cuál eliges y etiqueta a quien te llevarías. "
                     "Los vuelos están en viajespillados punto com.", "hold": 0.8,
             "media": {"type": "file", "path": rel("final.jpg")},
             "stick": {"action": "celebrate", "x0": 0.85, "y": 0.86, "size": 280, "facing": -1}},
        ],
        "caption": caption(a, b),
        "yt_title": f"¿{a['destino']} o {b['destino']}? Mismo precio desde Bogotá ✈️",
        "feed_title": f"Duelo: {a['destino']} o {b['destino']}",
        "destinos": [a["destino"], b["destino"]],
        "offers": [{"id": o["id"], "row": o["row"], "destino": o["destino"], "precio": o["precio_num"]} for o in (a, b)],
        "photo_credits": credits,
    }
    json.dump(sb, open(os.path.join(base, "storyboard.json"), "w"), ensure_ascii=False, indent=1)
    import reel
    reel.render(rid)
    return rid


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    state = load_state()
    if mode == "post" and any(d.get("date") == today() and d.get("permalink") for d in state["duelos"]):
        ig.summary("Ya se publicó un Reel de dos destinos hoy.")
        return
    pending = [d for d in state["duelos"] if d.get("date") == today() and not d.get("permalink")]
    offers = ig.load_offers()
    if pending:                                    # rendered earlier today (e.g. a run that failed while posting)
        d = pending[0]
        rid = d["id"]
    else:
        pair = find_pair(offers, state)
        if not pair:
            ig.summary("Hoy no hay dos ofertas publicadas (hoy o ayer) del mismo tipo con precios a menos del 5%. "
                       "No se hace Reel de dos destinos.")
            return
        a, b = pair
        diff = (b["precio_num"] - a["precio_num"]) / a["precio_num"]
        ig.summary(f"Pareja: {a['destino']} {ig.cop(a['precio_num'])} vs {b['destino']} {ig.cop(b['precio_num'])} "
                   f"({a['tipo']}, {diff:.1%})")
        if mode == "check":
            return
        rid = build(a, b)
        if mode == "preview":                      # test render only: not recorded, so it is never posted
            ig.commit_push([f"reels/{rid}"], f"Reel dos destinos (vista previa): {rid}")
            return
        d = {"date": today(), "id": rid, "offers": [a["id"], b["id"]], "destinos": [a["destino"], b["destino"]]}
        state["duelos"].append(d)
        json.dump(state, open(STATE, "w"), ensure_ascii=False, indent=1)
        ig.commit_push([f"reels/{rid}", "reels/duelos.json"], f"Reel dos destinos: {rid}")
    if mode != "post":
        return
    import reel
    reel.publish(rid)
    pub = json.load(open(os.path.join(ROOT, "reels", rid, "published.json")))
    state = load_state()                           # publish() pulled: reload before changing
    for x in state["duelos"]:
        if x["id"] == rid:
            x["permalink"] = pub.get("permalink", "")
    json.dump(state, open(STATE, "w"), ensure_ascii=False, indent=1)
    ig.commit_push(["reels/duelos.json"], f"Reel dos destinos publicado: {rid}")
    ig.summary(f"✅ Reel de dos destinos publicado: {pub.get('permalink')}")


if __name__ == "__main__":
    main()
