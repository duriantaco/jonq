Welcome to jonq's documentation!
================================

.. image:: https://img.shields.io/pypi/v/jonq.svg
   :target: https://pypi.org/project/jonq/
   :alt: PyPI Version

.. image:: https://img.shields.io/badge/Skylos-A%2B%20%28100%29-brightgreen
   :target: https://github.com/duriantaco/skylos
   :alt: Skylos Grade

jonq is a **local JSON & CI workbench powered by readable jq**. It connects five everyday terminal workflows in one small CLI: inspect unfamiliar payloads, query and reshape nested JSON or NDJSON, profile field coverage, diff breaking shape drift, and enforce payload contracts in CI.

.. important::

   **Where jonq stands:** ``jonq`` sits between raw ``jq`` and heavyweight SQL or formal schema-validation stacks. It is not a database, ETL system, network client, or full ``jq`` replacement — ``--jq`` and ``--explain`` always let you drop straight into raw ``jq``. See :doc:`comparison` for the full positioning guide.

Key Features
-------------

- **Readable jq syntax**: ``select name, age if age > 30`` (accepts ``where`` and ``order by`` aliases, multi-column sorting, ``offset``, and ``select * except (...)``)
- **DISTINCT, LIMIT, OFFSET, IN/NOT IN, NOT, LIKE/ILIKE, MATCHES (~), IS NULL** operators
- **CASE/WHEN**: conditional expressions inline
- **COALESCE / DEFAULT**: null fallback with nested function support
- **String concat**: ``||`` or ``+`` for concatenation
- **Composable shaping functions**: ``upper``, ``lower``, ``length``, ``trim``, ``split``, ``join``, ``replace``, ``substr``, ``round``, ``abs``, ``ceil``, ``floor`` (nestable and combinable with arithmetic or aggregates like ``round(avg(age))``)
- **Type casting**: ``int``, ``float``, ``str``, ``type``
- **Date/time**: ``todate``, ``fromdate``, ``date``
- **Aggregations**: ``sum``, ``avg``, ``min``, ``max``, ``count``, ``count(distinct ...)``
- **GROUP BY** with **HAVING**
- **Table output**: ``-t`` for aligned terminal tables
- **JSONL / YAML output**: ``--format jsonl`` and ``--format yaml``
- **Raw scalar output**: ``-r`` for unquoted values in shell pipelines
- **Deep JSON search**: ``jonq find data.json "timeout"`` to locate keys or values at any depth and suggest runnable queries
- **Smart Inspect**: run ``jonq data.json`` to see fields, samples, and suggested queries
- **Profile & JSON Schema export**: ``jonq profile data.json [--from PATH] [-f text|json|json-schema]`` for presence, nulls, missing counts, and type conflicts
- **Drift & breaking-change diff**: ``jonq diff old.json new.json [--from PATH] [--ignore FIELDS] [--fail-on breaking|change]``
- **Contract checks & bootstrapping**: ``jonq check`` with ``--init``, inline flags, or ``jonq.yaml`` rules (``require``, ``forbid``, ``no_null``, ``types``, ``enum``, ``pattern``, ``ranges``, ``unique``, ``min_count``, ``max_count``)
- **Reusable named queries**: ``jonq run NAME [SOURCE] [--var KEY=VAL]`` from ``jonq.yaml``
- **Interactive REPL**: ``jonq -i data.json`` with tab completion, history, and dot-commands (``.schema``, ``.profile``, ``.find``, ``.format``, ``.limit``, ``.jq``, ``.explain``, ``.save``)
- **Follow mode**: ``--follow`` streams NDJSON through a persistent ``jq --unbuffered`` process
- **Streaming mode**: ``--stream`` for row-wise root-array queries
- **Watch mode**: ``--watch`` to re-run on file change
- **Multiple inputs**: local JSON, NDJSON, transparent ``.gz`` files, globs, and stdin (auto-detected)
- **Shell completions**: ``--completions bash|zsh|fish``
- **Explain mode**: ``--explain`` and ``--jq`` to see query breakdown and exact jq filter
- **Fuzzy suggestions**: typo correction for field names with runnable ``Try:`` commands
- **Colorized output**: syntax-highlighted JSON in terminal

.. toctree::
   :maxdepth: 2
   :caption: Contents:

   installation
   usage
   usage_in_python
   cookbook
   comparison
   examples
   api
   contribution

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
