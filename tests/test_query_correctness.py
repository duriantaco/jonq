import json

import pytest

from jonq import compile_query, query


def test_project_and_filter_boolean_literals(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps([{"id": 1, "active": False}, {"id": 2, "active": True}]))

    assert query(source, "select id, active where active = false") == [{"id": 1, "active": False}]
    assert query(source, "select id where active = true") == [{"id": 2}]
    assert query(source, "select active") == [{"active": False}, {"active": True}]


def test_null_fallbacks_preserve_false():
    assert query(
        [{"active": False}, {"active": None}, {}],
        "select coalesce(active, true) as coalesced, if_null(active, true) as replaced",
    ) == [
        {"coalesced": False, "replaced": False},
        {"coalesced": True, "replaced": True},
        {"coalesced": True, "replaced": True},
    ]


def test_quoted_dotted_path_selects_literal_key(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps([{"item.sku_id": "A.12.8", "item": {"sku_id": "A.12.9"}}]))

    assert query(source, 'select "item.sku_id" as source, item.sku_id as nested') == [
        {"source": "A.12.8", "nested": "A.12.9"}
    ]


def test_quoted_path_segments_work_in_sources_and_predicates():
    row = {"arr.key": [{"is-active": True, "x[0]": "kept"}, {"is-active": False, "x[0]": "ignored"}]}

    assert query(
        [row], 'select "x[0]" as value from []."arr.key" where "is-active" = true'
    ) == [{"value": "kept"}]


def test_filtered_nested_projection_keeps_rows_aligned(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps({"orders": [{"id": "A", "total": 50}, {"id": "B", "total": 200}]}))

    assert query(
        source, "select orders[].id, orders[].total where orders[].total > 100"
    ) == [{"id": "B", "total": 200}]


def test_nested_projection_can_filter_on_outer_and_inner_values():
    row = {"active": True, "orders": [{"id": "A", "total": 50}, {"id": "B", "total": 200}]}
    expression = "select orders[].id where active = true and orders[].total > 100"

    assert query(row, expression) == [{"id": "B"}]
    assert query({**row, "active": False}, expression) == []


@pytest.mark.parametrize("root_array", [False, True])
def test_implicit_parent_and_child_projection_requires_an_explicit_row_source(root_array):
    record = {"owner": "A", "items": [{"price": 10}, {"price": 30}]}
    data = [record] if root_array else record

    with pytest.raises(ValueError, match=r"[Ff][Rr][Oo][Mm] .*items"):
        query(data, "select owner, items[].price where items[].price > 20")


def test_explicit_parent_scope_can_expand_one_child_column():
    data = [{"owner": "A", "items": [{"price": 10}, {"price": 30}]}]

    assert query(data, "select owner, items[].price from [] where owner = 'A'") == [
        {"owner": "A", "price": 10}, {"owner": "A", "price": 30},
    ]
    with pytest.raises(ValueError, match=r"[Ff][Rr][Oo][Mm] \[\]\.items"):
        query(data, "select owner, items[].price from [] where items[].price > 20")


@pytest.mark.parametrize("source", ["", " from []"])
def test_independent_array_projections_require_one_row_source(source):
    clause = f"select orders[].id as order_id, refunds[].id as refund_id{source}"

    with pytest.raises(ValueError, match=r"one row source"):
        compile_query(clause)


def test_equivalent_quoted_array_paths_share_typed_scope():
    data = {"items": [{"id": "A", "price": 10}, {"id": "B", "price": 30}]}

    assert query(data, 'select items[].id, "items"[].price where "items"[].price > 20') == [
        {"id": "B", "price": 30},
    ]


@pytest.mark.parametrize("query_text", [
    "select items[].id, items[].price where items[].price > -3.5e2",
    "select items[].id, items[].price from [] where items[].price > -3.5e2",
    "select id, price from [].items where price > -3.5e2",
])
def test_filtered_nested_projection_keeps_rows_aligned_across_array_parents(tmp_path, query_text):
    source = tmp_path / "input.json"
    source.write_text(json.dumps([
        {"items": [{"id": "A", "price": 10}, {"id": "missing"}, {"id": "C", "price": -350}]},
        {"items": None},
        {},
        {"items": [{"id": "D", "price": 55}, {"id": "E", "price": -500}]},
    ]))

    assert query(source, query_text) == [{"id": "A", "price": 10}, {"id": "D", "price": 55}]


def test_explicit_from_skips_missing_null_or_wrong_shape_arrays(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps([
        {"orders": [{"id": 1}]}, {"orders": None}, {}, {"orders": {"id": 2}},
        {"orders": [{"id": 3}]},
    ]))

    assert query(source, "select id from [].orders") == [{"id": 1}, {"id": 3}]


def test_expression_only_projection_applies_filter_sort_and_limit():
    assert query(
        [{"age": 10}, {"age": 42}, {"age": 30}],
        "select age * 2 as score where age > 25 sort score desc limit 1",
    ) == [{"score": 84}]


def test_aggregate_calculation_uses_filtered_rows():
    data = [{"age": 10}, {"age": 20}, {"age": 42}, {"age": "unknown"}]
    assert query(data, "select max(age) - min(age) as age_range") == {"age_range": 32}
    assert query(
        data, "select max(age) - min(age) as age_range, count(*) as total where age > 10"
    ) == {"age_range": 22, "total": 2}


def test_aggregate_calculation_respects_from_and_handles_no_numeric_values():
    data = {"orders": [{"price": None}, {"price": 12}, {"price": 18}]}
    assert query(data, "select max(price) - min(price) as spread from orders") == {"spread": 6}
    assert query(
        data, "select max(price) - min(price) as spread from orders where price > 30"
    ) == {"spread": None}


def test_aggregate_calculation_can_share_a_nested_path_with_a_direct_aggregate():
    data = {"orders": [{"price": 12}, {"price": 18}]}
    assert query(
        data, "select max(orders[].price) - min(orders[].price) as spread, sum(orders[].price) as total"
    ) == {"spread": 6, "total": 30}


def test_count_collection_with_projected_fields_is_per_record():
    data = [{"name": "Alice", "orders": [1, 2]}, {"name": "Bob", "orders": [3]}, {"name": "Eve"}]
    assert query(data, "select name, count(orders) as order_count") == [
        {"name": "Alice", "order_count": 2},
        {"name": "Bob", "order_count": 1},
        {"name": "Eve", "order_count": 0},
    ]


def test_nested_array_aggregates_with_row_fields_use_each_rows_values():
    data = [
        {"name": "Alice", "orders": [{"price": 10}, {"price": 90}]},
        {"name": "Bob", "orders": [{"price": 30}]},
    ]
    assert query(
        data, "select name, min(orders[].price) as low, max(orders[].price) as high, avg(orders[].price) as average"
    ) == [
        {"name": "Alice", "low": 10, "high": 90, "average": 50},
        {"name": "Bob", "low": 30, "high": 30, "average": 30},
    ]


def test_having_can_compare_an_arithmetic_expression_of_selected_aliases():
    data = [{"city": "A", "age": 10}, {"city": "A", "age": 32}, {"city": "B", "age": 50}]
    assert query(
        data, "select city, max(age) as high, min(age) as low group by city having high - low > 5"
    ) == [{"city": "A", "high": 32, "low": 10}]


def test_sort_can_use_an_unselected_source_field():
    assert query(
        [{"id": "A", "age": 30}, {"id": "B", "age": 10}, {"id": "C", "age": 20}],
        "select id sort age limit 2",
    ) == [{"id": "B"}, {"id": "C"}]


@pytest.mark.parametrize(("comparison", "expected"), [("age < 30", 1), ("age > 30", 2)])
def test_numeric_ordering_excludes_missing_null_and_string_values(comparison, expected):
    rows = [{"id": 1, "age": 17}, {"id": 2, "age": 42}, {"id": 3},
            {"id": 4, "age": None}, {"id": 5, "age": "unknown"}]
    assert query(rows, f"select id where {comparison}") == [{"id": expected}]


@pytest.mark.parametrize("clause", ["where", "where age >", "sort", "group by age,"])
def test_incomplete_query_clauses_fail_during_compilation(clause):
    with pytest.raises(ValueError):
        compile_query(f"select age {clause}")


def test_adjacent_field_paths_require_a_comma():
    with pytest.raises(ValueError, match="comma"):
        compile_query("select name profile.age")


def test_where_supports_scalar_calculations_and_rejects_aggregates():
    rows = [
        {"name": "Alice", "profile": {"age": 30}, "orders": [1, 2]},
        {"name": "Bob", "profile": {"age": 20}, "orders": [1]},
        {"name": "Cara", "profile": {"age": None}, "orders": []},
        {"name": "Dan", "profile": {"age": "30"}},
    ]
    assert query(rows, "select name where profile.age * 2 > 50") == [{"name": "Alice"}]
    assert query(rows, "select name where length(orders) > 1") == [{"name": "Alice"}]

    for agg_condition in ("count(orders) > 1", "sum(profile.age) > 10"):
        with pytest.raises(ValueError, match="not allowed in WHERE"):
            compile_query(f"select name where {agg_condition}")


@pytest.mark.parametrize("projection", ["v / sum(v) as share", "sum(v) as total", "max(v) as high", "avg(v) as mean"])
def test_row_level_aggregates_reject_scalar_values_instead_of_returning_them(projection):
    with pytest.raises(ValueError, match=r"calculated within each row.*Use group by"):
        query([{"v": 1}, {"v": 3}], f"select v, {projection}")


def test_row_level_aggregates_still_read_each_rows_array_and_treat_missing_as_empty():
    rows = [{"name": "A", "v": [1, 3]}, {"name": "B"}]
    assert query(rows, "select name, sum(v) as total, max(v) as high") == [
        {"name": "A", "total": 4, "high": 3},
        {"name": "B", "total": 0, "high": None},
    ]
    assert query([{"v": 1}, {"v": 3}], "select sum(v) as total") == {"total": 4}


ROWS_AB = [{"a": 1, "b": 1}, {"a": 1, "b": 2}, {"a": 2, "b": 1}, {"a": 2, "b": None}]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("not a = 1 and b = 1", [(2, 1)]),
        ("b = 1 and not a = 1", [(2, 1)]),
        ("not (a = 1 and b = 1)", [(1, 2), (2, 1), (2, None)]),
        ("not a = 1 or b = 2", [(1, 2), (2, 1), (2, None)]),
        ("a between 1 and 1 and b = 2", [(1, 2)]),
        ("b = 2 and a between 1 and 1", [(1, 2)]),
        ("not a between 2 and 3 and b = 1", [(1, 1)]),
        ("a = 2 and b is null", [(2, None)]),
    ],
)
def test_not_binds_tighter_than_and(condition, expected):
    rows = query(ROWS_AB, f"select a, b where {condition}")
    assert [(row["a"], row["b"]) for row in rows] == expected


NAMES = ["Al", "xAl", "Alx", "abc", "ac", "a\nc", "a.b", "ab", "a(b", "a\\b", 'say "hi"', 12, None, ["Al"]]


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("Al", ["Al"]),
        ("Al%", ["Al", "Alx"]),
        ("%Al", ["Al", "xAl"]),
        ("a%c", ["abc", "ac", "a\nc"]),
        ("%.%", ["a.b"]),
        ("a(b", ["a(b"]),
        ("a\\\\b", ["a\\b"]),
        ('%"hi"', ['say "hi"']),
        ("1%", [12]),
        ("%", ["Al", "xAl", "Alx", "abc", "ac", "a\nc", "a.b", "ab", "a(b", "a\\b", 'say "hi"', 12]),
    ],
)
def test_like_matches_the_whole_value_with_percent_wildcards(pattern, expected):
    rows = [{"n": name} for name in NAMES]
    literal = "'" + pattern.replace("'", "\\'") + "'"
    assert [row["n"] for row in query(rows, f"select n where n like {literal}")] == expected


TAGGED = [
    {"id": 1, "tags": ["a", "a", "b"], "scores": ["high", 5], "items": [{"p": 5}, {"p": 20}, {"p": 30}]},
    {"id": 2, "tags": ["b"], "scores": [40, 50], "items": [{"p": 1}]},
    {"id": 3},
]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("tags[] = 'a'", [1]),
        ("not tags[] = 'a'", [2, 3]),
        ("tags[] = 'a' and tags[] = 'b'", [1]),
        ("tags[] in ('a', 'b')", [1, 2]),
        ("tags[] like 'a%'", [1]),
        ("scores[] > 30", [2]),
        ("scores[] between 45 and 60", [2]),
        ("items[].p > 10", [1]),
    ],
)
def test_array_conditions_select_each_row_once_when_any_element_matches(condition, expected):
    assert [row["id"] for row in query(TAGGED, f"select id where {condition}")] == expected


def test_array_condition_counts_rows_not_matching_elements():
    assert query(TAGGED, "select count(*) as n where tags[] = 'a'") == {"n": 1}


def test_colliding_nested_fields_keep_their_full_paths():
    rows = [{"id": 1, "title": "t", "user": {"id": 99}, "a": {"x": 1}, "b": {"x": 2}}]

    assert query(rows, "select id, title, user.id") == [{"id": 1, "title": "t", "user.id": 99}]
    assert query(rows, "select a.x, b.x") == [{"a.x": 1, "b.x": 2}]
    assert query(rows, "select a.x, title") == [{"x": 1, "title": "t"}]


@pytest.mark.parametrize("projection", ["id, id", "id, user.id as id", "a.x, a.x"])
def test_duplicate_column_names_ask_for_an_alias(projection):
    with pytest.raises(ValueError, match="both named .* Rename one with 'as'"):
        compile_query(f"select {projection}")


ISSUES = [
    {"team": "a", "closed_at": "2024-01-02", "items": [{"p": 1}, {"p": None}]},
    {"team": "a", "closed_at": None, "items": [{"p": 2}]},
    {"team": "b", "items": []},
]


def test_count_of_a_field_skips_missing_and_null_values():
    assert query(ISSUES, "select count(*) as rows, count(closed_at) as closed") == {"rows": 3, "closed": 1}
    assert query(ISSUES, "select team, count(closed_at) as closed group by team") == [
        {"team": "a", "closed": 1},
        {"team": "b", "closed": 0},
    ]
    assert query(ISSUES, "select count(p) as priced from [].items") == {"priced": 2}


def test_count_of_a_child_field_beside_row_fields_skips_null_values():
    assert query(ISSUES, "select team, count(items[].p) as priced") == [
        {"team": "a", "priced": 1},
        {"team": "a", "priced": 1},
        {"team": "b", "priced": 0},
    ]


def test_grouped_aggregates_over_array_fields_use_every_element():
    rows = [{"g": 1, "s": [1, 3]}, {"g": 1, "s": [5]}, {"g": 1, "s": None}, {"g": 2, "s": 7}]

    assert query(rows, "select g, sum(s) as total, avg(s) as mean, min(s) as lo, max(s) as hi group by g") == [
        {"g": 1, "total": 9, "mean": 3, "lo": 1, "hi": 5},
        {"g": 2, "total": 7, "mean": 7, "lo": 7, "hi": 7},
    ]


EVENTS = [
    {"team": "a", "at": "2024-01-02T00:00:00Z", "seen": ["2023-05-01", "2024-02-01"]},
    {"team": "a", "at": "2025-03-01T00:00:00Z", "seen": ["2022-01-01"]},
    {"team": "b", "at": None, "seen": []},
]


def test_min_and_max_order_strings_when_a_column_has_no_numbers():
    assert query(EVENTS, "select min(at) as first, max(at) as last") == {
        "first": "2024-01-02T00:00:00Z",
        "last": "2025-03-01T00:00:00Z",
    }
    assert query(EVENTS, "select team, max(at) as last, min(seen) as first_seen group by team") == [
        {"team": "a", "last": "2025-03-01T00:00:00Z", "first_seen": "2022-01-01"},
        {"team": "b", "last": None, "first_seen": None},
    ]
    assert query(EVENTS, "select team, max(seen) as last_seen") == [
        {"team": "a", "last_seen": "2024-02-01"},
        {"team": "a", "last_seen": "2022-01-01"},
        {"team": "b", "last_seen": None},
    ]
    assert query({"rows": EVENTS}, "select max(at) as last from rows") == {"last": "2025-03-01T00:00:00Z"}


def test_min_and_max_prefer_numbers_over_strings():
    rows = [{"v": 3}, {"v": "n/a"}, {"v": 10}]
    assert query(rows, "select min(v) as lo, max(v) as hi") == {"lo": 3, "hi": 10}


ORDERS = [
    {"g": "a", "price": 5, "qty": 7, "items": [{"p": 2, "q": 3}]},
    {"g": "a", "price": 1, "qty": None, "items": [{"p": 1, "q": None}]},
    {"g": "b", "price": None, "items": []},
]


def test_aggregates_compute_an_expression_for_each_row():
    assert query(ORDERS, "select sum(price * qty) as total, sum(price * 2) as doubled, count(price * qty) as n") == {
        "total": 35,
        "doubled": 12,
        "n": 1,
    }
    assert query(ORDERS, "select g, sum(price * 2) as s, avg(price + 1) as m, max(price * 10) as hi group by g") == [
        {"g": "a", "s": 12, "m": 4, "hi": 50},
        {"g": "b", "s": 0, "m": None, "hi": None},
    ]
    assert query(ORDERS, "select sum(items[].p * 2) as s") == {"s": 6}
    assert query(ORDERS, "select sum(p * q) as s from [].items") == {"s": 6}


@pytest.mark.parametrize(
    ("projection", "message"),
    [
        ("sum(max(price)) as s", r"sum\(max\(price\)\) nests one aggregate"),
        ("sum(items[].p * items[].q) as s", "pair every value of one array"),
    ],
)
def test_aggregate_operands_that_cannot_be_computed_fail(projection, message):
    with pytest.raises(ValueError, match=message):
        compile_query(f"select {projection}")


@pytest.mark.parametrize(
    ("data", "query_text", "message"),
    [
        ({"orders": {"a": {"p": 1}}}, "select p from orders", "needs an array of rows, but the value there is object"),
        ({"orders": [{"p": 1}]}, "select p from order", "from order found no value at that path"),
        ([{"items": [{"p": 1}]}], "select p from items", r"Use from \[\]\.items to read it from each element"),
        ({"items": [{"p": 1}]}, "select p from []", "needs an array input, but the input is object"),
        ({"name": "a", "orders": [{"item": "x"}]}, "select name, orders[].item from []", "needs an array input"),
    ],
)
def test_from_paths_without_an_array_in_the_input_fail(data, query_text, message):
    with pytest.raises(ValueError, match=message):
        query(data, query_text)


def test_from_paths_skip_rows_without_the_child_array():
    rows = [{"items": [{"p": 1}]}, {"other": True}, {"items": None}, {"items": [{"p": 2}]}]
    assert query(rows, "select p from [].items") == [{"p": 1}, {"p": 2}]
    assert query({"data": {"rows": [{"p": 1}]}}, "select p from data.rows") == [{"p": 1}]


def test_top_level_scalar_functions_support_nested_calls_arithmetic_and_aggregates(tmp_path):
    rows = [
        {"city": " ny ", "price": 10.0, "age": 31},
        {"city": " ny ", "price": 20.0, "age": 32},
        {"city": " la ", "price": 5.0, "age": 20},
    ]
    source = tmp_path / "rows.json"
    source.write_text(json.dumps(rows))

    assert query(source, "select upper(trim(city)) as city, round(price * 1.1) as taxed") == [
        {"city": "NY", "taxed": 11},
        {"city": "NY", "taxed": 22},
        {"city": "LA", "taxed": 6},
    ]
    assert query(source, "select round(avg(age)) as mean_age") == {"mean_age": 28}
    assert query(source, "select round(avg(age)) as mean_age where age > 999") == {"mean_age": None}
    assert query(source, "select city, round(avg(age)) as mean_age group by city") == [
        {"city": " la ", "mean_age": 20},
        {"city": " ny ", "mean_age": 32},
    ]
    with pytest.raises(ValueError, match="Streaming mode does not support"):
        query(source, "select round(avg(age)) as mean_age", streaming=True)


def test_in_operator_preserves_commas_inside_quoted_strings():
    rows = [
        {"id": 1, "city": "New, York"},
        {"id": 2, "city": "New"},
        {"id": 3, "city": "York"},
        {"id": 4, "city": "LA"},
    ]

    assert query(rows, "select id where city in ('New, York', 'LA')") == [{"id": 1}, {"id": 4}]


def test_count_distinct_skips_missing_and_null_values():
    rows = [
        {"team": "a", "city": "NY"},
        {"team": "a", "city": "NY"},
        {"team": "a", "city": None},
        {"team": "a"},
        {"team": "b", "city": None},
    ]

    assert query(rows, "select count(distinct city) as cities") == {"cities": 1}
    assert query(rows, "select team, count(distinct city) as cities group by team") == [
        {"team": "a", "cities": 1},
        {"team": "b", "cities": 0},
    ]


def test_order_by_alias_matches_sort_without_breaking_order_field_names(tmp_path):
    rows = [{"name": "Alice", "age": 30}, {"name": "Bob", "age": 25}, {"name": "Cara", "age": 35}]
    assert query(rows, "select name, age order by age desc limit 2") == [
        {"name": "Cara", "age": 35},
        {"name": "Alice", "age": 30},
    ]
    assert query({"order": [{"order": 2}, {"order": 1}]}, "select order from order order by order asc") == [
        {"order": 1},
        {"order": 2},
    ]

    source = tmp_path / "people.json"
    source.write_text(json.dumps(rows))
    from jonq.error_handler import validate_query_against_schema

    err = validate_query_against_schema(source, compile_query("select upper(trim(nme)) as n order by ag desc"))
    assert err is not None
    assert "nme -> name" in err
    assert "ag -> age" in err
    assert '"select upper(trim(name)) as n order by age desc"' in err
