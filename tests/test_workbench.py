import json
from unittest.mock import patch

import pytest

from jonq.main import main
from jonq.workbench import (
    build_profile,
    compare_profiles,
    parse_config_text,
    parse_simple_yaml,
    run_profile_check,
)


def test_profile_tracks_missing_null_and_type_conflicts(tmp_path):
    source = tmp_path / "users.json"
    source.write_text(
        json.dumps(
            [
                {"id": 1, "email": "a@example.com", "age": 30},
                {"id": 2, "email": None},
                {"id": 3, "age": "unknown"},
            ]
        )
    )

    profile = build_profile(str(source))

    assert profile.records == 3
    assert profile.fields["email"].present == 2
    assert profile.fields["email"].null == 1
    assert profile.fields["email"].missing(profile.records) == 1
    assert set(profile.fields["age"].types) == {"number", "string"}


def test_profile_diff_reports_added_removed_and_type_changes(tmp_path):
    old = tmp_path / "old.json"
    new = tmp_path / "new.json"
    old.write_text(json.dumps([{"id": 1, "gone": True}]))
    new.write_text(json.dumps([{"id": "1", "email": "a@example.com"}]))

    diff = compare_profiles(build_profile(str(old)), build_profile(str(new)))

    assert diff.has_changes()
    assert diff.added == ["email"]
    assert diff.removed == ["gone"]
    assert diff.type_changed == [("id", {"number"}, {"string"})]


def test_check_reports_contract_failures(tmp_path):
    source = tmp_path / "users.json"
    source.write_text(json.dumps([{"id": 1, "email": None}, {"id": 2}]))

    profile = build_profile(str(source))
    result = run_profile_check(
        profile,
        {
            "require": ["id", "email"],
            "types": {"id": "string"},
            "no_null": ["email"],
        },
        "user_contract",
    )

    assert not result.ok
    assert "Required field 'email' is missing" in "\n".join(result.failures)
    assert "expected type string" in "\n".join(result.failures)
    assert "is null" in "\n".join(result.failures)


def test_parse_simple_jonq_yaml_config():
    config = parse_config_text(
        """
queries:
  users:
    source: users.json
    query: select id, email
    format: table
checks:
  user_contract:
    source: users.json
    require:
      - id
      - email
    types:
      id: number
      email: string
    no_null: [id, email]
    min_count: 1
"""
    )

    assert config["queries"]["users"]["query"] == "select id, email"
    assert config["checks"]["user_contract"]["require"] == ["id", "email"]
    assert config["checks"]["user_contract"]["types"]["id"] == "number"
    assert config["checks"]["user_contract"]["no_null"] == ["id", "email"]


def test_cli_profile_command_outputs_profile(tmp_path, capsys):
    source = tmp_path / "users.json"
    source.write_text(json.dumps([{"id": 1, "email": "a@example.com"}]))

    with patch("sys.argv", ["jonq", "profile", str(source)]):
        main()

    captured = capsys.readouterr()
    assert "Root: array (1 record)" in captured.out
    assert "email" in captured.out
    assert "string" in captured.out


def test_cli_named_check_uses_relative_config_paths(tmp_path, capsys):
    source = tmp_path / "users.json"
    config = tmp_path / "jonq.yaml"
    source.write_text(json.dumps([{"id": 1, "email": "a@example.com"}]))
    config.write_text(
        """
checks:
  user_contract:
    source: users.json
    require:
      - id
      - email
    types:
      id: number
      email: string
    no_null:
      - id
      - email
"""
    )

    with patch("sys.argv", ["jonq", "check", "user_contract", "--config", str(config)]):
        main()

    captured = capsys.readouterr()
    assert "Check user_contract: PASS" in captured.out
    assert str(source) in captured.out


def test_cli_run_named_query_from_config(tmp_path, capsys):
    source = tmp_path / "users.json"
    config = tmp_path / "jonq.yaml"
    source.write_text(
        json.dumps(
            [
                {"id": 1, "email": "a@example.com"},
                {"id": 2, "email": "b@example.com"},
            ]
        )
    )
    config.write_text(
        """
queries:
  emails:
    source: users.json
    query: select email
    format: json
"""
    )

    with patch("sys.argv", ["jonq", "run", "emails", "--config", str(config), "-r"]):
        main()

    captured = capsys.readouterr()
    assert captured.out == "a@example.com\nb@example.com\n"


def test_cli_inline_check_exits_nonzero_on_failure(tmp_path, capsys):
    source = tmp_path / "users.json"
    source.write_text(json.dumps([{"id": 1}]))

    with patch("sys.argv", ["jonq", "check", str(source), "--require", "email"]):
        with pytest.raises(SystemExit) as excinfo:
            main()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "Check inline: FAIL" in captured.out
    assert "Required field 'email' was not found." in captured.out


def test_profile_from_nested_array_and_error_cases(tmp_path):
    source = tmp_path / "response.json"
    source.write_text(
        json.dumps(
            {
                "meta": {"total": 2},
                "users": [
                    {"id": 1, "email": "a@example.com"},
                    {"id": 2, "email": None},
                ],
            }
        )
    )

    profile = build_profile(str(source), from_path="users")
    assert profile.records == 2
    assert profile.from_path == "users"
    assert profile.fields["id"].present == 2
    assert profile.fields["email"].null == 1
    assert profile.to_dict()["from"] == "users"

    with pytest.raises(ValueError, match="found no value"):
        build_profile(str(source), from_path="missing_key")
    with pytest.raises(ValueError, match="needs an array of rows"):
        build_profile(str(source), from_path="meta")


def test_profile_from_child_array_on_root_array_and_glob(tmp_path):
    (tmp_path / "a.json").write_text(
        json.dumps([{"orders": [{"id": 1, "price": 10}]}, {"orders": None}])
    )
    (tmp_path / "b.json").write_text(
        json.dumps([{"orders": [{"id": 2, "price": 20}]}])
    )

    profile = build_profile(str(tmp_path / "*.json"), from_path="[].orders")
    assert profile.records == 2
    assert profile.fields["price"].present == 2

    with pytest.raises(ValueError, match=r"Use --from \[\]\.orders"):
        build_profile(str(tmp_path / "a.json"), from_path="orders")


def test_profile_to_json_schema_cli_and_structure(tmp_path, capsys):
    source = tmp_path / "response.json"
    source.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "name": "Alice", "note": "hi", "tags": ["a"]},
                    {"id": 2, "name": "Bob", "note": None, "tags": ["b"]},
                ]
            }
        )
    )

    with patch(
        "sys.argv",
        ["jonq", "profile", str(source), "--from", "users", "--format", "json-schema"],
    ):
        main()

    schema = json.loads(capsys.readouterr().out)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["type"] == "array"
    item_props = schema["items"]["properties"]
    assert item_props["id"]["type"] == "integer"
    assert item_props["note"]["type"] == ["string", "null"]
    assert item_props["tags"]["items"]["type"] == "string"
    assert set(schema["items"]["required"]) == {"id", "name", "note", "tags"}


def test_diff_breaking_vs_additive_and_ignore(tmp_path, capsys):
    old = tmp_path / "old.json"
    new_additive = tmp_path / "new_additive.json"
    new_breaking = tmp_path / "new_breaking.json"

    old.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "email": "a@example.com", "debug": {"trace": "x"}},
                    {"id": 2, "email": "b@example.com", "debug": {"trace": "y"}},
                ]
            }
        )
    )
    new_additive.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "email": "a@example.com", "plan": "pro", "debug": {"trace": 123}},
                    {"id": 2, "email": "b@example.com", "plan": "free", "debug": {"trace": 456}},
                ]
            }
        )
    )
    new_breaking.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "email": None},
                    {"id": 2},
                ]
            }
        )
    )

    # Additive change + ignored volatile debug tree passes --fail-on breaking
    with patch(
        "sys.argv",
        [
            "jonq",
            "diff",
            str(old),
            str(new_additive),
            "--from",
            "users",
            "--ignore",
            "debug",
            "--fail-on",
            "breaking",
        ],
    ):
        main()
    out = capsys.readouterr().out
    assert "+ plan" in out
    assert "debug" not in out
    assert "Breaking changes: none" in out

    # Same additive change still fails --fail-on change
    with patch(
        "sys.argv",
        [
            "jonq",
            "diff",
            str(old),
            str(new_additive),
            "--from",
            "users",
            "--ignore",
            "debug",
            "--fail-on",
            "change",
        ],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1
    capsys.readouterr()

    # Removed/newly-missing/newly-nullable changes fail --fail-on breaking
    with patch(
        "sys.argv",
        [
            "jonq",
            "diff",
            str(old),
            str(new_breaking),
            "--from",
            "users",
            "--ignore",
            "debug",
            "--fail-on",
            "breaking",
            "--format",
            "json",
        ],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["breaking"] is True
    assert len(payload["breaking_changes"]) >= 2


def test_check_init_bootstraps_working_contract_roundtrip(tmp_path, capsys):
    source = tmp_path / "response.json"
    source.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "email": "a@example.com", "display name": "Alice"},
                    {"id": 2, "email": "b@example.com", "display name": "Bob"},
                ]
            }
        )
    )

    with patch(
        "sys.argv",
        ["jonq", "check", "--init", str(source), "--from", "users", "--name", "users_api"],
    ):
        main()
    generated = capsys.readouterr().out
    assert "users_api:" in generated
    assert "from: users" in generated

    # Both fallback YAML parser and PyYAML must parse the generated file identically
    assert parse_simple_yaml(generated) == parse_config_text(generated)

    config_file = tmp_path / "jonq.yaml"
    config_file.write_text(generated)

    with patch("sys.argv", ["jonq", "check", "users_api", "--config", str(config_file)]):
        main()
    assert "Check users_api: PASS" in capsys.readouterr().out


def test_check_rich_assertions_pass_and_fail(tmp_path, capsys):
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    good.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "status": "active", "code": "AB-12", "age": 30},
                    {"id": 2, "status": "pending", "code": "XYZ-99", "age": 45},
                ]
            }
        )
    )
    bad.write_text(
        json.dumps(
            {
                "users": [
                    {"id": 1, "status": "active", "code": "bad", "age": 200, "secret": "leak"},
                    {"id": 1, "status": "deleted", "code": "AB-12", "age": True},
                ]
            }
        )
    )

    flags = [
        "--from", "users",
        "--require", "id,status",
        "--forbid", "secret",
        "--enum", "status:active|pending",
        "--pattern", r"code:^[A-Z]{2,3}-\d+$",
        "--range", "age:0..150",
        "--unique", "id",
    ]

    with patch("sys.argv", ["jonq", "check", str(good), *flags]):
        main()
    assert "Check inline: PASS" in capsys.readouterr().out

    with patch("sys.argv", ["jonq", "check", str(bad), *flags]):
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "Forbidden field 'secret'" in out
    assert "outside allowed enum" in out
    assert "not matching" in out
    assert "outside range" in out
    assert "duplicate value" in out


def test_cli_run_supports_source_override_and_template_vars(tmp_path, capsys):
    default_src = tmp_path / "default.json"
    override_src = tmp_path / "prod.json"
    config = tmp_path / "jonq.yaml"

    default_src.write_text(json.dumps([{"name": "Dev", "status": "active", "age": 20}]))
    override_src.write_text(
        json.dumps(
            [
                {"name": "Alice", "status": "active", "age": 35},
                {"name": "Bob", "status": "paused", "age": 40},
            ]
        )
    )
    config.write_text(
        """
queries:
  by_status:
    source: default.json
    query: select name where status = '{{status}}' and age >= {{min_age}}
"""
    )

    with patch(
        "sys.argv",
        [
            "jonq",
            "run",
            "by_status",
            str(override_src),
            "--config",
            str(config),
            "--var",
            "status=active",
            "--var",
            "min_age=30",
            "-r",
        ],
    ):
        main()
    assert capsys.readouterr().out == "Alice\n"

    # Missing template variable fails cleanly
    with patch("sys.argv", ["jonq", "run", "by_status", "--config", str(config)]):
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1
    assert "requires variable 'status'" in capsys.readouterr().err


def test_workbench_profile_and_diff_accept_stdin(tmp_path):
    import subprocess
    import sys

    baseline = tmp_path / "base.json"
    baseline.write_text(json.dumps({"users": [{"id": 1, "name": "Alice"}]}))
    incoming = json.dumps({"users": [{"id": 2, "name": "Bob", "role": "admin"}]})

    repo_root = str(__file__.rsplit("/tests/", 1)[0])

    prof = subprocess.run(
        [sys.executable, "-B", "-m", "jonq", "profile", "--from", "users", "--format", "json"],
        cwd=repo_root,
        input=incoming,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert prof.returncode == 0, prof.stderr
    assert json.loads(prof.stdout)["records"] == 1

    diff_res = subprocess.run(
        [
            sys.executable, "-B", "-m", "jonq",
            "diff", str(baseline), "-", "--from", "users", "--fail-on", "breaking",
        ],
        cwd=repo_root,
        input=incoming,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert diff_res.returncode == 0, diff_res.stderr
    assert "+ role" in diff_res.stdout
