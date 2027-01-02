from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
import glob as globmod
import gzip
from pathlib import Path
from typing import Any
import json
import os
import re
import sys

from jonq.ast import PathType
from jonq.parser import resolve_from_path


MAX_SAMPLE_TEXT = 80


@dataclass
class FieldProfile:
    path: str
    present: int = 0
    null: int = 0
    types: OrderedDict[str, int] = field(default_factory=OrderedDict)
    sample: Any = None
    has_sample: bool = False

    def add_record_values(self, values: list[Any]) -> None:
        self.present += 1
        if any(value is None for value in values):
            self.null += 1

        for value in values:
            type_name = value_type(value)
            self.types[type_name] = self.types.get(type_name, 0) + 1
            if not self.has_sample and value is not None:
                self.sample = value
                self.has_sample = True

        if not self.has_sample and values:
            self.sample = values[0]
            self.has_sample = True

    def missing(self, total_records: int) -> int:
        return max(0, total_records - self.present)

    def non_null_types(self) -> set[str]:
        return {type_name for type_name in self.types if type_name != "null"}

    def to_dict(self, total_records: int) -> dict[str, Any]:
        return {
            "path": self.path,
            "types": dict(self.types),
            "present": self.present,
            "null": self.null,
            "missing": self.missing(total_records),
            "sample": self.sample if self.has_sample else None,
        }


@dataclass
class JsonProfile:
    source: str
    root: str
    records: int
    fields: OrderedDict[str, FieldProfile]
    from_path: str | None = None
    _records: list[Any] | None = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source": self.source,
            "root": self.root,
            "records": self.records,
            "fields": [
                field.to_dict(self.records) for field in self.fields.values()
            ],
        }
        if self.from_path is not None:
            payload["from"] = self.from_path
        return payload


@dataclass
class ProfileDiff:
    old: JsonProfile
    new: JsonProfile
    added: list[str]
    removed: list[str]
    type_changed: list[tuple[str, set[str], set[str]]]
    required_changed: list[tuple[str, int, int]]
    nullability_changed: list[tuple[str, int, int]]

    def has_changes(self) -> bool:
        return bool(
            self.added
            or self.removed
            or self.type_changed
            or self.required_changed
            or self.nullability_changed
        )

    def breaking_changes(self) -> list[str]:
        reasons: list[str] = []
        for path in self.removed:
            reasons.append(f"Removed field '{path}'")
        for path, old_types, new_types in self.type_changed:
            reasons.append(
                f"Type changed on '{path}': {format_type_set(old_types)} -> {format_type_set(new_types)}"
            )
        for path, old_missing, new_missing in self.required_changed:
            if old_missing == 0 and new_missing > 0:
                reasons.append(
                    f"Required field '{path}' is now missing on {new_missing} record(s)"
                )
        for path, old_null, new_null in self.nullability_changed:
            if old_null == 0 and new_null > 0:
                reasons.append(
                    f"Non-null field '{path}' is now null on {new_null} record(s)"
                )
        return reasons

    def has_breaking_changes(self) -> bool:
        return bool(self.breaking_changes())

    def to_dict(self) -> dict[str, Any]:
        breaking = self.breaking_changes()
        return {
            "old": self.old.source,
            "new": self.new.source,
            "added": self.added,
            "removed": self.removed,
            "type_changed": [
                {
                    "path": path,
                    "old": sorted(old_types),
                    "new": sorted(new_types),
                }
                for path, old_types, new_types in self.type_changed
            ],
            "required_changed": [
                {"path": path, "old_missing": old_missing, "new_missing": new_missing}
                for path, old_missing, new_missing in self.required_changed
            ],
            "nullability_changed": [
                {"path": path, "old_null": old_null, "new_null": new_null}
                for path, old_null, new_null in self.nullability_changed
            ],
            "changed": self.has_changes(),
            "breaking": bool(breaking),
            "breaking_changes": breaking,
        }


@dataclass
class CheckResult:
    name: str
    source: str
    ok: bool
    records: int
    failures: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source": self.source,
            "ok": self.ok,
            "records": self.records,
            "failures": self.failures,
        }


def _parse_json_or_ndjson_text(text: str, label: str) -> tuple[Any, str]:
    if not text.strip():
        raise ValueError(f"JSON source '{label}' is empty.")

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        records = []
        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSON on line {line_no} in '{label}': {exc.msg}"
                ) from exc
        if not records:
            raise ValueError(f"JSON source '{label}' has no JSON records.")
        return records, "ndjson"

    if isinstance(data, list):
        return data, "array"
    if isinstance(data, dict):
        return data, "object"
    return data, "scalar"


def is_gzip_file(path: str) -> bool:
    try:
        with open(path, "rb") as fp:
            return fp.read(2) == b"\x1f\x8b"
    except OSError:
        return False


def open_text_source(path: str):
    if is_gzip_file(path):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def load_json_source(path: str, *, text: str | None = None) -> tuple[Any, str]:
    if text is not None:
        return _parse_json_or_ndjson_text(text, path)

    if path == "-":
        return _parse_json_or_ndjson_text(sys.stdin.read(), "-")

    if not os.path.exists(path) and any(char in path for char in "*?"):
        matched = sorted(globmod.glob(path))
        if not matched:
            raise FileNotFoundError(f"No files matched pattern: {path}")
        combined: list[Any] = []
        for matched_path in matched:
            item_data, _ = load_json_source(matched_path)
            if isinstance(item_data, list):
                combined.extend(item_data)
            else:
                combined.append(item_data)
        return combined, "array"

    with open_text_source(path) as fp:
        raw_text = fp.read()

    if not raw_text.strip():
        raise ValueError(f"JSON file '{path}' is empty.")

    return _parse_json_or_ndjson_text(raw_text, path)


def _walk_remaining_rows(value: Any, elements: list[Any]) -> list[Any]:
    if not elements:
        return [value]
    element, *rest = elements
    if element.type == PathType.FIELD or (element.type == PathType.ARRAY and element.value):
        if not isinstance(value, dict) or element.value not in value:
            return []
        value = value[element.value]
    if element.type == PathType.ARRAY:
        if not isinstance(value, list):
            return []
        rows: list[Any] = []
        for item in value:
            rows.extend(_walk_remaining_rows(item, rest))
        return rows
    if element.type == PathType.ARRAY_INDEX:
        index = int(element.value)
        if not isinstance(value, list) or index >= len(value):
            return []
        return _walk_remaining_rows(value[index], rest)
    return _walk_remaining_rows(value, rest)


def extract_records_at_path(data: Any, from_path: str) -> list[Any]:
    """Extract row records along a jonq `from` path, failing if the root array is absent."""
    elements = resolve_from_path(from_path).elements
    first_array_idx = next(
        (idx for idx, el in enumerate(elements) if el.type == PathType.ARRAY),
        None,
    )
    if first_array_idx is None:
        raise ValueError(f"from {from_path} needs an array path.")

    current = data
    leading = elements[:first_array_idx]
    first_array = elements[first_array_idx]

    if leading:
        if leading[0].type == PathType.FIELD and isinstance(current, list):
            raise ValueError(
                f"from {from_path} reads a field of the input, but the input is an array. "
                f"Use --from [].{from_path.lstrip('.')} to read it from each element."
            )
        for element in leading:
            if element.type == PathType.FIELD:
                if not isinstance(current, dict) or element.value not in current:
                    raise ValueError(f"from {from_path} found no value at that path.")
                current = current[element.value]
            elif element.type == PathType.ARRAY_INDEX:
                index = int(element.value)
                if not isinstance(current, list) or index >= len(current):
                    raise ValueError(f"from {from_path} found no value at that path.")
                current = current[index]
    elif first_array.value and isinstance(current, list):
        raise ValueError(
            f"from {from_path} reads a field of the input, but the input is an array. "
            f"Use --from [].{from_path.lstrip('.')} to read it from each element."
        )

    if first_array.value:
        if not isinstance(current, dict) or first_array.value not in current:
            raise ValueError(f"from {from_path} found no value at that path.")
        current = current[first_array.value]

    if current is None:
        raise ValueError(f"from {from_path} found no value at that path.")
    if not isinstance(current, list):
        label = "array input" if not leading and not first_array.value else "array of rows"
        raise ValueError(
            f"from {from_path} needs an {label}, but the value there is {value_type(current)}."
        )

    tail = elements[first_array_idx + 1 :]
    if not tail:
        return list(current)
    rows: list[Any] = []
    for item in current:
        rows.extend(_walk_remaining_rows(item, tail))
    return rows


def build_profile(
    path: str,
    *,
    max_records: int | None = None,
    from_path: str | None = None,
    text: str | None = None,
) -> JsonProfile:
    data, root = load_json_source(path, text=text)
    return build_profile_from_data(
        data,
        source=path,
        root=root,
        max_records=max_records,
        from_path=from_path,
    )


def build_profile_from_data(
    data: Any,
    *,
    source: str = "<memory>",
    root: str | None = None,
    max_records: int | None = None,
    from_path: str | None = None,
) -> JsonProfile:
    if from_path:
        records = extract_records_at_path(data, from_path)
        root = f"array (from {from_path})"
    else:
        if root is None:
            if isinstance(data, list):
                root = "array"
            elif isinstance(data, dict):
                root = "object"
            else:
                root = "scalar"
        records = data if isinstance(data, list) else [data]

    if max_records is not None:
        records = records[: max(0, max_records)]

    fields: OrderedDict[str, FieldProfile] = OrderedDict()
    for record in records:
        record_paths: OrderedDict[str, list[Any]] = OrderedDict()
        if isinstance(record, dict):
            _collect_value_paths(record, "", record_paths)
        elif isinstance(record, list):
            _collect_value_paths(record, "value", record_paths)
        else:
            record_paths["value"] = [record]

        for path, values in record_paths.items():
            field_profile = fields.setdefault(path, FieldProfile(path=path))
            field_profile.add_record_values(values)

    return JsonProfile(
        source=source,
        root=root,
        records=len(records),
        fields=fields,
        from_path=from_path,
        _records=list(records),
    )


def _collect_value_paths(
    value: Any,
    path: str,
    paths: OrderedDict[str, list[Any]],
) -> None:
    if path:
        paths.setdefault(path, []).append(value)

    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            _collect_value_paths(child, child_path, paths)
        return

    if isinstance(value, list):
        item_path = f"{path}[]" if path else "[]"
        for child in value:
            if isinstance(child, (dict, list)):
                _collect_value_paths(child, item_path, paths)
            else:
                paths.setdefault(item_path, []).append(child)


def value_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        if not value:
            return "array[empty]"
        labels = []
        for item in value:
            label = value_type(item)
            if label not in labels:
                labels.append(label)
        return "array[" + " | ".join(labels) + "]"
    return type(value).__name__


def _is_ignored_path(path: str, ignored: set[str]) -> bool:
    for prefix in ignored:
        if path == prefix or path.startswith(f"{prefix}.") or path.startswith(f"{prefix}[]"):
            return True
    return False


def compare_profiles(
    old: JsonProfile,
    new: JsonProfile,
    *,
    ignore: list[str] | set[str] | None = None,
) -> ProfileDiff:
    ignored = set(normalize_list(ignore)) if ignore else set()
    old_paths = {p for p in old.fields if not _is_ignored_path(p, ignored)}
    new_paths = {p for p in new.fields if not _is_ignored_path(p, ignored)}
    shared = sorted(old_paths & new_paths)

    type_changed = []
    required_changed = []
    nullability_changed = []
    for path in shared:
        old_field = old.fields[path]
        new_field = new.fields[path]

        old_types = old_field.non_null_types()
        new_types = new_field.non_null_types()
        if old_types != new_types:
            type_changed.append((path, old_types, new_types))

        old_missing = old_field.missing(old.records)
        new_missing = new_field.missing(new.records)
        if (old_missing == 0) != (new_missing == 0):
            required_changed.append((path, old_missing, new_missing))

        if (old_field.null == 0) != (new_field.null == 0):
            nullability_changed.append((path, old_field.null, new_field.null))

    return ProfileDiff(
        old=old,
        new=new,
        added=sorted(new_paths - old_paths),
        removed=sorted(old_paths - new_paths),
        type_changed=type_changed,
        required_changed=required_changed,
        nullability_changed=nullability_changed,
    )


def _record_values_by_path(records: list[Any], target_paths: set[str]) -> dict[str, list[Any]]:
    collected: dict[str, list[Any]] = {path: [] for path in target_paths}
    if not target_paths:
        return collected
    for record in records:
        record_paths: OrderedDict[str, list[Any]] = OrderedDict()
        if isinstance(record, dict):
            _collect_value_paths(record, "", record_paths)
        elif isinstance(record, list):
            _collect_value_paths(record, "value", record_paths)
        else:
            record_paths["value"] = [record]
        for path in target_paths:
            if path in record_paths:
                collected[path].extend(record_paths[path])
    return collected


def _normalize_enum_values(raw: Any) -> list[Any]:
    if isinstance(raw, (list, tuple, set)):
        return list(raw)
    text = str(raw).strip()
    if "|" in text:
        parts = [part.strip() for part in text.split("|") if part.strip()]
    else:
        parts = normalize_list(text)
    return [_parse_yaml_scalar(part) for part in parts]


def _normalize_range_bounds(path: str, raw: Any) -> tuple[float | None, float | None]:
    if isinstance(raw, dict):
        low = raw.get("min")
        high = raw.get("max")
        if low is None and high is None:
            raise ValueError(f"Range check for '{path}' needs 'min' and/or 'max'.")
        low_num = float(low) if low is not None else None
        high_num = float(high) if high is not None else None
        return low_num, high_num
    text = str(raw).strip()
    if ".." not in text:
        raise ValueError(
            f"Range check for '{path}' expects 'min..max' or a {{min, max}} mapping, got {raw!r}."
        )
    low_str, high_str = text.split("..", 1)
    low_str = low_str.strip()
    high_str = high_str.strip()
    if not low_str and not high_str:
        raise ValueError(f"Range check for '{path}' needs a min and/or max bound.")
    return (
        float(low_str) if low_str else None,
        float(high_str) if high_str else None,
    )


def _value_identity(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def run_profile_check(profile: JsonProfile, spec: dict[str, Any], name: str) -> CheckResult:
    failures = []

    min_count = spec.get("min_count")
    if min_count is not None and profile.records < int(min_count):
        failures.append(
            f"Expected at least {int(min_count)} record(s), found {profile.records}."
        )

    max_count = spec.get("max_count")
    if max_count is not None and profile.records > int(max_count):
        failures.append(
            f"Expected at most {int(max_count)} record(s), found {profile.records}."
        )

    for path in normalize_list(spec.get("require")):
        field_profile = profile.fields.get(path)
        if field_profile is None:
            failures.append(f"Required field '{path}' was not found.")
            continue
        missing = field_profile.missing(profile.records)
        if missing:
            failures.append(
                f"Required field '{path}' is missing on {missing}/{profile.records} record(s)."
            )

    for path in normalize_list(spec.get("forbid")):
        field_profile = profile.fields.get(path)
        if field_profile is not None and field_profile.present > 0:
            failures.append(
                f"Forbidden field '{path}' is present on {field_profile.present}/{profile.records} record(s)."
            )

    for path in normalize_list(spec.get("no_null")):
        field_profile = profile.fields.get(path)
        if field_profile is None:
            failures.append(f"Field '{path}' was not found for no_null check.")
            continue
        if field_profile.null:
            failures.append(
                f"Field '{path}' is null on {field_profile.null}/{profile.records} record(s)."
            )

    types = spec.get("types") or {}
    if not isinstance(types, dict):
        raise ValueError("check 'types' must be a mapping of field path to type.")

    for path, expected in types.items():
        field_profile = profile.fields.get(path)
        if field_profile is None:
            failures.append(f"Field '{path}' was not found for type check.")
            continue
        expected_types = normalize_types(expected)
        actual_types = field_profile.non_null_types()
        if not actual_types and "null" in field_profile.types:
            actual_types = {"null"}
        unexpected = sorted(
            type_name
            for type_name in actual_types
            if not type_is_allowed(type_name, expected_types)
        )
        if unexpected:
            failures.append(
                f"Field '{path}' expected type {format_type_set(expected_types)}, "
                f"found {format_type_set(actual_types)}."
            )

    enum_spec = spec.get("enum") or {}
    if not isinstance(enum_spec, dict):
        raise ValueError("check 'enum' must be a mapping of field path to allowed values.")
    pattern_spec = spec.get("pattern") or {}
    if not isinstance(pattern_spec, dict):
        raise ValueError("check 'pattern' must be a mapping of field path to regex.")
    range_spec = spec.get("ranges") or spec.get("range") or {}
    if not isinstance(range_spec, dict):
        raise ValueError("check 'ranges' must be a mapping of field path to min/max bounds.")
    unique_paths = normalize_list(spec.get("unique"))

    value_check_paths = set(enum_spec) | set(pattern_spec) | set(range_spec) | set(unique_paths)
    if value_check_paths:
        if profile._records is None:
            raise ValueError(
                "Value checks (enum, pattern, ranges, unique) require a profile built from records."
            )
        values_by_path = _record_values_by_path(profile._records, value_check_paths)

        for path, allowed_raw in enum_spec.items():
            if path not in profile.fields:
                failures.append(f"Field '{path}' was not found for enum check.")
                continue
            allowed = _normalize_enum_values(allowed_raw)
            allowed_keys = {_value_identity(item) for item in allowed}
            invalid = [
                value
                for value in values_by_path[path]
                if value is not None and _value_identity(value) not in allowed_keys
            ]
            if invalid:
                samples = ", ".join(preview_value(v) for v in invalid[:3])
                failures.append(
                    f"Field '{path}' has {len(invalid)} value(s) outside allowed enum "
                    f"[{', '.join(preview_value(v) for v in allowed)}]: {samples}."
                )

        for path, regex_str in pattern_spec.items():
            if path not in profile.fields:
                failures.append(f"Field '{path}' was not found for pattern check.")
                continue
            try:
                compiled_re = re.compile(str(regex_str))
            except re.error as exc:
                raise ValueError(f"Invalid regex for pattern check on '{path}': {exc}") from exc
            non_matching = [
                value
                for value in values_by_path[path]
                if value is not None and (not isinstance(value, str) or compiled_re.search(value) is None)
            ]
            if non_matching:
                samples = ", ".join(preview_value(v) for v in non_matching[:3])
                failures.append(
                    f"Field '{path}' has {len(non_matching)} value(s) not matching /{regex_str}/: {samples}."
                )

        for path, bounds_raw in range_spec.items():
            if path not in profile.fields:
                failures.append(f"Field '{path}' was not found for range check.")
                continue
            low, high = _normalize_range_bounds(path, bounds_raw)
            out_of_range = []
            for value in values_by_path[path]:
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    out_of_range.append(value)
                    continue
                if (low is not None and value < low) or (high is not None and value > high):
                    out_of_range.append(value)
            if out_of_range:
                bound_desc = f"{'' if low is None else low}..{'' if high is None else high}"
                samples = ", ".join(preview_value(v) for v in out_of_range[:3])
                failures.append(
                    f"Field '{path}' has {len(out_of_range)} value(s) outside range {bound_desc}: {samples}."
                )

        for path in unique_paths:
            if path not in profile.fields:
                failures.append(f"Field '{path}' was not found for unique check.")
                continue
            seen: set[str] = set()
            duplicates: list[Any] = []
            for value in values_by_path[path]:
                if value is None:
                    continue
                key = _value_identity(value)
                if key in seen:
                    duplicates.append(value)
                else:
                    seen.add(key)
            if duplicates:
                samples = ", ".join(preview_value(v) for v in duplicates[:3])
                failures.append(
                    f"Field '{path}' has {len(duplicates)} duplicate value(s): {samples}."
                )

    return CheckResult(
        name=name,
        source=profile.source,
        ok=not failures,
        records=profile.records,
        failures=failures,
    )


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for item in value:
            items.extend(normalize_list(item))
        return items
    return [str(value)]


def normalize_types(value: Any) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        raw = []
        for item in value:
            raw.extend(normalize_list(str(item).replace("|", ",")))
    else:
        raw = normalize_list(str(value).replace("|", ","))
    aliases = {
        "bool": "boolean",
        "int": "number",
        "float": "number",
        "num": "number",
        "str": "string",
        "dict": "object",
        "list": "array",
    }
    return {aliases.get(item.strip().lower(), item.strip().lower()) for item in raw}


def type_is_allowed(actual: str, expected: set[str]) -> bool:
    if actual in expected:
        return True
    if actual.startswith("array[") and "array" in expected:
        return True
    return False


def format_type_set(types: set[str]) -> str:
    if not types:
        return "<none>"
    return " | ".join(sorted(types))


def format_profile(profile: JsonProfile) -> str:
    lines = [
        profile.source,
        f"Root: {profile.root} ({profile.records} record{'s' if profile.records != 1 else ''})",
    ]
    if not profile.fields:
        lines.append("No fields found.")
        return "\n".join(lines)

    rows = []
    for field_profile in profile.fields.values():
        rows.append(
            {
                "path": field_profile.path,
                "types": " | ".join(field_profile.types.keys()),
                "present": str(field_profile.present),
                "null": str(field_profile.null),
                "missing": str(field_profile.missing(profile.records)),
                "sample": preview_value(field_profile.sample)
                if field_profile.has_sample
                else "",
            }
        )

    lines.append("")
    lines.append("Fields:")
    lines.append(render_table(rows, ["path", "types", "present", "null", "missing", "sample"]))
    return "\n".join(lines)


def format_diff(diff: ProfileDiff) -> str:
    lines = [
        f"Schema diff: {diff.old.source} -> {diff.new.source}",
    ]
    if not diff.has_changes():
        lines.append("No profile changes found.")
        return "\n".join(lines)

    if diff.added:
        lines.append("")
        lines.append("Added fields:")
        for path in diff.added:
            field_profile = diff.new.fields[path]
            lines.append(f"  + {path} ({' | '.join(field_profile.types.keys())})")

    if diff.removed:
        lines.append("")
        lines.append("Removed fields:")
        for path in diff.removed:
            field_profile = diff.old.fields[path]
            lines.append(f"  - {path} ({' | '.join(field_profile.types.keys())})")

    if diff.type_changed:
        lines.append("")
        lines.append("Type changes:")
        for path, old_types, new_types in diff.type_changed:
            lines.append(
                f"  * {path}: {format_type_set(old_types)} -> {format_type_set(new_types)}"
            )

    if diff.required_changed:
        lines.append("")
        lines.append("Presence changes:")
        for path, old_missing, new_missing in diff.required_changed:
            lines.append(f"  * {path}: missing {old_missing} -> {new_missing}")

    if diff.nullability_changed:
        lines.append("")
        lines.append("Nullability changes:")
        for path, old_null, new_null in diff.nullability_changed:
            lines.append(f"  * {path}: null {old_null} -> {new_null}")

    breaking = diff.breaking_changes()
    lines.append("")
    if breaking:
        lines.append(f"Breaking changes: {len(breaking)}")
    else:
        lines.append("Breaking changes: none (additive or tightening only)")

    return "\n".join(lines)


def _contract_type_label(field_profile: FieldProfile) -> str | None:
    non_null = field_profile.non_null_types()
    if not non_null:
        return None
    normalized = sorted({"array" if t.startswith("array[") else t for t in non_null})
    return " | ".join(normalized)


def _yaml_quote_key_or_val(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.\-\[\]/]+", value):
        return value
    return json.dumps(value, ensure_ascii=False)


def generate_check_yaml(
    profile: JsonProfile,
    *,
    name: str = "contract",
    source: str | None = None,
    from_path: str | None = None,
) -> str:
    """Generate a starter jonq.yaml check contract from an observed JsonProfile."""
    effective_source = source or profile.source
    effective_from = from_path if from_path is not None else profile.from_path

    required = [
        path
        for path, fp in profile.fields.items()
        if profile.records > 0 and fp.missing(profile.records) == 0
    ]
    no_null = [
        path
        for path, fp in profile.fields.items()
        if fp.present > 0 and fp.null == 0 and fp.missing(profile.records) == 0
    ]
    types = [
        (path, label)
        for path, fp in profile.fields.items()
        if (label := _contract_type_label(fp)) is not None
    ]

    lines = [
        "checks:",
        f"  {name}:",
        f"    source: {_yaml_quote_key_or_val(effective_source)}",
    ]
    if effective_from:
        lines.append(f"    from: {_yaml_quote_key_or_val(effective_from)}")
    if profile.records > 0:
        lines.append("    min_count: 1")
    if required:
        lines.append("    require:")
        for path in required:
            lines.append(f"      - {_yaml_quote_key_or_val(path)}")
    if no_null:
        lines.append("    no_null:")
        for path in no_null:
            lines.append(f"      - {_yaml_quote_key_or_val(path)}")
    if types:
        lines.append("    types:")
        for path, label in types:
            lines.append(f"      {_yaml_quote_key_or_val(path)}: {_yaml_quote_key_or_val(label)}")
    return "\n".join(lines)


def _json_schema_from_values(values: list[Any]) -> dict[str, Any]:
    non_null = [v for v in values if v is not None]
    has_null = any(v is None for v in values)

    if not non_null:
        return {"type": "null"} if has_null else {}

    observed_types: list[str] = []
    dicts: list[dict[str, Any]] = []
    lists: list[list[Any]] = []
    for val in non_null:
        if isinstance(val, bool):
            t = "boolean"
        elif isinstance(val, int):
            t = "integer"
        elif isinstance(val, float):
            t = "number"
        elif isinstance(val, str):
            t = "string"
        elif isinstance(val, dict):
            t = "object"
            dicts.append(val)
        elif isinstance(val, list):
            t = "array"
            lists.append(val)
        else:
            t = "string"
        if t not in observed_types:
            observed_types.append(t)

    if "integer" in observed_types and "number" in observed_types:
        observed_types = [t for t in observed_types if t != "integer"]

    schema: dict[str, Any] = {}
    type_list = list(observed_types) + (["null"] if has_null else [])
    schema["type"] = type_list[0] if len(type_list) == 1 else type_list

    if dicts and observed_types == ["object"]:
        all_keys: OrderedDict[str, list[Any]] = OrderedDict()
        key_counts: dict[str, int] = {}
        for obj in dicts:
            for k, v in obj.items():
                all_keys.setdefault(k, []).append(v)
                key_counts[k] = key_counts.get(k, 0) + 1
        schema["properties"] = {
            k: _json_schema_from_values(vals) for k, vals in all_keys.items()
        }
        required = [k for k in all_keys if key_counts.get(k, 0) == len(dicts)]
        if required:
            schema["required"] = required

    if lists and observed_types == ["array"]:
        elem_values = [item for lst in lists for item in lst]
        if elem_values:
            schema["items"] = _json_schema_from_values(elem_values)

    return schema


def profile_to_json_schema(profile: JsonProfile) -> dict[str, Any]:
    """Export an inferred Draft 2020-12 JSON Schema for the profiled records."""
    records = profile._records if profile._records is not None else []
    item_schema = _json_schema_from_values(records) if records else {}
    schema: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": profile.source,
    }
    if profile.from_path or profile.root.startswith(("array", "ndjson")):
        schema["type"] = "array"
        schema["items"] = item_schema
    else:
        schema.update(item_schema)
    return schema


@dataclass(frozen=True)
class FindMatch:
    path: str
    pattern: str
    kind: str  # "key" or "value"
    value: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "pattern": self.pattern,
            "kind": self.kind,
            "value": self.value,
        }


def _find_key_segment(key: str) -> str:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return key
    return json.dumps(key, ensure_ascii=False)


def _join_find_path(base: str, segment: str) -> str:
    return f"{base}.{segment}" if base else segment


def _scalar_to_search_text(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def search_json_data(
    data: Any,
    needle: str,
    *,
    keys_only: bool = False,
    values_only: bool = False,
    regex: bool = False,
    ignore_case: bool | None = None,
    limit: int | None = 50,
) -> tuple[list[FindMatch], bool]:
    """Recursively search keys and/or scalar values, returning (matches, truncated)."""
    if not needle:
        raise ValueError("Search pattern cannot be empty.")

    # Smart-case by default: lowercase pattern matches case-insensitively.
    case_insensitive = (needle == needle.lower()) if ignore_case is None else ignore_case
    if regex:
        flags = re.IGNORECASE if case_insensitive else 0
        try:
            compiled = re.compile(needle, flags)
        except re.error as exc:
            raise ValueError(f"Invalid search regex {needle!r}: {exc}") from exc

        def matches_text(text: str) -> bool:
            return compiled.search(text) is not None
    else:
        target = needle.lower() if case_insensitive else needle

        def matches_text(text: str) -> bool:
            return target in (text.lower() if case_insensitive else text)

    check_keys = not values_only
    check_values = not keys_only
    results: list[FindMatch] = []
    truncated = False

    def walk(value: Any, concrete: str, pattern: str) -> None:
        nonlocal truncated
        if truncated:
            return

        if isinstance(value, dict):
            for key, child in value.items():
                if truncated:
                    return
                seg = _find_key_segment(str(key))
                child_concrete = _join_find_path(concrete, seg)
                child_pattern = _join_find_path(pattern, seg)
                if check_keys and matches_text(str(key)):
                    if limit and len(results) >= limit:
                        truncated = True
                        return
                    results.append(
                        FindMatch(
                            path=child_concrete,
                            pattern=child_pattern,
                            kind="key",
                            value=child,
                        )
                    )
                walk(child, child_concrete, child_pattern)
            return

        if isinstance(value, list):
            for idx, item in enumerate(value):
                if truncated:
                    return
                child_concrete = f"{concrete}[{idx}]"
                child_pattern = f"{pattern}[]"
                walk(item, child_concrete, child_pattern)
            return

        if check_values and matches_text(_scalar_to_search_text(value)):
            if limit and len(results) >= limit:
                truncated = True
                return
            results.append(
                FindMatch(
                    path=concrete or "$",
                    pattern=pattern or "$",
                    kind="value",
                    value=value,
                )
            )

    walk(data, "", "")
    return results, truncated


def suggest_queries_for_matches(
    source: str,
    matches: list[FindMatch],
    *,
    needle: str,
    root_is_array: bool,
    regex: bool = False,
) -> list[str]:
    """Build runnable jonq queries from discovered match patterns."""
    import shlex

    suggestions: list[str] = []
    seen_patterns: set[str] = set()
    escaped_needle = needle.replace("'", "\\'")

    for match in matches:
        pattern = match.pattern
        if not pattern or pattern == "$" or pattern in seen_patterns:
            continue
        seen_patterns.add(pattern)

        # Split pattern at its last array boundary so `from` targets the row array.
        if pattern.endswith("[]"):
            continue
        last_arr = pattern.rfind("[]")
        if last_arr != -1:
            scope = pattern[:last_arr]
            field = pattern[last_arr + 2 :].lstrip(".")
            if not field:
                continue
            if not scope and root_is_array:
                from_clause = ""
            else:
                from_clause = f" from {scope or '[]'}"
        else:
            from_clause = ""
            field = pattern

        if match.kind == "value" and isinstance(match.value, (str, int, float)) and not isinstance(match.value, bool):
            if regex:
                query_text = f"select {field}{from_clause} where {field} matches '{escaped_needle}'"
            else:
                query_text = f"select {field}{from_clause} where {field} ilike '%{escaped_needle}%'"
        else:
            query_text = f"select {field}{from_clause}"

        if any(char in query_text for char in ('"', "\\", "$", "`", "!")):
            query_arg = shlex.quote(query_text)
        else:
            query_arg = f'"{query_text}"'
        cmd = f"jonq {shlex.quote(source)} {query_arg} -t"
        if cmd not in suggestions:
            suggestions.append(cmd)
        if len(suggestions) >= 3:
            break

    return suggestions


def format_find_results(
    source: str,
    matches: list[FindMatch],
    *,
    truncated: bool = False,
    suggestions: list[str] | None = None,
) -> str:
    if not matches:
        return f"No matches found in {source}."

    suffix = "+" if truncated else ""
    plural = "match" if len(matches) == 1 and not truncated else "matches"
    lines = [f"Found {len(matches)}{suffix} {plural} in {source}:"]
    rows = [
        {
            "path": match.path,
            "kind": match.kind,
            "value": preview_value(match.value),
        }
        for match in matches
    ]
    lines.append("")
    lines.append(render_table(rows, ["path", "kind", "value"]))
    if truncated:
        lines.append("")
        lines.append("(Results truncated; pass --limit 0 to show all matches.)")
    if suggestions:
        lines.append("")
        lines.append("Suggested queries:")
        for cmd in suggestions:
            lines.append(f"  {cmd}")
    return "\n".join(lines)


def format_check_result(result: CheckResult) -> str:
    status = "PASS" if result.ok else "FAIL"
    lines = [
        f"Check {result.name}: {status}",
        f"Source: {result.source}",
        f"Records: {result.records}",
    ]
    if result.failures:
        lines.append("Failures:")
        lines.extend(f"  - {failure}" for failure in result.failures)
    return "\n".join(lines)


def preview_value(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_SAMPLE_TEXT:
        return text[: MAX_SAMPLE_TEXT - 1] + "..."
    return text


def render_table(rows: list[dict[str, str]], headers: list[str]) -> str:
    widths = {header: len(header) for header in headers}
    for row in rows:
        for header in headers:
            widths[header] = max(widths[header], len(row.get(header, "")))

    def line_for(row: dict[str, str]) -> str:
        return "  ".join(row.get(header, "").ljust(widths[header]) for header in headers)

    header_row = {header: header for header in headers}
    separator = {header: "-" * widths[header] for header in headers}
    return "\n".join([line_for(header_row), line_for(separator)] + [line_for(row) for row in rows])


def load_config(path: str = "jonq.yaml") -> dict[str, Any]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Config file '{path}' was not found.")

    with open(path, "r", encoding="utf-8") as fp:
        text = fp.read()

    data = parse_config_text(text)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"Config file '{path}' must contain a mapping.")
    return resolve_config_paths(data, path)


def parse_config_text(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        return {}

    if stripped[0] in "[{":
        return json.loads(stripped)

    try:
        import yaml

        return yaml.safe_load(text)
    except ImportError:
        return parse_simple_yaml(text)


def resolve_config_paths(config: dict[str, Any], config_path: str) -> dict[str, Any]:
    resolved = deepcopy(config)
    base_dir = Path(config_path).resolve().parent
    for section in ("queries", "checks"):
        entries = resolved.get(section)
        if not isinstance(entries, dict):
            continue
        for spec in entries.values():
            if not isinstance(spec, dict):
                continue
            source = spec.get("source")
            if isinstance(source, str) and source != "-" and not os.path.isabs(source):
                spec["source"] = str(base_dir / source)
    return resolved


def parse_simple_yaml(text: str) -> Any:
    lines = []
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        lines.append((indent, raw_line.strip()))

    if not lines:
        return {}

    value, index = _parse_yaml_block(lines, 0, lines[0][0])
    if index != len(lines):
        raise ValueError("Could not parse jonq.yaml.")
    return value


def _parse_yaml_block(
    lines: list[tuple[int, str]],
    index: int,
    indent: int,
) -> tuple[Any, int]:
    container: dict[str, Any] | list[Any] | None = None

    while index < len(lines):
        current_indent, content = lines[index]
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ValueError(f"Unexpected indentation near: {content}")

        if content.startswith("- "):
            if container is None:
                container = []
            if not isinstance(container, list):
                raise ValueError("Cannot mix YAML lists and mappings at one level.")
            item_text = content[2:].strip()
            if item_text:
                container.append(_parse_yaml_scalar(item_text))
                index += 1
            else:
                child, index = _parse_yaml_child(lines, index, indent)
                container.append(child)
            continue

        if container is None:
            container = {}
        if not isinstance(container, dict):
            raise ValueError("Cannot mix YAML lists and mappings at one level.")

        if ":" not in content:
            raise ValueError(f"Expected key/value pair near: {content}")
        key, raw_value = content.split(":", 1)
        key = key.strip()
        if len(key) >= 2 and (key[0], key[-1]) in {('"', '"'), ("'", "'")}:
            key = key[1:-1]
        raw_value = raw_value.strip()
        if raw_value:
            container[key] = _parse_yaml_scalar(raw_value)
            index += 1
        else:
            child, index = _parse_yaml_child(lines, index, indent)
            container[key] = child

    return container if container is not None else {}, index


def _parse_yaml_child(
    lines: list[tuple[int, str]],
    index: int,
    parent_indent: int,
) -> tuple[Any, int]:
    index += 1
    if index >= len(lines) or lines[index][0] <= parent_indent:
        return {}, index
    return _parse_yaml_block(lines, index, lines[index][0])


def _parse_yaml_scalar(value: str) -> Any:
    value = value.strip()
    if not value:
        return ""
    if len(value) >= 2 and (value[0], value[-1]) in {('"', '"'), ("'", "'")}:
        return value[1:-1]
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    if lowered in ("null", "none", "~"):
        return None
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in _split_inline_list(inner)]
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _split_inline_list(value: str) -> list[str]:
    parts = []
    current = []
    quote = None
    for char in value:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
            continue
        if char == ",":
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    parts.append("".join(current).strip())
    return parts
