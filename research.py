"""Rank manually collected, permitted market observations; never invent sales data."""

from __future__ import annotations

import argparse
import collections
import csv
import json
import pathlib

import net

REQUIRED_COLUMNS = {"niche", "source_url", "observed_at"}


def analyze_observations(input_path: str | pathlib.Path) -> list[dict[str, object]]:
    """Load, validate, and aggregate manually recorded niche observations."""
    groups: collections.defaultdict[str, list[dict[str, str]]] = collections.defaultdict(list)
    with pathlib.Path(input_path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or ())
        if not REQUIRED_COLUMNS.issubset(fieldnames):
            missing = ", ".join(sorted(REQUIRED_COLUMNS - fieldnames))
            raise ValueError(f"Missing required CSV columns: {missing}")

        for row in reader:
            source_url = (row.get("source_url") or "").strip()
            observed_at = (row.get("observed_at") or "").strip()
            niche = (row.get("niche") or "").strip().lower()
            if not source_url or not observed_at or not niche:
                raise ValueError("Niche, source URL, and observation date are required")
            net.validate_url(source_url, allow_http=False)
            groups[niche].append(row)

    result = [
        {
            "niche": niche,
            "observations": len(rows),
            "sources": sorted({(r.get("source_url") or "").strip() for r in rows}),
            "brief": (
                f"Create original apparel artwork for the {niche} audience. "
                "Do not reproduce existing designs, slogans, brands or characters."
            ),
        }
        for niche, rows in groups.items()
    ]
    return sorted(result, key=lambda item: -int(item["observations"]))


def main() -> None:
    """CLI entry point for validating and ranking market observations."""
    parser = argparse.ArgumentParser(
        description="Rank manually collected, permitted market observations."
    )
    parser.add_argument("input", help="Path to CSV file with niche, source_url, observed_at")
    args = parser.parse_args()
    print(json.dumps(analyze_observations(args.input), indent=2))


if __name__ == "__main__":
    main()
