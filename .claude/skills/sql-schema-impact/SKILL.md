---
name: sql-schema-impact
description: Compare two stable local SQLite database files using read-only schema metadata to screen for removed tables or columns, required inputs, changed types, primary keys, foreign keys, indexes, views and triggers before a migration review. Does not execute migrations, change databases or inspect row contents.
disable-model-invocation: true
---
# SQL schema impact

Review an older SQLite schema against a newer schema. This is a limited static screen, not an approval or rehearsal of the migration.

1. Establish the baseline and candidate paths. Use only user-approved, stable, checkpointed offline SQLite copies. If a database is active, has sidecars, or is a SQL script instead of a database, stop and request a safe copy or schema evidence. Do not execute an arbitrary migration to construct a candidate.
2. Run the bundled helper, resolving its actual location if installed personally:
   ```sh
   python .claude/skills/sql-schema-impact/scripts/compare.py baseline.db candidate.db --output schema-impact.json
   ```
   Use a new output filename or omit the argument for a JSON report on stdout.
3. Interpret potential high-impact findings and review-only findings separately. Exit 0 is no detected structural difference, 1 is high-impact candidates, 3 is review only and 2 is an input/inspection failure. A 0 does not prove data conversion, application compatibility or safe deployment.
4. Present affected names and risk categories without revealing row values, definition SQL or default expressions. Explain the limitations (e.g. added constraints may fail on existing rows, but no rows were inspected). Identify evidence needed for a real migration plan, such as an authorized isolated replay and application tests.
5. Do not modify a source DB, run supplied SQL, connect to live servers, upload data or apply a migration without a separate explicit request and suitable permission.

Read repository README for the exact supported metadata and examples.
