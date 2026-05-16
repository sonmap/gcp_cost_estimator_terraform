#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd


def normalize_filename(sheet_name: str) -> str:
    name = sheet_name.strip().lower()
    name = re.sub(r"\s+", "_", name)
    name = re.sub(r"[^0-9a-zA-Z가-힣_\-]", "_", name)
    name = re.sub(r"_+", "_", name).strip("_")
    return f"{name}.csv"


def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]
    df.columns = [str(col).strip().replace("\ufeff", "") for col in df.columns]
    df = df.fillna("")

    for col in df.columns:
        if df[col].dtype == "object":
            df[col] = df[col].astype(str).str.strip()

    return df


def convert_excel_to_csv(excel_path: Path, out_dir: Path) -> None:
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    out_dir.mkdir(parents=True, exist_ok=True)

    workbook = pd.ExcelFile(excel_path)

    for sheet_name in workbook.sheet_names:
        df = pd.read_excel(workbook, sheet_name=sheet_name, dtype=str)
        df = clean_dataframe(df)

        if df.empty:
            print(f"SKIP empty sheet: {sheet_name}")
            continue

        csv_path = out_dir / normalize_filename(sheet_name)
        df.to_csv(csv_path, index=False, encoding="utf-8")

        print(f"OK {sheet_name} -> {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--excel", required=True)
    parser.add_argument("--out-dir", default="data")
    args = parser.parse_args()

    convert_excel_to_csv(Path(args.excel), Path(args.out_dir))


if __name__ == "__main__":
    main()
