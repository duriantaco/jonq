"""Compare real jq results with Python calculations on small, exhaustive input grids."""

import json
from itertools import product

import pytest

from jonq import query


def test_grouped_calculations_match_python():
    prices = [{}, {"price": None}, {"price": -3}, {"price": 0}, {"price": 7}]
    quantities = [{}, {"qty": None}, {"qty": 0}, {"qty": 2}, {"qty": 5}]
    rows = [
        {"team": team, **price, **qty}
        for team, price, qty in product(("west", "east"), prices, quantities)
        if team == "west" or price.get("price") is None
    ]
    expected = []
    for team in sorted({row["team"] for row in rows}):
        group = [row for row in rows if row["team"] == team]
        totals = [
            row["price"] * row["qty"] for row in group
            if row.get("price") is not None and row.get("qty") is not None
        ]
        expected.append({
            "team": team,
            "rows": len(group),
            "priced": len(totals),
            "total": sum(totals),
            "mean": sum(totals) / len(totals) if totals else None,
            "low": min(totals, default=None),
            "high": max(totals, default=None),
        })

    assert query(
        rows,
        "select team, count(*) as rows, count(price * qty) as priced, "
        "sum(price * qty) as total, avg(price * qty) as mean, "
        "min(price * qty) as low, max(price * qty) as high group by team sort team",
    ) == expected


def test_nested_aggregates_match_python_per_parent():
    children = [{}, {"cost": None}, {"cost": 0}, {"cost": -2}, {"cost": 5}]
    parents = [{"items": list(pair)} for pair in product(children, repeat=2)]
    parents.extend([{"items": []}, {"items": None}, {}])
    rows = [{"id": i, **parent} for i, parent in enumerate(parents)]
    expected = []
    for row in rows:
        costs = [item["cost"] for item in row.get("items") or [] if item.get("cost") is not None]
        expected.append({"id": row["id"], "n": len(costs), "total": sum(costs)})

    assert query(
        rows, "select id, count(items[].cost) as n, sum(items[].cost) as total"
    ) == expected


@pytest.mark.parametrize("streaming", [False, True])
def test_compound_filter_matches_python_across_chunks(tmp_path, streaming):
    tags = [
        {}, {"tags": None}, {"tags": []}, {"tags": ["blocked", "blocked"]},
        {"tags": ["urgent", "urgent"]}, {"tags": ["blocked", "urgent"]},
    ]
    scores = [{}] + [{"score": v} for v in (None, -1, 0, 1, 2, 3)]
    flags = [{}] + [{"flag": v} for v in (None, False, True, 0, "")]
    # Repeat the grid with unique IDs so order, duplicates and dropped rows are observable.
    grid = list(product(tags, scores, flags))
    rows = [{"id": i, **t, **s, **f} for i, (t, s, f) in enumerate(grid * 5)]
    path = tmp_path / "records.json"
    path.write_text(json.dumps(rows), encoding="utf-8")

    expected = []
    for row in rows:
        labels = row.get("tags") or []
        score = row.get("score")
        in_range = score is not None and 0 <= score <= 2
        if ("blocked" not in labels and in_range) or "urgent" in labels:
            flag = row.get("flag")
            expected.append({"id": row["id"], "status": flag if flag is not None else "unset"})

    actual = query(
        path,
        "select id, coalesce(flag, 'unset') as status "
        "where not tags[] = 'blocked' and score between 0 and 2 or tags[] = 'urgent'",
        streaming=streaming,
    )
    assert len(actual) == len(expected)
    for result, reference in zip(actual, expected):
        # Python compares False and 0 as equal. JSON distinguishes them.
        assert json.dumps(result, sort_keys=True) == json.dumps(reference, sort_keys=True)


@pytest.mark.parametrize("size", [0, 1, 999, 1_000, 1_001, 2_001])
def test_child_projections_at_chunk_boundaries(tmp_path, size):
    rows = [
        {
            "active": i % 5 != 2,
            "items": [
                {"id": 2 * i, "price": 3, "qty": i},
                {"id": 2 * i + 1, "price": i % 3, "qty": 2},
            ],
        }
        for i in range(size)
    ]
    path = tmp_path / "orders.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    expected = [
        {"id": item["id"], "amount": item["price"] * item["qty"]}
        for row in rows if row["active"]
        for item in row["items"] if item["price"] > 0
    ]
    statement = (
        "select items[].id, items[].price * items[].qty as amount "
        "where active and items[].price > 0"
    )
    assert query(path, statement) == expected
    assert query(path, statement, streaming=True) == expected
