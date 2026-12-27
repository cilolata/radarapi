#!/usr/bin/env python3
"""
Apply scraped CTLU data to helipads.json.

Applies corrections for wrong auto-matches identified by address lookup,
then updates ctlu.status/referencia/ciclo_diurno/ciclo_vespertino/link in helipads.json.

When two CTLUs match the same helipad, the most recent one wins.
"""

import json
import re
from pathlib import Path

RESULTS_JSON = Path(__file__).parent / "ctlu_results.json"
HELIPADS_JSON = Path(__file__).parent.parent.parent / "frontend/public/helipads.json"

# Manual corrections: ctlu_ref → { "match_name": ..., "ciclo_diurno": ..., "ciclo_vespertino": ... }
# match_name=None means helipad not in JSON (skip)
CORRECTIONS = {
    # Address-based match fixes
    "CTLU/013/2024": {"match_name": "Heliponto Privado Condomínio Faria Lima - SP0548"},
    "CTLU/016/2024": {"match_name": "Heliponto Privado Condomínio Faria Lima - SP0548"},
    "CTLU/020/2024": {"match_name": None},          # Rubens Gomes Bueno 691 not in JSON
    "CTLU/019/2025": {"match_name": None},          # Nações Unidas 14401 not in JSON
    "CTLU/004/2026": {"match_name": "Heliponto AVENIDA CONSOLAÇÃO 1601 - SP0864 (Partifib)"},
    "CTLU/008/2026": {"match_name": "Heliponto Edifício Milennium"},
    "CTLU/011/2026": {"match_name": "Heliponto Privado São Paulo Corporate Towers"},
    "CTLU/013/2026": {"match_name": "Heliponto Privado CARMO COURI"},
    # Cycle fixes (D=None resolved from page content)
    "CTLU/021/2024": {"ciclo_diurno": 2, "ciclo_vespertino": 0},
    "CTLU/004/2025": {"ciclo_diurno": 2, "ciclo_vespertino": 0},
    "CTLU/007/2026": {"ciclo_diurno": 2, "ciclo_vespertino": 0},
    "CTLU/014/2026": {"ciclo_diurno": 4, "ciclo_vespertino": 1},
}


def ctlu_year(ref: str) -> int:
    m = re.search(r"/(\d{4})$", ref)
    return int(m.group(1)) if m else 0


def ctlu_num(ref: str) -> int:
    m = re.search(r"/(\d+)/\d{4}$", ref)
    return int(m.group(1)) if m else 0


def main():
    with open(RESULTS_JSON) as f:
        results = json.load(f)["ctlu_found"]

    with open(HELIPADS_JSON) as f:
        helipads = json.load(f)

    # Apply corrections
    for r in results:
        ref = r["ctlu_ref"]
        if ref in CORRECTIONS:
            r.update(CORRECTIONS[ref])

    # Build mapping: helipad_name → best (most recent) CTLU entry
    # "best" = highest year, then highest num
    best: dict[str, dict] = {}
    for r in results:
        name = r.get("match_name")
        if not name:
            continue
        ref = r["ctlu_ref"]
        if name not in best:
            best[name] = r
        else:
            prev = best[name]["ctlu_ref"]
            if (ctlu_year(ref), ctlu_num(ref)) > (ctlu_year(prev), ctlu_num(prev)):
                best[name] = r

    # Build URL for each CTLU ref from the scraped url field
    url_map = {r["ctlu_ref"]: r["url"] for r in results}

    # Apply to helipads
    updated = 0
    skipped_no_match = 0
    for hp in helipads:
        name = hp["name"]
        if name not in best:
            continue
        r = best[name]
        hp["ctlu"]["status"] = "Deferido"
        hp["ctlu"]["referencia"] = r["ctlu_ref"]
        hp["ctlu"]["ciclo_diurno"] = r["ciclo_diurno"]
        hp["ctlu"]["ciclo_vespertino"] = r["ciclo_vespertino"]
        hp["ctlu"]["link"] = url_map.get(r["ctlu_ref"], "")
        hp["ctlu"]["processo"] = r["processo"]
        updated += 1
        print(f"✓ {r['ctlu_ref']} → {name} (D={r['ciclo_diurno']} V={r['ciclo_vespertino']})")

    for r in results:
        if not r.get("match_name"):
            skipped_no_match += 1
            print(f"⚠ {r['ctlu_ref']} | {r['interessado']} | {r['local']} → NOT IN JSON (skipped)")

    with open(HELIPADS_JSON, "w") as f:
        json.dump(helipads, f, ensure_ascii=False, indent=2)

    print(f"\nDone. {updated} helipads updated, {skipped_no_match} CTLUs skipped (not in JSON).")
    print(f"helipads.json saved.")


if __name__ == "__main__":
    main()
