# ============================================================
# GENERATE DEMO SO DATA
# Purpose: Generate simulated sales data for testing
# the Streamlit dashboard without using confidential data.
# ============================================================

import pandas as pd
import numpy as np
from pathlib import Path

rng = np.random.default_rng(42)

BASE_DIR = Path(__file__).resolve().parent

DEMO_PATH = BASE_DIR / "demo_data"
DEMO_PATH.mkdir(exist_ok=True)

dates = pd.date_range(
    "2025-01-01",
    "2026-11-30",
    freq="D"
)

models = [
    "DEMO ROUTER A",
    "DEMO ROUTER B",
    "DEMO MESH A",
    "DEMO MESH B",
    "DEMO CAMERA A",
    "DEMO CAMERA B"
]

accounts = [
    "Retailer A",
    "Retailer B",
    "Retailer C"
]

rows = []

for date in dates:
    for model in models:
        for account in accounts:

            units = int(rng.integers(0, 200))

            rows.append({
                "Date": date,
                "Model": model,
                "Account": account,
                "Units": units,
                "Department Total": (
                    "Networking"
                    if "CAMERA" not in model
                    else "Smart Home"
                ),
                "Category-CTM": model.split()[1]
            })

demo_df = pd.DataFrame(rows)

demo_df.to_parquet(
    DEMO_PATH / "SO_demo.parquet",
    index=False
)

print(f"Generated {len(demo_df):,} rows")
print("Demo data successfully saved.")