Usage
======

Overview
---------

``jonq`` is a command-line tool for exploring, extracting, and reshaping JSON with readable jq-powered queries. It is designed for JSON-native terminal workflows: inspect a payload, select the fields you need, filter rows, reshape nested arrays, and hand the result to the next shell command or script.

Basic Command Structure
~~~~~~~~~~~~~~~~~~~~~~~~

Run ``jonq`` with the following syntax:

.. code-block:: bash

   jonq <path/to/json_file> "<query>" [options]
   jonq find [path/to/json_file] "<pattern>"
   jonq profile <path/to/json_file>
   jonq diff <old.json> <new.json>
   jonq check [check_name|path/to/json_file]
   jonq run <query_name>

**Available Options:**

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Option
     - Description
   * - ``--format, -f``
     - Output format: ``json`` (default), ``jsonl``, ``csv``, ``table``, ``yaml``
   * - ``-t, --table``
     - Shorthand for ``--format table``
   * - ``-r, --raw, --raw-output``
     - Print scalar values without JSON quoting
   * - ``--stream, -s``
     - Process row-wise root-array queries in chunks
   * - ``--ndjson``
     - Force NDJSON mode (auto-detected by default)
   * - ``--follow``
     - Stream NDJSON from stdin line-by-line
   * - ``--limit, -n N``
     - Limit rows post-query
   * - ``--out, -o PATH``
     - Write output to file
   * - ``--jq``
     - Print generated jq filter and exit
   * - ``--explain``
     - Show parsed query breakdown and generated jq filter
   * - ``--time``
     - Print execution timing to stderr
   * - ``--pretty, -p``
     - Pretty-print JSON output
   * - ``--watch, -w``
     - Re-run query when file changes
   * - ``--no-color``
     - Disable colorized output
   * - ``--completions SHELL``
     - Print shell completion script (``bash``, ``zsh``, ``fish``)
   * - ``--version``
     - Show the installed jonq version
   * - ``-i <file>``
     - Interactive query mode (REPL) with tab completion
   * - ``-h, --help``
     - Show help message

**Quick Example:**

.. code-block:: bash

   jonq users.json "select name, age if age > 30"

This command selects the ``name`` and ``age`` fields from ``users.json`` where the ``age`` is greater than 30.

Query Syntax Breakdown
-----------------------

The ``jonq`` query syntax mirrors SQL but is tailored for JSON. Here's the full structure:

.. code-block:: sql

   select [distinct] <fields> | select * except (<fields>) [from <path>] [if|where <condition>] [group by <fields> [having <condition>]] [sort|order by <field> [asc|desc], ...] [limit N] [offset M]

- **``<fields>``**: Fields to select (e.g., ``name``, ``age``), including aliases, expressions, or aggregations.
- **``distinct``**: Optional keyword to return only unique rows.
- **``from <path>``**: Optional path to query a specific part of the JSON (for example, ``from products`` or ``from [].orders``).
- **``if <condition>`` / ``where <condition>``**: Optional filter (e.g., ``age > 30``).
- **``group by <fields>``**: Optional grouping (e.g., ``group by city``).
- **``having <condition>``**: Optional filter on grouped results (e.g., ``having count > 2``).
- **``sort <field>`` / ``order by <field>``**: Optional sorting field (e.g., ``sort age`` or ``order by age``).
- **``asc|desc``**: Optional sort direction (default: ``asc``).
- **``limit N``**: Optional number of results (e.g., ``limit 5``).

Field Selection
----------------

You can select specific fields, all fields, or even compute new values from your JSON data.

Selecting Fields
~~~~~~~~~~~~~~~~~

- **All Fields (``*``) and Exclusions (``except``):**

  .. code-block:: bash

     jonq data.json "select *"
     jonq data.json "select * except (secret, metadata.internal)"

  Retrieves all top-level fields, optionally dropping noisy or sensitive keys.

- **Specific Fields:**

  .. code-block:: bash

     jonq data.json "select name, age"

  Returns only ``name`` and ``age`` from each object.

- **Nested Fields (Using Dot Notation):**

  .. code-block:: bash

     jonq data.json "select profile.age, profile.address.city"

  Accesses nested fields like ``age`` inside ``profile`` and ``city`` inside ``address``.

- **Array Elements (Using Brackets):**

  .. code-block:: bash

     jonq data.json "select orders[0].item"

  Retrieves the ``item`` from the first element of the ``orders`` array.

- **Fields with Spaces or Special Characters (Quotes):**

  .. code-block:: bash

     jonq data.json "select 'first name', \"last-name\""

  Use single or double quotes for field names with spaces or special characters.

DISTINCT
~~~~~~~~~

Return only unique rows:

.. code-block:: bash

   jonq data.json "select distinct city"
   jonq data.json "select distinct name, city"

Aliases
~~~~~~~~

Rename fields in the output using ``as``:

.. code-block:: bash

   jonq data.json "select name as full_name, age as years"

**Output Example:**

.. code-block:: json

   [
     {"full_name": "Alice", "years": 30},
     {"full_name": "Bob", "years": 25}
   ]

Arithmetic Expressions
~~~~~~~~~~~~~~~~~~~~~~~

Perform calculations within the ``select`` clause:

.. code-block:: bash

   jonq data.json "select name, age + 10 as age_plus_10, price * 2 as doubled_price"

String Functions
~~~~~~~~~~~~~~~~~

Transform string values with built-in functions:

.. code-block:: bash

   jonq data.json "select upper(name) as name_upper"     # ALICE, BOB, ...
   jonq data.json "select lower(city) as city_lower"     # new york, ...
   jonq data.json "select length(name) as name_len"      # 5, 3, ...
   jonq data.json "select join(tags, ', ') as tags"      # array -> string
   jonq data.json "select split(email, '@') as parts"    # string -> array
   jonq data.json "select replace(url, 'https://', '') as path"
   jonq data.json "select substr(created_at, 0, 10) as day"

Math Functions
~~~~~~~~~~~~~~~

Apply math functions to numeric values:

.. code-block:: bash

   jonq data.json "select round(price) as price_rounded"
   jonq data.json "select abs(balance) as abs_balance"
   jonq data.json "select ceil(score) as score_ceil"
   jonq data.json "select floor(score) as score_floor"

Type Casting
~~~~~~~~~~~~~

Convert between types:

.. code-block:: bash

   jonq data.json "select int(price) as price"        # string -> integer
   jonq data.json "select float(amount) as amount"     # string -> float
   jonq data.json "select str(code) as code"           # number -> string
   jonq data.json "select type(value) as t"            # get type name

Date/Time Functions
~~~~~~~~~~~~~~~~~~~~

Convert between epoch timestamps and ISO dates:

.. code-block:: bash

   jonq data.json "select todate(timestamp) as date"   # epoch -> ISO date
   jonq data.json "select date(created_at) as d"       # alias for todate
   jonq data.json "select fromdate(iso_date) as epoch"  # ISO -> epoch

Null-safe: returns ``null`` instead of crashing on null input.

CASE/WHEN Expressions
~~~~~~~~~~~~~~~~~~~~~~

Conditional logic inline in queries:

.. code-block:: bash

   jonq data.json "select name, case when age > 30 then 'senior' when age > 25 then 'mid' else 'junior' end as level"

Must include at least one ``WHEN ... THEN ...``, optional ``ELSE``, and close with ``END``.

COALESCE
~~~~~~~~~

Return the first non-null value. A missing field counts as null, and ``false`` is preserved.

.. code-block:: bash

   jonq data.json "select coalesce(nickname, name) as display"
   jonq data.json "select coalesce(todate(ts), 'unknown') as date"

String Concatenation
~~~~~~~~~~~~~~~~~~~~~

Use ``||`` (SQL standard) or ``+``:

.. code-block:: bash

   jonq data.json "select first || ' ' || last as full_name"
   jonq data.json "select name + ' (' + city + ')' as label"

IS NULL / IS NOT NULL
~~~~~~~~~~~~~~~~~~~~~~

Check for null values in conditions:

.. code-block:: bash

   jonq data.json "select name if email is not null"
   jonq data.json "select * if nickname is null"

FROM Clause
------------

The ``FROM`` clause lets you target a specific part of the JSON structure, such as a nested array.

- **Basic Usage:**

  .. code-block:: bash

     jonq catalog.json "select type, name from products"

  Queries the ``products`` array within the JSON.

- **With Filtering:**

  .. code-block:: bash

     jonq data.json "select order_id, price from [].orders if price > 800"

  Filters ``orders`` where ``price`` exceeds 800.

For a root array, use ``from []`` when returning a parent field alongside
values from one child array, as in ``select name, orders[].item from []``.
Each order produces a row. A parent with no orders produces no rows.
An order with a missing ``item`` produces a null value for that column.
Filters in that projection refer to the parent. Choose ``from [].orders`` to
filter by order fields. Query independent child arrays separately.

Filtering with Conditions
--------------------------

The ``if`` clause filters data based on conditions using comparison and logical operators. ``where`` is accepted as an alias.

Basic Filtering
~~~~~~~~~~~~~~~~

- **Comparison Operators:** ``=``, ``==``, ``!=``, ``>``, ``<``, ``>=``, ``<=``

  .. code-block:: bash

     jonq data.json "select name, age if age >= 30"

  In an ordered comparison (``>``, ``<``, ``>=``, ``<=``), a numeric
  literal requires the other operand to be a JSON number. The example skips
  strings such as ``"35"``, nulls, and missing ages.

- **String Equality:**

  .. code-block:: bash

     jonq data.json "select name if city = 'New York'"

- **Functions and Expressions in Filters:**

  .. code-block:: bash

     jonq data.json "select name where upper(trim(city)) = 'NEW YORK'"
     jonq data.json "select name where length(tags) > 1 and price * qty >= 100"
     jonq data.json "select name where coalesce(retries, 0) >= 3"

  Scalar functions and arithmetic inside ``if`` / ``where`` are null- and
  type-safe (missing, ``null``, non-numeric, or divide-by-zero operands evaluate
  to ``null`` without crashing). Cross-row aggregates belong in ``having``.

Logical Operators
~~~~~~~~~~~~~~~~~~

Combine conditions with ``and``, ``or``, and parentheses:

- **Multiple Conditions:**

  .. code-block:: bash

     jonq data.json "select name if age > 25 and city = 'Chicago'"

- **With ``or``:**

  .. code-block:: bash

     jonq data.json "select name if age > 30 or city = 'Los Angeles'"

- **Complex Logic:**

  .. code-block:: bash

     jonq data.json "select name if (age > 30 and city = 'Chicago') or profile.active = true"

Advanced Operators
~~~~~~~~~~~~~~~~~~~

- **IN / NOT IN (Set membership):**

  .. code-block:: bash

     jonq data.json "select * if city in ('New York', 'Chicago', 'Los Angeles')"
     jonq data.json "select * where status not in ('draft', 'deleted')"

  Matches values in (or absent from) the given set.

- **NOT (Logical negation):**

  .. code-block:: bash

     jonq data.json "select * if not age > 30"

  Negates the condition.

- **LIKE / ILIKE / MATCHES (Pattern and regex matching):**

  .. code-block:: bash

     jonq data.json "select * if name like 'Al%'"            # case-sensitive starts with "Al"
     jonq data.json "select * if name ilike '%alice%'"       # case-insensitive contains "alice"
     jonq data.json "select * if email not like '%@test.com'"
     jonq data.json "select * if message matches 'timeout|50[0-9]'"
     jonq data.json "select * if message ~ '^ERR-'"

  ``like`` and ``ilike`` match the whole value with ``%`` standing for any
  characters. ``matches`` (or ``~``) evaluates a regular expression.

- **BETWEEN (Numeric Ranges):**

  .. code-block:: bash

     jonq data.json "select item, price from [].orders if price between 700 and 1000"

  Matches values inclusively between 700 and 1000.

- **CONTAINS (String Search):**

  .. code-block:: bash

     jonq data.json "select item from [].orders if item contains 'book'"

  Returns items with "book" in the string.

Sorting and Limiting
--------------------

Control the order and number of results.

- **Sort Ascending:**

  .. code-block:: bash

     jonq data.json "select name, age sort age"

- **Sort Descending:**

  .. code-block:: bash

     jonq data.json "select name, age sort age desc"

- **Inline Limit (after sort):**

  .. code-block:: bash

     jonq data.json "select name, age sort age desc 3"

  Returns the top 3 results sorted by ``age`` descending.

- **Multi-column Sort & Offset:**

  .. code-block:: bash

     jonq data.json "select name, city, age sort city asc, age desc limit 10 offset 5"
     jonq data.json "select name, age order by age desc offset 2"

- **Standalone Limit:**

  .. code-block:: bash

     jonq data.json "select * limit 5"
     jonq data.json "select name, age if age > 25 limit 10"
     jonq data.json "select city, count(*) as cnt group by city limit 3"

  Can be used anywhere after the main query, independent of sorting.

Aggregation Functions
----------------------

Summarize data with built-in functions: ``sum``, ``avg``, ``count``, ``max``, ``min``.

Use ``select sum(price * qty) as total from [].orders`` for a total across
orders. An order with a missing or null operand contributes no value.
For a total per parent, use ``select id, sum(orders[].price) as total``.

``count(*)`` counts rows. ``count(field)`` and ``count(distinct field)``
skip null and missing values. Zero and false are distinct values.

- **Sum:**

  .. code-block:: bash

     jonq data.json "select sum(age) as total_age"

- **Average:**

  .. code-block:: bash

     jonq data.json "select avg(price) as average_price from [].orders"

- **Count:**

  .. code-block:: bash

     jonq data.json "select count(*) as total_users"

- **Count Distinct:**

  .. code-block:: bash

     jonq data.json "select count(distinct city) as unique_cities"

- **Maximum:**

  .. code-block:: bash

     jonq data.json "select max(age) as oldest"

- **Minimum:**

  .. code-block:: bash

     jonq data.json "select min(age) as youngest"

Combining Aggregations
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   jonq data.json "select sum(price) as total, avg(price) as avg_price from [].orders"

Grouping Data
--------------

Use ``group by`` to aggregate data by categories.

- **Simple Grouping:**

  .. code-block:: bash

     jonq data.json "select city, count(*) as user_count group by city"

- **Multiple Fields:**

  .. code-block:: bash

     jonq data.json "select city, country, avg(age) as avg_age group by city, country"

Having Clause
-------------

Filter grouped results with ``having``:

- **Basic Example:**

  .. code-block:: bash

     jonq data.json "select city, count(*) as cnt group by city having cnt > 2"

- **With Aggregation:**

  .. code-block:: bash

     jonq data.json "select city, avg(age) as avg_age group by city having avg_age >= 30"

- **Complex Conditions:**

  .. code-block:: bash

     jonq data.json "select city, count(*) as cnt, avg(age) as avg_age group by city having cnt > 1 and avg_age > 25"

Output Formats
---------------

Choose how results are displayed:

- **JSON (Default):**

  .. code-block:: bash

      jonq data.json "select name, age"

- **Table:**

  .. code-block:: bash

      jonq data.json "select name, age" -t
      jonq data.json "select name, age" --format table

  Renders aligned columns with headers and separators.

- **CSV:**

  .. code-block:: bash

      jonq data.json "select name, age" --format csv

- **JSONL:**

  .. code-block:: bash

      jonq data.json "select name, age" --format jsonl

- **YAML:**

  .. code-block:: bash

      jonq data.json "select name, age" --format yaml

  Uses ``pyyaml`` if installed, built-in fallback otherwise.

- **Raw scalar values:**

  .. code-block:: bash

      jonq data.json "select name" -r

  Prints one selected value per line, without JSON string quotes. Multi-field
  rows remain compact JSON objects, one per line.

Smart Inspect
--------------

Run ``jonq`` with just a file (no query) to inspect the root shape, fields, sample values, and suggested queries before writing a query:

.. code-block:: bash

   jonq data.json

This shows root type information, nested fields with inferred types, a truncated sample object, and copy-paste query suggestions based on the fields found in the data.

Profile, Diff, And Check
-------------------------

Use ``profile`` when you need a fuller contract-oriented view of a payload. Pass
``--from`` to profile a nested array, or pipe JSON/NDJSON via stdin:

.. code-block:: bash

   jonq profile response.json --from users
   cat response.json | jonq profile --from users

The profile shows each discovered path, inferred types, how many records contain
that path, how many records contain ``null``, how many records are missing it,
and a sample value. Export structured JSON or an inferred Draft 2020-12 JSON
Schema when another tool or CI job needs to consume it:

.. code-block:: bash

   jonq profile response.json --from users --format json
   jonq profile response.json --from users --format json-schema

Compare two payload shapes with ``diff``. Use ``--ignore`` to skip volatile
fields and ``--fail-on breaking`` in CI to fail only on breaking changes
(removed fields, type changes, or fields becoming optional/nullable) while
allowing additive fields:

.. code-block:: bash

   jonq diff old-response.json new-response.json --from users
   jonq diff old-response.json new-response.json --from users --ignore request_id --fail-on breaking
   jonq diff old-response.json new-response.json --fail-on-change

Bootstrap a starter ``jonq.yaml`` check contract directly from a golden sample:

.. code-block:: bash

   jonq check --init response.json --from users > jonq.yaml

Run quick inline checks from flags:

.. code-block:: bash

   jonq check response.json --from users \
     --require id,email,status \
     --forbid password \
     --type id:number \
     --type email:string \
     --no-null id,email \
     --enum status:active|pending|disabled \
     --pattern email:'^[^@]+@[^@]+$' \
     --range age:0..150 \
     --unique id \
     --min-count 1

For repeatable workflows, save named queries (with optional ``{{var}}``
placeholders) and checks in ``jonq.yaml``:

.. code-block:: yaml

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

Then run the saved workflow (with optional source overrides and variables):

.. code-block:: bash

   jonq run users_by_status --var status=active
   jonq run users_by_status prod-response.json --var status=active
   jonq check user_contract
   jonq check --all

Interactive REPL
-----------------

Launch an interactive session with tab completion and persistent history:

.. code-block:: bash

   jonq -i data.json

.. code-block:: text

   jonq interactive mode - querying data.json
   Type a query, or 'quit' to exit. Tab completes field names.

   jonq> select name, age
   [{"name":"Alice","age":30},{"name":"Bob","age":25}]
   jonq> select * if age > 28
   [{"id":1,"name":"Alice","age":30,"city":"New York"}]
   jonq> quit

Features: tab completion for field names + keywords + dot-commands, persistent history (``~/.jonq_history``), up/down arrow recall, and interactive dot-commands (``.schema``, ``.profile [FROM]``, ``.find <pattern>``, ``.format <fmt>``, ``.limit <N|off>``, ``.jq``, ``.explain``, ``.save <path>``, ``.help``).

Watch Mode
-----------

Re-run a query automatically whenever the file changes:

.. code-block:: bash

   jonq data.json "select name, age" --watch

Multiple Input Sources
-----------------------

**Compressed (.gz) Files:**

Gzipped ``.json.gz``, ``.ndjson.gz``, and ``.jsonl.gz`` files are decompressed
automatically across queries, inspect, ``find``, ``profile``, ``diff``,
``check``, and ``run``:

.. code-block:: bash

   jonq logs.ndjson.gz "select ts, level, message where level = 'error'" -t

**Multi-File Glob:**

.. code-block:: bash

   jonq 'logs/*.json' "select * if level = 'error'"

**Stdin**

Omit the query to inspect piped JSON. Supply a query to filter or reshape the data.

.. code-block:: bash

   cat data.json | jonq
   cat data.json | jonq "select name, age where age > 25"
   cat data.json | jonq - "select name, age"

Follow Mode
------------

Stream NDJSON from stdin line-by-line, applying the query to each object:

.. code-block:: bash

   tail -f app.log | jonq --follow "select level, message if level = 'error'" -t

Non-matching lines are silently skipped. Combine with ``-t`` for table output or ``-f yaml`` for YAML.

Shell Completions
------------------

Generate completion scripts for your shell:

.. code-block:: bash

   # Bash
   eval "$(jonq --completions bash)"

   # Zsh
   eval "$(jonq --completions zsh)"

   # Fish
   jonq --completions fish > ~/.config/fish/completions/jonq.fish

NDJSON Input
------------

Inspect or query files ending in ``.ndjson`` or ``.jsonl`` directly. Use
``--ndjson`` to select the format explicitly on stdin or for a file with a
different extension.

.. code-block:: bash

   jonq data.ndjson
   jonq data.ndjson "select name, age if age > 25"
   cat data.ndjson | jonq --ndjson "select name, age if age > 25"

Use ``--follow`` for a row-wise NDJSON stream. The ``--stream`` flag requires
a root-array JSON file.

Query Repair Suggestions
-------------------------

When you mistype a field name, jonq suggests similar fields and a copy-paste
repair command. This works across selected fields, filters, sorting, grouping,
and aggregations. Repairs preserve quoted values and change field references.

.. code-block:: text

   $ jonq users.json "select name where cty = 'Chicago'"
   Error: Unknown field(s): cty
   Did you mean: cty -> city?
   Available fields: id, name, age, city
   Try: jonq users.json "select name where city = 'Chicago'"

If the input came from a pipe, pass the same data to the suggested command and
keep any input flags such as ``--ndjson``.

Colorized Output
-----------------

When outputting to a terminal, jonq auto-pretty-prints and colorizes JSON output with syntax highlighting. Pipe to a file or use ``--no-color`` to disable.

Handling Large Files
---------------------

For big JSON files, use streaming mode:

.. code-block:: bash

   jonq large_data.json "select name, age" --stream

- **Requirement:** Use a local JSON file with an array at the root.
- **Input:** Reads the array incrementally, including during field validation. An individual large record can still use substantial memory.
- **Output:** JSON, JSONL, and raw CLI results are staged on disk until processing succeeds. CSV, table, and YAML output are assembled in memory.
- **Scope:** Streaming supports row-wise queries only. It rejects aggregations, ``group by``, ``sort``, ``distinct``, and ``limit`` because those need the full input.
- **Indices:** Use batch mode for a root index such as ``from [1].orders``. Streaming supports an index within each row, such as ``from [].orders[0].items``.

Tips and Tricks
----------------

Debugging Queries
~~~~~~~~~~~~~~~~~~

- **Test Small:** Start with a simple ``select *`` to verify the JSON structure.
- **Use Smart Inspect:** Run ``jonq data.json`` (no query) to inspect nested fields, types, samples, and suggested queries.
- **See the jq filter:** Use ``--jq`` to see the generated jq filter, or ``--explain`` for a full breakdown.
- **Quote Strings:** Always quote string literals in conditions (e.g., ``'New York'``).

Optimizing Performance
~~~~~~~~~~~~~~~~~~~~~~~

- **Use FROM:** Narrow down the data with ``from`` to avoid processing unnecessary parts.
- **Limit Early:** Apply ``limit`` or strict ``if`` conditions to reduce output size.
- **Stream Row-wise Queries:** Use ``--stream`` for large root-array JSON files when the query can be evaluated one row at a time.

Working with Arrays
~~~~~~~~~~~~~~~~~~~~

- **Unpack Arrays:** Use ``from [].path`` to query array elements directly.
- **Index Safely:** Check array lengths in your data to avoid out-of-bounds errors.

Handling Nulls
~~~~~~~~~~~~~~~

- **Filter Nulls:** Use ``if field is not null`` or ``if field != null`` to exclude missing values.
- **Default Values:** Use ``coalesce(field, default)`` to provide fallback values.
- **Null-safe functions:** Date/time and type casting functions return ``null`` on null input instead of crashing.

Known Limitations
------------------

- **Performance with Very Large Files**: Processing JSON files exceeding 100MB may still be slow, even with streaming.
- **Streaming Scope**: ``--stream`` is intentionally limited to row-wise queries; use normal mode for global operations.
- **Advanced jq Features**: Some complex ``jq`` functionalities (e.g., recursive descent or custom filters) are not exposed through ``jonq``'s readable query syntax.
- **Joins**: ``jonq`` does not support joining data across multiple JSON files.
- **Custom Functions**: Users cannot define custom functions within queries.
- **Window Functions**: Not supported; use an analytical query engine for analytical queries.
