"""Create the reproducible sample used by the app and README."""

from __future__ import annotations

import csv
import logging
import random
from datetime import date, timedelta
from pathlib import Path

_OUTPUT = Path("sample_data/messy_sales.csv")
_PRODUCTS = [
    ("Bàn phím", "Phụ kiện"),
    ("Chuột", "Phụ kiện"),
    ("Màn hình", "Thiết bị"),
    ("Giá đỡ", "Nội thất"),
    ("Đèn bàn", "Nội thất"),
    ("Tai nghe", "Thiết bị"),
]


def generate_sample_data(path: Path = _OUTPUT) -> None:
    """Write 5,000 seeded synthetic sales rows including exact duplicates."""
    rng = random.Random(42)
    rows = []
    for number in range(1, 4951):
        day = date(2025, 1, 1) + timedelta(days=rng.randrange(365))
        product, category = rng.choice(_PRODUCTS)
        quantity = rng.randint(1, 12)
        unit_price = round(rng.uniform(19, 1500), 2)
        discount = rng.choice([0, 5, 10, 12, 20])
        amount = quantity * unit_price * (1 - discount / 100)
        if number % 181 == 0:
            amount *= 100
        rows.append(
            [
                f"SO-{number:05d}",
                day.strftime(rng.choice(["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"]))
                if number % 67
                else "N/A",
                f"  Khách  hàng {rng.randrange(1, 600):03d} " if number % 31 else "",
                rng.choice(
                    [" HCM ", "hcm", "Ho Chi Minh", "Hà Nội", "Đà Nẵng", "Cần Thơ", "-"]
                ),
                product,
                category if number % 47 else "N/A",
                quantity if number % 51 else "",
                f"${unit_price:,.2f}" if number % 3 else f"{unit_price:,.2f}",
                f"{discount}%" if number % 37 else "-",
                f"${amount:,.2f}" if number % 53 else "",
                rng.choice(["Tiền mặt", "Thẻ", "Chuyển khoản", " thẻ ", "THẺ"]),
            ]
        )
    rows.extend(rng.sample(rows, 50))
    rng.shuffle(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                " Order ID ",
                "ORDER DATE",
                "Customer Name",
                " City ",
                "Product",
                "Category",
                " Quantity",
                "Unit Price",
                "Discount",
                "Total Amount ",
                "Payment Method",
            ]
        )
        writer.writerows(rows)
    logging.info("Đã tạo %s với %s dòng.", path, len(rows))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    generate_sample_data()
