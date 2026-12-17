#!/usr/bin/env python3
"""
±3-day date check with live Google Flights prices (Serpent API, owner's request 17 Dec 2026).

For every round-trip offer published today in Ofertas ("sí" or "revisar"):
  1. one live search for the offer's own dates (is the price still there? exact stops and layovers),
  2. searches for the same trip shifted -3…+3 days (and one day shorter/longer) ONLY where that needs
     fewer workdays off than the offer – so few searches are spent.
The best alternative = fewest workdays off, at most 5% more than the live price of the offer's dates.
Writes reports/date_check.json; the daily price check (Claude) updates the offer from it.

Needs SERPENT_KEY. Usage: python scripts/date_check.py [--max-calls N]
"""
import csv, io, json, os, re, sys, time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from instagram import days_off  # noqa: E402  (Colombian holidays included)

KEY = os.environ.get("SERPENT_KEY", "").strip()
API = "https://apiserpent.com/api/google/flights"
SHEET = "1us2JZr8rQRmeYlMTke9k2nPU26Cp6MLYQbtz3fHeL3c"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOG = ZoneInfo("America/Bogota")
MAX_EXTRA = 0.05
DAYS = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--days=")), "0"))   # test: also older offers
MAX_CALLS = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--max-calls=")), "40"))
calls = 0


def today():
    return datetime.now(BOG).date()


def gf_link(dest, dep, ret):
    return (f"https://www.google.com/travel/flights?q=Flights%20to%20{dest}%20from%20BOG%20on%20{dep}"
            f"%20through%20{ret}&curr=COP&hl=es-419")


def search(orig, dest, dep, ret):
    global calls
    if calls >= MAX_CALLS:
        return None
    calls += 1
    params = {"departure_id": orig, "arrival_id": dest, "outbound_date": str(dep), "return_date": str(ret),
              "currency": "COP", "country": "co", "language": "es"}
    for attempt in range(2):
        try:
            r = requests.get(API, params=params, headers={"X-API-Key": KEY}, timeout=90)
            if r.status_code == 429:
                time.sleep(10)
                continue
            r.raise_for_status()
            data = r.json()
            break
        except Exception as e:
            print(f"  error {dest} {dep}/{ret}: {e}")
            return None
    else:
        return None
    flights = [f for f in (data.get("flights") or []) if f.get("price")]
    if not flights:
        return {"precio": None}
    f = min(flights, key=lambda x: (x["price"], x.get("total_duration") or 9999))
    lay = []
    for l in f.get("layovers") or []:
        if isinstance(l, dict):
            ap = l.get("airport") if isinstance(l.get("airport"), dict) else {}
            lay.append({"ciudad": l.get("name") or l.get("city") or ap.get("name") or l.get("id") or ap.get("id"),
                        "aeropuerto": l.get("id") or l.get("airport_id") or ap.get("id"),
                        "min": l.get("duration"), "noche": bool(l.get("overnight")),
                        "raw": {k: v for k, v in l.items() if isinstance(v, (str, int, float, bool))}})
    return {"precio": int(f["price"]), "aerolineas": f.get("airlines") or [], "escalas": f.get("stops"),
            "duracion_min": f.get("total_duration"), "escalas_detalle": lay,
            "salida": (f.get("segments") or [{}])[0].get("departure_time")}


def load_ofertas():
    url = f"https://docs.google.com/spreadsheets/d/{SHEET}/gviz/tq?tqx=out:csv&sheet=Ofertas&_={int(time.time())}"
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    rows = list(csv.reader(io.StringIO(r.text)))
    out = []
    for n, row in enumerate(rows[1:], start=2):
        row += [""] * (19 - len(row))
        out.append({"row": n, "publicar": row[0].strip().lower(), "publicado": row[1].lstrip("'")[:10],
                    "destino": row[2], "precio": int(re.sub(r"\D", "", row[4]) or 0), "link": row[9],
                    "fechas": row[15].lstrip("'")})
    return out


def main():
    if not KEY:
        sys.exit("Falta el secreto SERPENT_KEY")
    t = str(today())
    res = {"fecha": t, "generado": datetime.now(BOG).strftime("%Y-%m-%d %H:%M"), "ofertas": []}
    for o in load_ofertas():
        if not (str(today() - timedelta(days=DAYS)) <= o["publicado"] <= t) or o["publicar"] not in ("sí", "si", "revisar"):
            continue
        m = re.search(r"to%20([A-Z]{3})%20from%20([A-Z]{3})", o["link"])
        ds = re.findall(r"\d{4}-\d{2}-\d{2}", o["fechas"])
        if not m or len(ds) != 2:
            continue                                   # only round trips with a Google Flights link
        dest, orig = m.group(1), m.group(2)
        dep, ret = (date.fromisoformat(x) for x in ds)
        cur_off, length = days_off(dep, ret), (ret - dep).days
        print(f"{o['destino']} {dep}–{ret}: {cur_off} días libres")
        if calls >= MAX_CALLS:
            print("  límite de búsquedas alcanzado")
            continue
        base = search(orig, dest, dep, ret)
        rec = {"row": o["row"], "destino": o["destino"], "precio_oferta": o["precio"], "fechas": f"{dep}/{ret}",
               "dias_libres": cur_off, "en_vivo": base, "alternativa": None, "busquedas": 1}
        ref = (base or {}).get("precio") or o["precio"]
        cands = []
        if cur_off > 0:
            for shift in range(-3, 4):
                for dl in (0, -1, 1):
                    if shift == 0 and dl == 0:
                        continue
                    a, b = dep + timedelta(days=shift), ret + timedelta(days=shift + dl)
                    if a <= today() or b - a < timedelta(days=2):
                        continue
                    off = days_off(a, b)
                    if off < cur_off:
                        cands.append((off, abs(shift) + abs(dl), a, b))
        cands.sort()
        best = None
        for off, _, a, b in cands[:8]:                 # at most 8 extra searches per offer, fewest days off first
            if best and off > best["dias_libres"]:
                break
            if calls >= MAX_CALLS:
                rec["sin_busquedas"] = True
                break
            r = search(orig, dest, a, b)
            rec["busquedas"] += 1
            if not r or not r.get("precio") or r["precio"] > ref * (1 + MAX_EXTRA):
                continue
            if not best or (off, r["precio"]) < (best["dias_libres"], best["precio"]):
                best = {"fechas": f"{a}/{b}", "dias_libres": off, "precio": r["precio"],
                        "aerolineas": r["aerolineas"], "escalas": r["escalas"], "escalas_detalle": r["escalas_detalle"],
                        "link": gf_link(dest, a, b)}
        rec["alternativa"] = best
        res["ofertas"].append(rec)
    res["busquedas_total"] = calls
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(ROOT, "reports", "date_check.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
