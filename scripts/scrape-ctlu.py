#!/usr/bin/env python3
"""
Scrape CTLU pronouncements from prefeitura.sp.gov.br and match to helipads.json.
Outputs ctlu_results.json with matched/unmatched entries.

Usage: python3 scrape-ctlu.py
"""

import asyncio
import json
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

YEARS = [2023, 2024, 2025, 2026]
MAX_NUM = 40
BASE_URL = "https://prefeitura.sp.gov.br/web/licenciamento/w/pronunciamento-smul.atecc.ctlu/{num:03d}/{year}"
HELIPADS_JSON = Path(__file__).parent.parent.parent / "frontend/public/helipads.json"
OUT_JSON = Path(__file__).parent / "ctlu_results.json"


def parse_cycles(text: str) -> tuple[int | None, int | None]:
    """Extract ciclo_diurno and ciclo_vespertino from pronouncement text."""
    diurno = None
    vespertino = None

    # Pattern: "X (numero) ciclos diurnos" or "X ciclos diurnos"
    for pat in [
        r'(\d+)\s*\([^)]+\)\s*ciclos?\s*diurn',
        r'(\d+)\s*ciclos?\s*diurn',
        # "X (numero) ciclos de pousos diários" (medical helipad format)
        r'(\d+)\s*\([^)]+\)\s*ciclos?\s*de\s*pousos?\s*di',
        r'(\d+)\s*ciclos?\s*de\s*pousos?\s*di',
        # "X (numero) ciclo das Xh às Xh" - single cycle window
        r'(\d+)\s*\([^)]+\)\s*ciclo\s*das\s*\d',
    ]:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            diurno = int(m.group(1))
            break

    for pat in [
        r'(\d+)\s*\([^)]+\)\s*ciclos?\s*vespert',
        r'(\d+)\s*ciclos?\s*vespert',
        r'(\d+)\s*\([^)]+\)\s*ciclos?\s*noturno',
        r'(\d+)\s*ciclos?\s*noturno',
    ]:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            vespertino = int(m.group(1))
            break

    # "nenhum ciclo noturno/vespertino" → 0
    if vespertino is None and re.search(r'nenhum ciclo\s*(noturno|vespert)', text, re.IGNORECASE):
        vespertino = 0
    # "nenhum ciclo das 19h" → 0
    if vespertino is None and re.search(r'nenhum ciclo das 19', text, re.IGNORECASE):
        vespertino = 0

    return diurno, vespertino


def normalize(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip().upper()


def best_match(interessado: str, local: str, helipads: list) -> dict | None:
    """Find best matching helipad by name/address similarity."""
    norm_int = normalize(interessado)
    norm_loc = normalize(local)

    best = None
    best_score = 0

    for hp in helipads:
        norm_name = normalize(hp["name"])
        norm_addr = normalize(hp.get("address", ""))

        # Token overlap score
        int_tokens = set(norm_int.split())
        loc_tokens = set(norm_loc.split())
        name_tokens = set(norm_name.split())
        addr_tokens = set(norm_addr.split())

        # Remove very common words
        stopwords = {"DE", "DO", "DA", "DOS", "DAS", "E", "A", "O", "S/A", "SA", "LTDA", "SP", "SAO", "PAULO"}
        int_tokens -= stopwords
        loc_tokens -= stopwords
        name_tokens -= stopwords
        addr_tokens -= stopwords

        name_score = len(int_tokens & name_tokens) / max(len(int_tokens | name_tokens), 1)
        addr_score = len(loc_tokens & addr_tokens) / max(len(loc_tokens | addr_tokens), 1)
        score = name_score * 0.6 + addr_score * 0.4

        if score > best_score and score > 0.15:
            best_score = score
            best = hp

    return best, best_score


async def scrape_page(page, url: str) -> dict | None:
    """Scrape a single CTLU page. Returns parsed data or None if not a helipad."""
    try:
        resp = await page.goto(url, wait_until="networkidle", timeout=25000)
        if resp and resp.status == 404:
            return None
    except Exception:
        return None

    text = await page.inner_text("body")
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    # Skip if no helipad content
    if not any("helipont" in l.lower() for l in lines):
        return None
    if not any("ALVARÁ DE INSTALAÇÃO DE HELIPONTO" in l for l in lines):
        return None

    # Extract fields
    result = {"url": url, "interessado": "", "local": "", "processo": "", "ctlu_ref": "", "ciclo_diurno": None, "ciclo_vespertino": None, "raw_text": ""}

    full = " ".join(lines)
    result["raw_text"] = full

    for l in lines:
        if l.startswith("PROCESSO:"):
            result["processo"] = l.replace("PROCESSO:", "").strip()
        elif l.startswith("INTERESSADO:"):
            result["interessado"] = l.replace("INTERESSADO:", "").strip()
        elif l.startswith("LOCAL:"):
            result["local"] = l.replace("LOCAL:", "").strip()
        elif re.match(r"PRONUNCIAMENTO SMUL\.ATECC\.CTLU/\d+/\d+", l):
            result["ctlu_ref"] = re.search(r"CTLU/\d+/\d+", l).group()

    result["ciclo_diurno"], result["ciclo_vespertino"] = parse_cycles(full)
    return result


async def main():
    print(f"Loading helipads from {HELIPADS_JSON}")
    with open(HELIPADS_JSON) as f:
        helipads = json.load(f)
    if isinstance(helipads, dict):
        helipads = list(helipads.values())[0]

    results = []
    not_found = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        page = await context.new_page()

        for year in YEARS:
            print(f"\n--- {year} ---")
            for num in range(1, MAX_NUM + 1):
                url = BASE_URL.format(num=num, year=year)
                data = await scrape_page(page, url)
                if data is None:
                    sys.stdout.write(".")
                    sys.stdout.flush()
                    continue

                hp, score = best_match(data["interessado"], data["local"], helipads)
                data["match_name"] = hp["name"] if hp else None
                data["match_score"] = round(score, 3)
                results.append(data)

                status = f"✓ {data['ctlu_ref']} | {data['interessado'][:40]} → {hp['name'][:40] if hp else 'NO MATCH'} (score={score:.2f})"
                print(f"\n{num:03d}/{year}: {status}")

        await browser.close()

    output = {"ctlu_found": results, "summary": {"total": len(results), "matched": sum(1 for r in results if r["match_name"]), "unmatched": sum(1 for r in results if not r["match_name"])}}
    OUT_JSON.write_text(json.dumps(output, indent=2, ensure_ascii=False))
    print(f"\n\nDone. {len(results)} helipad CTLUs found.")
    print(f"Matched: {output['summary']['matched']} | Unmatched: {output['summary']['unmatched']}")
    print(f"Results saved to {OUT_JSON}")


if __name__ == "__main__":
    asyncio.run(main())
