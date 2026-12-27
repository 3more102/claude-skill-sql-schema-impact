# SQL Schema Impact — Claude Code skill
Read-only structural comparison of two stable local SQLite database files before a migration review. Python 3.10+ with SQLite 3.37+; no external dependencies.

## Install and use
Copy `.claude/skills/sql-schema-impact/` into your project's `.claude/skills/` or your `~/.claude/skills/`. In Claude Code, invoke:
```
/sql-schema-impact Compare baseline.db and candidate.db
```
The skill is manually invoked, following https://code.claude.com/docs/en/skills. No actual Claude agent session tested.

Standalone CLI:
```sh
python .claude/skills/sql-schema-impact/scripts/compare.py baseline.db candidate.db
python .claude/skills/sql-schema-impact/scripts/compare.py baseline.db candidate.db --output impact.json
python -m unittest discover -s tests -v
```
Output must be a new file; existing files, including inputs and symlinks, cannot be overwritten. Exit 0 means no findings in the limited metadata comparison, 1 means high-impact candidates, 3 means review-only findings, 2 means failed inspection.

## Safety and scope
- User-designated, stable, checkpointed offline SQLite copies only, up to 64 MiB each. Refuses WAL, SHM or journal sidecars, symlink inputs, invalid database headers, virtual/shadow tables. Opens mode=ro and immutable=1 with query_only enabled and trusted_schema disabled. Immutable read is only safe on a stable offline copy; metadata pre/post checks cannot guarantee a complete snapshot if another process changes the files.
- Does not accept migration SQL, execute arbitrary DDL, select from application tables, run triggers, read actual rows, modify databases, or contact servers. Reads main.sqlite_schema and fixed schema metadata PRAGMAs only. The synthetic fixture generator executes only embedded known test DDL in newly created test files.
- Reports affected table/column/index/view/trigger names and risk codes, not SQL definitions, defaults or row values. Names themselves may be private. Definitions/defaults are internally digested for conservative change detection.
- High-impact candidates include table/column removal, newly required ordinary column without a non-NULL default, changed SQLite affinity, strengthened nullability, changed primary key, changed rowid mode, new STRICT mode, foreign-key changes and new/changed unique index definitions. Existing values might violate new rules; this helper deliberately does not inspect them.
- Review-only includes additions to ordinary schema, changed declarations without affinity change, changed defaults/generated flags, index removals, view/trigger additions or textual changes, foreign-key removals, weakened nullability and any table definition text change. Removed views/triggers are high-impact candidates. Names compared exactly; renames may appear as remove/add. Definition comparison is textual via SHA-256, so formatting or semantically equivalent SQL may produce a review item.
- No general SQL parser, CHECK/constraint semantic interpretation, true data migration validation, dependency graph, data loss/preservation proof, concurrency/locking or performance predictions, PostgreSQL/MySQL support, or security audit. SQLite STRICT ANY, generated expressions, CHECKs, collations, expression indexes, deferred FK behavior and app-specific constraints need manual review. SQL text hash changes are intentionally review flags, not proof of semantic incompatibility.
- A finding-free report must never be interpreted as proof a migration is safe. Use a separate authorized migration rehearsal and application tests.

## Sample
Generate wholly synthetic fixtures into a new directory:
```sh
python examples/create_fixtures.py /tmp/schema-impact-example
python .claude/skills/sql-schema-impact/scripts/compare.py /tmp/schema-impact-example/baseline.db /tmp/schema-impact-example/candidate.db
```
The example intentionally removes a column, adds a required field, changes affinity, adds a unique index, changes a view and changes constraints. Evidence JSON and native test logs are included; example database binaries are intentionally excluded.
