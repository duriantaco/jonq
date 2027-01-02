# jonq

<img src="docs/source/_static/jonq.png" alt="" width="96" align="right" />

**The terminal & CI JSON workbench powered by readable `jq`.** Inspect unfamiliar payloads, find deeply buried keys or values, query and reshape nested JSON/NDJSON/gzip files, profile field coverage, diff breaking shape drift, and enforce payload contracts in CI — with `--jq` and `--explain` whenever you want to drop straight into raw `jq`.

[What it's used for](#what-jonq-is-used-for) · [Where jonq stands](#where-jonq-stands) · [Quick start](#quick-start) · [Profile, diff & check](#profile-diff-and-check) · [Documentation](https://jonq.readthedocs.io) · [PyPI releases](https://pypi.org/project/jonq/) · [CI](https://github.com/duriantaco/jonq/actions)

## What jonq Is Used For

- **Inspect unfamiliar API responses & config dumps**: Run `jonq response.json` with no query to see root shape, field types, sample values, and runnable query suggestions — or `jonq find response.json "timeout"` to locate any key or value at any nesting depth.
- **Filter, reshape, and aggregate nested JSON/NDJSON/gzip without wrestling raw `jq`**: Use readable SQL-like `select`, `select * except (...)`, `from`, `where` (with scalar functions, arithmetic, `ilike`, regex `matches`, `not in`), `group by`/`having`, multi-column `sort`/`order by`, `limit`/`offset`, and shaping functions (`join`, `split`, `replace`, `substr`, `coalesce`, `case`).
- **Convert JSON straight into the format your next step needs**: Aligned terminal tables (`-t`), CSV, JSONL, YAML, pretty colorized JSON, or raw unquoted values (`-r`) for shell pipelines.
- **Profile payload coverage & export JSON Schema**: `jonq profile` reports present/null/missing counts and type conflicts across nested arrays (`--from users`) and exports an inferred Draft 2020-12 schema (`--format json-schema`).
- **Catch breaking API & payload drift in CI**: `jonq diff old.json new.json --from users --fail-on breaking` fails CI on removed fields, type changes, or newly optional/nullable keys while allowing additive fields.
- **Enforce lightweight payload contracts & reusable workflows**: Bootstrap `jonq.yaml` with `jonq check --init`, validate `require`, `forbid`, `types`, `no_null`, `enum`, `pattern`, `ranges`, and `unique` in CI, and rerun parameterized queries via `jonq run NAME --var key=val`.
- **Tail live logs & explore interactively**: Stream live NDJSON through a persistent `jq --unbuffered` process (`--follow`), query compressed `.json.gz`/`.ndjson.gz` files directly, or explore in an interactive REPL (`-i`) with `.schema`, `.profile`, `.find`, `.format`, `.jq`, and `.save`.
- **Stay lock-in free**: `--jq` and `--explain` always show the exact generated `jq` filter, and a small Python API (`query`, `execute`, `compile_query`) lets you reuse the same queries in scripts.

## From Source

Use this checkout for the examples below. jonq requires Python 3.9+. SQL-like queries use the `jq` command-line tool.

```bash
git clone https://github.com/duriantaco/jonq.git
cd jonq
python -m pip install -e .
```

## Install

Install a published release from PyPI. For the current inspection workflow shown here, [install from source](#from-source).

```bash
pipx install jonq
# or
pip install jonq
```

Check that `jq` is available before running SQL-like queries.

```bash
jq --version
```

## Where jonq Stands

`jonq` sits between raw `jq` and heavyweight SQL or schema-validation stacks. It owns the day-to-day **local JSON & CI workbench** workflow:

> **Inspect** an unknown payload → **Query & reshape** nested rows → **Profile** field coverage & types → **Diff** breaking drift → **Check** payload contracts in CI.

| Tool category | When to use them | Where `jonq` stands instead |
|---------------|------------------|-----------------------------|
| **Raw `jq`** | Arbitrary Turing-complete transforms, custom recursive filters, jq modules | Readable `select ... from ... where ...` compiled to safe `jq` (numeric guards, `false`-preserving `coalesce`, typo repair, table/CSV/JSONL output) with `--jq` and `--explain` so you are never locked in |
| **`duckdb` / `sqlite` / analytics DBs** | Multi-table joins, window functions, Parquet, GB-scale analytical workloads | Instant shell inspection, nested JSON reshaping, and lightweight CI shape checks with zero database setup |
| **`gron` / `jello` / `dasel` / `yq`** | Grep-friendly path flattening, Python expressions, or multi-format config editing | One cohesive workflow spanning discovery (`inspect` / `profile`), SQL-like querying, breaking-drift `diff`, and declarative `jonq.yaml` checks |
| **JSON Schema validators (`ajv`, `check-jsonschema`)** | Formal Draft 2020-12 spec validation (`$ref`, `oneOf`, external schema registries) | Infer contracts straight from real payloads (`check --init`), gate breaking drift (`diff --fail-on breaking`), run readable CI checks (`require`, `forbid`, `types`, `enum`, `pattern`, `ranges`, `unique`), or export an inferred JSON Schema (`profile --format json-schema`) |

**Explicit product boundaries (what `jonq` is not):**
- **Not a network client**: `jonq` works on local files, globs, and piped stdin (`curl ... | jonq`).
- **Not a database or ETL engine**: no joins, window functions, or external connectors.
- **Not a domain-specific log or security scanner**: stays general-purpose across any JSON or NDJSON payload.
- **Not a walled garden**: `--jq` and `--explain` always show the underlying `jq` filter so you can graduate to raw `jq` anytime.

See the full positioning guide and side-by-side jq comparisons in [docs/source/comparison.rst](docs/source/comparison.rst).

## Quick Start

Save a sample API response with users inside a `users` array.

```bash
cat > response.json <<'JSON'
{
  "meta": {"total": 3},
  "users": [
    {"id": 1, "name": "Alice", "age": 30, "city": "New York"},
    {"id": 2, "name": "Bob", "age": 25, "city": "Los Angeles"},
    {"id": 3, "name": "Charlie", "age": 35, "city": "Chicago"}
  ]
}
JSON
```

Inspect the file or pipe the same JSON to find paths such as `users[].name` and a suggested query using `from users`.

```bash
jonq response.json
cat response.json | jonq
```

Use `from users` to choose the array to query. Preview the result as a table, then save it as CSV.

```bash
jonq response.json "select age, name from users where age > 30" -t
jonq response.json "select age, name from users where age > 30" --format csv --out older-users.csv
```

`older-users.csv` contains one matching row.

```csv
age,name
35,Charlie
```

Create `users.json` for the examples that follow.

```bash
jonq response.json "select * from users" --out users.json
```

Select fields:

```bash
jonq users.json "select name, age"
```

Filter rows:

```bash
jonq users.json "select name, age if age > 30"
```

In a `where` filter, an ordered comparison against a number matches JSON number values. For example, `age > 30` skips missing ages and ages stored as strings.

Print raw values for shell pipelines:

```bash
jonq users.json "select name" -r
```

Render a table:

```bash
jonq users.json "select name, city, age sort age desc" -t
```

Get unique values:

```bash
jonq users.json "select distinct city"
```

Aggregate:

```bash
jonq users.json "select count(*) as total, avg(age) as avg_age"
```

See what jq will run:

```bash
jonq users.json "select name if age > 30" --explain
```

## Query Syntax

```text
select [distinct] <fields> | select * except (<fields>)
  [from <path>]
  [if|where <condition>]
  [group by <fields> [having <condition>]]
  [sort|order by <field> [asc|desc], ...]
  [limit N] [offset M]
```

Examples:

```bash
jonq users.json "select *"
jonq users.json "select * except (password, internal_notes)"
jonq users.json "select name as full_name, age"
jonq users.json "select name if city in ('New York', 'Chicago')"
jonq users.json "select name where status not in ('deleted', 'draft')"
jonq users.json "select name where age > 30"
jonq users.json "select name where upper(trim(city)) = 'NEW YORK'"
jonq users.json "select name where length(tags) > 1 and price * qty >= 100"
jonq users.json "select name if not age > 30"
jonq users.json "select name if name ilike 'al%'"
jonq users.json "select name if email matches '^[^@]+@gmail\\.com$'"
jonq users.json "select name if age between 25 and 35"
jonq users.json "select city, count(*) as count group by city"
jonq users.json "select city, avg(age) as avg_age group by city having avg_age > 30"
jonq users.json "select name, city, age sort city asc, age desc limit 10 offset 5"
jonq users.json "select name, age order by age desc limit 2"
```

## Fields and Expressions

Create a sample with nested fields, an array, and optional values.

```bash
cat > details.json <<'JSON'
[
  {
    "name": "Alice",
    "nickname": null,
    "notifications": false,
    "profile": {"email": "alice@example.com", "address": {"city": "New York"}},
    "orders": [{"order_id": 42, "item": "Monitor", "price": 150}]
  }
]
JSON
```

Select nested fields with dot notation.

```bash
jonq details.json "select profile.email, profile.address.city"
```

Select rows from the Quick Start response or from arrays inside each user.

```bash
jonq response.json "select id, name from users"
jonq details.json "select order_id, price from [].orders if price > 100"
```

`from [].orders` makes each order a row. For a root array, use `from []` to select a parent field while expanding one child array. Query independent child arrays separately. [See the nested array syntax](SYNTAX.md#nested-arrays-with-from).

Use an array index to select the first order.

```bash
jonq details.json "select name, orders[0].item as first_order"
```

Use functions and expressions to transform values or add a derived column.

```bash
jonq users.json "select upper(name) as name, str(age) as age"
jonq users.json "select name || ' (' || city || ')' as label"
jonq users.json "select age * 2 + 3 as score"
jonq details.json "select coalesce(nickname, name) as display, coalesce(notifications, true) as notifications"
jonq users.json "select case when age > 30 then 'senior' else 'junior' end as segment"
```

`coalesce` falls back on `null` or a missing field. It preserves the `false` value for `notifications`.

Common functions:

| Category | Functions |
|----------|-----------|
| Strings | `upper`, `lower`, `length`, `trim`, `ltrim`, `rtrim`, `split`, `join`, `replace`, `substr` |
| Math | `round`, `abs`, `ceil`, `floor` |
| Casting | `int`, `float`, `str`, `string`, `type` |
| Dates | `todate`, `fromdate`, `date`, `timestamp` |
| JSON/arrays | `keys`, `values`, `tojson`, `fromjson`, `reverse`, `sort`, `unique`, `flatten`, `join` |
| Nulls | `coalesce`, `default`, `is null`, `is not null` |

## Output Formats

JSON is the default. Query results go to stdout and error messages go to stderr.

```bash
jonq users.json "select name, age"
```

Table:

```bash
jonq users.json "select name, age, city" -t
jonq users.json "select name, age, city" --format table
```

CSV:

```bash
jonq users.json "select name, age" --format csv > users.csv
```

JSONL:

```bash
jonq users.json "select name, age" --format jsonl > users.jsonl
```

YAML:

```bash
jonq users.json "select name, age" --format yaml
```

Raw scalar values:

```bash
jonq users.json "select name" -r
```

## Input Sources

Local file:

```bash
jonq data.json "select id, name"
```

Piped stdin:

```bash
cat data.json | jonq "select id, name where active = true"
cat data.json | jonq - "select id, name"
```

Glob:

```bash
jonq 'logs/*.json' "select * if level = 'error'"
```

NDJSON or gzipped `.json.gz` / `.ndjson.gz` file:

```bash
jonq app.ndjson
jonq app.ndjson.gz "select level, message if level = 'error'" -t
```

Use `--ndjson` to make the input format explicit when piping records.

```bash
cat app.ndjson | jonq --ndjson "select level, message"
```

Follow live NDJSON from stdin (runs through a single persistent `jq --unbuffered` process):

```bash
tail -f app.ndjson | jonq --follow "select level, message if level = 'error'" -t
```

## Find Keys Or Values In Deeply Nested JSON

When you do not know where a key or value lives inside a large payload, search it with `find`:

```bash
jonq find response.json "timeout"
jonq find response.json --key email
cat response.json | jonq find "50[0-9]" --regex
```

`find` searches keys and scalar values at any nesting depth (smart-case by default, or `-i` / `-s`), prints exact paths and matched values, and suggests runnable `jonq` queries.

## Inspect Before Querying

Run jonq with no query to inspect shape, fields, sample values, and suggested queries:

```bash
jonq data.json
```

Example output:

```text
data.json
Root: array of objects (sampled 3 items)

Fields:
  id    number  sample: 1
  name  string  sample: "Alice"
  age   number  sample: 30
  city  string  sample: "New York"

Sample:
  {
    "id": 1,
    "name": "Alice",
    "age": 30,
    "city": "New York"
  }

Suggested queries:
  jonq data.json "select id, name, city" -t
  jonq data.json "select name" -r
  jonq data.json "select city, count(*) as count group by city" -t
```

## Profile, Diff, And Check

Use `profile` when you need a contract-level view of field coverage, nullability, and types. Add `--from` to scope into a nested array, or pipe JSON/NDJSON via stdin:

```bash
jonq profile response.json --from users
cat response.json | jonq profile --from users
```

It reports each discovered path, inferred types, present count, null count, missing count, and a sample value. Export structured JSON or an inferred Draft 2020-12 JSON Schema when another tool needs it:

```bash
jonq profile response.json --from users --format json
jonq profile response.json --from users --format json-schema
```

Compare two payload shapes with `diff`. Use `--ignore` for volatile fields and `--fail-on breaking` in CI to catch removed fields, type changes, or fields that became optional/nullable while allowing additive fields:

```bash
jonq diff old-response.json new-response.json --from users
jonq diff old-response.json new-response.json --from users --ignore request_id --fail-on breaking
jonq diff old-response.json new-response.json --fail-on-change
```

Bootstrap a starter `jonq.yaml` contract directly from a golden payload:

```bash
jonq check --init response.json --from users > jonq.yaml
```

Run one-off checks from flags (including `require`, `forbid`, `type`, `no-null`, `enum`, `pattern`, `range`, `unique`, and count bounds):

```bash
jonq check response.json --from users \
  --require id,email,status \
  --forbid password,secret \
  --type id:number \
  --type email:string \
  --no-null id,email \
  --enum status:active|pending|disabled \
  --pattern email:'^[^@]+@[^@]+$' \
  --range age:0..150 \
  --unique id \
  --min-count 1
```

Or save reusable queries (with optional `{{var}}` placeholders) and checks in `jonq.yaml`:

```yaml
queries:
  users_by_status:
    source: response.json
    query: select id, email, status from users where status = '{{status}}'
    format: table

checks:
  user_contract:
    source: response.json
    from: users
    require:
      - id
      - email
      - status
    forbid:
      - password
    types:
      id: number
      email: string
      status: string
    no_null:
      - id
      - email
    enum:
      status: [active, pending, disabled]
    pattern:
      email: "^[^@]+@[^@]+$"
    ranges:
      age:
        min: 0
        max: 150
    unique:
      - id
    min_count: 1
```

Then run the saved workflow (optionally overriding the source file or substituting variables):

```bash
jonq run users_by_status --var status=active
jonq run users_by_status prod-response.json --var status=active
jonq check user_contract
jonq check --all
```

## Streaming and Watch Modes

Streaming mode reads a local root-array JSON file incrementally and runs the query in chunks.

```bash
jonq large.json "select id, name if active = true" --stream
```

Field checks still run before execution. The CLI stages JSON, JSONL, and raw results on disk and publishes them after successful processing. CSV, table, YAML, and Python API results are assembled in memory. An individual large record can still use substantial memory.

Streaming is for row-wise queries. It intentionally rejects queries that require global input state, including `group by`, `sort`, `distinct`, `limit`, `count`, `sum`, `avg`, `min`, `max`, and `count(distinct ...)`.
Use batch mode for a root index like `from [1].orders`. You can still index a child array within each row.

Watch mode reruns a query when a file changes:

```bash
jonq data.json "select name, age" --watch
```

Interactive mode provides history, field-aware completion, and dot-commands (`.schema`, `.profile`, `.find`, `.format`, `.limit`, `.jq`, `.explain`, `.save`):

```bash
jonq -i data.json
```

## Python API

Use `query(...)` when you want Python data back:

```python
from jonq import query

data = [
    {"name": "Alice", "age": 30},
    {"name": "Bob", "age": 25},
]

rows = query(data, "select name if age > 26")
print(rows)
```

Use `execute(...)` when you want text output plus metadata:

```python
from jonq import execute

result = execute(data, "select name, age", format="jsonl")
print(result.text)
print(result.compiled.jq_filter)
```

Compile once and reuse:

```python
from jonq import compile_query, query

compiled = compile_query("select name if age > 25")
print(query([{"name": "Alice", "age": 30}], compiled))
```

Async helpers are also available: `query_async(...)` and `execute_async(...)`.

## CLI Options

Workbench commands:

| Command | Description |
|---------|-------------|
| `jonq find [SOURCE] PATTERN [--key\|--value] [--regex]` | Search keys and values at any depth and suggest runnable queries |
| `jonq profile [SOURCE] [--from PATH] [-f text\|json\|json-schema]` | Show field paths, types, present/null/missing counts, samples, or inferred JSON Schema |
| `jonq diff OLD NEW [--from PATH] [--ignore FIELDS] [--fail-on change\|breaking]` | Compare two JSON profiles and catch shape or breaking drift |
| `jonq check [NAME\|SOURCE] [--init] [--from PATH]` | Run named checks from `jonq.yaml`, inline contract assertions, or generate a starter contract with `--init` |
| `jonq run NAME [SOURCE] [--var KEY=VAL]` | Run a named query from `jonq.yaml` with optional source override and template variables |

Query options:

| Option | Description |
|--------|-------------|
| `-f, --format {json,jsonl,csv,table,yaml}` | Output format |
| `-t, --table` | Shorthand for `--format table` |
| `-r, --raw, --raw-output` | Print scalar values without JSON quoting |
| `-s, --stream` | Chunk-safe streaming for root-array JSON |
| `--ndjson` | Force NDJSON mode |
| `--follow` | Process NDJSON from stdin line-by-line |
| `-n, --limit N` | Limit rows after query execution |
| `-o, --out PATH` | Write output to a file |
| `--jq` | Print the generated jq filter and exit |
| `--explain` | Show parsed query details and generated jq |
| `--time` | Print parse/execute/format timing to stderr |
| `-p, --pretty` | Pretty-print JSON output |
| `-w, --watch` | Rerun when the input file changes |
| `--no-color` | Disable terminal color |
| `--completions {bash,zsh,fish}` | Print shell completions |
| `--version` | Print version |
| `-i FILE, --interactive FILE` | Start the REPL |

## Shell Completions

```bash
# Bash
eval "$(jonq --completions bash)"

# Zsh
eval "$(jonq --completions zsh)"

# Fish
jonq --completions fish > ~/.config/fish/completions/jonq.fish
```

## Troubleshooting

- **`jq` is not found**: Install jq and make sure it is on `PATH`.

- **No query was provided**: Run `jonq data.json` to inspect the file, or pass a query such as `jonq data.json "select *"`.

- **A field is missing or misspelled**: jonq validates fields in selections, filters, sorting, grouping, and aggregations, then suggests close matches and a copy-paste `Try:` command.

- **Streaming mode rejected a query**: Use non-streaming mode for global operations like aggregation, grouping, sorting, distinct, or limit.

- **The generated jq looks surprising**: Run the same command with `--explain` to see the parsed query and generated jq filter.

## Known Limitations

- jonq exposes a practical subset of jq, not the full jq language.
- Streaming mode supports row-wise queries only.
- Joins, SQL window functions, and relational analytics are outside the query language.
- Very large files can still be slow if the query requires full-input state.

## Documentation

- Full docs: https://jonq.readthedocs.io/en/latest/
- Cookbook: https://jonq.readthedocs.io/en/latest/cookbook.html
- Tool comparison: [jq, jello, gron, and other tools](docs/source/comparison.rst)
- Syntax reference: [SYNTAX.md](SYNTAX.md)
- Usage examples: [USAGE.md](USAGE.md)
- Contributing: [CONTRIBUTIONS.md](CONTRIBUTIONS.md)

## License

jonq is licensed under the MIT License. See [License](License).

SQL-like queries use the [jq command-line JSON processor](https://stedolan.github.io/jq/), available separately under the MIT License.
