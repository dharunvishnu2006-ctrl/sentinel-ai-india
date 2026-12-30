Layer 3 Review (Steps 134–173)
B1 – Database tables and fleet data

B1 introduced a structured database with six tables and proper relationships using primary and foreign keys. The fleet data was separated into its own database so the original Sentinel database remained untouched.

I learned:

Foreign keys protect relationships between tables.
SQLite foreign keys must be enabled on every connection.
WHERE filters rows, while HAVING filters groups.
NULL comparisons produce UNKNOWN.
One business rule should not be duplicated across multiple places.
B2 – Joins, windows and rankings

B2 taught me how to retrieve information across multiple tables using INNER JOIN, LEFT JOIN, FULL OUTER JOIN and self joins.

I also learned window functions such as ROW_NUMBER, RANK, DENSE_RANK, LAG and FIRST_VALUE.

Important lessons:

INNER JOIN silently removes rows without matches.
DENSE_RANK preserves ties without gaps.
ROW_NUMBER assigns a unique row number.
Window functions need the correct ORDER BY and PARTITION BY.
Recursive queries need depth limits to prevent endless recursion.
B3 – Text search, Python and migrations

B3 introduced text cleaning, duplicate reporting, SQLite FTS5 search, SQLAlchemy and Alembic migrations.

I learned:

Bound parameters keep user data separate from SQL.
SQL injection can happen when values are inserted directly into SQL strings.
FTS5 supports stemming and relevance ranking.
Fewer SQL statements do not always mean faster execution.
Database migrations need both upgrade and downgrade paths.
A migration that has already run should never be edited; new changes belong in a new revision.
B4 – PostgreSQL and performance

B4 added PostgreSQL support alongside SQLite. I learned about PostgreSQL-specific types such as JSONB and tsvector, database migrations, partitioning and indexing.

Important lessons:

PostgreSQL is stricter about data types than SQLite.
Composite indexes are most useful when queries use their leading columns.
Indexes can improve reads but increase write costs.
EXPLAIN helps understand whether PostgreSQL uses an index or performs a sequential scan.
Performance measurements need careful interpretation because unused indexes and noisy results can be misleading.
B5 – Transactions, triggers and replicas

B5 introduced safe task assignment using transactions and SELECT FOR UPDATE.

Without row locking, two agents could read the same unassigned task and overwrite each other's assignments. With FOR UPDATE, the second transaction waits, sees the first assignment and receives TaskTaken.

I also learned:

Task assignment, event insertion and open-task count updates must happen in one transaction.
If any operation fails, PostgreSQL rolls back all changes.
Triggers enforce database rules even when updates come directly from SQL.
The orchestrator must use the primary because the replica can lag and does not provide the same row-lock protection.
Reports can use a read replica to reduce load on the primary.
If the replica is unavailable, the Reports page must show an error rather than silently reading from the primary.
Moving reports to the replica reduced the impact on primary query latency.
Overall lessons

Layer 3 taught me that building a reliable database application involves more than writing SQL.

Data integrity, migrations, query performance, transactions, concurrency control and database-level validation all matter.

The most important lesson is that correctness must be enforced at the database level, not just in application code. Performance improvements must also be measured rather than assumed.