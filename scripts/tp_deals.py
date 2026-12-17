#!/usr/bin/env python3
"""
Daily Travelpayouts / Aviasales check (owner's rules, 17 Dec 2026). Writes reports/tp_daily.json; the daily
price check (Claude) reads it and does the sheet work.

1. "links": for recent offers in Ofertas (published today or in the last 3 days, "sí" or "revisar") that have no
   Aviasales link yet (column S), the cached Aviasales price for the SAME route and exact dates. Only when it is
   within 5% of the offer's (Google Flights) price, an affiliate link is proposed for column S. The Google Flights
   link in column J always stays.
2. "deals": cheap cached ROUND TRIPS from Bogotá (popular routes + "anywhere", next 4 months), searched in the last
   2 days, at least 15% below the median cached price of that route. The price check compares them with the price
   log and adds the good ones to Ofertas as "revisar" (the owner checks the live price on Offer check).

Needs TRAVELPAYOUTS_TOKEN. Affiliate ID: TP_MARKER (default 824451).
"""
import csv, io, json, os, re, statistics, sys, time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

TOKEN = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
MARKER = os.environ.get("TP_MARKER", "").strip() or "824451"
API = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
SHEET = "1us2JZr8rQRmeYlMTke9k2nPU26Cp6MLYQbtz3fHeL3c"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOG = ZoneInfo("America/Bogota")
CLOSE = 0.05          # owner: Aviasales link only if within 5% of the Google Flights price
DEAL = 0.85           # cached price at least 15% below the route's median
FRESH_DAYS = 2

DEST = ["CTG", "SMR", "ADZ", "MDE", "CLO", "BAQ", "PEI", "BGA", "LET", "CCS", "MIA", "FLL", "MCO", "JFK", "MEX", "CUN",
        "TIJ", "YYZ", "PTY", "SJO", "PUJ", "SDQ", "AUA", "CUR", "HAV", "MBJ", "SJU", "LIM", "CUZ", "SCL", "EZE",
        "GRU", "GIG", "UIO", "GYE", "MAD", "BCN", "LIS", "CDG", "FCO", "AMS"]
AIRLINES = {"JA": "JetSMART", "P5": "Wingo", "DM": "Arajet", "AV": "Avianca", "LA": "LATAM", "4C": "LATAM",
            "CM": "COPA", "VB": "Viva", "Y4": "Volaris", "AM": "Aeroméxico", "9R": "SATENA", "VE": "EasyFly",
            "2K": "Avianca", "AC": "Air Canada", "IB": "Iberia", "UX": "Air Europa", "F9": "Frontier",
            "NK": "Spirit", "UA": "United", "AA": "American", "DL": "Delta", "B6": "JetBlue",
            "AR": "Aerolíneas Argentinas", "H2": "SKY", "G3": "Gol", "AD": "Azul", "KL": "KLM", "AF": "Air France",
            "LH": "Lufthansa", "TK": "Turkish Airlines", "EK": "Emirates", "QR": "Qatar Airways", "WK": "Edelweiss",
            "J6": "Jet Airways"}


def today():
    return datetime.now(BOG).date()


def get(params):
    p = {"currency": "cop", "sorting": "price", "limit": 1000, "token": TOKEN, **params}
    for attempt in range(4):
        r = requests.get(API, params=p, timeout=60)
        if r.status_code == 429:
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json().get("data") or []
    return []


def searched(item):
    m = re.search(r"search_date=(\d{2})(\d{2})(\d{4})", item.get("link", ""))
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def aff(item):
    link = "https://www.aviasales.com" + item.get("link", "")
    return link + ("&" if "?" in link else "?") + f"marker={MARKER}"


def describe(i):
    st = i.get("transfers", 0)
    rt = i.get("return_transfers")
    return {
        "destino_iata": i.get("destination"), "precio": i["price"],
        "ida": (i.get("departure_at") or "")[:16], "vuelta": (i.get("return_at") or "")[:16],
        "escalas_ida": st, "escalas_vuelta": rt,
        "aerolinea": AIRLINES.get(i.get("airline", ""), i.get("airline", "")), "aerolinea_iata": i.get("airline"),
        "duracion_ida_min": i.get("duration_to") or i.get("duration"), "duracion_vuelta_min": i.get("duration_back"),
        "buscado": str(searched(i) or ""), "link_aviasales": aff(i),
    }


def load_ofertas():
    url = f"https://docs.google.com/spreadsheets/d/{SHEET}/gviz/tq?tqx=out:csv&sheet=Ofertas&_={int(time.time())}"
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    rows = list(csv.reader(io.StringIO(r.text)))
    out = []
    for n, row in enumerate(rows[1:], start=2):
        row += [""] * (19 - len(row))
        if not row[2]:
            continue
        out.append({"row": n, "publicar": row[0].strip().lower(), "publicado": row[1].lstrip("'")[:10],
                    "destino": row[2], "precio": int(re.sub(r"\D", "", row[4]) or 0), "tipo": row[5],
                    "link": row[9], "fechas": row[15].lstrip("'"), "aviasales": row[18].strip()})
    return out


def links(ofertas):
    out, since = [], today() - timedelta(days=3)
    for o in ofertas:
        if o["aviasales"] or o["publicar"] not in ("sí", "si", "revisar") or not o["precio"]:
            continue
        try:
            if date.fromisoformat(o["publicado"]) < since:
                continue
        except ValueError:
            continue
        m = re.search(r"to%20([A-Z]{3})%20from%20([A-Z]{3})", o["link"])
        if not m or not o["fechas"]:
            continue
        dest, orig = m.group(1), m.group(2)
        ida, _, vuelta = o["fechas"].partition("/")
        params = {"origin": orig, "destination": dest, "departure_at": ida, "one_way": "false" if vuelta else "true"}
        if vuelta:
            params["return_at"] = vuelta
        items = [i for i in get(params) if (i.get("departure_at") or "").startswith(ida)
                 and (not vuelta or (i.get("return_at") or "").startswith(vuelta))]
        time.sleep(0.3)
        if not items:
            out.append({"row": o["row"], "destino": o["destino"], "precio_oferta": o["precio"], "resultado": "sin precio"})
            continue
        best = min(items, key=lambda i: i["price"])
        diff = (best["price"] - o["precio"]) / o["precio"]
        rec = {"row": o["row"], "destino": o["destino"], "precio_oferta": o["precio"], "precio_aviasales": best["price"],
               "diferencia": round(diff, 3), "buscado": str(searched(best) or "")}
        if abs(diff) <= CLOSE:
            rec.update(resultado="poner link", link_aviasales=aff(best))
        else:
            rec["resultado"] = "precio distinto (>5%)"
        out.append(rec)
    return out


def months(n=4):
    d, out = today().replace(day=1), []
    for _ in range(n):
        d = (d + timedelta(days=32)).replace(day=1)
        out.append(d.strftime("%Y-%m"))
    return out


def deals(ofertas):
    fresh_from = today() - timedelta(days=FRESH_DAYS)
    by_dest = {}
    for m in months():
        for d in DEST:
            for i in get({"origin": "BOG", "destination": d, "departure_at": m, "one_way": "false", "unique": "false"}):
                by_dest.setdefault(i["destination"], []).append(i)
            time.sleep(0.25)
        for i in get({"origin": "BOG", "departure_at": m, "one_way": "false", "unique": "true"}):
            by_dest.setdefault(i["destination"], []).append(i)
    recent = {}
    for o in ofertas:                               # skip what Ofertas already has (same destination, last 7 days)
        try:
            if date.fromisoformat(o["publicado"]) >= today() - timedelta(days=7):
                m = re.search(r"to%20([A-Z]{3})", o["link"])
                if m:
                    recent.setdefault(m.group(1), []).append(o["precio"])
        except ValueError:
            pass
    out = []
    for d, items in by_dest.items():
        items = list({(i.get("departure_at"), i.get("return_at"), i["price"]): i for i in items}.values())
        if len(items) < 3:
            continue
        med = statistics.median(i["price"] for i in items)
        fresh = [i for i in items if (searched(i) or date.min) >= fresh_from]
        if not fresh:
            continue
        best = min(fresh, key=lambda i: i["price"])
        if best["price"] > DEAL * med:
            continue
        if any(abs(best["price"] - p) / p <= 0.05 or best["price"] > p for p in recent.get(d, [])):
            continue
        rec = describe(best)
        rec.update(mediana_cache=int(med), bajo_mediana=round(1 - best["price"] / med, 3), precios_en_cache=len(items))
        out.append(rec)
    return sorted(out, key=lambda r: -r["bajo_mediana"])[:10]


def main():
    if not TOKEN:
        sys.exit("Falta el secreto TRAVELPAYOUTS_TOKEN")
    ofertas = load_ofertas()
    res = {"fecha": str(today()), "generado": datetime.now(BOG).strftime("%Y-%m-%d %H:%M"), "marker": MARKER,
           "links": links(ofertas), "deals": deals(ofertas)}
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(ROOT, "reports", "tp_daily.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: (v if k != "deals" else [(d["destino_iata"], d["precio"], d["bajo_mediana"]) for d in v])
                      for k, v in res.items()}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
