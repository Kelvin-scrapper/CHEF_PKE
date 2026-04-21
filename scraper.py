"""
CHEF_PKE scraper
Dataset: PKE Pensionskasse Energie — performance of capital investments
Source:  https://www.pke.ch/de/geschaeftsberichte-_content---1--1139.html

Downloads the latest (or all) annual report PDFs, finds the
'Struktur der Vermögensanlage' table, and extracts:
  - Total assets (CHF)
  - Actual allocation % per asset class
  - Strategic allocation % per asset class

Usage:
    from scraper import fetch_data
    df = fetch_data()               # latest report only
    df = fetch_data(backfill=True)  # all reports from 2020 onwards
"""

import os
import re
import requests
import pdfplumber
from bs4 import BeautifulSoup

BASE_URL    = "https://www.pke.ch"
SOURCE_PAGE = f"{BASE_URL}/de/geschaeftsberichte-_content---1--1139.html"

_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# ---------------------------------------------------------------------------
# Label → series code mapping.
# Lists allow for label name changes across report years.
# Matched in ORDER, so put longer/more-specific labels first.
# ---------------------------------------------------------------------------
_LABEL_TO_CODE = [
    (["Liquidität"],                                              "CASH"),
    (["Obligationen CHF"],                                        "DOMESTICBONDSLOCALFX"),
    (["Obligationen FX"],                                         "FOREIGNBONDS"),
    (["Obligationen"],                                            "BONDS"),
    (["Hypotheken"],                                              "MORTGAGES"),
    (["Developed Markets (inkl. Derivat Exposure)"],              "DEVELOPEDEQUITIES"),
    (["Emerging Markets"],                                        "EMEQUITIES"),
    (["Aktien"],                                                  "EQUITIES"),
    (["Immobilien Schweiz"],                                      "DOMESTICREALESTATE"),
    (["Immobilien Ausland"],                                      "FOREIGNREALESTATE"),
    (["Immobilien"],                                              "REALESTATE"),
    (["Private Infrastructure", "Infrastruktur"],                 "INFRASTRUCTURE"),
    (["Private Equity"],                                          "PRIVATEEQUITY"),
    (["Hedge Funds"],                                             "HEDGEFUNDS"),
    (["Private Credit / Loans", "Loans / Sonstige"],              "LOANS"),
    (["Rohstoffe"],                                               "COMMODITIES"),
    (["Alternative Anlagen"],                                     "ALTERNATIVES"),
    (["Total Vermögensanlagen"],                                  "TOTAL"),
]


# ---------------------------------------------------------------------------
# Link discovery
# ---------------------------------------------------------------------------

def _get_annual_report_links():
    """
    Return list of (year, url) sorted newest-first for pke-gbYY-de PDFs.
    """
    r = requests.get(SOURCE_PAGE, headers=_HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    reports = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"pke-gb(\d{2})-de", href, re.I)
        if m and href not in seen:
            seen.add(href)
            year = 2000 + int(m.group(1))
            full_url = (BASE_URL + href) if href.startswith("/") else href
            reports.append((year, full_url))
    return sorted(reports, key=lambda x: x[0], reverse=True)


# ---------------------------------------------------------------------------
# PDF parsing
# ---------------------------------------------------------------------------

def _match_label(line_text):
    """Return series code for the first matching label, or None."""
    stripped = line_text.strip()
    # Remove footnote markers (superscript digits attached to label)
    stripped = re.sub(r"\d+$", "", stripped).strip()
    for labels, code in _LABEL_TO_CODE:
        for lbl in labels:
            if stripped == lbl or stripped.startswith(lbl + " "):
                return code
    return None


def _parse_decimal(s):
    """Convert German decimal string '14,6' → 14.6."""
    return float(s.replace(",", "."))


def _parse_row_values(line):
    """
    Extract (pct_current, strategic) from a table data row.
    Rows contain: ... CHF_current  pct_current,d  CHF_prior  pct_prior,d  strategic  [min max]
    Returns (pct_current, strategic) or None if the line has no decimal values.
    """
    # Use finditer to get exact positions — avoids re-finding first occurrence
    # when both decimal values are identical (e.g. "33,5 ... 33,5")
    matches = list(re.finditer(r"\b(\d+),(\d+)\b", line))
    if not matches:
        return None

    pct_current = _parse_decimal(f"{matches[0].group(1)},{matches[0].group(2)}")

    # Strategic % is the first integer after the END of the second decimal match
    after = line[matches[1].end():] if len(matches) >= 2 else ""
    ints_after = re.findall(r"\b(\d+)\b", after)
    strategic = int(ints_after[0]) if ints_after else None

    return pct_current, strategic


def _parse_total_chf(line):
    """
    Extract the current-year CHF total from the 'Total Vermögensanlagen' row.
    Returns value in CHF (raw integer).
    """
    # Everything before the first decimal number is label + CHF amount
    decimals = re.findall(r"\b(\d+),(\d+)\b", line)
    if not decimals:
        return None
    first_dec = f"{decimals[0][0]},{decimals[0][1]}"
    pre = line[:line.index(first_dec)]
    # Remove the label text, keep only digits
    digits = re.sub(r"[^\d]", "", pre.split("Total Vermögensanlagen")[-1])
    return int(digits) if digits else None


def _extract_year(text):
    """Extract the most recent reporting year from '31.12.YYYY' date headers."""
    years = re.findall(r"31\.12\.(\d{4})", text)
    return max(int(y) for y in years) if years else None


def _parse_pdf(pdf_path):
    """
    Open annual report PDF, find the Struktur der Vermögensanlage table,
    and return a dict:
      {
        "year": int,
        "TOTAL_chf": int,          # raw CHF value
        "CASH_actual": float,      # actual allocation %
        "CASH_target": float,      # strategic allocation %
        ...
      }
    Returns None if the table is not found.
    """
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            txt = page.extract_text() or ""
            if "Struktur der Verm" not in txt:
                continue

            year = _extract_year(txt)
            result = {"year": year}

            for line in txt.splitlines():
                code = _match_label(line)
                if code is None:
                    continue

                if code == "TOTAL":
                    chf = _parse_total_chf(line)
                    if chf:
                        result["TOTAL_chf"] = chf
                    vals = _parse_row_values(line)
                    if vals:
                        result["TOTAL_actual"], _ = vals
                    continue

                vals = _parse_row_values(line)
                if vals:
                    pct, strategic = vals
                    result[f"{code}_actual"] = pct
                    if strategic is not None:
                        result[f"{code}_target"] = float(strategic)

            if "year" in result and result.get("TOTAL_chf"):
                return result

    return None


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def fetch_data(downloads_dir="downloads", backfill=False):
    """
    Discover annual report PDFs, download, parse, and return a DataFrame.

    backfill=False (default): latest report only (1 row).
    backfill=True:            all available reports.

    Columns: year | TOTAL_chf | CASH_actual | CASH_target | ... per asset class
    """
    import pandas as pd

    os.makedirs(downloads_dir, exist_ok=True)

    reports = _get_annual_report_links()
    if not reports:
        raise RuntimeError("No annual report links found on source page")

    if not backfill:
        reports = [reports[0]]  # latest only

    print(f"Reports to process: {[r[0] for r in reports]}")

    rows = []
    for year, url in reports:
        fname = url.split("/")[-1].split("?")[0]
        local_path = os.path.join(downloads_dir, fname)

        if not os.path.exists(local_path):
            print(f"  Downloading {fname}...")
            resp = requests.get(url, headers=_HEADERS, timeout=120)
            resp.raise_for_status()
            with open(local_path, "wb") as f:
                f.write(resp.content)
        else:
            print(f"  Using cached {fname}")

        data = _parse_pdf(local_path)
        if data is None:
            print(f"  WARNING: Could not parse table from {fname}")
            continue

        rows.append(data)

    return pd.DataFrame(rows)
