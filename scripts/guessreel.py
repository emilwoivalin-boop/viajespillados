#!/usr/bin/env python3
"""
"Adivina el destino" Reels (owner's idea #8, 30 Nov 2026): three clues, the photo gets sharper with every clue,
a 3-2-1 pause to comment, then the reveal and the flight deal.

  reels/<id>/plan.json ({"kind": "guess", "offer": {"sheet_row", "destino", "fechas", …}})
  reels/<id>/storyboard.json → reels/<id>/reel.mp4 (+ cover_ig.jpg, cover.jpg, caption.txt, rendered_with.json)

Daily storyboard (what step A writes – the rest is filled in from the offer row at render time):
{"answer": "Aruba",
 "clues": [{"text": "aquí te reciben con un «Bon bini», que significa bienvenido.",
            "stickers": [{"emoji": "👋", "at": "Bon", "x": 0.32, "y": 0.47, "size": 250}]},
           {"text": "…medium…"}, {"text": "…easy…"}]}

The reference examples in reels/guess/ have the full format below (rid "guess/<id>"):

storyboard.json:
{
  "voice": "es-CO-SalomeNeural", "rate": "+18%",
  "photo": "https://commons.wikimedia.org/wiki/Special:FilePath/…?width=1080", "credit": "Autor / Wikimedia Commons, CC BY 2.0",
  "answer": "Aruba",
  "scenes": [
    {"kind": "hook",   "text": "¿Adivinas a dónde vamos? Tienes tres pistas.", "stickers": [{"emoji": "❓", "at": "Adivinas"}]},
    {"kind": "clue",   "text": "Pista uno: …", "stickers": [{"emoji": "👋", "at": "bienvenida", "x": 0.3, "y": 0.45}]},
    {"kind": "clue",   "text": "Pista dos: …"},
    {"kind": "clue",   "text": "Pista tres: …"},
    {"kind": "pause",  "text": "¿Ya sabes? Escríbelo en los comentarios. Tres, dos, uno.", "count": ["Tres", "dos", "uno"]},
    {"kind": "reveal", "text": "¡Es Aruba! Vuelos directos desde 891 mil pesos, ida y vuelta.", "card_at": "Vuelos"}
  ],
  "end": {"title": "Aruba", "airline": "Wingo · directo", "price": "$890.930", "detail": "ida y vuelta · jue 4 – dom 7 mar"},
  "captura": "<the offer's Ofertas column R: 1–2 Drive links>",
  "caption": "…"
}

Usage: python scripts/guessreel.py render <id> [--dry]
       python scripts/guessreel.py sticker <emoji>   (add a Twemoji sticker to assets/stickers, needs cairosvg)   (--dry: no TTS/downloads, silent, estimated timing – local tests)
"""
import io, json, math, os, re, subprocess, sys

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import instagram as ig  # noqa: E402
import reel  # noqa: E402
import reelfx  # noqa: E402
import stickman  # noqa: E402

W, H, FPS = 1080, 1920, 30
YELLOW, NAVY, WHITE, CORAL = (255, 198, 49), (20, 34, 59), (255, 255, 255), (255, 90, 78)
BLUR = {"hook": 46, "clue1": 46, "clue2": 30, "clue3": 16, "pause": 16, "reveal": 0}
TXT = {"es": {"title": "¿ADIVINA EL DESTINO?", "clue": "PISTA", "photo": "Foto", "answer": "¡ES {}!",
              "cover": ["¿ADIVINAS", "EL DESTINO?"], "chip": "3 PISTAS · 1 OFERTA"},
       "en": {"title": "GUESS THE DESTINATION", "clue": "CLUE", "photo": "Photo", "answer": "IT'S {}!",
              "cover": ["CAN YOU GUESS", "THE DESTINATION?"], "chip": "3 CLUES · 1 DEAL"}}
T = dict(TXT["es"])
UA = {"User-Agent": "ViajesPilladosBot/1.0 (https://viajespillados.com; reels)"}


def base_dir(rid):
    """Daily Reels: reels/<id>/ (like the other daily Reels). The reference examples: rid "guess/<id>"."""
    return os.path.join(ROOT, "reels", rid)


NUM = {"es": ["uno", "dos", "tres"], "en": ["one", "two", "three"]}


def find_offer(plan):
    """The offer row in Ofertas (fresh, so a corrected price or newly added screenshots are used)."""
    o = plan.get("offer") or {}
    offers = ig.load_offers()
    row = [x for x in offers if x["row"] == o.get("sheet_row") and ig.slug(x["destino"]) == ig.slug(o.get("destino", ""))]
    if not row:
        row = [x for x in offers if ig.slug(x["destino"]) == ig.slug(o.get("destino", ""))
               and x["fechas"] == o.get("fechas", x["fechas"])]
    if not row:
        raise RuntimeError(f"No encuentro la oferta {o} en Ofertas")
    return row[-1]


def spoken_price(n):
    k = round(n / 1000)
    m, r = divmod(k, 1000)
    if m == 0:
        return f"{k} mil"
    return ("un millón" if m == 1 else f"{m} millones") + (f" {r} mil" if r else "")


def expand(sb, offer):
    """Daily format: the storyboard only has the answer and 3 clues; the rest comes from the offer (Ofertas row).
    Spanish only (the daily Reels are in Colombian Spanish)."""
    if "scenes" in sb:                             # reference examples written out in full
        return sb
    ans = sb["answer"]
    clues = sb["clues"]
    stops = (offer["escalas"] or "").lower()
    how = "directos" if stops.startswith("directo") else f"con {stops}"
    tipo = offer["tipo"] or "ida y vuelta"
    scenes = [{"kind": "hook", "text": "¿Adivinas a dónde vamos? Tienes tres pistas.",
               "stickers": [{"emoji": "❓", "at": "Adivinas", "x": 0.5, "y": 0.5, "size": 340}]}]
    for k, c in enumerate(clues[:3]):
        t = c["text"].strip()
        scenes.append({"kind": "clue", "text": f"Pista {NUM['es'][k]}: {t[0].lower() + t[1:]}",
                       "stickers": c.get("stickers", [])})
    scenes.append({"kind": "pause", "text": "¿Ya sabes? Tres, dos, uno.", "count": ["Tres", "dos", "uno"]})
    scenes.append({"kind": "reveal", "card_at": "Vuelos",
                   "text": f"¡Es {ans}! Vuelos {how} desde {spoken_price(offer['precio_num'])} pesos, {tipo}. "
                           "¿Le atinaste? ¡Cuéntanos en los comentarios!"})
    end = {"title": ans, "airline": " · ".join(x for x in [offer["aerolinea"], offer["escalas"]] if x),
           "price": ig.cop(offer["precio_num"]), "detail": " · ".join(x for x in [tipo, ig.dates_short(offer)] if x),
           "cta": "¿Le atinaste? ¡Comenta!", "small": "viajespillados.com"}
    full = {"voice": "es-CO-SalomeNeural", "rate": "+18%", "photo": sb.get("photo") or offer["foto"],
            "credit": sb.get("credit") or offer["credito"], "scenes": scenes, "end": end, "captura": offer["captura"],
            "caption": sb.get("caption") or (
                "¿Adivinas el destino? 🤔 Tres pistas, y la respuesta está al final del video.\n\n"
                "¿Le atinaste? Cuéntanos en los comentarios 👇\n\n"
                "Vuelos baratos desde Bogotá en viajespillados.com (link en la bio).\n\n"
                "#viajespillados #vuelosbaratos #vuelosdesdebogota #adivinaeldestino #viajarbarato")}
    full.update({k: v for k, v in sb.items() if k not in ("clues",)})
    full["scenes"], full["end"] = scenes, end
    full.setdefault("photo", offer["foto"])
    return full


# ---------------------------------------------------------------- pictures
def load_photo(sb, base, dry):
    local = os.path.join(base, "img", "photo.jpg")
    if not os.path.exists(local):
        if dry:
            im = Image.new("RGB", (W, H), (60, 150, 200))
            ImageDraw.Draw(im).ellipse([200, 500, 900, 1200], fill=(250, 220, 120))
        else:
            r = requests.get(re.sub(r"width=\d+", "width=1600", sb["photo"]), headers=UA, timeout=90)
            r.raise_for_status()
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
        os.makedirs(os.path.dirname(local), exist_ok=True)
        im.save(local, quality=92)
    im = Image.open(local).convert("RGB")
    return ImageOps.fit(im, (W, H), Image.LANCZOS, centering=(0.5, sb.get("focus_y", 0.5)))


def blurred_levels(photo):
    out = {}
    for r in sorted(set(BLUR.values())):
        im = photo.filter(ImageFilter.GaussianBlur(r)) if r else photo.copy()
        im = im.convert("RGBA")
        if r:   # darker while it is a mystery, so the clues stand out
            im.alpha_composite(Image.new("RGBA", (W, H), (10, 18, 34, 95)))
        out[r] = im
    return out


_STK = {}


def sticker(emoji, size):
    """Twemoji sticker with a white border and soft shadow (same look as the fact Reels)."""
    key = (emoji, size)
    if key not in _STK:
        code = "-".join(f"{ord(ch):x}" for ch in emoji if ord(ch) != 0xFE0F)
        src = Image.open(os.path.join(ROOT, "assets", "stickers", code + ".png")).convert("RGBA")
        pad = int(size * 0.12)
        im = Image.new("RGBA", (size + 2 * pad, size + 2 * pad), (0, 0, 0, 0))
        im.alpha_composite(src.resize((size, size), Image.LANCZOS), (pad, pad))
        border = im.split()[3].filter(ImageFilter.MaxFilter(2 * (size // 22) + 1)).point(lambda v: 255 if v > 40 else 0)
        out = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.paste((0, 0, 0, 110), (0, 0), border)
        out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(size // 28)), (size // 40, size // 25))
        wh = Image.new("RGBA", im.size, (255, 255, 255, 0))
        wh.paste((255, 255, 255, 255), (0, 0), border)
        out.alpha_composite(wh)
        out.alpha_composite(im)
        _STK[key] = out
    return _STK[key]


def pop(t):
    """Scale of something that pops in: 0 → overshoot → 1."""
    if t <= 0:
        return 0.0
    if t < 0.18:
        return 1.15 * (t / 0.18)
    if t < 0.32:
        return 1.15 - 0.15 * ((t - 0.18) / 0.14)
    return 1.0


def paste_scaled(fr, im, cx, cy, sc, alpha=1.0):
    if sc <= 0.02 or alpha <= 0:
        return
    w, h = max(1, int(im.width * sc)), max(1, int(im.height * sc))
    s = im.resize((w, h), Image.BICUBIC)
    if alpha < 1:
        a = s.split()[3].point(lambda v: int(v * alpha))
        s.putalpha(a)
    fr.alpha_composite(s, (int(cx - w / 2), int(cy - h / 2)))


def pill_img(text, fnt, fill, color, padx=36, h=None):
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = d.textlength(text, font=fnt)
    h = h or fnt.size + 36
    im = Image.new("RGBA", (int(tw + 2 * padx) + 20, h + 20), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([10, 16, im.width - 10, h + 16], radius=h / 2, fill=(0, 0, 0, 90))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    dd = ImageDraw.Draw(im)
    dd.rounded_rectangle([10, 10, im.width - 10, h + 10], radius=h / 2, fill=fill)
    dd.text((im.width / 2, h / 2 + 10), text, font=fnt, fill=color, anchor="mm")
    return im


def shadow_text(text, fnt, fill, stroke=8):
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = d.textbbox((0, 0), text, font=fnt, stroke_width=stroke)
    im = Image.new("RGBA", (r - l + 60, b - t + 60), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((30 - l, 38 - t), text, font=fnt, fill=(0, 0, 0, 160), stroke_width=stroke,
                            stroke_fill=(0, 0, 0, 160))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(im).text((30 - l, 30 - t), text, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=NAVY)
    return im


def top_layer():
    """Logo + "viajespillados" (same place as the other Reels) and a top shade."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade = Image.new("L", (1, 420))
    for y in range(420):
        shade.putpixel((0, y), int(150 * (1 - y / 420) ** 1.6))
    img.paste(Image.new("RGBA", (W, 420), (10, 18, 34, 255)), (0, 0), shade.resize((W, 420)))
    shade2 = Image.new("L", (1, 650))
    for y in range(650):
        shade2.putpixel((0, y), int(170 * (y / 650) ** 1.4))
    img.paste(Image.new("RGBA", (W, 650), (10, 18, 34, 255)), (0, H - 650), shade2.resize((W, 650)))
    logo = Image.open(os.path.join(ROOT, "logo-icon.png")).convert("RGBA").resize((76, 76), Image.LANCZOS)
    img.alpha_composite(logo, (60, 150))
    ImageDraw.Draw(img).text((152, 188), "viajespillados", font=ig.font("ExtraBold", 38), fill="white", anchor="lm")
    return img


def progress_img(done, current):
    """Three clue chips under the title: done = solid yellow, current = yellow outline, later = faint."""
    im = Image.new("RGBA", (W, 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ig.font("Black", 44)
    for k in range(3):
        cx = W / 2 + (k - 1) * 130
        box = [cx - 46, 14, cx + 46, 106]
        if k < done:
            d.ellipse(box, fill=YELLOW)
            d.text((cx, 60), str(k + 1), font=f, fill=NAVY, anchor="mm")
        elif k == current:
            d.ellipse(box, fill=(255, 255, 255, 235), outline=YELLOW, width=8)
            d.text((cx, 60), str(k + 1), font=f, fill=NAVY, anchor="mm")
        else:
            d.ellipse(box, fill=(255, 255, 255, 70))
            d.text((cx, 60), str(k + 1), font=f, fill=(255, 255, 255, 170), anchor="mm")
    return im


def credit_layer(text):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if text:
        ImageDraw.Draw(im).text((W - 30, H - 26), T["photo"] + ": " + text, font=ig.font("SemiBold", 20),
                                fill=(255, 255, 255, 200), anchor="rs")
    return im


# ---------------------------------------------------------------- timing
def word_at(words, key, default):
    k = re.sub(r"[^\wáéíóúüñ]", "", key.lower())
    for s, e, w in words:
        if re.sub(r"[^\wáéíóúüñ]", "", w.lower()).startswith(k):
            return s
    return default


def fake_words(text):
    toks = text.split()
    out, t = [], 0.0
    for w in toks:
        d = 0.08 + 0.055 * len(w)
        out.append((t, t + d, w))
        t += d + 0.05
    return out


def voice_all(sb, work, dry):
    """TTS per scene → list of dicts with start, dur, words (relative), wav."""
    voice, rate = sb.get("voice", "es-CO-SalomeNeural"), sb.get("rate", "+18%")
    t, out = 0.0, []
    for i, sc in enumerate(sb["scenes"]):
        if dry:
            words = fake_words(sc["text"])
            vdur, wav = words[-1][1], None
        else:
            wav, vdur, words = reel.tight_voice(sc["text"], voice, os.path.join(work, f"v{i}.mp3"), rate)
        hold = sc.get("hold", {"hook": 0.35, "clue": 2.0, "pause": 0.45, "reveal": 3.2}.get(sc["kind"], 0.4))
        dur = vdur + hold
        out.append({"start": t, "dur": dur, "vdur": vdur, "words": words, "wav": wav})
        t += dur
    return out, t


# ---------------------------------------------------------------- render
def render(rid, dry=False):
    base = base_dir(rid)
    sb = json.load(open(os.path.join(base, "storyboard.json")))
    T.update(TXT[sb.get("lang", "es")])
    used = None
    if "scenes" not in sb:                         # daily Reel: take price, dates, photo, screenshots from the offer
        plan = json.load(open(os.path.join(base, "plan.json")))
        offer = None if dry else find_offer(plan)
        if dry:
            offer = {"destino": sb["answer"], "precio_num": 890930, "tipo": "ida y vuelta", "escalas": "directo",
                     "aerolinea": "Wingo", "fechas": "2027-03-04/2027-03-07", "mes": "", "foto": "", "credito": "",
                     "captura": ""}
        sb = expand(sb, offer)
        used = {"captura": offer["captura"], "price": offer["precio_num"]}
    work = f"/tmp/guess-{rid}"
    os.makedirs(work, exist_ok=True)
    photo = load_photo(sb, base, dry)
    levels = blurred_levels(photo)
    timing, total = voice_all(sb, work, dry)
    scenes = sb["scenes"]

    clue_no, keys = 0, []
    for sc in scenes:                              # which blur level each scene uses
        if sc["kind"] == "clue":
            clue_no += 1
            keys.append(f"clue{clue_no}")
        else:
            keys.append(sc["kind"])
    top = top_layer()
    credit = credit_layer(sb.get("credit"))
    title = pill_img(sb.get("title", T["title"]), ig.font("Black", 58), YELLOW, NAVY, padx=44, h=110)

    # end card (the deal), with the owner's flight screenshots when the offer has them
    end = dict(sb.get("end") or {})
    shots = [] if dry else [s for s in (ig.download_screenshot(u) for u in (sb.get("captura") or "").split()[:2]) if s]
    endcard = os.path.join(work, "endcard.png")
    reel.end_png({**end, "cta": end.get("cta", "viajespillados.com")}, endcard, shots)
    endcard = Image.open(endcard).convert("RGBA")
    ans = T["answer"].format(sb["answer"].upper())
    answer = shadow_text(ans, ig.fit_font(ImageDraw.Draw(Image.new("RGB", (1, 1))), ans, "Black", 150, W - 140, 80),
                         YELLOW, 10)

    # stick man: one move per scene
    stick_moves = {"hook": "shrug", "clue": "teach", "pause": "shrug", "reveal": "celebrate"}
    figs = []
    for sc, tm in zip(scenes, timing):
        st = {"action": stick_moves[sc["kind"]], "x0": 0.82, "y": 0.84, "size": 320, "facing": -1, **(sc.get("stick") or {})}
        n = int(tm["dur"] * FPS) + 2
        figs.append(stickman.frames(st["action"], n, FPS, x0=st["x0"], x1=st.get("x1", st["x0"]), feet=int(st["y"] * H),
                                    size=st["size"], facing=st["facing"], band_h=H, patch=True))

    # sound effects
    sfx = [(0.0, "whoosh", 0.22)]
    for sc, tm in zip(scenes, timing):
        t0 = tm["start"]
        for k, s in enumerate(sc.get("stickers", [])):
            s["t"] = word_at(tm["words"], s["at"], tm["vdur"] * (k + 1) / 3) if s.get("at") else 0.3
            sfx.append((t0 + s["t"], s.get("sfx", "pop" if k % 2 == 0 else "sparkle"), 0.26))
        if sc["kind"] == "clue":
            sfx.append((t0 + 0.02, "ding", 0.22))
            tt = 1.0
            while tt < tm["dur"] - 0.3:            # soft clock while you think
                sfx.append((t0 + tt, "tick", 0.10))
                tt += 1.0
        if sc["kind"] == "pause":
            sc["_count"] = [word_at(tm["words"], w, tm["vdur"] * (j + 1) / 4) for j, w in enumerate(sc.get("count", []))]
            for ct in sc["_count"]:
                sfx.append((t0 + ct, "tick", 0.35))
            sfx.append((t0 + tm["dur"] - 0.8, "drumroll", 0.28))
        if sc["kind"] == "reveal":
            sfx.append((t0, "tada", 0.32))
            sc["_card"] = max(sc.get("answer_min", 1.8), word_at(tm["words"], sc.get("card_at", "Vuelos"), 1.4))
            sfx.append((t0 + sc["_card"], "whoosh", 0.2))
            sfx.append((t0 + sc["_card"] + 0.6, "coin", 0.26))

    # subtitles
    subs = []
    for sc, tm in zip(scenes, timing):
        ch = reel.chunk_words(reel.attach_punctuation(tm["words"], sc["text"]), tm["start"])
        if sc["kind"] == "reveal":                 # no captions over the price card (its own call to action says it)
            cut = tm["start"] + sc["_card"]
            ch = [(a, min(b, cut), x) for a, b, x in ch if a < cut]
        subs += ch
    ass = os.path.join(work, "subs.ass")
    reel.subtitles(subs, ass, sb.get("caption_margin", 300))

    # audio
    audio = os.path.join(work, "audio.wav")
    if dry:
        reel.sh("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{total:.2f}", audio)
    else:
        parts = []
        for i, tm in enumerate(timing):
            p = os.path.join(work, f"p{i}.wav")
            reel.sh("ffmpeg", "-y", "-i", tm["wav"], "-af", f"apad=whole_dur={tm['dur']:.3f}", "-ar", "44100", "-ac", "2", p)
            parts.append(p)
        with open(os.path.join(work, "audio.txt"), "w") as f:
            f.writelines(f"file '{p}'\n" for p in parts)
        voice = os.path.join(work, "voice.wav")
        reel.sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", os.path.join(work, "audio.txt"), voice)
        fx = os.path.join(work, "sfx.wav")
        reelfx.write_track(sfx, total, fx)
        reel.sh("ffmpeg", "-y", "-i", voice, "-i", fx, "-filter_complex",
                "[0:a][1:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]", "-map", "[a]", audio)

    out = os.path.join(base, "reel.mp4")
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", audio, "-vf", f"ass={ass}:fontsdir={ig.FONTS}", "-map", "0:v", "-map", "1:a", "-t", f"{total:.2f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    n_frames = int(total * FPS)
    si, chip_cache = 0, {}
    for i in range(n_frames):
        t = i / FPS
        while si + 1 < len(scenes) and t >= timing[si + 1]["start"]:
            si += 1
        sc, tm, key = scenes[si], timing[si], keys[si]
        lt = t - tm["start"]
        # background: blend from the previous blur level into this one
        cur = levels[BLUR[key]]
        prev = levels[BLUR[keys[si - 1]]] if si else cur
        trans = 0.5 if sc["kind"] == "reveal" else 0.7
        a = min(1.0, lt / trans)
        a = a * a * (3 - 2 * a)
        fr = Image.blend(prev, cur, a) if prev is not cur and a < 1 else cur.copy()
        # gentle zoom out on the reveal
        if sc["kind"] == "reveal":
            z = 1.0 + 0.06 * (1 - min(1.0, lt / 3.0))
            bw, bh = W / z, H / z
            fr = fr.resize((W, H), Image.BICUBIC, box=((W - bw) / 2, (H - bh) / 2, (W + bw) / 2, (H + bh) / 2))
        fr.alpha_composite(top)
        card_on = sc["kind"] == "reveal" and lt >= sc.get("_card", 99)
        if sc["kind"] != "reveal":
            fr.alpha_composite(title, ((W - title.width) // 2, 255))
            done = sum(1 for k in keys[:si] if k.startswith("clue")) + (1 if key.startswith("clue") else 0)
            curc = done - 1 if key.startswith("clue") else -1
            pk = (done if not key.startswith("clue") else done - 1, curc)
            if pk not in chip_cache:
                chip_cache[pk] = progress_img(*pk)
            fr.alpha_composite(chip_cache[pk], (0, 390))
        if sc["kind"] == "clue":
            n = int(key[-1])
            chip = chip_cache.setdefault(("pista", n), pill_img(f"{T['clue']} {n}", ig.font("Black", 64), WHITE, NAVY, padx=46))
            paste_scaled(fr, chip, W / 2, 600, pop(lt))
            # countdown bar while you think
            frac = max(0.0, 1 - lt / tm["dur"])
            bar = Image.new("RGBA", (W - 360, 28), (0, 0, 0, 0))
            bd = ImageDraw.Draw(bar)
            bd.rounded_rectangle([0, 0, W - 361, 27], radius=14, fill=(255, 255, 255, 90))
            if frac > 0.02:
                bd.rounded_rectangle([0, 0, (W - 361) * frac, 27], radius=14, fill=YELLOW)
            fr.alpha_composite(bar, (100, 1200))
        if sc["kind"] == "pause":
            cnt = sc.get("_count", [])
            k = max([j for j, ct in enumerate(cnt) if lt >= ct] or [-1])
            if k >= 0:
                big = chip_cache.setdefault(("n", k), shadow_text(str(len(cnt) - k), ig.font("Black", 360), WHITE, 12))
                paste_scaled(fr, big, W / 2, 850, pop(lt - cnt[k]))
            else:
                q = chip_cache.setdefault("q", shadow_text("?", ig.font("Black", 420), YELLOW, 12))
                paste_scaled(fr, q, W / 2, 850, pop(lt))
        for s in sc.get("stickers", []):
            if lt >= s["t"]:
                paste_scaled(fr, sticker(s["emoji"], s.get("size", 250)), s.get("x", 0.5) * W, s.get("y", 0.45) * H,
                             pop(lt - s["t"]))
        if sc["kind"] == "reveal" and not card_on:
            q = 1.0 + 0.6 * max(0.0, 1 - lt / 0.35)
            paste_scaled(fr, answer, W / 2, 720, q, min(1.0, lt / 0.2))
        # stick man (behind the end card)
        band = next(figs[si], None)
        if band and not card_on:
            fr.alpha_composite(band[0], band[1])
        if card_on:
            ca = min(1.0, (lt - sc["_card"]) / 0.3)
            if ca < 1:
                e = endcard.copy()
                e.putalpha(e.split()[3].point(lambda v: int(v * ca)))
                fr.alpha_composite(e)
            else:
                fr.alpha_composite(endcard)
        fr.alpha_composite(credit)
        p.stdin.write(fr.convert("RGB").tobytes())
    p.stdin.close()
    err = p.stderr.read().decode(errors="ignore")
    if p.wait() != 0:
        raise RuntimeError("ffmpeg: " + err[-2000:])

    make_cover(sb, levels, title, os.path.join(base, "cover_ig.jpg"))
    reel.sh("ffmpeg", "-y", "-ss", "1.0", "-i", out, "-frames:v", "1", "-q:v", "3", os.path.join(base, "cover.jpg"))
    open(os.path.join(base, "caption.txt"), "w").write(sb.get("caption", "") + "\n")
    if used is not None:                           # step B compares this with the sheet (new screenshots / price)
        json.dump(used, open(os.path.join(base, "rendered_with.json"), "w"), ensure_ascii=False)
        full = json.load(open(os.path.join(base, "storyboard.json")))
        full["caption"] = sb["caption"]            # reel.publish posts the caption from storyboard.json
        json.dump(full, open(os.path.join(base, "storyboard.json"), "w"), ensure_ascii=False, indent=1)
    print(f"Reel listo: {out} ({total:.1f} s)")
    return out


def make_cover(sb, levels, title, path):
    """Grid cover: the blurred photo, the question and a big "?" – never the answer."""
    img = levels[BLUR["clue2"]].copy()
    img.alpha_composite(top_layer())
    d = ImageDraw.Draw(img)
    big = ig.fit_font(d, max(T["cover"], key=len), "Black", 150, W - 120, 80)
    for k, line in enumerate(T["cover"]):
        im = shadow_text(line, big, WHITE if k == 0 else YELLOW, 10)
        img.alpha_composite(im, ((W - im.width) // 2, 330 + k * (big.size + 30)))
    paste_scaled(img, sticker("❓", 360), W / 2, 1060, 1.0)
    chip = pill_img(T["chip"], ig.font("Black", 56), WHITE, NAVY, padx=44)
    img.alpha_composite(chip, ((W - chip.width) // 2, 1270))
    fig = next(stickman.frames("shrug", 12, FPS, x0=0.85, x1=0.85, feet=int(0.93 * H), size=280, facing=-1, band_h=H,
                               patch=True), None)
    if fig:
        img.alpha_composite(fig[0], fig[1])
    img.alpha_composite(credit_layer(sb.get("credit")))
    img.convert("RGB").save(path, "JPEG", quality=92)


if __name__ == "__main__":
    cmd, rid = sys.argv[1], sys.argv[2]
    dry = "--dry" in sys.argv
    if cmd == "sticker":
        import cairosvg
        e = rid
        code = "-".join(f"{ord(ch):x}" for ch in e if ord(ch) != 0xFE0F)
        r = requests.get(f"https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/{code}.svg", timeout=30)
        r.raise_for_status()
        cairosvg.svg2png(bytestring=r.content, write_to=os.path.join(ROOT, "assets", "stickers", code + ".png"),
                         output_width=512, output_height=512)
        print("sticker", e, code)
    elif cmd == "render":
        render(rid, dry)
        if not dry and os.environ.get("GITHUB_ACTIONS"):
            ig.commit_push([f"reels/{rid}"], f"Reel adivina el destino: {rid}")
