"""Regenerate the clearly labeled, fictional marketing data for testing."""

import csv
from datetime import date, timedelta
from pathlib import Path
from random import Random

r = Random(86)
with open(
    Path(__file__).parents[1] / "samples" / "marketing.csv", "w", encoding="utf-8-sig", newline=""
) as file:
    out = csv.writer(file)
    out.writerow(["Ngày", "Kênh", "Chiến dịch", "Chi phí", "Lượt nhấp", "Chuyển đổi"])
    for i in range(365):
        d = date(2025, 1, 1) + timedelta(days=i)
        for j, ch in enumerate(["Google", "Facebook", "TikTok", "Email", "LinkedIn"]):
            n = int(r.randint(220, 650) * (1 + d.month / 25) * (1 - j / 8))
            out.writerow(
                [
                    d,
                    ch,
                    ["Nhận diện", "Ra mắt", "Duy trì"][r.randrange(3)],
                    n * r.randrange(300, 900),
                    n,
                    int(n * r.uniform(0.01, 0.1)),
                ]
            )
