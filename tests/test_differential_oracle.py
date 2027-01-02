"""Differential oracle tests: compare jonq + jq against an independent pure-Python evaluator."""

from __future__ import annotations

import json
import math
import random
import re

import pytest

from jonq import compile_query, query
from jonq.error_handler import validate_query_against_schema


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _jq_round(value: float) -> int:
    # jq uses C round() (round half away from zero).
    if value >= 0:
        return int(math.floor(value + 0.5))
    return int(math.ceil(value - 0.5))


def _like_match(value, pattern: str, *, case_insensitive: bool = False) -> bool:
    if not (isinstance(value, str) or _is_num(value)):
        return False
    text = str(value)
    regex = r"\A" + r"[\s\S]*".join(re.escape(part) for part in pattern.split("%")) + r"\Z"
    flags = re.IGNORECASE if case_insensitive else 0
    return re.search(regex, text, flags) is not None


def _make_messy_records(seed: int, count: int = 35) -> list[dict]:
    rng = random.Random(seed)
    names = ["Alice", "ALICE", " Bob ", "a.b", "a(b)", "New, York", "", None, "__MISSING__"]
    cities = ["NY", "LA", "Chicago", "New, York", " ny ", None, "__MISSING__"]
    ages = [0, 15, 25, 30, 42, -5, 30.5, "35", False, None, "__MISSING__"]
    scores = [0, 10, 50, 95, -2.5, "n/a", None, "__MISSING__"]
    actives = [True, False, None, "__MISSING__"]
    tag_pool = [[], ["urgent"], ["Urgent", "api"], ["api", "bg"], None, "__MISSING__"]
    timestamps = ["2024-03-01T10:00:00Z", "2025-11-20T08:30:00Z", "2026-06-15T23:59:59Z", None, "__MISSING__"]

    records = []
    for i in range(count):
        rec: dict = {"id": i}
        for key, pool in (
            ("name", names),
            ("city", cities),
            ("age", ages),
            ("score", scores),
            ("active", actives),
            ("tags", tag_pool),
            ("ts", timestamps),
        ):
            val = rng.choice(pool)
            if val != "__MISSING__":
                rec[key] = list(val) if isinstance(val, list) else val

        order_kind = rng.choice(["list", "empty", "none", "missing", "wrong_type"])
        if order_kind == "list":
            rec["orders"] = [
                {
                    "price": rng.choice([5, 20, 100, None]),
                    "qty": rng.choice([1, 2, 3, None]),
                    "item": rng.choice(["Laptop", "book", "Pen"]),
                }
                for _ in range(rng.randint(1, 3))
            ]
        elif order_kind == "empty":
            rec["orders"] = []
        elif order_kind == "none":
            rec["orders"] = None
        elif order_kind == "wrong_type":
            rec["orders"] = {"price": 999}
        records.append(rec)
    return records


def _compare_num(left, op: str, right_num: float) -> bool:
    if not _is_num(left):
        return False
    if op == ">":
        return left > right_num
    if op == ">=":
        return left >= right_num
    if op == "<":
        return left < right_num
    if op == "<=":
        return left <= right_num
    raise AssertionError(op)


def _eval_atom_predicate(row: dict, kind: str, param) -> bool:
    if kind == "age_cmp":
        op, thresh = param
        return _compare_num(row.get("age"), op, thresh)
    if kind == "active_eq":
        return row.get("active") is param
    if kind == "city_in":
        vals, negated = param
        hit = row.get("city") in vals
        return (not hit) if negated else hit
    if kind == "age_between":
        lo, hi, negated = param
        val = row.get("age")
        hit = _is_num(val) and lo <= val <= hi
        return (not hit) if negated else hit
    if kind == "name_like":
        pat, ci, negated = param
        hit = _like_match(row.get("name"), pat, case_insensitive=ci)
        return (not hit) if negated else hit
    if kind == "tags_ilike":
        pat = param
        tags = row.get("tags")
        return isinstance(tags, list) and any(_like_match(t, pat, case_insensitive=True) for t in tags)
    if kind == "upper_trim_city_eq":
        city = row.get("city")
        return isinstance(city, str) and city.strip(" ").upper() == param
    if kind == "len_tags_gt":
        tags = row.get("tags")
        return isinstance(tags, list) and len(tags) > param
    if kind == "age_times_2_gt":
        age = row.get("age")
        return _is_num(age) and (age * 2) > param
    if kind == "coalesce_score_ge":
        val = row.get("score")
        eff = 0 if val is None else val
        return _is_num(eff) and eff >= param
    if kind == "substr_ts_eq":
        ts = row.get("ts")
        return isinstance(ts, str) and ts[0:4] == param
    if kind == "is_null":
        field, negated = param
        is_n = row.get(field) is None
        return (not is_n) if negated else is_n
    raise AssertionError(kind)


def _atom_to_sql(kind: str, param) -> str:
    if kind == "age_cmp":
        op, thresh = param
        return f"age {op} {thresh}"
    if kind == "active_eq":
        return f"active = {'true' if param else 'false'}"
    if kind == "city_in":
        vals, negated = param
        quoted = ", ".join(json.dumps(v) for v in vals)
        op = "not in" if negated else "in"
        return f"city {op} ({quoted})"
    if kind == "age_between":
        lo, hi, negated = param
        op = "not between" if negated else "between"
        return f"age {op} {lo} and {hi}"
    if kind == "name_like":
        pat, ci, negated = param
        kw = ("not " if negated else "") + ("ilike" if ci else "like")
        return f"name {kw} {json.dumps(pat)}"
    if kind == "tags_ilike":
        return f"tags[] ilike {json.dumps(param)}"
    if kind == "upper_trim_city_eq":
        return f"upper(trim(city)) = {json.dumps(param)}"
    if kind == "len_tags_gt":
        return f"length(tags) > {param}"
    if kind == "age_times_2_gt":
        return f"age * 2 > {param}"
    if kind == "coalesce_score_ge":
        return f"coalesce(score, 0) >= {param}"
    if kind == "substr_ts_eq":
        return f"substr(ts, 0, 4) = {json.dumps(param)}"
    if kind == "is_null":
        field, negated = param
        return f"{field} is {'not ' if negated else ''}null"
    raise AssertionError(kind)


def _random_atom(rng: random.Random) -> tuple[str, object]:
    choice = rng.choice(
        [
            "age_cmp",
            "active_eq",
            "city_in",
            "age_between",
            "name_like",
            "tags_ilike",
            "upper_trim_city_eq",
            "len_tags_gt",
            "age_times_2_gt",
            "coalesce_score_ge",
            "substr_ts_eq",
            "is_null",
        ]
    )
    if choice == "age_cmp":
        return choice, (rng.choice([">", ">=", "<", "<="]), rng.choice([-10, 0, 20, 30]))
    if choice == "active_eq":
        return choice, rng.choice([True, False])
    if choice == "city_in":
        vals = rng.sample(["NY", "LA", "Chicago", "New, York"], k=rng.randint(1, 3))
        return choice, (vals, rng.choice([False, True]))
    if choice == "age_between":
        return choice, (rng.choice([-5, 10, 20]), rng.choice([30, 45]), rng.choice([False, True]))
    if choice == "name_like":
        pat = rng.choice(["Al%", "%b%", "a.b", "a(b)", "%York"])
        return choice, (pat, rng.choice([False, True]), rng.choice([False, True]))
    if choice == "tags_ilike":
        return choice, rng.choice(["urg%", "%api%"])
    if choice == "upper_trim_city_eq":
        return choice, rng.choice(["NY", "LA", "CHICAGO"])
    if choice == "len_tags_gt":
        return choice, rng.choice([0, 1])
    if choice == "age_times_2_gt":
        return choice, rng.choice([30, 60])
    if choice == "coalesce_score_ge":
        return choice, rng.choice([0, 25, 50])
    if choice == "substr_ts_eq":
        return choice, rng.choice(["2024", "2025", "2026"])
    return "is_null", (rng.choice(["age", "city", "tags", "ts"]), rng.choice([False, True]))


@pytest.mark.parametrize("seed", [1, 7, 42, 99, 2027])
def test_differential_random_where_predicates_and_streaming_parity(tmp_path, seed):
    rng = random.Random(seed)
    records = _make_messy_records(seed, count=30)
    source = tmp_path / f"data_{seed}.json"
    source.write_text(json.dumps(records), encoding="utf-8")

    # Generate 20 random boolean combinations (NOT, AND, OR, parens) per seed = 100 queries total
    for _ in range(20):
        a1 = _random_atom(rng)
        a2 = _random_atom(rng)
        a3 = _random_atom(rng)
        shape = rng.choice(["single", "not_and", "and_or", "parens_or_and", "double_not"])

        if shape == "single":
            sql = _atom_to_sql(*a1)
            expected_ids = [r["id"] for r in records if _eval_atom_predicate(r, *a1)]
        elif shape == "not_and":
            # Verifies `not` binds tighter than `and`
            sql = f"not {_atom_to_sql(*a1)} and {_atom_to_sql(*a2)}"
            expected_ids = [
                r["id"]
                for r in records
                if (not _eval_atom_predicate(r, *a1)) and _eval_atom_predicate(r, *a2)
            ]
        elif shape == "and_or":
            # Verifies `and` binds tighter than `or`
            sql = f"{_atom_to_sql(*a1)} or {_atom_to_sql(*a2)} and {_atom_to_sql(*a3)}"
            expected_ids = [
                r["id"]
                for r in records
                if _eval_atom_predicate(r, *a1)
                or (_eval_atom_predicate(r, *a2) and _eval_atom_predicate(r, *a3))
            ]
        elif shape == "parens_or_and":
            sql = f"({_atom_to_sql(*a1)} or {_atom_to_sql(*a2)}) and not {_atom_to_sql(*a3)}"
            expected_ids = [
                r["id"]
                for r in records
                if (_eval_atom_predicate(r, *a1) or _eval_atom_predicate(r, *a2))
                and (not _eval_atom_predicate(r, *a3))
            ]
        else:
            sql = f"not ({_atom_to_sql(*a1)} and {_atom_to_sql(*a2)})"
            expected_ids = [
                r["id"]
                for r in records
                if not (_eval_atom_predicate(r, *a1) and _eval_atom_predicate(r, *a2))
            ]

        q = f"select id where {sql}"
        in_mem = [r["id"] for r in query(records, q)]
        from_file = [r["id"] for r in query(source, q)]
        streamed = [r["id"] for r in query(source, q, streaming=True)]

        assert in_mem == expected_ids, f"Mismatch for query: {q}"
        assert from_file == expected_ids, f"File mismatch for query: {q}"
        assert streamed == expected_ids, f"Stream mismatch for query: {q}"


@pytest.mark.parametrize("seed", [3, 19, 101])
def test_differential_aggregates_grouping_and_from_orders(seed):
    records = _make_messy_records(seed, count=40)

    # 1. Global aggregates on messy numbers / nulls / strings
    nums_age = [r["age"] for r in records if _is_num(r.get("age"))]
    non_null_cities = [r["city"] for r in records if r.get("city") is not None]
    non_null_ts = [r["ts"] for r in records if isinstance(r.get("ts"), str)]

    got_global = query(
        records,
        "select count(*) as total, count(city) as has_city, count(distinct city) as uniq_city, "
        "sum(age) as sum_age, round(avg(age)) as mean_age, max(ts) as last_ts, min(ts) as first_ts",
    )
    assert got_global == {
        "total": len(records),
        "has_city": len(non_null_cities),
        "uniq_city": len(set(non_null_cities)),
        "sum_age": sum(nums_age),
        "mean_age": _jq_round(sum(nums_age) / len(nums_age)) if nums_age else None,
        "last_ts": max(non_null_ts) if non_null_ts else None,
        "first_ts": min(non_null_ts) if non_null_ts else None,
    }

    # 2. Nested `from [].orders` with calculation inside aggregate
    order_rows = [
        order
        for r in records
        if isinstance(r.get("orders"), list)
        for order in r["orders"]
    ]
    revenue_terms = [
        o["price"] * o["qty"]
        for o in order_rows
        if _is_num(o.get("price")) and _is_num(o.get("qty"))
    ]
    assert query(
        records,
        "select count(*) as n, sum(price * qty) as rev from [].orders",
    ) == {"n": len(order_rows), "rev": sum(revenue_terms)}

    # 3. GROUP BY with HAVING + ORDER BY + LIMIT/OFFSET
    grouped: dict[object, list[dict]] = {}
    for r in records:
        grouped.setdefault(r.get("city"), []).append(r)

    expected_groups = []
    for city, grp in grouped.items():
        grp_ages = [x["age"] for x in grp if _is_num(x.get("age"))]
        entry = {
            "city": city,
            "cnt": len(grp),
            "sum_age": sum(grp_ages),
        }
        if entry["cnt"] >= 2:
            expected_groups.append(entry)
    # Sort descending by cnt, then ascending by sum_age
    expected_groups.sort(key=lambda row: row["sum_age"])
    expected_groups.sort(key=lambda row: row["cnt"], reverse=True)
    expected_slice = expected_groups[1:4]

    got_groups = query(
        records,
        "select city, count(*) as cnt, sum(age) as sum_age "
        "group by city having cnt >= 2 "
        "order by cnt desc, sum_age asc limit 3 offset 1",
    )
    assert [(g["cnt"], g["sum_age"]) for g in got_groups] == [
        (g["cnt"], g["sum_age"]) for g in expected_slice
    ]


def test_where_rich_expressions_functions_div_by_zero_and_typo_repair(tmp_path):
    rows = [
        {"id": 1, "city": " ny ", "tags": ["a", "b"], "price": 100, "qty": 2, "denom": 4, "age": 30},
        {"id": 2, "city": "LA", "tags": ["x"], "price": 50, "qty": 1, "denom": 0, "age": None},
        {"id": 3, "city": None, "tags": None, "price": "bad", "qty": 3, "denom": 2, "age": "30"},
        {"id": 4, "city": "Boston", "tags": ["p", "q", "r"], "price": 30, "qty": 5, "denom": 3, "age": -10},
    ]
    source = tmp_path / "rows.json"
    source.write_text(json.dumps(rows), encoding="utf-8")

    assert [r["id"] for r in query(source, "select id where upper(trim(city)) in ('NY', 'LA')")] == [1, 2]
    assert [r["id"] for r in query(source, "select id where length(tags) between 2 and 3")] == [1, 4]
    assert [r["id"] for r in query(source, "select id where (price * qty) / denom >= 50")] == [1, 4]
    assert [r["id"] for r in query(source, "select id where type(age) = 'number'")] == [1, 4]
    assert [r["id"] for r in query(source, "select id where -age > 5")] == [4]
    assert [r["id"] for r in query(source, "select id where coalesce(age, 100) >= 30")] == [1, 2]

    # Typo repair catches misspelled fields inside WHERE functions, IN, and BETWEEN expressions
    err = validate_query_against_schema(
        source, compile_query("select id where upper(trim(cty)) in ('NY', 'LA') and length(tgs) between 1 and 3")
    )
    assert err is not None
    assert "cty -> city" in err
    assert "tgs -> tags" in err
