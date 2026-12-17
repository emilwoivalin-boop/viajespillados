#!/usr/bin/env python3
"""
Test: how well does the Travelpayouts / Aviasales Data API (free, cached prices from real users' searches)
cover flights from Bogotá? Writes reports/tp_coverage.md + reports/tp_coverage.json.

For each popular destination: round-trip and one-way results for the next 4 months (market "co" and the
default market), the cheapest price, how many date combinations have a price, and how fresh the data is.
Needs the secret TRAVELPAYOUTS_TOKEN.  Usage: python scripts/tp_coverage.py
"""
import json, os, statistics, sys, time
from datetime import date, datetime, timezone

import requests

TOKEN = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
API = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = {
    "CTG": "Cartagena", "SMR": "Santa Marta", "ADZ": "San Andrés", "MDE": "Medellín", "CLO": "Cali",
    "BAQ": "Barranquilla", "PEI": "Pereira", "BGA": "Bucaramanga", "LET": "Leticia",
    "MIA": "Miami", "FLL": "Fort Lauderdale", "MCO": "Orlando", "JFK": "Nueva York", "MEX": "Ciudad de México",
    "CUN": "Cancún", "TIJ": "Tijuana", "YYZ": "Toronto", "PTY": "Ciudad de Panamá", "SJO": "San José",
    "PUJ": "Punta Cana", "SDQ": "Santo Domingo", "AUA": "Aruba", "CUR": "Curazao", "HAV": "La Habana",
    "MBJ": "Montego Bay", "SJU": "San Juan", "LIM": "Lima", "CUZ": "Cusco", "SCL": "Santiago de Chile",
    "EZE": "Buenos Aires", "GRU": "São Paulo", "GIG": "Río de Janeiro", "UIO": "Quito", "GYE": "Guayaquil",
    "MAD": "Madrid", "BCN": "Barcelona", "LIS": "Lisboa", "CDG": "París", "FCO": "Roma", "AMS": "Ámsterdam",
}


def months(n=4):
    d = date.today().replace(day=1)
    out = []
    for _ in range(n):
        d = d.replace(month=d.month % 12 + 1, year=d.year + (d.month == 12))
        out.append(d.strftime("%Y-%m"))
    return out


def query(dest, month, one_way, market):
    p = {"origin": "BOG", "destination": dest, "departure_at": month, "one_way": str(one_way).lower(),
         "currency": "cop", "sorting": "price", "limit": 1000, "token": TOKEN, "unique": "false"}
    if market:
        p["market"] = market
    for attempt in range(3):
        r = requests.get(API, params=p, timeout=30)
        if r.status_code == 429:
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json().get("data") or []
    return []


def age_days(found):
    try:
        t = datetime.fromisoformat(found.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return None


def main():
    if not TOKEN:
        sys.exit("Falta el secreto TRAVELPAYOUTS_TOKEN")
    ms = months()
    rows, raw = [], {}
    for code, name in DEST.items():
        res = {}
        for market in ("co", ""):
            for one_way in (False, True):
                items = []
                for m in ms:
                    items += query(code, m, one_way, market)
                    time.sleep(0.25)
                res[(market or "default", "ow" if one_way else "rt")] = items
        raw[code] = {f"{k[0]}-{k[1]}": v for k, v in res.items()}
        best = res[("co", "rt")] or res[("default", "rt")]
        ow = res[("co", "ow")] or res[("default", "ow")]
        allit = best + ow
        ages = [a for a in (age_days(i.get("found_at", "")) for i in allit) if a is not None]
        direct = [i for i in best if i.get("transfers") == 0]
        rows.append({
            "code": code, "destino": name,
            "rt_co": len(res[("co", "rt")]), "rt_def": len(res[("default", "rt")]),
            "ow_co": len(res[("co", "ow")]), "ow_def": len(res[("default", "ow")]),
            "rt_min": min((i["price"] for i in best), default=None),
            "ow_min": min((i["price"] for i in ow), default=None),
            "rt_direct_min": min((i["price"] for i in direct), default=None),
            "fresh_h": round(min(ages) * 24, 1) if ages else None,
            "median_age_d": round(statistics.median(ages), 1) if ages else None,
            "airlines": sorted({i.get("airline", "") for i in allit} - {""}),
            "sample": sorted(best, key=lambda i: i["price"])[:1],
        })
        print(code, rows[-1]["rt_co"], rows[-1]["rt_def"], rows[-1]["ow_co"], rows[-1]["rt_min"], flush=True)

    def cop(v):
        return "–" if v is None else f"${v:,.0f}".replace(",", ".")
    covered = [r for r in rows if r["rt_co"] + r["rt_def"] + r["ow_co"] + r["ow_def"] > 0]
    lines = [f"# Travelpayouts – cobertura desde Bogotá ({date.today()})", "",
             f"Meses: {', '.join(ms)} · {len(covered)}/{len(rows)} destinos con algún precio.", "",
             "| Destino | IV co | IV def | Ida co | Ida def | IV más barato | IV directo | Ida más barata | Más reciente (h) | Edad mediana (d) | Aerolíneas |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['destino']} ({r['code']}) | {r['rt_co']} | {r['rt_def']} | {r['ow_co']} | {r['ow_def']} | "
                     f"{cop(r['rt_min'])} | {cop(r['rt_direct_min'])} | {cop(r['ow_min'])} | {r['fresh_h'] if r['fresh_h'] is not None else '–'} | "
                     f"{r['median_age_d'] if r['median_age_d'] is not None else '–'} | {', '.join(r['airlines'][:6])} |")
    lines += ["", "IV = ida y vuelta, Ida = solo ida; co = mercado Colombia, def = mercado por defecto. "
              "Número = fechas con precio en caché (4 meses)."]
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    open(os.path.join(ROOT, "reports", "tp_coverage.md"), "w").write("\n".join(lines) + "\n")
    json.dump({"date": str(date.today()), "months": ms, "rows": rows, "raw": raw},
              open(os.path.join(ROOT, "reports", "tp_coverage.json"), "w"), ensure_ascii=False)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
