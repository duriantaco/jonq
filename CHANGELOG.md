# Changelog

## [v0.4.0] - 2027-01-02

### Added
- **Functions and expressions in `WHERE` / `IF`**: scalar functions (`upper`, `lower`, `trim`, `length`, `substr`, `coalesce`, `type`, etc.), unary minus, and arithmetic expressions (`price * qty > 100`, `upper(trim(city)) in ('NY', 'LA')`, `length(tags) between 1 and 3`) now work inside filter predicates with null- and type-safe evaluation.
- **Deep JSON search (`jonq find`)**: search keys and/or scalar values at any depth (substring, smart-case, `-i`/`-s`, `--regex`) across JSON, NDJSON, globs, `.gz`, and stdin, with exact paths and runnable query suggestions.
- **Wide-object exclusion**: `select * except (a, b)` / `select * exclude (a, b)` drops noisy or sensitive fields without listing every remaining column.
- **Everyday query filters & pagination**: `ilike` (case-insensitive `like`), `matches` / `~` (regex), infix `not in` / `not like` / `not ilike` / `not contains` / `not matches` / `not between`, multi-column `sort` / `order by` (`sort city asc, age desc`), and `offset N`.
- **Shaping functions**: `join(arr, sep)`, `split(str, sep)`, `replace(str, old, new)`, `substr(str, start[, len])`, and `default(expr, fallback)`.
- **Interactive REPL dot-commands**: `.schema`, `.profile`, `.find`, `.format`, `.limit`, `.jq`, `.explain`, `.save`, and `.help` inside `jonq -i`.
- **Transparent `.gz` input support**: `.json.gz`, `.ndjson.gz`, and `.jsonl.gz` work directly across queries, inspect, `find`, `profile`, `diff`, `check`, and `run`.
- **JSON workbench commands**: `jonq profile`, `jonq diff`, `jonq check`, and `jonq run`, with `--from` array scoping, glob patterns, and piped stdin (`-`) support.
- **`jonq.yaml` workflows** for named queries (with optional `{{var}}` template placeholders and CLI source overrides) and repeatable contract checks.
- **Contract bootstrapping & JSON Schema export**: `jonq check --init` generates a starter `jonq.yaml` check from a sample payload, and `jonq profile --format json-schema` exports an inferred Draft 2020-12 JSON Schema.
- **Richer contract checks**: `forbid`, `enum`, `pattern`, `ranges` (`--range`), and `unique` assertions alongside `require`, `no_null`, `types`, `min_count`, and `max_count`.
- **Breaking-change drift gating**: `jonq diff --fail-on breaking` and `--ignore` distinguish breaking changes (removed fields, type changes, newly missing/nullable fields) from additive changes.
- **`order by` alias** accepted alongside `sort`.
- **Inspect suggestions** find nested row arrays and show runnable `from` queries. Inspect accepts piped JSON and NDJSON files.

### Changed
- Unified expression and condition parsing into a single token-driven recursive-descent parser (`jonq/expr_parser.py`), removing duplicate regex parsers in `jonq/parser.py` and `jonq/query_parser.py`.
- Direct zero-copy `jq` file execution passes local files straight to `jq` instead of slurping and re-parsing them in Python, and large root-array schema validation short-circuits after the first confirming chunk.
- `--stream` and `--follow` now run through a single persistent `jq --unbuffered` process instead of spawning a new `jq` process per chunk or per line.
- Removed the `aiofiles` runtime dependency in favor of `asyncio.to_thread`.
- Clarified jonq's product positioning and boundaries against raw `jq`, SQL analytics engines, `gron`/`jello`/`dasel`/`yq`, and JSON Schema validators across `README.md` and `docs/source/comparison.rst`.
- The CLI no longer fetches URLs. Save the JSON locally or pipe it into jonq.
- Selecting parent fields alongside unaggregated child values requires an explicit row source. Query independent child arrays separately.
- Streaming reads local root-array JSON incrementally and still checks referenced fields. The CLI stages JSON, JSONL, and raw results on disk until processing succeeds.

### Fixed
- Preserve real `_empty` fields in CSV output.
- Expanding a child array beside a parent field no longer adds an empty row for parents with no children. Indexed lookups tolerate fields that vary between strings and objects.
- Keep nested calculations on the same child row. Count each matching parent once and apply filters before grouping.
- Support calculated group keys and reject root array indices in streaming mode so each chunk cannot return a different row for the same index.
- Mixed-direction multi-column sorts (`sort cnt desc, sum_age asc`) now preserve secondary tie-breaking order cleanly via `group_by(...) | reverse | add // []`.
- Unary minus on identifiers (`-age`) and standalone arithmetic minus (`a - b`) are now tokenized and parsed consistently.
- Nested scalar function calls and expressions inside top-level functions (such as `upper(trim(name))`, `round(price * 1.1)`, and `round(avg(age))`) now compile and validate properly instead of treating their argument as a literal field name.
- `in (...)` lists now split arguments quote-aware so commas inside string literals (such as `city in ('New, York', 'LA')`) no longer break generated jq filters.
- `count(distinct field)` skips missing and null values, matching `count(field)`.
- `from` reports an error when the input has no array at its path. A misspelled path, a path to an object, or `from items` on an array of records returned `[]`. Errors from jonq's own checks print without the jq filter.
- Aggregates compute calculations such as `sum(price * qty)` for each row. They read the calculation as a field name and returned 0. Rows with a missing operand are skipped, and nested aggregates such as `sum(max(x))` report an error.
- `min` and `max` compare text when a column has no numbers. Normalize timestamps to a common UTC format for chronological results.
- With `group by`, `avg`, `min`, and `max` of an array field use every element in the group. They used each row's sum, so `min(scores)` over `[1, 3]` and `[5]` returned 4.
- `count(field)` skips missing and null values. It counted every row, so `count(closed_at)` matched `count(*)`.
- Selected fields no longer overwrite each other. `select id, user.id` returned only the user ID under `id`. A nested field whose name collides now keeps its full path, such as `user.id`, and remaining duplicate names report an error that suggests an alias.
- A filter on a child path such as `tags[] = 'a'` keeps each parent row once when any child value matches. Rows were repeated once per matching value, which inflated counts. `in`, `between`, and numeric comparisons test each value on its own.
- `like` matches the whole value. `like 'Al'` matched `xAl`, `'a%c'` matched nothing, `'%.%'` matched every value, and `'a(b'` stopped jq. `%` can now appear anywhere in a pattern, and null no longer matches `'nu%'`.
- `not` applies only to the condition right after it, so `not a = 1 and b = 1` means `(not a = 1) and b = 1`. It previously negated the whole `and`. `between` ranges and `is null` checks combine with `and`.
- `sum`, `avg`, `min`, and `max` beside row fields read each row's array and now fail on a scalar instead of returning it. For example, `select v, v / sum(v)` returned 1 for every row.
- Preserve `false` and quoted keys in jq queries. Apply filters, sorting, and limits to the intended rows, and compare numeric thresholds against JSON numbers.
- Keep query diagnostics on stderr and suggest repairs using the original input path or stdin. Repairs change field references and preserve literal values. Preserve raw value whitespace and clear stale CSV exports after successful empty queries.
- Read complete jq output, handle subprocess errors, and preserve valid JSON when combining streamed chunks.

## [v0.3.4] - 2026-04-30

### Fixed
- **Query repair suggestions** now handle dotted string literals, sparse arrays, nested leaf matches, quoted special-character keys, `from` queries, expression fields, and selected aliases in `having` clauses.

## [v0.3.3] - 2026-04-30

### Added
- **Query repair suggestions**: unknown fields in selected fields, filters, sorting, grouping, and aggregations now include nearby field matches plus a copy-paste `Try:` command.

## [v0.3.2] - 2026-04-30

### Added
- **Smart Inspect mode**: running `jonq data.json` now shows root shape, readable field types, sample values, and suggested queries without adding new CLI flags.

## [v0.3.1] - 2026-04-29

### Added
- **Raw scalar output**: `-r`, `--raw`, and `--raw-output` print selected scalar values without JSON quotes for shell pipelines.

## [v0.3.0] - 2026-03-22

### Added

#### Output & Display
- **Table output**: `--format table` or `-t` renders results as aligned terminal tables with headers and separators
- **YAML output**: `--format yaml` renders results as YAML (uses pyyaml if available, built-in fallback otherwise)
- **`--explain` mode**: shows parsed query breakdown (fields, conditions, grouping) and the generated jq filter
- **`--time` flag**: prints parse/execute/format timing to stderr
- **Auto-detect stdin**: `curl ... | jonq "select name"` works without needing `-` as source

#### Query Language
- **CASE/WHEN/THEN/ELSE/END**: conditional expressions — `select case when age > 30 then "senior" else "junior" end as level`
- **COALESCE**: null fallback with nested function support — `select coalesce(nickname, name) as display`
- **`||` operator**: SQL-standard string concatenation — `select first || ' ' || last as full_name`
- **IS NULL / IS NOT NULL**: null checks in conditions — `select * if email is not null`
- **Type casting**: `int()`, `float()`, `str()` / `string()`, `type()`
- **Date/time functions**: `todate()`, `fromdate()`, `date()`, `timestamp()` with null-safe execution
- **Utility functions**: `keys()`, `values()`, `trim()`, `ltrim()`, `rtrim()`, `tojson()`, `fromjson()`, `reverse()`, `sort()`, `unique()`, `flatten()`, `not_null()`, `to_entries()`, `from_entries()`

#### Terminal UX
- **Rich REPL**: readline with persistent history (`~/.jonq_history`) and tab completion for field names + keywords
- **`--follow` mode**: stream NDJSON from stdin line-by-line — `tail -f app.log | jonq --follow "select level, msg if level = 'error'"`
- **Shell completions**: `jonq --completions bash|zsh|fish` generates completion scripts

### Changed
- Version bump to 0.3.0
- Unified all function-name-to-jq-builtin mappings into a single `_FUNC_MAP` constant (eliminated 3 duplicate copies)
- Expression-only queries now properly map over array elements instead of wrapping the whole input
- Path-explorer schema preview now shows nested JSON paths like `orders[].price` instead of only shallow field listings
- Reuse bounded sync and async jq worker pools for repeated identical filters
- Main streaming execution path now chunks root-array JSON in memory instead of splitting to temp files
- Repositioned README/package metadata around JSON exploration and extraction

### Fixed
- Null-sensitive functions (`todate`, `tonumber`) are now guarded against null input instead of crashing
- Schema validator recognizes CASE expressions, `||` operator, and `coalesce` — no longer rejects them as unknown fields
- Sync jq runtime errors that only write to `stderr` no longer hang waiting on `stdout`
- Async jq workers are cleaned up with their event loop, preventing leftover subprocess transport warnings
- `--follow` mode skips empty results instead of printing `[]` for non-matching lines

## [v0.2.0] - 2026-03-08

### Added
- **DISTINCT**: `select distinct city` returns unique rows
- **COUNT DISTINCT**: `select count(distinct city) as n`
- **Standalone LIMIT**: `select * limit 10` (independent of sort)
- **IN operator**: `select * if city in ('New York', 'Chicago')`
- **NOT operator**: `select * if not age > 30`
- **LIKE operator**: `select * if name like 'Al%'` (supports `%` wildcard for startswith, endswith, contains)
- **String functions**: `upper()`, `lower()`, `length()`
- **Math functions**: `round()`, `abs()`, `ceil()`, `floor()`
- **Schema preview**: run `jonq data.json` with no query to inspect fields and types
- **Interactive REPL**: `jonq -i data.json` for interactive querying
- **Watch mode**: `--watch` flag to re-run query on file change
- **URL fetch**: `jonq https://api.example.com/data "select id"`
- **Multi-file glob**: `jonq 'logs/*.json' "select *"`
- **Auto-detect NDJSON**: no flag needed for newline-delimited JSON
- **Fuzzy field suggestions**: typo correction with Levenshtein distance
- **Colorized output**: syntax-highlighted JSON when outputting to terminal
- **`python -m jonq`**: added `__main__.py` entry point
- **Constants module**: centralized all magic numbers and ANSI codes

### Fixed
- Dynamic HAVING field mappings instead of hardcoded alias dict
- Removed inline jq comments (`# sum`) from generated filters
- `from` clause now correctly iterates arrays (`.path[]` instead of `.path`)
- Schema validator recognizes `sort`, `distinct`, `as`, arithmetic operators
- Schema validator skips validation when `from` clause is used
- Logging level changed from INFO to WARNING (no more filter spam)

### Changed
- Version bump to 0.2.0
- Replaced all star imports with explicit imports
- Replaced all hardcoded ANSI codes with `_Colors` class
- Replaced all magic numbers with named constants
- Removed dead code: `handle_error`, `extract_value_from_quotes`, `_AGG_FUNCTIONS`, `parse_condition` (jq_filter.py), `use_fast` parameter
- Executor raises `ValueError` instead of `RuntimeError` for jq errors
- Updated all Sphinx docs, README, and SYNTAX.md

## [v0.1.1] - 2025-08-22

### Added

- NDJSON input mode: --ndjson (supports - stdin). Lines are wrapped into a JSON array for querying. Currently incompatible with `--stream`.. prints a friendly message if combined

### Fixed

- Properly await aclose()/close() to eliminate RuntimeWarning: coroutine ... was never awaited etc etc.
- Schema validation now allows nested paths (e.g., items[].price) by validating only the top level head
- Better handling of comparisons (`== != >= <= > <`), numbers (ints/floats), and `contains`

### Changed

- CSV pipeline. Convert JSON -> CSV before applying `--limit`
- Pretty printing applies only to JSON output

## [v0.1.0] - 2025-06-22

### Added
- Concurrent chunk processing for 2-5x performance improvement on large files
- Prevents freezing on large datasets
- New `run_jq_async()` and `run_jq_streaming_async()` functions for concurrent processing
- Streaming mode now processes chunks in parallel

### Improved  
- Tool remains responsive during large file processing

### Technical
- Added `aiofiles` dependency for async file operations
- Internal async architecture for streaming operations

## [v0.0.1]  
- Prototype implementation
- Initial public release
- SQL-like query syntax for JSON files
- Support for field selection, filtering, sorting, and limiting results
- Support for aggregation functions (sum, avg, count, max, min)
- Support for nested JSON traversal with dot notation
- Support for array indexing with [n] syntax
- Support for complex boolean expressions with AND, OR, and parentheses
- Support for grouping and aggregation with GROUP BY
- Support for handling special characters in field names
- Comprehensive test suite
