Comparison & Product Positioning
=================================

Where jonq Stands as a Product
------------------------------

``jonq`` is a **local JSON & CI workbench powered by readable jq**. It occupies the practical middle ground between raw ``jq`` one-liners and heavyweight database or formal schema-validation stacks.

.. important::

   Use ``jonq`` whenever your job is to **inspect** an unfamiliar JSON/NDJSON payload, **query and reshape** nested records, **profile** real field coverage, **diff** breaking shape drift, or **check** payload contracts in CI.
   Once the job becomes multi-table joins, window functions, Parquet analytics, or formal JSON Schema Draft 2020-12 spec validation with ``$ref``/``oneOf``, move to a tool built for that job.

Core Workflow
~~~~~~~~~~~~~

``jonq`` connects five everyday JSON tasks in one small CLI:

1. **Inspect & find**: ``jonq response.json`` (shape, samples, suggestions) and ``jonq find response.json "timeout"`` (locate any key or value at any nesting depth with runnable query suggestions).
2. **Query & reshape**: ``jonq response.json "select id, email from users where active = true" -t`` — readable SQL-like queries compiled to safe ``jq``, exported to JSON, JSONL, CSV, table, YAML, or raw lines.
3. **Profile**: ``jonq profile response.json --from users`` — full presence, nullability, missing counts, type conflicts, or inferred JSON Schema (``--format json-schema``).
4. **Diff**: ``jonq diff old.json new.json --from users --fail-on breaking`` — catch removed fields, type changes, and newly optional/nullable fields in CI without failing on additive changes.
5. **Check & reuse**: ``jonq check --init response.json --from users > jonq.yaml`` followed by ``jonq check --all`` and ``jonq run <query> --var ...`` for repeatable terminal and CI workflows.

Product Boundaries & Non-Goals
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Keeping strict boundaries is intentional — it keeps ``jonq`` fast, predictable, and easy to trust:

- **Local & piped inputs only**: ``jonq`` reads local JSON/NDJSON/``.gz`` files, globs, and stdin (``curl ... | jonq``). It is not a network client.
- **No lock-in**: ``--jq`` and ``--explain`` always print the exact generated ``jq`` filter so you can debug, learn, or graduate directly to raw ``jq``.
- **Not a database or ETL engine**: no joins, window functions, CTEs, persistent catalogs, or external connectors.
- **General-purpose JSON tool**: not a domain-specific security or log scanner.

How jonq Compares to Neighboring Tools
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 22 38 40

   * - Tool
     - Best used for
     - Where ``jonq`` stands instead
   * - **Raw jq**
     - Arbitrary Turing-complete JSON programs, custom recursive transforms, jq modules, or when you already know the exact filter
     - Readable ``select`` / ``from`` / ``where`` syntax with safe numeric comparisons, ``false``-preserving ``coalesce``, typo repair, table/CSV/YAML output, and ``--jq``/``--explain`` to drop down to raw ``jq`` anytime
   * - **DuckDB / SQLite / analytics engines**
     - Multi-table joins, window functions, Parquet, repeated analytical queries over large datasets
     - Instant shell exploration, nested JSON reshaping, and CI payload shape contracts with zero database or schema setup
   * - **gron / jello / dasel / yq**
     - Grep-friendly path flattening (``gron``), Python expressions in the shell (``jello``), or multi-format config editing (``dasel`` / ``yq``)
     - One cohesive JSON/NDJSON workflow combining smart inspection, SQL-like extraction, breaking-drift ``diff``, and declarative ``jonq.yaml`` contract checks
   * - **JSON Schema validators (ajv, check-jsonschema)**
     - Formal Draft 2020-12 schema enforcement with ``$ref``, ``oneOf``/``anyOf``, custom formats, and shared schema registries
     - Fast human-readable contracts inferred from real payloads (``check --init``), breaking-drift checks (``diff --fail-on breaking``), practical rules (``require``, ``forbid``, ``types``, ``enum``, ``pattern``, ``ranges``, ``unique``), plus ``profile --format json-schema`` export when you need a JSON Schema file

jonq vs raw jq
---------------

The examples query the same array and produce equivalent results. Jonq
checks that values compared with numeric thresholds are JSON numbers.
Its ``coalesce`` uses the first non-null value and preserves ``false``.
The corresponding jq filters include those checks explicitly.

.. code-block:: bash

   cat > data.json <<'JSON'
   [
     {"name":"Alice","first":"Alice","last":"Ng","age":35,"city":"NY",
      "nickname":false,"email":"alice@example.com","price":"12.5","ts":1700000000},
     {"name":"Bob","first":"Bob","last":"Lee","age":"35","city":"LA",
      "nickname":null,"email":null,"price":null,"ts":null}
   ]
   JSON

.. list-table::
   :header-rows: 1
   :widths: 25 35 40

   * - Task
     - Raw **jq** filter
     - **jonq** one-liner
   * - Select fields
     - ``jq 'map({name, age})' data.json``
     - ``jonq data.json "select name, age"``
   * - Filter rows
     - ``jq 'map(select((.age | type) == "number" and .age > 30) | {name, age})' data.json``
     - ``jonq data.json "select name, age where age > 30"``
   * - Sort + limit
     - ``jq 'sort_by(.age) | reverse | .[:2] | map({name, age})' data.json``
     - ``jonq data.json "select name, age sort age desc limit 2"``
   * - Standalone limit
     - ``jq '.[0:5]' data.json``
     - ``jonq data.json "select * limit 5"``
   * - Distinct values
     - ``jq 'map({city}) | unique' data.json``
     - ``jonq data.json "select distinct city"``
   * - IN filter
     - ``jq 'map(select(.city == "NY" or .city == "LA"))' data.json``
     - ``jonq data.json "select * if city in ('NY', 'LA')"``
   * - NOT filter
     - ``jq 'map(select(((.age | type) == "number" and .age > 30) | not))' data.json``
     - ``jonq data.json "select * if not age > 30"``
   * - LIKE filter
     - ``jq 'map(select(.name | tostring | startswith("Al")))' data.json``
     - ``jonq data.json "select * if name like 'Al%'"``
   * - Uppercase
     - ``jq 'map({name: (.name | ascii_upcase)})' data.json``
     - ``jonq data.json "select upper(name) as name"``
   * - Group & count
     - ``jq 'group_by(.city) | map({city: .[0].city, count: length})' data.json``
     - ``jonq data.json "select city, count(*) as count group by city"``
   * - CASE/WHEN
     - ``jq 'map({level: (if (.age | type) == "number" and .age > 30 then "senior" else "junior" end)})' data.json``
     - ``jonq data.json "select case when age > 30 then 'senior' else 'junior' end as level"``
   * - COALESCE
     - ``jq 'map({display: first(((.nickname, .name) | select(. != null)), null)})' data.json``
     - ``jonq data.json "select coalesce(nickname, name) as display"``
   * - IS NULL
     - ``jq 'map(select(.email != null))' data.json``
     - ``jonq data.json "select * if email is not null"``
   * - String concat
     - ``jq 'map({full: (.first + " " + .last)})' data.json``
     - ``jonq data.json "select first || ' ' || last as full"``
   * - Type cast
     - ``jq 'map({p: (.price | if . == null then null else tonumber end)})' data.json``
     - ``jonq data.json "select float(price) as p"``
   * - Date convert
     - ``jq 'map({d: (.ts | if . == null then null else todate end)})' data.json``
     - ``jonq data.json "select todate(ts) as d"``
   * - Tabular output
     - ``jq -r '(["name", "age"], (.[] | [.name, .age])) | @tsv' data.json`` (TSV)
     - ``jonq data.json "select name, age" -t``
