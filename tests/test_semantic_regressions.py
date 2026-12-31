import json
import os
import tempfile

import pytest

from jonq.api import compile_query, execute, query


def test_count_star_respects_filter():
    data = [{"age": 10}, {"age": 30}, {"age": 40}]

    result = query(data, "select count(*) as over_25 if age > 25")

    assert result == {"over_25": 2}


def test_group_by_respects_filter_before_grouping():
    data = [
        {"city": "New York", "age": 30},
        {"city": "New York", "age": 20},
        {"city": "Chicago", "age": 35},
    ]

    result = query(data, "select city, count(*) as count if age > 25 group by city")

    assert result == [
        {"city": "Chicago", "count": 1},
        {"city": "New York", "count": 1},
    ]


def test_where_alias_matches_if_filter():
    data = [{"name": "Alice", "age": 30}, {"name": "Bob", "age": 20}]

    assert query(data, "select name where age > 25") == [{"name": "Alice"}]


def test_count_star_respects_from_path():
    data = {"products": [{"name": "A"}, {"name": "B"}]}

    result = query(data, "select count(*) as n from products")

    assert result == {"n": 2}


def test_select_requires_field_list():
    with pytest.raises(ValueError, match="Expected field"):
        compile_query("select")


def test_select_rejects_trailing_tokens():
    with pytest.raises(ValueError, match="Unexpected token"):
        compile_query("select name limit 1 junk")


def test_from_requires_path_before_limit():
    with pytest.raises(ValueError, match="Expected path after 'from'"):
        compile_query("select name from limit 1")


def test_arithmetic_precedence_matches_standard_math():
    result = query([{"age": 10}], "select age * 2 + 3 as total")

    assert result == [{"total": 23}]


def test_inline_shared_array_fields_stay_aligned():
    data = {"products": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]}

    result = query(data, "select products[].id, products[].name")

    assert result == [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]


def test_json_string_with_slash_is_not_treated_as_path():
    payload = json.dumps([{"url": "https://example.com", "name": "A"}])

    result = query(payload, "select name")

    assert result == [{"name": "A"}]


def test_api_streaming_rejects_global_queries():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump([{"id": i} for i in range(1005)], f)
        path = f.name

    try:
        with pytest.raises(ValueError, match="Streaming mode does not support"):
            query(path, "select count(*) as n", streaming=True, validate=False)
    finally:
        os.unlink(path)


def test_api_streaming_keeps_simple_select_shape():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump([{"id": i} for i in range(3)], f)
        path = f.name

    try:
        result = query(path, "select id", streaming=True, validate=False)
        assert result == [{"id": 0}, {"id": 1}, {"id": 2}]
    finally:
        os.unlink(path)


def test_jsonl_output_format():
    result = execute([{"name": "A"}, {"name": "B"}], "select name", format="jsonl")

    assert result.output_format == "jsonl"
    assert result.text == '{"name":"A"}\n{"name":"B"}'
    assert result.data is None


@pytest.mark.parametrize(
    "pattern, expected",
    [
        ("%C++%", ["C++ guide"]),
        ("%(%", ["f(x)"]),
        ("%a.c%", ["a.c"]),
        ("a.%", ["a.c"]),
        ("A%n", ["Alan", "Allison"]),
        ("%l%n", ["Alan", "Allison", "xAlan"]),
        ("A%s%", ["Allison"]),
    ],
)
def test_like_treats_only_percent_as_special(pattern, expected):
    names = ["C++ guide", "C guide", "f(x)", "a.c", "abc", "Alan", "Allison", "xAlan"]
    data = [{"name": name} for name in names]

    result = query(data, f"select name if name like '{pattern}'")

    assert [row["name"] for row in result] == expected


@pytest.mark.parametrize(
    "pattern, expected",
    [
        ("Al", ["Al"]),
        ("", [""]),
        ("A%n", ["An", "A\nn"]),
        ("A%%n", ["An", "A\nn"]),
        ("a_b", ["a_b"]),
        ("a\\b", ["a\\b"]),
        ('%"hi"', ['say "hi"']),
        ("1%", [12]),
    ],
)
def test_like_matches_the_whole_value(pattern, expected):
    names = [
        "Al", "Ally", "xAl", "al", "", "An", "A\nn", "An\n", "xAn",
        "a_b", "axb", "a\\b", 'say "hi"', 12, None, ["Al"], {"name": "Al"},
    ]
    rows = [{"name": name} for name in names]
    result = query(rows, f"select name where name like {json.dumps(pattern)}")
    assert [row["name"] for row in result] == expected


def test_like_skips_missing_fields_null_booleans_and_containers():
    rows = [{"v": v} for v in ["", 0, "null", None, True, False, [], {}]]
    rows.append({})

    assert query(rows, "select v where v like '%'") == [{"v": ""}, {"v": 0}, {"v": "null"}]
    assert query(rows, "select v where v like 'nu%'") == [{"v": "null"}]


def test_like_selects_each_row_once_for_array_paths():
    rows = [
        {"id": 1, "tags": ["a", "ab", "b"]},
        {"id": 2, "tags": ["b"]},
        {"id": 3, "tags": []},
    ]

    assert query(rows, "select id where tags[] like 'a%'") == [{"id": 1}]
    assert query(rows, "select id where not tags[] like 'a%'") == [{"id": 2}, {"id": 3}]


@pytest.mark.parametrize("text", ['"', ")", " between a and b "])
def test_like_keeps_quoted_text_in_compound_conditions(text):
    rows = [{"id": 1, "name": text}, {"id": 2, "name": text}, {"id": 1, "name": "x"}]
    result = query(rows, f"select id where (name like '%{text}%') and id = 1")
    assert result == [{"id": 1}]


@pytest.mark.parametrize(
    "condition",
    [
        "name like 'A%' and id between 1 and 2",
        "id between 1 and 2 and name like 'A%'",
        "not name like 'B%' and note is null",
    ],
)
def test_like_combines_with_other_filters(condition):
    rows = [
        {"id": 1, "name": "Alice", "note": None},
        {"id": 2, "name": "Bob", "note": None},
        {"id": 3, "name": "Alex", "note": "later"},
    ]
    assert query(rows, f"select id where {condition}") == [{"id": 1}]


def test_like_after_comparison_to_a_field_named_between():
    rows = [{"name": "Ann", "id": 1, "between": 1}, {"name": "Bob", "id": 2, "between": 2}]
    assert query(rows, "select id where id = between and name like 'A%'") == [{"id": 1}]
