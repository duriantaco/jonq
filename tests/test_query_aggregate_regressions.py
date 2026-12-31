import json

import pytest

from jonq import compile_query, query


def test_grouped_aggregate_rebases_operands_to_inferred_child_rows(tmp_path):
    source = tmp_path / "orders.json"
    orders = [
        {"team": "A", "price": 2, "qty": 3, "cancelled": False},
        {"team": "A", "price": 4, "qty": 2, "cancelled": True},
        {"team": "B", "price": 5, "qty": 2},
    ]
    source.write_text(json.dumps({"orders": orders}))

    assert query(
        source,
        "select orders[].team, "
        "sum(orders[].price * orders[].qty) as total, "
        "sum(case when orders[].cancelled = true then 0 else orders[].price * 2 end) as active "
        "group by orders[].team",
    ) == [
        {"team": "A", "total": 14, "active": 4},
        {"team": "B", "total": 10, "active": 10},
    ]


@pytest.mark.parametrize("root_array", [False, True])
def test_per_row_aggregate_rebases_operands_to_inferred_child_rows(
    tmp_path, root_array
):
    source = tmp_path / "orders.json"
    data = {"orders": [{"id": 1, "lines": [{"amount": 3}, {"amount": 4}]}, {"id": 2}]}
    source.write_text(json.dumps([data] if root_array else data))
    statement = "select orders[].id, sum(orders[].lines[].amount * 2) as total"

    assert query(source, statement + (" from []" if root_array else "")) == [
        {"id": 1, "total": 14},
        {"id": 2, "total": 0},
    ]


def test_calculated_aggregate_handles_missing_function_and_case_operands(tmp_path):
    source = tmp_path / "rows.json"
    rows = [
        {"tags": ["a", "b"], "price": 3.5, "qty": 2},
        {"price": None, "qty": 3},
        {"price": 2.5, "qty": None},
        {},
    ]
    source.write_text(json.dumps(rows))

    assert query(
        source,
        "select avg(length(tags)) as tag_count, avg(round(price)) as rounded, "
        "sum(round(price * qty)) as total, "
        "count(case when qty > 0 then price + 1 else null end) as priced, "
        "sum(case when qty is null then 0 else coalesce(round(price), 1) end) as fallback",
    ) == {"tag_count": 2, "rounded": 3.5, "total": 7, "priced": 1, "fallback": 5}


@pytest.mark.parametrize(
    "operand",
    [
        "case when keep = true then a[] * b[] else 0 end",
        "case when keep = true then 0 else a[] * b[] end",
        "(case when keep = true then a[] else 0 end) * b[]",
        "round(a[] * b[])",
    ],
)
def test_aggregate_rejects_cartesian_products_in_functions_and_case(operand):
    with pytest.raises(ValueError, match="would pair every value"):
        compile_query(f"select sum({operand}) as total")


def test_case_can_choose_a_single_array_per_row():
    data = [
        {"a": [2, 3], "b": [100], "keep": True},
        {"a": [100], "b": [5, 7], "keep": False},
    ]

    assert query(
        data, "select sum(case when keep = true then a[] else b[] end) as total"
    ) == {"total": 17}


def test_independent_totals_keep_the_parent_row_count_and_filter():
    rows = [
        {"ok": True, "sales": [{"v": 2}, {"v": 4}], "fees": [{"v": 1}]},
        {"ok": True, "sales": [], "fees": [{"v": 3}, {"v": 0}]},
        {"ok": False, "sales": [{"v": 8}], "fees": []},
    ]
    assert query(
        rows, "select count(*) as n, sum(sales[].v) as gross, sum(fees[].v) as cost where ok"
    ) == {"n": 2, "gross": 6, "cost": 4}
    assert query(rows, "select sum(sales[].v) as gross") == {"gross": 14}
    assert query(rows[0], "select sum(sales[].v) as gross") == {"gross": 6}


@pytest.mark.parametrize("root_array", [False, True])
def test_group_filter_and_distinct_use_only_matching_children(root_array):
    parent = {"active": True, "items": [
        {"team": "A", "v": 0, "ok": True},
        {"team": "A", "v": 3, "ok": True},
        {"team": "A", "v": 3, "ok": True},
        {"team": "A", "ok": True},
        {"team": "A", "v": 9, "ok": False},
    ]}
    rows = [parent, {**parent, "active": False}] if root_array else parent
    assert query(
        rows, "select items[].team, count(*) as n, sum(items[].v) as total, "
        "count(distinct items[].v) as different where active and items[].ok "
        "group by items[].team"
    ) == [{"team": "A", "n": 4, "total": 6, "different": 2}]


def test_count_distinct_skips_nulls_and_preserves_false_and_zero():
    rows = [{"v": False}, {"v": 0}, {"v": False}, {"v": None}, {}]
    assert query(rows, "select count(distinct v) as n") == {"n": 2}
    assert query(
        [{"id": 1, "items": rows}, {"id": 2}],
        "select id, count(distinct items[].v) as n, count(*) as rows",
    ) == [{"id": 1, "n": 2, "rows": 1}, {"id": 2, "n": 0, "rows": 1}]


def test_calculated_scalar_function_and_function_of_an_aggregate():
    rows = [{"p": 2.75, "q": 2}, {"p": 5, "q": 1}]
    assert query(rows, "select round(p * q) as price") == [{"price": 6}, {"price": 5}]
    assert query(rows, "select round(avg(p)) as price") == {"price": 4}


@pytest.mark.parametrize("projection", ["price - sum(price) as diff", "sum(price), qty * 2 as q"])
def test_mixed_scalar_and_total_need_an_explicit_scope(projection):
    with pytest.raises(ValueError, match="calculated within each row"):
        query([{"price": 2, "qty": 5}], f"select {projection}")


@pytest.mark.parametrize("call", ["count(distinct)", "count(distinct a + b)", "sum(*)", "round()"])
def test_bad_aggregate_and_function_arguments(call):
    with pytest.raises(ValueError):
        compile_query(f"select {call}")


def test_projection_calculates_each_child_once_and_preserves_missing_values():
    data = [{"items": [{"p": 2.5, "q": 2}, {"p": 3, "q": 3}, {"p": 4}, {"q": 2}]}]
    costs = [{"cost": 5}, {"cost": 9}, {"cost": None}, {"cost": None}]
    assert query(data, "select items[].p * items[].q as cost") == costs
    assert query(data, "select items[].p, round(items[].p * items[].q) as cost") == [
        {"p": p, **cost} for p, cost in zip([2.5, 3, 4, None], costs)
    ]
    assert query(data, "select p * q as cost from [].items") == costs
    assert query([], "select round(avg(p)) as mean") == {"mean": None}


def test_aggregate_constants_and_quoted_numeric_keys_are_distinct(tmp_path):
    source = tmp_path / "rows.json"
    rows = [{"1": 7}, {"1": 3}, {}]
    source.write_text(json.dumps(rows))
    for data in (rows, source):
        assert query(
            data, 'select count(1) as n, count(null) as missing, sum(1) as ones, sum("1") as total'
        ) == {"n": 3, "missing": 0, "ones": 3, "total": 10}


def test_group_by_calculated_key_uses_the_key_for_each_row(tmp_path):
    source = tmp_path / "rows.json"
    rows = [{"v": 5}, {"v": 7}, {"v": 2}]
    source.write_text(json.dumps(rows))
    for data in (rows, source):
        assert query(
            data, "select case when v > 5 then 'high' else 'low' end as band, "
            "sum(v) as total group by band sort band"
        ) == [{"band": "high", "total": 7}, {"band": "low", "total": 7}]
        assert query(
            data, "select v as amount, count(*) as n group by amount sort amount"
        ) == [{"amount": v, "n": 1} for v in (2, 5, 7)]


def test_malformed_case_fails_at_compile_time():
    with pytest.raises(ValueError, match="CASE"):
        compile_query("select sum(case when v > 0 end) as total")


def test_explicit_array_paths_skip_objects_and_keep_zeroes():
    rows = [{"items": {"p": 8}}, {"items": [0, 3]}, {"items": None}]
    assert query(rows, "select count(items[]) as n, sum(items[]) as total") == {"n": 2, "total": 3}


def test_arithmetic_with_constants_preserves_nulls_on_either_side():
    rows = [{"v": 0}, {"v": 3}, {"v": None}, {}]
    assert query(rows, "select v + 2 as raised, 2 - v as gap") == [
        {"raised": 2, "gap": 2}, {"raised": 5, "gap": -1},
        {"raised": None, "gap": None}, {"raised": None, "gap": None},
    ]
