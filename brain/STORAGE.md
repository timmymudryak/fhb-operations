# Search and evidence storage

The Oracle deployment uses a dedicated PostgreSQL 16 database and pgvector. See [installation and recovery](ops/README.md). Repository content includes code and reviewed generic procedures only. Keep original private records and their hashes in the private database and its encrypted recovery copies.

## What a search can return

The public-facing service must authenticate the caller and confirm their business scope before looking up a lead. Give it **only** the reader connection. The reader has access to a security-barrier view with current verified records. The default scope includes general procedures. An authorized exact Leo UUID adds that one lead for one database transaction. The application must resolve ambiguity before setting this scope. A UUID alone is no proof of authorization. The view deliberately lets a trusted server set a different UUID for each authorized request.

The writer is internal. It can inspect held evidence via `get(key)` for source validation and append receipts. It cannot update or delete a receipt. Only the current revision pointer can change. Never give this identity to the MCP client. Neither role owns a table, and the cluster owner never signs in as an application.

Search first requires matching English words using PostgreSQL full-text stemming. It ranks by title, tags, content, kind, lead scope and pgvector cosine proximity. The vectors are deterministic signed hashes of words and adjacent word pairs. This gives inexpensive lexical reranking without model calls. It will not infer all synonyms. Keep practical aliases on the source note. A hash collision by itself cannot return an unrelated record. Historical SOP locators receive a lower ranking than reviewed working methods. Search considers titles, tags and body text only. It does not search arbitrary metadata or source URL tokens.

This database does not generate answers. The service must select short excerpts, preserve source dates, verify current operational facts and enforce its output budget. A later semantic model would need a separate embedding column, model version and held-out ranking tests. Never mix different models in the existing lexical column.

## Ingestion contract

Use Python 3.11+ with psycopg 3. Each document has required `key`, `kind`, `title`, `body`, `source` and timezone-aware ISO `as_of`. Optional fields are `lead_id`, `tags`, `status` and `meta`. The source is a stable private locator or an approved business reference. Never put secrets, temporary file links or unrelated lead details into a document. Use a lead ID for every private record. A missing lead means organization-wide visibility for verified records. Deal and outcome types reject a missing lead. Capture untrusted material as pending even when its wording sounds authoritative. The trusted writer defaults to verified for already reviewed inputs.

* `Brain(dsn).put(doc)` records a direct source revision. An identical replay does nothing. Altering a body requires a later source timestamp. A status-only change can use the existing source time. A key cannot move between leads or source namespaces.
* `sync(items, namespace, expected_count=n)` accepts an authoritative complete snapshot. Upstream must finish all pages and verify the source set before invoking it. Never use a partial fetch or a guessed count. Empty, duplicate, cross-scope, invalid and mismatched-count batches abort. Removal requires a count. The transaction appends each revision or removal receipt and advances the corresponding pointer atomically. Prior records stay intact. A timestamp-only change in a snapshot ignores checkout timestamp churn. A confirmed reappearance produces another revision.
* `search(query, lead_id=None, limit=5)` returns at most 20 verified records with score, revision and source hash. `get(key, lead_id=None)` looks up one source with the same reader scope. `stats()` returns only general verified counts. Additional authenticated lead membership checks belong at the application boundary.
* One transaction-level writer lock serializes short changes. A concurrent invocation times out instead of leaving a half-written snapshot. Upstream must avoid overlapping whole-source fetches and must not promote assistant suggestions automatically.

## Prove the setup

Use a dedicated empty test database with PostgreSQL, the vector extension available and a schema administrator. The tests install the schema twice, check ordinary role separation, confirm per-lead and approval filtering, exercise rollback, compare replay receipts and test deletion and reappearance. Tests require a disposable database because they provision roles and tables. Pass no live credentials.

```sh
python -m unittest discover -s brain -p 'test_storage.py' -v
```

Set `BRAIN_TEST_DSN` for database coverage. Without it only the pure Python checks run.
