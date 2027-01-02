import csv
import gzip
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys

from jonq import compile_query, query
from jonq.error_handler import validate_query_against_schema


ROOT = Path(__file__).resolve().parents[1]


def run_jonq(*args, stdin=""):
    return subprocess.run(
        [sys.executable, "-B", "-m", "jonq", *args],
        cwd=ROOT,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=15,
    )


def test_find_searches_deep_json_and_emits_runnable_queries(tmp_path):
    payload = {
        "meta": {"env": "prod"},
        "events": [
            {"id": 1, "error": {"message": "Upstream TIMEOUT on auth"}},
            {"id": 2, "error": {"message": "ok"}},
            {"id": 3, "error": {"message": "read timeout"}},
        ],
    }
    source = tmp_path / "events.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    # Smart-case lowercase matches both TIMEOUT and timeout
    res = run_jonq("find", str(source), "timeout")
    assert res.returncode == 0, res.stderr
    assert "events[0].error.message" in res.stdout
    assert "events[2].error.message" in res.stdout
    assert "Suggested queries:" in res.stdout

    # Execute the suggested query directly and verify it returns the matching rows
    suggested = [
        line.strip() for line in res.stdout.splitlines() if line.strip().startswith("jonq ")
    ]
    assert suggested, res.stdout
    _, *cmd_args = shlex.split(suggested[0])
    q_res = run_jonq(*cmd_args)
    assert q_res.returncode == 0, q_res.stderr
    assert "Upstream TIMEOUT on auth" in q_res.stdout
    assert "read timeout" in q_res.stdout
    assert "ok" not in q_res.stdout

    # Uppercase pattern uses case-sensitive smart-case unless -i is given
    upper_only = run_jonq("find", str(source), "TIMEOUT", "--format", "json")
    assert len(json.loads(upper_only.stdout)["matches"]) == 1
    upper_ci = run_jonq("find", str(source), "TIMEOUT", "-i", "--format", "json")
    assert len(json.loads(upper_ci.stdout)["matches"]) == 2


def test_find_supports_key_value_regex_limit_and_stdin(tmp_path):
    payload = [
        {"user_email": "alice@example.com", "code": "ERR-503"},
        {"user_email": "bob@example.com", "code": "OK-200"},
    ]
    raw = json.dumps(payload)

    keys = run_jonq("find", "email", "--key", "--format", "json", stdin=raw)
    assert keys.returncode == 0, keys.stderr
    matches = json.loads(keys.stdout)["matches"]
    assert len(matches) == 2
    assert all(m["kind"] == "key" for m in matches)

    regex_res = run_jonq("find", "50[0-9]", "--value", "--regex", "--format", "json", stdin=raw)
    assert regex_res.returncode == 0, regex_res.stderr
    r_matches = json.loads(regex_res.stdout)["matches"]
    assert len(r_matches) == 1
    assert r_matches[0]["path"] == "[0].code"

    limited = run_jonq("find", "example.com", "--limit", "1", "--format", "json", stdin=raw)
    parsed = json.loads(limited.stdout)
    assert len(parsed["matches"]) == 1
    assert parsed["truncated"] is True


def test_select_star_except_drops_top_level_and_nested_keys(tmp_path):
    rows = [
        {"id": 1, "name": "Alice", "secret": "s1", "meta": {"internal": "x", "public": "ok"}},
        {"id": 2, "name": "Bob", "meta": {"public": "fine"}},
    ]
    source = tmp_path / "users.json"
    source.write_text(json.dumps(rows), encoding="utf-8")

    result = query(source, "select * except (secret, meta.internal) where id >= 1")
    assert result == [
        {"id": 1, "name": "Alice", "meta": {"public": "ok"}},
        {"id": 2, "name": "Bob", "meta": {"public": "fine"}},
    ]
    assert query(source, "select * exclude (secret)", streaming=True) == [
        {"id": 1, "name": "Alice", "meta": {"internal": "x", "public": "ok"}},
        {"id": 2, "name": "Bob", "meta": {"public": "fine"}},
    ]

    # Typo repair validates excluded field names too
    err = validate_query_against_schema(source, compile_query("select * except (secrt)"))
    assert err is not None
    assert "secrt -> secret" in err


def test_everyday_where_operators_ilike_matches_and_infix_not():
    rows = [
        {"id": 1, "name": "Alice", "status": "active", "msg": "upstream 503 timeout", "age": 30, "tags": ["Urgent", "api"]},
        {"id": 2, "name": "ALICE", "status": "draft", "msg": "healthcheck ok", "age": 15, "tags": ["bg"]},
        {"id": 3, "name": "Bob", "status": "paused", "msg": None, "age": 45, "tags": []},
    ]

    assert [r["id"] for r in query(rows, "select id where name ilike 'al%'")] == [1, 2]
    assert [r["id"] for r in query(rows, "select id where name not ilike 'al%'")] == [3]
    assert [r["id"] for r in query(rows, "select id where status not in ('draft', 'deleted')")] == [1, 3]
    assert [r["id"] for r in query(rows, "select id where msg matches '50[0-9]|timeout'")] == [1]
    assert [r["id"] for r in query(rows, "select id where msg ~ '^health'")] == [2]
    assert [r["id"] for r in query(rows, "select id where msg not contains 'health'")] == [1, 3]
    assert [r["id"] for r in query(rows, "select id where age not between 10 and 20 and status != 'paused'")] == [1]
    assert [r["id"] for r in query(rows, "select id where tags[] ilike 'urg%'")] == [1]


def test_multi_column_sort_offset_and_offset_field_name(tmp_path):
    rows = [
        {"name": "Bob", "city": "NY", "age": 25},
        {"name": "Alice", "city": "NY", "age": 35},
        {"name": "Cara", "city": "LA", "age": 30},
        {"name": "Dan", "city": "LA", "age": 40},
    ]

    assert query(rows, "select name, city, age sort city asc, age desc") == [
        {"name": "Dan", "city": "LA", "age": 40},
        {"name": "Cara", "city": "LA", "age": 30},
        {"name": "Alice", "city": "NY", "age": 35},
        {"name": "Bob", "city": "NY", "age": 25},
    ]
    assert query(rows, "select name order by city asc, age desc limit 2 offset 1") == [
        {"name": "Cara"},
        {"name": "Alice"},
    ]
    assert query(rows, "select name sort name asc offset 2") == [
        {"name": "Cara"},
        {"name": "Dan"},
    ]

    # A JSON field literally named "offset" still works alongside the OFFSET clause
    kafka_rows = [{"offset": 100}, {"offset": 101}, {"offset": 102}]
    assert query(kafka_rows, "select offset offset 1 limit 1") == [{"offset": 101}]

    source = tmp_path / "people.json"
    source.write_text(json.dumps(rows), encoding="utf-8")
    err = validate_query_against_schema(source, compile_query("select name sort city asc, ag desc"))
    assert err is not None
    assert "ag -> age" in err


def test_shaping_functions_join_split_replace_substr_and_default(tmp_path):
    rows = [
        {
            "tags": ["web", "api"],
            "url": "https://a.example.com/v1/users",
            "created_at": "2026-04-01T12:30:00Z",
            "flag": False,
        },
        {
            "tags": None,
            "url": None,
            "created_at": None,
            "flag": None,
        },
    ]
    source = tmp_path / "items.json"
    source.write_text(json.dumps(rows), encoding="utf-8")

    result = query(
        source,
        "select join(tags, ', ') as tag_list, "
        "replace(url, 'https://a.example.com/', '') as path, "
        "split(created_at, 'T') as parts, "
        "substr(created_at, 0, 10) as day, "
        "default(flag, true) as enabled",
    )
    assert result == [
        {
            "tag_list": "web, api",
            "path": "v1/users",
            "parts": ["2026-04-01", "12:30:00Z"],
            "day": "2026-04-01",
            "enabled": False,
        },
        {
            "tag_list": None,
            "path": None,
            "parts": None,
            "day": None,
            "enabled": True,
        },
    ]

    err = validate_query_against_schema(source, compile_query("select join(tgs, ',') as t"))
    assert err is not None
    assert "tgs -> tags" in err


def test_transparent_gzip_support_for_json_and_ndjson(tmp_path):
    json_gz = tmp_path / "response.json.gz"
    with gzip.open(json_gz, "wt", encoding="utf-8") as fp:
        json.dump({"users": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]}, fp)

    q_res = run_jonq(str(json_gz), "select name from users where id = 1")
    assert q_res.returncode == 0, q_res.stderr
    assert json.loads(q_res.stdout) == [{"name": "Alice"}]

    p_res = run_jonq("profile", str(json_gz), "--from", "users", "--format", "json")
    assert p_res.returncode == 0, p_res.stderr
    assert json.loads(p_res.stdout)["records"] == 2

    f_res = run_jonq("find", str(json_gz), "Alice", "--format", "json")
    assert f_res.returncode == 0, f_res.stderr
    assert json.loads(f_res.stdout)["matches"][0]["path"] == "users[0].name"

    ndjson_gz = tmp_path / "logs.ndjson.gz"
    with gzip.open(ndjson_gz, "wt", encoding="utf-8") as fp:
        fp.write('{"level":"info","msg":"ok"}\n{"level":"error","msg":"boom"}\n')

    nd_res = run_jonq(str(ndjson_gz), "select msg where level = 'error'", "-r")
    assert nd_res.returncode == 0, nd_res.stderr
    assert nd_res.stdout == "boom\n"


def test_repl_dot_commands_end_to_end(tmp_path):
    source = tmp_path / "users.json"
    source.write_text(
        json.dumps(
            [
                {"name": "Alice", "age": 30, "city": "NY"},
                {"name": "Bob", "age": 25, "city": "LA"},
            ]
        ),
        encoding="utf-8",
    )
    saved_csv = tmp_path / "exported.csv"

    script = (
        "import runpy, sys; sys.modules['readline'] = None; "
        "runpy.run_module('jonq', run_name='__main__')"
    )
    repl_input = "\n".join(
        [
            ".help",
            ".schema",
            ".profile",
            ".find Alice",
            ".format table",
            ".limit 1",
            "select name, age sort age desc",
            ".jq",
            f".save {saved_csv}",
            "quit",
        ]
    ) + "\n"

    res = subprocess.run(
        [sys.executable, "-B", "-c", script, "-i", str(source)],
        cwd=ROOT,
        input=repl_input,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert res.returncode == 0, res.stderr
    assert "Commands:" in res.stdout
    assert "Root: array of objects" in res.stdout
    assert "Found 1 match" in res.stdout
    assert "Format set to table" in res.stdout
    assert "Limit set to 1" in res.stdout
    assert "Alice" in res.stdout
    assert "sort_by(.age) | reverse" in res.stdout
    assert f"Saved output to {saved_csv}" in res.stdout

    rows = list(csv.reader(io.StringIO(saved_csv.read_text(encoding="utf-8"))))
    assert rows == [["age", "name"], ["30", "Alice"]]


def test_persistent_follow_handles_high_line_count_and_errors():
    lines = [json.dumps({"id": i, "level": "error" if i % 10 == 0 else "info"}) for i in range(100)]
    lines.insert(25, "{not valid json")
    payload = "\n".join(lines) + "\n"

    res = run_jonq("--follow", "select id where level = 'error'", "-r", stdin=payload)
    assert res.returncode == 1
    assert "Line 26" in res.stderr
    assert res.stdout.splitlines() == [str(i) for i in range(0, 100, 10)]
