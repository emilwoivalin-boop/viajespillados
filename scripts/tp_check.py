#!/usr/bin/env python3
"""
On-demand flight check with the Travelpayouts / Aviasales Data API (cached prices from real searches).

  python scripts/tp_check.py BOG CUN 2027-02            # a route, a whole month (round trip)
  python scripts/tp_check.py BOG CUN 2027-02-12 2027-02-15
  python scripts/tp_check.py BOG - 2027-02               # anywhere: cheapest per destination
  add --ow for one way.  Writes a table to stdout and to the Actions job summary.
"""
import os, sys
from datetime import datetime

import requests

TOKEN = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
API = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def cop(v):
    return f"${v:,.0f}".replace(",", ".")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ow = "--ow" in sys.argv
    origin, dest, dep = args[0].upper(), args[1].upper(), args[2]
    ret = args[3] if len(args) > 3 else ""
    p = {"origin": origin, "departure_at": dep, "one_way": str(ow).lower(), "currency": "cop", "sorting": "price",
         "limit": 1000, "token": TOKEN, "unique": "true" if dest in ("-", "") else "false"}
    if dest not in ("-", ""):
        p["destination"] = dest
    if ret and not ow:
        p["return_at"] = ret
    r = requests.get(API, params=p, timeout=60)
    r.raise_for_status()
    data = sorted(r.json().get("data") or [], key=lambda i: i["price"])
    title = f"{origin} → {'cualquier destino' if dest in ('-', '') else dest} · {dep}{(' – ' + ret) if ret else ''} · {'solo ida' if ow else 'ida y vuelta'}"
    lines = [f"### {title}", "", f"{len(data)} resultados (precios en caché de búsquedas reales; el precio final se ve al abrir el enlace)", "",
             "| Destino | Precio | Ida | Vuelta | Escalas | Aerolínea | Duración | Buscado | Enlace |", "|---|---|---|---|---|---|---|---|---|"]
    for i in data[:60]:
        d = (i.get("departure_at") or "")[:16].replace("T", " ")
        v = (i.get("return_at") or "")[:16].replace("T", " ")
        st = i.get("transfers", 0)
        st = "directo" if st == 0 and i.get("return_transfers", 0) in (0, None) else f"{st}/{i.get('return_transfers', '-')}"
        h = i.get("duration_to") or i.get("duration") or 0
        sd = ""
        link = i.get("link", "")
        if "search_date=" in link:
            s = link.split("search_date=")[1][:8]
            sd = f"{s[:2]}.{s[2:4]}."
        lines.append(f"| {i.get('destination')} | {cop(i['price'])} | {d} | {v or '–'} | {st} | {i.get('airline', '')} | "
                     f"{h // 60}h{h % 60:02d} | {sd} | [abrir](https://www.aviasales.com{link}) |")
    out = "\n".join(lines) + "\n"
    print(out)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a").write(out)


if __name__ == "__main__":
    main()
