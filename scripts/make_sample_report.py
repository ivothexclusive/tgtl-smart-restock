"""Write a 90-day sample Amazon order report to sample-data/ for testing the Import page."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from sample_data import build_report  # noqa: E402

out = Path(__file__).resolve().parents[1] / "sample-data" / "amazon_all_orders_sample.txt"
out.write_text(build_report())
print(f"Wrote {out}")
