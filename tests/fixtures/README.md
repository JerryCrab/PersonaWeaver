# Retained recall fixture

`v35_recall.json` contains synthetic documents and 44 query cases, not production data. P2 `tests/v4/test_p2.py::test_retained_fixture_quality_and_scope_time_isolation` loads its documents through the schema11 `MemoryRepository`, then checks exact top-1/empty results, Chinese/technical/NFKC normalization, cross-midnight overlap and scope isolation. Terms such as “来源删除” are query text only: no old evidence schema or source dependencies are restored. This small deterministic baseline does not establish general semantic recall quality.

`tests/v4/schema9.sql` is separately retained for offline migration regressions; P0 fixtures/Mock remain isolated from production packaging.

`tests/v4/schema9.sql` and `schema10.sql` are frozen offline migration DDL fixtures, not online schemas. T10 populates both with synthetic conflicting event IDs and disjoint real historical revisions, structured/revoked profiles, legacy paragraphs, knowledge, operation/deletion records, and (schema10) pending jobs/active recall ledgers. The migration tests verify source immutability, per-column preservation, explicit ID mapping, history/source removal, safe control retirement and unified event retrieval. Old event kind names are permitted only in these historical fixtures and explicit downgrade/migration tests.
