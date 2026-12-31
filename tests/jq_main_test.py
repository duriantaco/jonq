import csv
import io

import pytest
from unittest.mock import patch, AsyncMock
from jonq.main import main
from jonq.constants import VERSION


def test_main_success(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text('[{"name": "Alice", "age": 30}]')
    with patch("sys.argv", ["jonq", str(json_file), "select name"]):
        main()
    captured = capsys.readouterr()
    assert "Alice" in captured.out


def test_main_with_from_clause(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text('{"products": [{"type": "Software", "customers": [1, 2, 3]}]}')
    with patch("sys.argv", ["jonq", str(json_file), "select type from products"]):
        main()
    captured = capsys.readouterr()
    assert "Software" in captured.out


def test_main_summarizes_orders_in_mixed_ndjson(tmp_path, capsys):
    source = tmp_path / "events.ndjson"
    source.write_text(
        '{"event_type":"view","page":"home"}\n'
        '{"event_type":"order","product":{"id":900002}}\n'
        '{"event_type":"order","product":{"id":900001}}\n'
        '{"event_type":"view","page":"checkout"}\n'
        '{"event_type":"order","product":{"id":900001}}\n',
        encoding="utf-8",
    )
    query = (
        "select product.id as product_id, count(*) as total_orders "
        "where event_type = 'order' group by product.id sort total_orders desc"
    )

    main([str(source), query, "--ndjson", "--format", "csv"])

    assert list(csv.DictReader(io.StringIO(capsys.readouterr().out))) == [
        {"product_id": "900001", "total_orders": "2"},
        {"product_id": "900002", "total_orders": "1"},
    ]


def test_main_reads_piped_stdin_without_dash(capsys):
    stdin = io.StringIO(
        '[{"name":"Alice","age":30},{"name":"Bob","age":25},{"name":"Charlie","age":35}]'
    )

    with patch("sys.argv", ["jonq", "select name where age > 25"]):
        with patch("sys.stdin", stdin):
            main()

    captured = capsys.readouterr()
    assert "Alice" in captured.out
    assert "Charlie" in captured.out
    assert "Bob" not in captured.out


def test_main_reads_piped_stdin_with_dash(capsys):
    stdin = io.StringIO('[{"name":"Alice","age":30}]')

    with patch("sys.argv", ["jonq", "-", "select name"]):
        with patch("sys.stdin", stdin):
            main()

    captured = capsys.readouterr()
    assert "Alice" in captured.out


def test_main_raw_output_prints_single_field_values(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text(
        '[{"name": "Alice", "age": 30}, {"name": "Bob", "age": 25}]'
    )

    with patch("sys.argv", ["jonq", str(json_file), "select name", "-r"]):
        main()

    captured = capsys.readouterr()
    assert captured.out == "Alice\nBob\n"


def test_main_raw_output_keeps_multi_field_rows_scriptable(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text(
        '[{"name": "Alice", "age": 30}, {"name": "Bob", "age": 25}]'
    )

    with patch("sys.argv", ["jonq", str(json_file), "select name, age", "--raw"]):
        main()

    captured = capsys.readouterr()
    assert captured.out == (
        '{"name":"Alice","age":30}\n{"name":"Bob","age":25}\n'
    )


def test_main_raw_output_rejects_non_json_format(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text('[{"name": "Alice"}]')

    with patch("sys.argv", ["jonq", str(json_file), "select name", "-r", "-t"]):
        with pytest.raises(SystemExit) as excinfo:
            main()

    captured = capsys.readouterr()
    assert excinfo.value.code == 2
    assert "--raw/--raw-output" in captured.err


def test_main_file_not_found(capsys):
    with patch("sys.argv", ["jonq", "nonexistent.json", "select name"]):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not found" in captured.err


def test_main_empty_file(tmp_path, capsys):
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("")
    with patch("sys.argv", ["jonq", str(empty_file), "select name"]):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "empty" in captured.err


def test_main_invalid_query(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text('{"name": "Alice"}')
    with patch("sys.argv", ["jonq", str(json_file), "invalid"]):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "select" in captured.err.lower()


def test_main_jq_execution_error(tmp_path, capsys):
    json_file = tmp_path / "test.json"
    json_file.write_text('{"name": "Alice"}')
    with patch("sys.argv", ["jonq", str(json_file), "select name"]):
        with patch("jonq.main.execute_async", new_callable=AsyncMock, side_effect=RuntimeError("JQ error")):
            with pytest.raises(SystemExit) as excinfo:
                main()
            assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error" in captured.err.lower()


def test_main_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0

    captured = capsys.readouterr()
    assert VERSION in captured.out


def test_main_smart_inspect_shows_fields_and_suggestions(tmp_path, capsys):
    json_file = tmp_path / "nested.json"
    json_file.write_text(
        '[{"id":1,"name":"Alice","active":true,"user":{"address":{"city":"New York"}}}]'
    )

    with patch("sys.argv", ["jonq", str(json_file)]):
        main()

    captured = capsys.readouterr()
    assert "Root: array of objects" in captured.out
    assert "Fields:" in captured.out
    assert "user.address.city" in captured.out
    assert "sample: \"Alice\"" in captured.out
    assert "Suggested queries:" in captured.out
    assert "select id, name, user.address.city" in captured.out
    assert "select name" in captured.out
    assert "where active = true" in captured.out


def test_main_smart_inspect_shows_deep_leaf_paths(tmp_path, capsys):
    json_file = tmp_path / "deep.json"
    json_file.write_text('{"a":{"b":{"c":{"d":{"e":"value"}}}}}')

    with patch("sys.argv", ["jonq", str(json_file)]):
        main()

    captured = capsys.readouterr()
    assert "a.b.c.d.e" in captured.out
    assert 'sample: "value"' in captured.out
