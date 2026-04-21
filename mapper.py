"""
CHEF_PKE mapper
Transforms raw scraper DataFrame → AfricaAI 2-header-row format.

Raw DataFrame columns (one row per year):
  year | TOTAL_chf | CASH_actual | CASH_target | DOMESTICBONDSLOCALFX_actual | ...

Output: 35 series loaded from headers.json
  Row 0: codes
  Row 1: descriptions
  Row 2+: YYYY | total_chf | target×17 | actual×17
"""

import json
import os
import pandas as pd

# Load headers from headers.json (> 20 series)
_HERE = os.path.dirname(__file__)
with open(os.path.join(_HERE, "headers.json"), encoding="utf-8") as _f:
    COLUMN_HEADERS = json.load(_f)

# Asset class codes in series order (matches headers.json)
_ASSETS = [
    "CASH", "DOMESTICBONDSLOCALFX", "FOREIGNBONDS", "BONDS",
    "MORTGAGES", "DEVELOPEDEQUITIES", "EMEQUITIES", "EQUITIES",
    "DOMESTICREALESTATE", "FOREIGNREALESTATE", "REALESTATE",
    "PRIVATEEQUITY", "HEDGEFUNDS", "INFRASTRUCTURE", "LOANS",
    "COMMODITIES", "ALTERNATIVES",
]


def map_to_output(raw_df: pd.DataFrame) -> pd.DataFrame:
    """
    Convert raw scraper DataFrame to AfricaAI 2-header-row format.

    Column order:
      period | TOTAL.LEVEL | 17×TARGET | 17×ACTUAL
    """
    n_cols = len(COLUMN_HEADERS["codes"])
    data_rows = []

    for _, r in raw_df.sort_values("year").iterrows():
        row = [str(int(r["year"]))]                            # period YYYY
        row.append(r.get("TOTAL_chf"))                         # TOTAL.LEVEL (CHF)
        for asset in _ASSETS:                                  # 17 TARGET
            row.append(r.get(f"{asset}_target"))
        for asset in _ASSETS:                                  # 17 ACTUAL
            row.append(r.get(f"{asset}_actual"))
        data_rows.append(row)

    all_rows = [COLUMN_HEADERS["codes"], COLUMN_HEADERS["descriptions"]] + data_rows
    return pd.DataFrame(all_rows, columns=range(n_cols))


def build_metadata_rows() -> list:
    codes = COLUMN_HEADERS["codes"][1:]
    descs = COLUMN_HEADERS["descriptions"][1:]
    return [
        {
            "Code":        code,
            "Description": desc,
            "Source":      "pke.ch",
            "Frequency":   "Annual",
            "Unit":        "CHF (level) / % (allocation)",
            "Country":     "Switzerland",
        }
        for code, desc in zip(codes, descs)
    ]
