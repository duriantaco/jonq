import asyncio
import json
import subprocess

import pytest

from jonq import compile_query, query, query_async
from jonq.error_handler import JonqError, QuerySyntaxError, own_check_message
from jonq.main import main


def test_from_can_index_the_root_array(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(
        json.dumps([{"items": [{"price": 1}]}, {"items": [{"price": 2}]}])
    )

    assert query(source, "select price from [1].items") == [{"price": 2}]


def test_streaming_rejects_global_root_index_without_publishing_rows(tmp_path, capsys):
    source = tmp_path / "items.json"
    source.write_text(json.dumps([{"items": [{"price": i}]} for i in range(1_003)]))
    statement = "select price from [1].items"

    assert query(source, statement) == [{"price": 1}]
    with pytest.raises(ValueError, match="root array index"):
        query(source, statement, streaming=True, validate=False)
    with pytest.raises(ValueError, match="root array index"):
        asyncio.run(query_async(source, statement, streaming=True))
    with pytest.raises(SystemExit) as exit_info:
        main([str(source), statement, "--stream"])
    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.out == ""
    assert "root array index" in captured.err


def test_streaming_allows_an_index_within_each_row_across_chunks(tmp_path):
    source = tmp_path / "orders.json"
    first = {"orders": [{"items": [{"price": 1}]}, {"items": [{"price": 99}]}]}
    last = {"orders": [{"items": [{"price": 2}]}]}
    source.write_text(json.dumps([first] + [{}] * 1_001 + [last]))
    statement = "select price from [].orders[0].items"
    expected = [{"price": 1}, {"price": 2}]
    assert query(source, statement) == expected
    assert query(source, statement, streaming=True) == expected


@pytest.mark.parametrize("streaming", [False, True])
def test_empty_root_array_still_checks_from_path(tmp_path, streaming):
    source = tmp_path / "empty.json"
    source.write_text("[]")
    assert query(source, "select price from [].items", streaming=streaming) == []
    with pytest.raises(ValueError if streaming else JonqError, match=r"Use from \[\]\.items"):
        query(source, "select price from items", streaming=streaming)


def test_empty_child_array_aggregate_on_file(tmp_path):
    source = tmp_path / "empty-orders.json"
    source.write_text(json.dumps([{"id": 1, "orders": []}]))
    statement = "select id, sum(orders[].price) as total"
    assert query(source, statement) == [{"id": 1, "total": 0}]
    with pytest.raises(ValueError, match="Streaming mode does not support aggregations"):
        query(source, statement, streaming=True)


@pytest.mark.parametrize("streaming", [False, True])
def test_empty_child_arrays_have_no_fields_to_validate(tmp_path, streaming):
    source = tmp_path / "empty-orders.json"
    source.write_text(json.dumps([{"id": 1, "orders": []}]))
    assert query(source, "select orders[].price", streaming=streaming) == []
    assert query(source, "select id where orders[0].price > 0", streaming=streaming) == []
    with pytest.raises(QuerySyntaxError, match=r"ordrs\[\]\.price"):
        query(source, "select id where ordrs[].price > 0", streaming=streaming)


def test_empty_nested_arrays_only_defer_validation_below_the_empty_array(tmp_path):
    source = tmp_path / "empty-lines.json"
    source.write_text(json.dumps([{"id": 1, "orders": [{"lines": []}]}]))
    assert query(source, "select id, sum(orders[].lines[].price) as total") == [
        {"id": 1, "total": 0}
    ]
    with pytest.raises(QuerySyntaxError, match=r"orders\[\]\.lienz\[\]\.price"):
        query(source, "select id, sum(orders[].lienz[].price) as total")


@pytest.mark.parametrize("populated_first", [False, True])
def test_empty_arrays_do_not_hide_typos_in_other_chunks(tmp_path, populated_first):
    source = tmp_path / "orders.json"
    rows = [{"id": 1, "orders": []}] * 1_000
    rows.insert(0 if populated_first else len(rows), {"id": 2, "orders": [{"price": 5}]})
    source.write_text(json.dumps(rows))
    assert query(source, "select id where orders[].price > 0", streaming=True) == [{"id": 2}]
    with pytest.raises(QuerySyntaxError, match=r"orders\[\]\.prce"):
        query(source, "select id where orders[].prce > 0", streaming=True)


@pytest.mark.parametrize(
    ("data", "statement", "reason"),
    [
        ({"items": {}}, "select price from items", "needs an array of rows"),
        ({"items": None}, "select price from items", "found no value at that path"),
        ([{"price": 5}], "select price, sum(price) as total", "calculated within each row"),
    ],
)
def test_query_errors_match_for_memory_file_and_cli(tmp_path, capsys, data, statement, reason):
    source = tmp_path / "input (copy).json"
    source.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=reason) as memory:
        query(data, statement)
    with pytest.raises(JonqError, match=reason) as file:
        query(source, statement)
    assert str(file.value) == str(memory.value)

    with pytest.raises(SystemExit) as exit_info:
        main([str(source), statement])
    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.out == ""
    assert captured.err == f"Error: {memory.value}\n"
    assert "jq:" not in captured.err

    # The exported jq filter can also be run directly on a named file.
    result = subprocess.run(
        ["jq", "-c", compile_query(statement).jq_filter, str(source)],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode != 0
    assert own_check_message(result.stderr) == str(memory.value)


@pytest.mark.parametrize(
    ("data", "query_text", "message"),
    [
        (
            {"orders": 17},
            "select * from orders.items",
            "from orders.items found no value",
        ),
        ({"orders": False}, "select * from orders", "the value there is boolean"),
        (
            {"items": [{"price": 1}]},
            "select [].items[].price from [] where active = true",
            "needs an array input, but the input is object",
        ),
    ],
)
def test_from_rejects_missing_arrays_before_selecting_rows(data, query_text, message):
    with pytest.raises(ValueError, match=message):
        query(data, query_text)


def test_grouped_projection_escapes_a_colliding_quoted_path(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps([{"id": 1, "user": {"id": 9}}]))

    assert query(source, 'select id, user."id", count(*) as n group by id') == [
        {"id": 1, 'user."id"': 9, "n": 1},
    ]
