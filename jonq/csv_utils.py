import csv
import io
from itertools import islice

try:
    import orjson as _json_impl

    def _dumps(obj):
        return _json_impl.dumps(obj).decode()

    _loads = _json_impl.loads

except ModuleNotFoundError:
    import json as _json_impl

    _dumps = _json_impl.dumps
    _loads = _json_impl.loads


def flatten_json(data, parent_key="", sep="."):
    items = []

    if isinstance(data, dict):
        for k, v in data.items():
            if parent_key:
                new_key = parent_key + sep + k
            else:
                new_key = k
            if isinstance(v, (dict, list)):
                items.extend(flatten_json(v, new_key, sep=sep).items())
            else:
                items.append((new_key, v))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            if parent_key:
                new_key = parent_key + sep + str(i)
            else:
                new_key = str(i)
            if isinstance(v, (dict, list)):
                items.extend(flatten_json(v, new_key, sep=sep).items())
            else:
                items.append((new_key, v))
    else:
        items.append((parent_key, data))

    return dict(items)


def json_to_csv(json_data, *, limit=None):
    if isinstance(json_data, str):
        try:
            data = _loads(json_data)
        except (ValueError, TypeError):
            return json_data
    else:
        data = json_data

    if not isinstance(data, list):
        data = [data]

    if not data:
        return ""

    flattened_data = []
    for item in data:
        if isinstance(item, dict):
            flattened_data.append(flatten_json(item, sep="."))
        else:
            flattened_data.append({"value": item})

    fieldnames = set()
    for item in flattened_data:
        fieldnames.update(item.keys())

    # A placeholder header is only needed when every row has no fields.
    # Real JSON fields named "_empty" must remain ordinary columns.
    fieldnames = sorted(fieldnames) or ["_empty"]

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, quoting=csv.QUOTE_MINIMAL)
    writer.writeheader()

    rows = flattened_data if limit is None else islice(flattened_data, min(max(0, limit), len(flattened_data)))
    for item in rows:
        row = {}
        for key, value in item.items():
            if isinstance(value, (dict, list)):
                row[key] = _dumps(value)
            else:
                row[key] = value
        writer.writerow(row)

    return output.getvalue()
