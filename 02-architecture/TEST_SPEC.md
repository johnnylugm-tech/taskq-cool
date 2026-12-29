# TEST_SPEC.md — Named Test-Case Catalog for taskq-api (Single Source of Truth)

**Project**: taskq-api  
**SRS version**: 01-requirements/SRS.md (FR block created_at 2026-12-25)  
**SAD version**: 02-architecture/SAD.md (SEC block version 1.0)  
**TEST_INVENTORY.yaml version**: format_version 1.1 (all names preserved)  
**Generated**: 2026-12-25  
**Active NFR Patterns**: NP-01, NP-02, NP-03, NP-04, NP-06, NP-07, NP-08, NP-09, NP-10, NP-11, NP-12, NP-13, NP-14, NP-15

## Conventions

- Integration-type cases live under `03-development/tests/integration/` and drive the app with `httpx.AsyncClient(transport=ASGITransport(app))`; every case forced by an SAD trigger lives there.
- `state_mode="isolate_per_test"`: a function-scoped fixture builds a fresh SQLite file database (and app and executor) per test.
- `subprocess_mode` describes how the code under test is run. `out_of_process` tests pass `PYTHONPATH=03-development/src` and a per-test `TASKQ_DB_URL` to the child. This project defines no `TASKQ_HOME`, so `shared_TASKQ_HOME` is always `false`.
- `result_*` names are values observed from the product (response, database row, process table, log capture).
- Unless a row says otherwise, the key used has the minimum scope the route needs and `TASKQ_RATE_BURST` is high enough not to interfere.

## NFR Pattern Activation (Step 1 + Step 1b + Step 1c Output)

| Pattern | Trigger (SRS keyword / SAD module / SEC threat) | Activated |
|---------|--------------------------------------------------|-----------|
| NP-01 (auth 401) | SRS: auth / API key; SEC: T-01 | ✅ |
| NP-02 (authz 403) | SRS: scope authorization; SEC: T-02 | ✅ |
| NP-03 (rate limit 429) | SRS: rate limit; SEC: T-04, T-06 | ✅ |
| NP-04 (validation 422) | SRS: validation; SEC: T-05, T-08 | ✅ |
| NP-05 (idempotency) | not found | ❌ |
| NP-06 (latency SLA) | SRS: p95 (NFR-01) | ✅ |
| NP-07 (dependency fault) | SRS: database connection failure (NFR-03); SAD: taskq_api.repository.schema_state | ✅ |
| NP-08 (security attack) | SRS: injection; SEC: T-03, T-05, T-07, T-08, T-09, T-10, T-11 | ✅ |
| NP-09 (audit log) | SRS: logs; SEC: T-12 | ✅ |
| NP-10 (data round-trip) | SRS: round-trip reversibility (FR-07) | ✅ |
| NP-11 (backward compat) | SRS: migration (FR-07) | ✅ |
| NP-12 (pagination) | SRS: pagination / limit (FR-01) | ✅ |
| NP-13 (concurrency) | SRS: async; SAD: taskq_api.service.executor, taskq_api.repository.task_repo, taskq_api.repository.rate_repo, taskq_api.repository.session (shared mutable state) | ✅ |
| NP-14 (encryption / data at rest) | SEC: T-03, T-07, T-09, T-10, T-11 (information_disclosure) | ✅ |
| NP-15 (timeout) | SRS: timeout; SAD: taskq_api.service.runner (external process) | ✅ |

The SAD declares no cache and no network client, so the cache and retry-backoff case shapes of Step 1b do not apply. NP-11 is covered by the FR-07 downgrade and round-trip cases; this is a single-release project, so there is no earlier-phase contract to test.

---

## Functional Requirement Test Cases

### FR-01: Task resource CRUD API

**Classification**: API_ENDPOINT, DATA_ENTITY  
**Active Patterns**: NP-04, NP-08, NP-12

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr01_create_task_validated_by_task_create_model` | command="echo hi"; name="t1"; expected_model="TaskCreate"; expected_status="201"; state_mode="isolate_per_test" | 201; body parsed by TaskCreate | happy_path | Q1; AC-1.1 |
| 2 | `test_fr01_create_task_with_write_key_returns_201_and_id` | command="echo hi"; name="t2"; scope="write"; expected_status="201"; state_mode="isolate_per_test" | 201 with task id | interface_contract | Step 2.5; AC-1.2 |
| 3 | `test_fr01_get_task_returns_all_fields` | command="echo hi"; name="t3"; expected_status="200"; state_mode="isolate_per_test" | 200 with id, command, name, status, created_at | interface_contract | Step 2.5; AC-1.3 |
| 4 | `test_fr01_list_tasks_filters_by_status` | pending_count="3"; done_count="2"; status_filter="done"; expected_status="200"; expected_count="2"; state_mode="isolate_per_test" | only the 2 done tasks | interface_contract | Step 2.5; AC-1.4 |
| 5 | `test_fr01_list_tasks_applies_limit_and_cursor` | row_count="5"; limit="2"; expected_status="200"; expected_count="2"; state_mode="isolate_per_test" | page 1 has 2 items and a cursor; page 2 has the next 2 | happy_path | Q6/NP-12; AC-1.4 |
| 6 | `test_fr01_delete_task_removes_task_and_results_in_one_transaction` | seeded_result_rows="2"; seeded_tag_links="1"; scope="admin"; expected_status="204"; expected_remaining="0"; state_mode="isolate_per_test" | 204; task, results, tag links gone together | interface_contract | Step 2.5; AC-1.5 |
| 7 | `test_fr01_empty_command_rejected` | command=""; expected_valid="False" | rejected | validation | Q2; AC-1.6 |
| 8 | `test_fr01_command_over_1000_chars_rejected` | command_char="a"; command_length="1001"; expected_valid="False" | rejected | boundary | Q3; AC-1.6 |
| 9 | `test_fr01_command_at_1000_chars_accepted` | command_char="a"; command_length="1000"; expected_valid="True" | accepted | boundary | Q3; AC-1.6 |
| 10 | `test_fr01_command_with_blacklisted_injection_chars_rejected` | command="echo a; rm b"; expected_valid="False"; precondition="forbidden set decided under FR-01-deferred (SRS section 7); this row is the semicolon, cases 22-27 are the other six" | rejected | validation | Q2; AC-1.6 |
| 11 | `test_fr01_invalid_body_returns_422_problem_json` | command=""; name="bad"; expected_status="422"; expected_media="application/problem+json"; state_mode="isolate_per_test" | 422 problem+json | validation | Q6/NP-04; AC-1.6 |
| 12 | `test_fr01_duplicate_name_returns_409` | name="dup"; command="echo hi"; create_count="2"; expected_status="409"; state_mode="isolate_per_test" | second create is 409 | validation | Q2; AC-1.7 |
| 13 | `test_fr01_unknown_task_id_returns_404_problem_json` | task_id="00000000-0000-0000-0000-000000000000"; expected_status="404"; expected_type="/errors/not-found"; state_mode="isolate_per_test" | 404 problem+json | validation | Q2; AC-1.8 |
| 14 | `test_fr01_list_pagination_is_cursor_based_not_offset` | row_count="6"; limit="2"; inserted_between_pages="1"; expected_status="200"; state_mode="isolate_per_test" | no item repeats or is skipped; no non-zero SQL OFFSET | negative_constraint | Q8; AC-1.9 |
| 15 | `test_fr01_list_default_limit_is_50` | row_count="60"; expected_status="200"; expected_count="50"; state_mode="isolate_per_test" | 50 items | boundary | Q3; AC-1.10 |
| 16 | `test_fr01_list_limit_200_accepted` | row_count="210"; limit="200"; expected_status="200"; expected_count="200"; state_mode="isolate_per_test" | 200 items | boundary | Q3; AC-1.10 |
| 17 | `test_fr01_list_limit_over_200_returns_422` | limit="201"; expected_status="422"; state_mode="isolate_per_test" | 422 | boundary | Q6/NP-12; AC-1.10 |
| 18 | `test_sec_t08_injection_input_treated_as_data` | status_filter="done' OR '1'='1"; expected_status="422"; state_mode="isolate_per_test" | query parameter rejected, tables intact | nfr_pattern | Q6/1c/NP-04, NP-08; SEC: T-08 |
| 19 | `test_fr01_delete_task_failure_keeps_task_results_and_tag_links` | fault="task_row_delete_raises"; seeded_result_rows="2"; seeded_tag_links="1"; scope="admin"; expected_status="500"; precondition="an engine event raises on the DELETE of the tasks row, after the result and tag-link deletes of the SAD 3.3 order have run"; state_mode="isolate_per_test" | 500; task, both results and the tag link all remain | fault_injection | Q5; AC-1.5 |
| 20 | `test_fr01_undecodable_cursor_returns_422` | cursor="%%%not-a-cursor"; expected_status="422"; expected_type="/errors/validation"; state_mode="isolate_per_test" | 422 problem+json, tables intact | validation | Q2/NP-12; SEC: T-08 |
| 21 | `test_fr01_wrong_typed_cursor_returns_422` | cursor_created_at="not-a-timestamp"; cursor_id="not-a-task-id"; expected_status="422"; expected_type="/errors/validation"; precondition="build the cursor with the same encoding as a cursor the API returned, replacing its two keyset values"; state_mode="isolate_per_test" | decodes but fails the type check: 422 | validation | Q2/NP-12; SEC: T-08 |
| 22 | `test_fr01_command_with_blacklisted_injection_chars_rejected_pipe` | command="echo a \| rm b"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |
| 23 | `test_fr01_command_with_blacklisted_injection_chars_rejected_ampersand` | command="echo a & rm b"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |
| 24 | `test_fr01_command_with_blacklisted_injection_chars_rejected_dollar` | command="echo $HOME"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |
| 25 | `test_fr01_command_with_blacklisted_injection_chars_rejected_greater_than` | command="echo a > b"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |
| 26 | `test_fr01_command_with_blacklisted_injection_chars_rejected_less_than` | command="echo a < b"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |
| 27 | `test_fr01_command_with_blacklisted_injection_chars_rejected_backtick` | command="echo `id`"; expected_valid="False" | rejected | validation | Q2; AC-1.6; FR-01-deferred |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2, 3, 4, 5, 6, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21 |
| AC-1.1-model-validated | `result_validated_by == expected_model` | 1 |
| AC-1.2-has-id | `len(result_task_id) > 0` | 2 |
| AC-1.3-fields | `all(k in result_body for k in ["id", "command", "name", "status", "created_at"])` | 3 |
| AC-1.3-command | `result_command == command` | 3 |
| AC-1.4-filter | `result_item_count == int(expected_count)` | 4 |
| AC-1.4-limit | `result_item_count == int(expected_count)` | 5 |
| AC-1.4-no-overlap | `all(i not in result_page1_ids for i in result_page2_ids)` | 5 |
| AC-1.5-no-task | `result_task_rows == int(expected_remaining)` | 6 |
| AC-1.5-no-results | `result_result_rows == int(expected_remaining)` | 6 |
| AC-1.5-no-tag-links | `result_tag_link_rows == int(expected_remaining)` | 6 |
| AC-1.5-fault-fired | `result_fault_count == 1` | 19 |
| AC-1.5-task-kept | `result_task_rows == 1` | 19 |
| AC-1.5-results-kept | `result_result_rows == int(seeded_result_rows)` | 19 |
| AC-1.5-tag-links-kept | `result_tag_link_rows == int(seeded_tag_links)` | 19 |
| AC-1.6-empty | `result_is_valid == (expected_valid == "True")` | 7 |
| AC-1.6-too-long | `result_is_valid == (expected_valid == "True")` | 8 |
| AC-1.6-at-limit | `result_is_valid == (expected_valid == "True")` | 9 |
| AC-1.6-blacklist | `result_is_valid == (expected_valid == "True")` | 10, 22, 23, 24, 25, 26, 27 |
| AC-1.6-media | `expected_media in result_content_type` | 11 |
| AC-1.7-single-row | `result_rows_with_name == 1` | 12 |
| AC-1.8-type | `result_type == expected_type` | 13 |
| AC-1.9-no-offset | `result_max_offset_value == 0` | 14 |
| AC-1.9-no-skip | `all(i in result_seen_ids for i in result_preexisting_ids)` | 14 |
| AC-1.9-no-duplicates | `len(set(result_seen_ids)) == len(result_seen_ids)` | 14 |
| AC-1.10-default | `result_item_count == int(expected_count)` | 15 |
| AC-1.10-max | `result_item_count == int(expected_count)` | 16 |
| AC-1.10-over | `result_content_type == "application/problem+json"` | 17 |
| T-08-tables-intact | `result_task_rows == result_task_rows_before` | 18 |
| T-08-cursor-type | `result_type == expected_type` | 20, 21 |

**Properties**:

| property_id | invariant | applies_to | test_function | review_ref |
|---|---|---|---|---|
| PROP-FR01-pages-partition | `sorted(result_paged_ids) == sorted(result_all_ids)` | 5 | `test_fr01_pagination_pages_partition_property` | 02-architecture/TEST_SPEC.md |

Disposition (author; TECH_LEAD confirms at P2 review):

PROP-FR01-pages-partition: accepted — walking every cursor page must yield each task exactly once for any row count and limit; result_* are bound by the property test

### FR-02: Task execution endpoints

**Classification**: API_ENDPOINT, STATE_MACHINE, INTEGRATION  
**Active Patterns**: NP-08, NP-13, NP-14, NP-15

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr02_run_returns_202_with_run_id` | command="echo hi"; expected_status="202"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 202 with run_id | interface_contract | Step 2.5; AC-2.1 |
| 2 | `test_fr02_runner_uses_create_subprocess_exec_with_shlex_args_no_shell` | command="echo 'a b' c"; expected_argc="3"; expected_shell="False"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | argv is echo, a b, c; no shell | negative_constraint | Q8; AC-2.2 |
| 3 | `test_fr02_runner_applies_task_timeout_setting` | command="sleep 5"; task_timeout="0.2"; expected_state="timeout"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | run ends as timeout near 0.2 s | nfr_pattern | Q6/1b/NP-15; SAD: taskq_api.service.runner; AC-2.2 |
| 4 | `test_fr02_state_pending_running_done` | command="true"; initial_state="pending"; expected_state="done"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | pending, running, done | state_transition | Q4; AC-2.3 |
| 5 | `test_fr02_state_running_to_failed_on_nonzero_exit` | command="false"; expected_state="failed"; expected_exit="1"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | failed, exit_code 1 | state_transition | Q4; AC-2.3 |
| 6 | `test_fr02_state_running_to_timeout` | command="sleep 5"; task_timeout="0.2"; expected_state="timeout"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | timeout | state_transition | Q4; AC-2.3 |
| 7 | `test_fr02_run_result_persisted_to_task_results` | command="echo hi"; expected_exit="0"; expected_tail="hi"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | one task_results row with all five fields | happy_path | Q1; AC-2.4 |
| 8 | `test_fr02_list_runs_returns_history_newest_first` | run_count="3"; command="true"; expected_status="200"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 3 runs, newest first | interface_contract | Step 2.5; AC-2.5 |
| 9 | `test_fr02_timed_out_task_reads_200_with_status_timeout` | command="sleep 5"; task_timeout="0.2"; expected_status="200"; expected_state="timeout"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | GET returns 200, status timeout | happy_path | Q7/FR-01; AC-2.6 |
| 10 | `test_fr02_run_unknown_task_returns_404` | task_id="00000000-0000-0000-0000-000000000000"; expected_status="404"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 404, nothing spawned | validation | Q2; AC-2.1 |
| 11 | `test_fr02_concurrent_run_requests_single_reservation` | command="sleep 1"; concurrent_requests="10"; expected_accepted="1"; expected_conflicts="9"; precondition="SAD 3.3 reserve-before-202; SRS OI-08"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | exactly one 202, nine 409, one spawn | nfr_pattern | Q6/1b/NP-13; SAD: taskq_api.repository.task_repo |
| 12 | `test_fr02_rerun_after_finished_task_is_accepted` | command="true"; prior_state="done"; expected_status="202"; precondition="run once and wait for done; behaviour derived in SAD OI-08"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 202 and a second history row | state_transition | Q4; AC-2.3 |
| 13 | `test_sec_t05_shell_metacharacters_not_interpreted` | command="echo hi && touch pwned"; marker_name="pwned"; expected_exists="False"; precondition="seed the task row directly so input validation does not mask the runner"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | metacharacters are literal arguments | nfr_pattern | Q6/1c/NP-04, NP-08; SEC: T-05 |
| 14 | `test_sec_t07_child_env_excludes_taskq_settings` | command="awk 'BEGIN{print ENVIRON[ARGV[1]] ENVIRON[ARGV[2]] ENVIRON[ARGV[3]]}' T07_MARKER TASKQ_DB_URL TASKQ_T07_SENTINEL"; marker_value="t07-marker-visible"; db_url_value="sqlite:///sentinel.db"; sentinel_value="t07-secret-sentinel"; precondition="after the app is built, set T07_MARKER, TASKQ_DB_URL and TASKQ_T07_SENTINEL in the parent process to these three values; seed the task row directly so input validation does not mask the runner; the output is one line, far shorter than any tail bound"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | child output holds the marker value and neither TASKQ_ value | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-07 |
| 15 | `test_sec_t11_secret_lines_redacted` | output_line="token=abc123secret"; expected_line="[REDACTED]"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | line replaced before persistence and in logs | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-11 |
| 16 | `test_fr02_driver_qualified_db_url_redacted_in_tail_and_logs` | output_line="postgresql+pg8000://user:s3cretpw@db.example/taskq"; db_password="s3cretpw"; expected_line="[REDACTED]"; precondition="seed a task that echoes output_line; after the run, also log output_line once through a taskq_api logger; result_log_text is what the app's configured log handlers emit"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | stored tail and log line are [REDACTED]; password in neither | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-11; SAD 4; ADR-013 |
| 17 | `test_fr02_oversize_output_tail_is_bounded` | line_count="200000"; last_line="line-199999"; precondition="seed an awk command printing line-0 to line-199999; SPEC gives no tail size, so the bound is the runner's own constant"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | stored tail is shorter than the output and keeps its end | boundary | Q3; SEC: T-06; SAD 3.3 |
| 18 | `test_fr02_truncation_drops_leading_partial_secret_line` | secret_prefix="token="; fill_char="Z"; fill_multiple="2"; secret_fragment="ZZZZ"; next_line="after-cut"; precondition="seed a command printing secret_prefix, then fill_char repeated fill_multiple times the runner's tail bound (read from the runner constant), a newline, then next_line"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | the cut secret line is dropped; next_line is kept | boundary | Q3; SEC: T-11; ADR-013 |
| 19 | `test_fr02_truncated_single_long_line_stored_as_redacted` | secret_prefix="token="; fill_char="Z"; fill_multiple="2"; secret_fragment="ZZZZ"; expected_line="[REDACTED]"; precondition="as the previous case but with no newline anywhere, so the tail holds no complete line start"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | stored tail is [REDACTED] | boundary | Q3; SEC: T-11; ADR-013 |
| 20 | `test_fr02_stderr_secret_line_redacted` | command="ls token=errsecret123 taskq-plain-missing"; secret_value="errsecret123"; plain_fragment="taskq-plain-missing"; expected_line="[REDACTED]"; precondition="seed the task row directly; ls reports each missing operand on its own stderr line"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | stored stderr_tail has the secret line replaced and the plain line kept | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-11; AC-N4.1 |
| 21 | `test_fr02_expired_reservation_can_be_run_again` | command="true"; lease_until="0"; expected_status="202"; expected_state="done"; state_mode="isolate_per_test" | 202 and the run finishes | state_transition | Q4; AC-2.7 |
| 22 | `test_fr02_unexpired_reservation_still_conflicts` | command="true"; lease_seconds_left="3600"; expected_status="409"; state_mode="isolate_per_test" | 409, nothing spawned | negative_constraint | Q8; AC-2.7 |
| 23 | `test_fr02_lease_is_renewed_while_the_run_lasts` | command="sleep 1"; renew_every="0.05"; state_mode="isolate_per_test" | lease moves forward, then is cleared | state_transition | Q4; AC-2.7 |
| 24 | `test_fr02_lease_times_come_from_the_database_clock` | db_url="postgresql+pg8000://u:p@db.invalid/taskq"; clock_call="clock_timestamp()" | the PostgreSQL statement reads the server clock | interface_contract | Step 2.5; AC-2.7 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 8, 9, 10, 12, 21, 22 |
| AC-2.1-run-id | `len(result_run_id) > 0` | 1 |
| AC-2.2-argv | `len(result_argv) == int(expected_argc)` | 2 |
| AC-2.2-no-shell | `result_used_shell == (expected_shell == "True")` | 2 |
| AC-2.2-timeout | `result_task_status == expected_state` | 3 |
| AC-2.2-bounded | `result_duration_ms < 5000` | 3 |
| AC-2.3-done | `result_state_history == [initial_state, "running", expected_state]` | 4 |
| AC-2.3-failed | `result_task_status == expected_state` | 5 |
| AC-2.3-exit | `result_exit_code == int(expected_exit)` | 5 |
| AC-2.3-timeout | `result_task_status == expected_state` | 6 |
| AC-2.4-exit | `result_exit_code == int(expected_exit)` | 7 |
| AC-2.4-tail | `expected_tail in result_stdout_tail` | 7 |
| AC-2.4-columns | `all(k in result_row for k in ["exit_code", "stdout_tail", "stderr_tail", "duration_ms", "finished_at"])` | 7 |
| AC-2.5-order | `result_finished_at_list == sorted(result_finished_at_list, reverse=True)` | 8 |
| AC-2.5-count | `len(result_runs) == int(run_count)` | 8 |
| AC-2.6-state | `result_task_status == expected_state` | 9 |
| AC-2.1-no-spawn | `result_spawn_count == 0` | 10 |
| NP13-one-accepted | `result_accepted_count == int(expected_accepted)` | 11 |
| NP13-conflicts | `result_conflict_count == int(expected_conflicts)` | 11 |
| NP13-one-spawn | `result_spawn_count == 1` | 11 |
| AC-2.3-rerun | `result_history_count == 2` | 12 |
| T-05-no-marker | `result_marker_exists == (expected_exists == "True")` | 13 |
| T-05-literal | `"&&" in result_stdout_tail` | 13 |
| T-07-output-captured | `marker_value in result_stdout_tail` | 14 |
| T-07-db-url-absent | `db_url_value not in result_stdout_tail` | 14 |
| T-07-sentinel-absent | `sentinel_value not in result_stdout_tail` | 14 |
| T-11-redacted | `result_persisted_line == expected_line` | 15 |
| T-11-not-logged | `output_line not in result_log_text` | 15 |
| N4-driver-url-tail | `result_persisted_line == expected_line` | 16 |
| N4-driver-url-log-marker | `expected_line in result_log_text` | 16 |
| N4-driver-url-no-password-tail | `db_password not in result_stdout_tail` | 16 |
| N4-driver-url-no-password-log | `db_password not in result_log_text` | 16 |
| T-06-tail-bounded | `len(result_stdout_tail) < result_emitted_length` | 17 |
| T-06-tail-end-kept | `last_line in result_stdout_tail` | 17 |
| T-11-cut-no-fragment | `secret_fragment not in result_stdout_tail` | 18, 19 |
| T-11-cut-next-line-kept | `next_line in result_stdout_tail` | 18 |
| T-11-cut-whole-redacted | `result_stdout_tail == expected_line` | 19 |
| N4-stderr-redacted | `expected_line in result_stderr_tail` | 20 |
| N4-stderr-no-secret | `secret_value not in result_stderr_tail` | 20 |
| N4-stderr-plain-kept | `plain_fragment in result_stderr_tail` | 20 |
| AC-2.7-state | `result_task_status == expected_state` | 21 |
| AC-2.7-no-spawn | `result_spawn_count == 0` | 22 |
| AC-2.7-renewed | `result_second_lease > result_first_lease` | 23 |
| AC-2.7-cleared | `result_final_lease is None` | 23 |
| AC-2.7-db-clock | `clock_call in result_sql` | 24 |

### FR-03: API key authentication

**Classification**: SECURITY_CONTROL  
**Active Patterns**: NP-01, NP-14

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr03_missing_api_key_returns_401_problem_json` | path="/v1/tasks"; expected_status="401"; expected_type="/errors/unauthenticated"; state_mode="isolate_per_test" | 401 problem+json | nfr_pattern | Q6/NP-01; AC-3.1 |
| 2 | `test_fr03_invalid_api_key_returns_401_problem_json` | path="/v1/tasks"; api_key="not-a-real-key"; expected_status="401"; expected_type="/errors/unauthenticated"; state_mode="isolate_per_test" | 401 problem+json | validation | Q2; AC-3.1 |
| 3 | `test_fr03_api_key_stored_as_sha256_hex_only` | scope="read"; expected_length="64"; state_mode="isolate_per_test" | key_hash is 64 hex; plaintext absent | happy_path | Q1; AC-3.2 |
| 4 | `test_fr03_key_comparison_uses_hmac_compare_digest` | presented_key="k-unit-test"; expected_calls="1" | compare_digest called | negative_constraint | Q8; AC-3.3 |
| 5 | `test_fr03_key_create_cli_prints_plaintext_once` | argv="key create --scope write"; expected_occurrences="1"; state_mode="isolate_per_test"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | exit 0; plaintext printed once | interface_contract | Step 2.5; AC-3.4 |
| 6 | `test_fr03_revoked_key_returns_401` | revoked_at="2026-01-01T00:00:00Z"; expected_status="401"; state_mode="isolate_per_test" | 401 | validation | Q2; AC-3.5 |
| 7 | `test_fr03_health_endpoints_need_no_api_key` | paths="/healthz,/readyz"; expected_status="200"; state_mode="isolate_per_test" | both 200 without a key | happy_path | Q1; AC-3.6 |
| 8 | `test_sec_t01_invalid_or_revoked_key_rejected` | forged_key="forged-key"; revoked_key_state="revoked"; expected_status="401"; state_mode="isolate_per_test" | forged and revoked keys both 401 | nfr_pattern | Q6/1c/NP-01; SEC: T-01 |
| 9 | `test_sec_t09_api_key_stored_only_as_hash` | scope="admin"; state_mode="isolate_per_test" | no column holds the plaintext | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-09 |
| 10 | `test_fr03_every_v1_route_returns_401_without_key` | route_prefix="/v1"; expected_status="401"; precondition="enumerate every method and path under the prefix from the app routes; fill path parameters with a zero UUID; send no X-API-Key"; state_mode="isolate_per_test" | every /v1 operation answers 401 | negative_constraint | Q8; AC-3.1 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2, 6 |
| AC-3.1-type | `result_type == expected_type` | 1, 2 |
| AC-3.2-length | `len(result_key_hash) == int(expected_length)` | 3 |
| AC-3.2-no-plaintext | `result_plaintext not in result_database_dump` | 3 |
| AC-3.3-compare-digest | `result_compare_digest_calls >= int(expected_calls)` | 4 |
| AC-3.4-once | `result_plaintext_occurrences == int(expected_occurrences)` | 5 |
| AC-3.4-exit | `result_exit_code == 0` | 5 |
| AC-3.5-type | `result_type == "/errors/unauthenticated"` | 6 |
| AC-3.6-both | `all(s == int(expected_status) for s in result_status_codes)` | 7 |
| T-01-both | `all(s == int(expected_status) for s in result_status_codes)` | 8 |
| T-09-hash-only | `result_plaintext not in result_database_dump` | 9 |
| AC-3.1-all-routes | `all(s == int(expected_status) for s in result_status_codes)` | 10 |
| AC-3.1-routes-found | `len(result_status_codes) > 0` | 10 |

### FR-04: Scope authorization

**Classification**: SECURITY_CONTROL  
**Active Patterns**: NP-02, NP-08

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr04_scope_hierarchy_read_write_admin` | held_scope="read"; required_scope="read"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 2 | `test_fr04_scope_read_requires_write` | held_scope="read"; required_scope="write"; expected_allowed="False" | denied | validation | Q2; AC-4.1 |
| 3 | `test_fr04_scope_read_requires_admin` | held_scope="read"; required_scope="admin"; expected_allowed="False" | denied | validation | Q2; AC-4.1 |
| 4 | `test_fr04_scope_write_requires_read` | held_scope="write"; required_scope="read"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 5 | `test_fr04_scope_write_requires_write` | held_scope="write"; required_scope="write"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 6 | `test_fr04_scope_write_requires_admin` | held_scope="write"; required_scope="admin"; expected_allowed="False" | denied | validation | Q2; AC-4.1 |
| 7 | `test_fr04_scope_admin_requires_read` | held_scope="admin"; required_scope="read"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 8 | `test_fr04_scope_admin_requires_write` | held_scope="admin"; required_scope="write"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 9 | `test_fr04_scope_admin_requires_admin` | held_scope="admin"; required_scope="admin"; expected_allowed="True" | allowed | happy_path | Q1; AC-4.1 |
| 10 | `test_fr04_insufficient_scope_returns_403_problem_json` | held_scope="read"; method="POST"; path="/v1/tasks"; expected_status="403"; expected_type="/errors/forbidden"; state_mode="isolate_per_test" | 403 problem+json | nfr_pattern | Q6/NP-02; AC-4.2 |
| 11 | `test_fr04_forbidden_body_identical_for_existing_and_unknown_id` | held_scope="write"; method="DELETE"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403"; precondition="normalized bodies are the response bodies with correlation_id and instance removed"; state_mode="isolate_per_test" | bodies equal apart from correlation_id and instance | negative_constraint | Q8; AC-4.3 |
| 12 | `test_fr04_every_v1_route_uses_single_scope_dependency` | route_prefix="/v1"; expected_dependency="authorize" | every /v1 route declares the one dependency | negative_constraint | Q8; AC-4.4 |
| 13 | `test_sec_t02_every_v1_route_enforces_scope` | held_scope="read"; expected_status="403"; state_mode="isolate_per_test" | each write and admin route answers 403 | nfr_pattern | Q6/1c/NP-02; SEC: T-02 |
| 14 | `test_sec_t03_forbidden_hides_existence` | held_scope="read"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403"; state_mode="isolate_per_test" | no task lookup before the 403 | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-03 |
| 15 | `test_fr04_route_without_declared_scope_is_denied` | held_scope="admin"; declared_scopes=""; expected_allowed="False"; precondition="call authorize with a valid admin key and an empty SecurityScopes"; state_mode="isolate_per_test" | denied even for admin | validation | Q2/NP-02; SEC: T-02; SAD 3.2 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-4.1-hierarchy | `result_allowed == (expected_allowed == "True")` | 1, 2, 3, 4, 5, 6, 7, 8, 9 |
| status-matches | `result_status_code == int(expected_status)` | 10, 11, 14 |
| AC-4.2-type | `result_type == expected_type` | 10 |
| AC-4.3-same-body | `result_body_existing_normalized == result_body_unknown_normalized` | 11 |
| AC-4.4-single | `all(d == expected_dependency for d in result_route_dependencies)` | 12 |
| AC-4.4-nonempty | `len(result_route_dependencies) > 0` | 12 |
| T-02-all | `all(s == int(expected_status) for s in result_status_codes)` | 13 |
| T-02-nonempty | `len(result_status_codes) > 0` | 13 |
| T-03-no-lookup | `result_task_query_count == 0` | 14 |
| T-02-no-scope-denied | `result_allowed == (expected_allowed == "True")` | 15 |

**Properties**:

| property_id | invariant | applies_to | test_function | review_ref |
|---|---|---|---|---|
| PROP-FR04-monotonic | `result_allowed == (result_held_rank >= result_required_rank)` | 1 | `test_fr04_scope_monotonicity_property` | 02-architecture/TEST_SPEC.md |

Disposition (author; TECH_LEAD confirms at P2 review):

PROP-FR04-monotonic: accepted — access is allowed exactly when the held rank is at least the required rank, over all scope pairs

### FR-05: Rate limiting (per-token bucket)

**Classification**: SECURITY_CONTROL, STATE_MACHINE  
**Active Patterns**: NP-03, NP-07, NP-13

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr05_bucket_capacity_limited_to_burst` | burst="3"; rate_per_sec="1"; idle_seconds="1000"; expected_admitted="3" | only 3 admitted after a long idle | boundary | Q3; AC-5.1 |
| 2 | `test_fr05_bucket_refills_at_rate_per_sec` | burst="10"; rate_per_sec="5"; start_tokens="0"; elapsed_seconds="1"; expected_tokens="5" | 5 tokens after 1 s (injected clock) | happy_path | Q1; AC-5.1 |
| 3 | `test_fr05_over_limit_returns_429_with_retry_after` | burst="2"; rate_per_sec="0.01"; request_count="3"; expected_status="429"; state_mode="isolate_per_test" | third request 429 with Retry-After | validation | Q2/NP-03; AC-5.2 |
| 4 | `test_fr05_bucket_state_persisted_in_database` | burst="2"; rate_per_sec="0.01"; app_instances="2"; first_instance_requests="2"; second_instance_requests="1"; expected_status="429"; precondition="record SQL statements and transaction boundaries of the first admitted request"; state_mode="isolate_per_test" | the first instance admits both requests; the second instance answers 429; the bucket write precedes or is the token read, in one transaction | integration | Q7/FR-06; AC-5.3 |
| 5 | `test_fr05_concurrent_consume_does_not_over_admit` | burst="5"; rate_per_sec="0.01"; concurrent_requests="25"; expected_admitted="5"; state_mode="shared"; precondition="all 25 callers share one bucket row in a fresh SQLite file" | exactly 5 admitted | nfr_pattern | Q6/1b/NP-13; SAD: taskq_api.repository.rate_repo; AC-5.3 |
| 6 | `test_fr05_health_endpoints_not_rate_limited` | burst="1"; request_count="10"; paths="/healthz,/readyz"; expected_status="200"; state_mode="isolate_per_test" | all 200 | negative_constraint | Q8; AC-5.4 |
| 7 | `test_sec_t04_concurrent_requests_do_not_exceed_burst` | burst="3"; rate_per_sec="0.01"; concurrent_requests="12"; expected_admitted="3"; state_mode="shared" | 3 pass, 9 are 429 | nfr_pattern | Q6/1c/NP-03; SEC: T-04 |
| 8 | `test_fr05_rate_store_unavailable_fails_closed` | fault="database_unreachable"; path="/v1/tasks"; expected_status="503"; expected_type="/errors/not-ready"; precondition="key lookup succeeds, then the bucket write in rate_repo raises a connection error; SAD 3.5 maps database unavailable to 503"; state_mode="isolate_per_test" | 503 /errors/not-ready; request is not admitted | fault_injection | Q5/NP-07 |
| 9 | `test_fr05_bucket_is_isolated_per_token` | burst="2"; rate_per_sec="0.01"; key_count="2"; request_count="3"; expected_status="429"; expected_other_status="200"; precondition="exhaust key A with request_count requests, then send one request with key B"; state_mode="isolate_per_test" | key A is 429; key B is still admitted; one bucket row per key | integration | Q7; AC-5.1 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-5.1-capacity | `result_admitted_count == int(expected_admitted)` | 1 |
| AC-5.1-refill | `result_tokens == int(expected_tokens)` | 2 |
| AC-5.1-per-token | `result_other_status_code == int(expected_other_status)` | 9 |
| AC-5.1-row-per-key | `result_bucket_row_count == int(key_count)` | 9 |
| status-matches | `result_status_code == int(expected_status)` | 3, 4, 8, 9 |
| AC-5.2-retry-after | `result_retry_after_seconds > 0` | 3 |
| AC-5.2-media | `result_content_type == "application/problem+json"` | 3 |
| AC-5.3-row | `result_bucket_row_count == 1` | 4 |
| AC-5.3-write-first | `result_bucket_write_index <= result_token_read_index` | 4 |
| AC-5.3-one-transaction | `result_bucket_write_txn == result_token_read_txn` | 4 |
| AC-5.3-exact | `result_admitted_count == int(expected_admitted)` | 5 |
| AC-5.4-all | `all(s == int(expected_status) for s in result_status_codes)` | 6 |
| T-04-exact | `result_admitted_count == int(expected_admitted)` | 7 |
| NP07-not-admitted | `result_handler_calls == 0` | 8 |
| NP07-type | `result_type == expected_type` | 8 |

**Properties**:

| property_id | invariant | applies_to | test_function | review_ref |
|---|---|---|---|---|
| PROP-FR05-bounds | `0 <= result_tokens <= result_burst` | 1 | `test_fr05_bucket_tokens_bounded_property` | 02-architecture/TEST_SPEC.md |

Disposition (author; TECH_LEAD confirms at P2 review):

PROP-FR05-bounds: accepted — for any sequence of consumes and elapsed times the stored token count stays within zero and capacity

### FR-06: Persistence layer and transaction boundary

**Classification**: DATA_ENTITY, INFRASTRUCTURE  
**Active Patterns**: NP-13

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr06_service_layer_holds_no_session` | scanned_dir="taskq_api/service"; expected_hits="0" | no Session import or reference | negative_constraint | Q8; AC-6.1 |
| 2 | `test_fr06_session_scope_commits_on_success` | insert_count="1"; expected_rows="1"; state_mode="isolate_per_test" | row visible from a new session | happy_path | Q1; AC-6.2 |
| 3 | `test_fr06_session_scope_rolls_back_on_exception` | insert_count="1"; raised="RuntimeError"; expected_rows="0"; state_mode="isolate_per_test" | no row; exception propagates | validation | Q2; AC-6.2 |
| 4 | `test_fr06_no_string_built_sql` | scanned_dir="taskq_api"; expected_hits="0" | no f-string, percent or plus built SQL | negative_constraint | Q8; AC-6.3 |
| 5 | `test_fr06_relationship_queries_eager_load_without_n_plus_1` | small_rows="2"; large_rows="20"; tags_per_task="2"; state_mode="isolate_per_test" | same statement count for both sizes | integration | Q7/FR-01; AC-6.4 |
| 6 | `test_fr06_engine_pool_size_and_pre_ping_configured` | db_pool_size="7"; expected_pre_ping="True" | engine uses size 7 and pre-ping | happy_path | Q1; AC-6.5 |
| 7 | `test_fr06_concurrent_requests_use_separate_sessions` | concurrent_requests="10"; pool_size="2"; expected_rows="10"; state_mode="isolate_per_test" | 10 creates all commit with a pool of 2 | nfr_pattern | Q6/1b/NP-13; SAD: taskq_api.repository.session |
| 8 | `test_fr06_commit_failure_returns_500_and_no_row` | fault="commit_raises"; command="echo hi"; name="commit-fail"; expected_status="500"; expected_rows="0"; precondition="a session before_commit hook raises RuntimeError only for the unit of work that inserts the task, not for the auth and rate-limit transaction"; state_mode="isolate_per_test" | POST /v1/tasks answers 500, never 2xx; no row | fault_injection | Q5; AC-6.2; SAD 3.3 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-6.1-none | `result_session_reference_count == int(expected_hits)` | 1 |
| AC-6.2-commit | `result_row_count == int(expected_rows)` | 2 |
| AC-6.2-rollback | `result_row_count == int(expected_rows)` | 3 |
| AC-6.2-propagates | `result_raised == raised` | 3 |
| AC-6.3-none | `result_hit_count == int(expected_hits)` | 4 |
| AC-6.4-constant | `result_statement_count_small == result_statement_count_large` | 5 |
| AC-6.5-size | `result_pool_size == int(db_pool_size)` | 6 |
| AC-6.5-pre-ping | `result_pre_ping == (expected_pre_ping == "True")` | 6 |
| NP13-all-committed | `result_row_count == int(expected_rows)` | 7 |
| NP13-distinct-sessions | `len(set(result_session_ids)) == int(concurrent_requests)` | 7 |
| AC-6.2-commit-fault-fired | `result_fault_count == 1` | 8 |
| AC-6.2-commit-fault-status | `result_status_code == int(expected_status)` | 8 |
| AC-6.2-commit-fault-no-row | `result_row_count == int(expected_rows)` | 8 |

### FR-07: Schema migration (Alembic v1, v2, v3, v4)

**Classification**: INFRASTRUCTURE, DATA_ENTITY  
**Active Patterns**: NP-10, NP-11

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr07_each_revision_downgrade_works` | from_revision="v1"; to_revision="base"; db_kind="sqlite_file"; state_mode="isolate_per_test" | downgrade exits cleanly | happy_path | Q1; AC-7.1 |
| 2 | `test_fr07_each_revision_downgrade_works_v2` | from_revision="v2"; to_revision="v1"; db_kind="sqlite_file"; state_mode="isolate_per_test" | downgrade exits cleanly | state_transition | Q4; AC-7.1 |
| 3 | `test_fr07_each_revision_downgrade_works_v3` | from_revision="v3"; to_revision="v2"; db_kind="sqlite_file"; state_mode="isolate_per_test" | downgrade exits cleanly | state_transition | Q4; AC-7.1 |
| 4 | `test_fr07_v1_upgrade_and_downgrade_tasks_api_keys` | db_kind="sqlite_file"; state_mode="isolate_per_test" | v1 creates tasks, api_keys and rate_buckets; base drops them | happy_path | Q1; AC-7.2 |
| 5 | `test_fr07_v2_adds_tags_and_unique_name_index_downgrade_keeps_v1_data` | task_name="keep-me"; db_kind="sqlite_file"; state_mode="isolate_per_test" | v2 adds tags, task_tags, unique index; downgrade keeps the row | validation | Q2/NP-11; AC-7.3 |
| 6 | `test_fr07_v3_upgrade_moves_result_json_into_task_results` | exit_code="3"; stdout_tail="out"; db_kind="sqlite_file"; state_mode="isolate_per_test" | row moved; result_json column gone | nfr_pattern | Q6/NP-10; AC-7.4 |
| 7 | `test_fr07_v3_downgrade_restores_result_json_without_loss` | results_per_task="2"; expected_count="2"; db_kind="sqlite_file"; state_mode="isolate_per_test" | result_json array holds both results | boundary | Q3; AC-7.5 |
| 8 | `test_fr07_upgrade_head_and_downgrade_base_leave_no_tables` | expected_exit="0"; expected_tables="0"; state_mode="isolate_per_test"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | both commands exit 0; no application table left | interface_contract | Step 2.5; AC-7.6 |
| 9 | `test_fr07_round_trip_preserves_sample_data_column_by_column` | sample_tasks="3"; downgrade_step="v2"; seeded_result_rows="3"; unicode_tail="結果 ok"; precondition="at head, each sample task gets one task_results row before the downgrade"; db_kind="sqlite_file"; state_mode="isolate_per_test" | every column equal after down and up | nfr_pattern | Q6/NP-10; AC-7.7 |
| 10 | `test_fr07_migrations_have_no_destructive_drop_table_shortcut` | scanned_dir="migrations/versions"; expected_hits="0" | no op.execute DROP TABLE | negative_constraint | Q8; AC-7.8 |
| 11 | `test_fr07_migration_offline_sql_generation` | revision_range="base:head" | offline SQL names each table | happy_path | Q1; AC-7.9 |
| 12 | `test_fr07_cli_migrate_upgrades_to_head` | argv="migrate"; expected_exit="0"; precondition="behaviour derived in SAD OI-09"; state_mode="isolate_per_test"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | exit 0 and revision is head | interface_contract | Step 2.5 |
| 13 | `test_fr07_v3_data_move_failure_keeps_v2_revision_and_data` | fault="v3_data_move_raises"; start_revision="v2"; seeded_tasks="2"; db_kind="sqlite_file"; state_mode="isolate_per_test" | upgrade fails; revision stays v2, result_json data unchanged, no task_results table | fault_injection | Q5; AC-7.4 |
| 14 | `test_fr07_v4_upgrade_expires_existing_reservations` | start_revision="v3"; expected_lease="0"; db_kind="sqlite_file"; state_mode="isolate_per_test" | held task expired, idle task untouched | state_transition | Q4; AC-7.10 |
| 15 | `test_fr07_v4_downgrade_drops_lease_until` | from_revision="v4"; to_revision="v3"; db_kind="sqlite_file"; state_mode="isolate_per_test" | column dropped, task rows kept | state_transition | Q4; AC-7.10 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-7.1-revision | `result_current_revision == to_revision` | 1, 2, 3, 15 |
| AC-7.2-created | `all(t in result_tables_after_upgrade for t in ["tasks", "api_keys", "rate_buckets"])` | 4 |
| AC-7.2-dropped | `all(t not in result_tables_after_downgrade for t in ["tasks", "api_keys", "rate_buckets"])` | 4 |
| AC-7.3-tables | `all(t in result_tables_after_upgrade for t in ["tags", "task_tags"])` | 5 |
| AC-7.3-unique | `result_duplicate_insert_rejected == True` | 5 |
| AC-7.3-kept | `task_name in result_names_after_downgrade` | 5 |
| AC-7.4-moved | `result_stdout_tail == stdout_tail` | 6 |
| AC-7.4-moved-exit | `result_exit_code == int(exit_code)` | 6 |
| AC-7.4-column-gone | `"result_json" not in result_task_columns` | 6 |
| AC-7.5-count | `len(result_json_entries) == int(expected_count)` | 7 |
| AC-7.5-table-gone | `"task_results" not in result_tables_after_downgrade` | 7 |
| AC-7.6-exit | `result_exit_code == int(expected_exit)` | 8 |
| AC-7.6-empty | `result_app_table_count == int(expected_tables)` | 8 |
| AC-7.7-equal | `result_rows_after == result_rows_before` | 9 |
| AC-7.7-results-seeded | `result_result_row_count == int(seeded_result_rows)` | 9 |
| AC-7.8-none | `result_hit_count == int(expected_hits)` | 10 |
| AC-7.9-sql | `all(t in result_sql for t in ["tasks", "api_keys", "rate_buckets", "tags", "task_tags", "task_results"])` | 11 |
| CLI-migrate-exit | `result_exit_code == int(expected_exit)` | 12 |
| CLI-migrate-head | `result_current_revision == result_head_revision` | 12 |
| AC-7.4-fail-raised | `result_upgrade_failed == True` | 13 |
| AC-7.4-fail-revision | `result_current_revision == start_revision` | 13 |
| AC-7.4-fail-data | `result_json_after == result_json_before` | 13 |
| AC-7.4-fail-no-table | `"task_results" not in result_tables` | 13 |
| AC-7.10-expired | `result_held_lease == float(expected_lease)` | 14 |
| AC-7.10-idle | `result_idle_lease is None` | 14 |
| AC-7.10-dropped | `"lease_until" not in result_task_columns` | 15 |

**Properties**:

| property_id | invariant | applies_to | test_function | review_ref |
|---|---|---|---|---|
| PROP-FR07-round-trip | `result_rows_after == result_rows_before` | 9 | `test_fr07_round_trip_property` | 02-architecture/TEST_SPEC.md |

Disposition (author; TECH_LEAD confirms at P2 review):

PROP-FR07-round-trip: accepted — v3 downgrade followed by upgrade must be the identity on generated task_results rows

### FR-08: Asynchronous executor

**Classification**: STATE_MACHINE, INTEGRATION, INFRASTRUCTURE  
**Active Patterns**: NP-03, NP-13, NP-15

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr08_shutdown_drains_running_tasks_within_timeout` | command="sleep 0.3"; drain_timeout="5"; expected_state="done"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | running task finishes before shutdown returns | happy_path | Q1; AC-8.1 |
| 2 | `test_fr08_drain_timeout_marks_task_interrupted` | command="sleep 30"; drain_timeout="0.2"; queued_extra="1"; max_concurrent="1"; expected_state="interrupted"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | running and queued tasks interrupted; no child left | state_transition | Q4; AC-8.1 |
| 3 | `test_fr08_concurrency_capped_and_excess_tasks_queued` | max_concurrent="2"; submitted="6"; command="sleep 0.3"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | peak of 2 children; all 6 complete | nfr_pattern | Q6/1b/NP-13; SAD: taskq_api.service.executor; AC-8.2 |
| 4 | `test_fr08_timeout_kills_and_reaps_subprocess` | command="sleep 30"; task_timeout="0.2"; expected_alive="False"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | child killed and waited | nfr_pattern | Q6/1b/NP-15; SAD: taskq_api.service.runner; AC-8.3 |
| 5 | `test_fr08_cancelled_error_propagates_from_runner` | command="sleep 30"; cancel_after_seconds="0.1"; expected_raised="CancelledError" | CancelledError reaches the caller; child killed | negative_constraint | Q8; AC-8.4 |
| 6 | `test_sec_t06_timeout_kills_process_group` | command="sh -c 'sleep 30 & wait'"; task_timeout="0.2"; expected_alive="0"; precondition="argv passed to exec; the grandchild pid is recorded"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | child and grandchild dead | nfr_pattern | Q6/1c/NP-03; SEC: T-06 |
| 7 | `test_fr08_submit_after_drain_returns_503_and_marks_interrupted` | command="true"; drain_state="started"; expected_status="503"; expected_state="interrupted"; precondition="SAD 3.3 drain rule"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 503; reservation cleared | validation | Q2; AC-8.1 |
| 8 | `test_fr08_job_error_marks_failed_and_worker_continues` | fault="result_insert_raises_once"; max_concurrent="1"; submitted="2"; expected_first="failed"; expected_second="done"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | worker survives a failing job | fault_injection | Q5; AC-8.4 |
| 9 | `test_fr08_unbalanced_quote_marks_failed_and_worker_continues` | bad_command="echo 'unterminated"; next_command="true"; max_concurrent="1"; expected_first="failed"; expected_second="done"; precondition="seed both task rows directly so input validation does not mask the runner"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | first failed, the same worker finishes the second | fault_injection | Q5; SAD 3.3; ADR-007 |
| 10 | `test_fr08_missing_executable_marks_failed_and_worker_continues` | bad_command="taskq-no-such-binary-xyz"; next_command="true"; max_concurrent="1"; expected_first="failed"; expected_second="done"; precondition="seed both task rows directly"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | first failed, the same worker finishes the second | fault_injection | Q5; SAD 3.3; ADR-007 |
| 11 | `test_fr08_delete_running_task_discards_result` | command="sleep 0.5"; scope="admin"; expected_status="204"; expected_rows="0"; precondition="DELETE once the task is running, then wait for the worker to finish the job"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 204; no task or result row afterwards | state_transition | Q4; SAD 3.3; ADR-006 |
| 12 | `test_fr08_delete_queued_task_skips_claim` | blocker_command="sleep 0.5"; command="true"; max_concurrent="1"; scope="admin"; expected_status="204"; expected_spawns="1"; precondition="DELETE the second task while it waits behind the blocker"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | 204; only the blocker is spawned | state_transition | Q4; SAD 3.3; ADR-006 |
| 13 | `test_fr08_watchdog_kills_group_at_its_deadline` | seconds_to_deadline="0.2" | group killed | nfr_pattern | Q6/1b/NP-15; AC-8.5 |
| 14 | `test_fr08_watchdog_kills_every_group_when_its_pipe_closes` | group_count="2" | every group killed | fault_injection | Q5; AC-8.5 |
| 15 | `test_fr08_watchdog_leaves_a_forgotten_group_alone` | seconds_to_deadline="3600" | process still alive | negative_constraint | Q8; AC-8.5 |
| 16 | `test_fr08_killed_server_leaves_no_command` | script="sleep 30 & wait"; expected_alive="0"; subprocess_mode="out_of_process" | no process of the command's group survives | fault_injection | Q5; AC-8.5 |
| 17 | `test_fr08_unrenewed_command_is_stopped_and_marked_interrupted` | command="sleep 30"; fence_after="0.4"; expected_state="interrupted"; fault="renewal_raises"; state_mode="isolate_per_test" | command stopped, run recorded as interrupted | fault_injection | Q5; AC-8.5 |
| 18 | `test_fr08_superseded_run_is_stopped_and_discarded` | command="sleep 30"; new_owner="theirs"; state_mode="isolate_per_test" | command stopped, no result, new owner kept | state_transition | Q4; AC-8.5 |
| 19 | `test_fr08_claim_after_a_database_wait_gets_its_full_deadline` | command="sleep 0.1"; fence_after="0.4"; database_away="0.6"; expected_state="done"; state_mode="isolate_per_test" | run completes | boundary | Q3; AC-8.5 |
| 20 | `test_fr08_dead_watchdog_is_replaced` | seconds_overdue="3600"; fault="watchdog_killed" | a new watchdog takes the group | fault_injection | Q5; AC-8.5 |
| 21 | `test_fr08_watchdog_ignores_a_group_that_already_ended` | ended_groups="1" | later groups are still watched | boundary | Q3; AC-8.5 |
| 22 | `test_fr08_watchdog_program_outlives_interrupts_until_its_pipe_closes` | signal_count="2" | survives both signals, kills the group when the pipe closes | interface_contract | Step 2.5; AC-8.5 |
| 23 | `test_fr08_deleted_task_leaves_its_command_running` | command="sh -c 'sleep 1.2; touch finished'"; state_mode="isolate_per_test" | the command finishes | negative_constraint | Q8; AC-8.5 |
| 24 | `test_fr08_renewal_that_failed_is_retried_before_the_deadline` | command="sleep 2.2"; renew_every="0.6"; fence_after="1.6"; database_away="0.7"; expected_state="done"; state_mode="isolate_per_test" | run completes | fault_injection | Q5; AC-8.5 |
| 25 | `test_fr08_replacement_watchdog_is_told_every_group` | group_count="2"; fault="watchdog_killed" | every group is killed when the pipe closes | fault_injection | Q5; AC-8.5 |
| 26 | `test_fr08_watchdog_that_dies_during_an_outage_is_replaced` | command="sleep 30"; fence_after="0.6"; expected_state="interrupted"; fault="watchdog_killed"; state_mode="isolate_per_test" | the new watchdog stops the command | fault_injection | Q5; AC-8.5 |
| 27 | `test_fr08_renewal_connection_is_bounded_on_postgresql` | db_url="postgresql+pg8000://u:p@db.invalid/taskq"; network_timeout="5.0" | the socket wait is bounded | interface_contract | Step 2.5; AC-8.5 |
| 28 | `test_fr08_shipped_lease_times_and_own_renewal_connection` | lease_seconds="30"; renew_every="10"; fence_after="25"; network_timeout="5" | shipped times; renewal has its own engine | interface_contract | Step 2.5; AC-8.5 |
| 29 | `test_fr08_renewal_cost_does_not_grow_with_the_backlog` | backlog="300"; statement_limit="4"; state_mode="isolate_per_test" | all renewed by a fixed number of statements | boundary | Q3/NP-15; AC-8.5 |
| 30 | `test_fr08_backlog_is_renewed_in_batches_running_commands_first` | command="sleep 0.5"; batch_size="2"; queued_count="3"; state_mode="isolate_per_test" | batches of the size, the running command first | boundary | Q3; AC-8.5 |
| 31 | `test_fr08_renewal_goes_on_when_no_watchdog_can_be_started` | command="true"; attempts="1"; fault="watchdog_spawn_fails"; state_mode="isolate_per_test" | leases are still renewed | fault_injection | Q5; AC-8.5 |
| 32 | `test_fr08_command_keeps_its_result_without_a_watchdog` | command="sleep 0.3"; expected_state="done"; fault="watchdog_spawn_fails"; state_mode="isolate_per_test" | run recorded as done | fault_injection | Q5; AC-8.5 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-8.1-done | `result_task_status == expected_state` | 1 |
| AC-8.1-interrupted | `all(s == expected_state for s in result_task_statuses)` | 2 |
| AC-8.1-no-child | `result_live_child_count == 0` | 2 |
| AC-8.2-peak | `result_peak_running == int(max_concurrent)` | 3 |
| AC-8.2-all | `result_done_count == int(submitted)` | 3 |
| AC-8.3-dead | `result_pid_alive == (expected_alive == "True")` | 4 |
| AC-8.3-reaped | `result_returncode is not None and result_returncode != 0` | 4 |
| AC-8.4-raised | `result_raised == expected_raised` | 5 |
| AC-8.4-dead | `result_pid_alive == False` | 5 |
| T-06-group | `result_live_descendants == int(expected_alive)` | 6 |
| status-matches | `result_status_code == int(expected_status)` | 7, 11, 12 |
| AC-8.1-refused | `result_task_status == expected_state` | 7 |
| AC-8.4-first | `result_first_status == expected_first` | 8 |
| AC-8.4-second | `result_second_status == expected_second` | 8 |
| SAD33-bad-command-first | `result_first_status == expected_first` | 9, 10 |
| SAD33-bad-command-second | `result_second_status == expected_second` | 9, 10 |
| SAD33-delete-no-task | `result_task_rows == int(expected_rows)` | 11 |
| SAD33-delete-no-result | `result_result_rows == int(expected_rows)` | 11 |
| SAD33-delete-skip-claim | `result_spawn_count == int(expected_spawns)` | 12 |
| AC-8.5-deadline | `result_exit_code == -9` | 13, 20 |
| AC-8.5-all-killed | `result_killed_count == int(group_count)` | 14 |
| AC-8.5-forgotten | `result_child_alive == True` | 15 |
| AC-8.5-server-gone | `result_live_descendants == int(expected_alive)` | 16 |
| AC-8.5-interrupted | `result_task_status == expected_state` | 17, 26 |
| AC-8.5-recorded | `result_result_rows == 1` | 17 |
| AC-8.5-owner-kept | `result_active_run == new_owner` | 18 |
| AC-8.5-discarded | `result_result_rows == 0` | 18 |
| AC-8.5-late-claim | `result_task_status == expected_state` | 19 |
| AC-8.5-replaced | `result_replaced == True` | 20 |
| AC-8.5-still-watching | `result_survivor_exit == -9` | 21 |
| AC-8.5-own-signals | `result_watcher_alive == True` | 22 |
| AC-8.5-delete | `result_finished == True` | 23 |
| AC-8.5-retried | `result_task_status == expected_state` | 24 |
| AC-8.5-all-retold | `result_killed_count == int(group_count)` | 25 |
| AC-8.5-bounded | `result_connect_timeout == float(network_timeout)` | 27 |
| AC-8.5-times | `result_times == (float(lease_seconds), float(renew_every), float(fence_after))` | 28 |
| AC-8.5-own-connection | `result_own_engine == True` | 28 |
| AC-8.5-renewal-bounded | `bounds == [float(network_timeout)]` | 28 |
| AC-8.5-all-renewed | `result_renewed == int(backlog)` | 29 |
| AC-8.5-set-based | `result_statement_count <= int(statement_limit)` | 29 |
| AC-8.5-batched | `result_largest_batch == int(batch_size)` | 30 |
| AC-8.5-running-first | `result_first_renewed == run_id` | 30 |
| AC-8.5-still-renews | `result_complete == True` | 31 |
| AC-8.5-unguarded-result | `result_task_status == expected_state` | 32 |

### FR-09: Health checks and observability

**Classification**: API_ENDPOINT, INFRASTRUCTURE  
**Active Patterns**: NP-02, NP-07

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr09_healthz_returns_200_ok` | path="/healthz"; expected_status="200"; expected_value="ok"; state_mode="isolate_per_test" | body status ok | happy_path | Q1; AC-9.1 |
| 2 | `test_fr09_readyz_200_when_db_up_and_at_head` | path="/readyz"; revision="head"; expected_status="200"; state_mode="isolate_per_test" | 200 | happy_path | Q1; AC-9.2 |
| 3 | `test_fr09_readyz_503_when_db_unavailable` | fault="database_unreachable"; expected_status="503"; expected_type="/errors/not-ready"; state_mode="isolate_per_test" | 503; detail names the database | fault_injection | Q5/NP-07; AC-9.3 |
| 4 | `test_fr09_readyz_503_after_downgrade_one_revision` | downgrade_step="-1"; expected_status="503"; state_mode="isolate_per_test" | 503; detail names migration | negative_constraint | Q8; AC-9.4 |
| 5 | `test_fr09_metrics_reports_status_counts_latency_quantiles_rejections` | done_count="2"; failed_count="1"; rejected_requests="3"; expected_status="200"; fast_rows="60"; fast_ms="100"; mid_rows="37"; mid_ms="200"; slow_rows="3"; slow_ms="1000"; precondition="quantiles p50, p95, p99 derived in SAD OI-05; seed task_results rows under the done tasks with these duration_ms values, chosen so nearest-rank and linear interpolation agree"; state_mode="isolate_per_test" | counts, quantiles, rejection total | interface_contract | Step 2.5; AC-9.5 |
| 6 | `test_fr09_metrics_requires_admin_scope` | held_scope="write"; path="/v1/metrics"; expected_status="403"; state_mode="isolate_per_test" | 403 | validation | Q2/NP-02; AC-9.5 |
| 7 | `test_fr09_cli_healthcheck_exits_nonzero_when_not_ready` | argv="healthcheck"; revision="base"; precondition="behaviour derived in SAD OI-09"; state_mode="isolate_per_test"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | non-zero exit | interface_contract | Step 2.5 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2, 3, 4, 5, 6 |
| AC-9.1-body | `result_health_status == expected_value` | 1 |
| AC-9.2-no-failure | `result_failed_checks == []` | 2 |
| AC-9.3-type | `result_type == expected_type` | 3 |
| AC-9.3-detail | `"database" in result_detail.lower()` | 3 |
| AC-9.4-detail | `"migration" in result_detail.lower()` | 4 |
| AC-9.5-counts | `result_done_count == int(done_count)` | 5 |
| AC-9.5-failed | `result_failed_count == int(failed_count)` | 5 |
| AC-9.5-rejections | `result_rejected_count == int(rejected_requests)` | 5 |
| AC-9.5-quantiles | `all(q in result_quantiles for q in ["p50", "p95", "p99"])` | 5 |
| AC-9.5-p50 | `result_quantiles["p50"] == int(fast_ms)` | 5 |
| AC-9.5-p95 | `result_quantiles["p95"] == int(mid_ms)` | 5 |
| AC-9.5-p99 | `result_quantiles["p99"] == int(slow_ms)` | 5 |
| AC-9.5-forbidden | `result_type == "/errors/forbidden"` | 6 |
| CLI-healthcheck | `result_exit_code != 0` | 7 |

### FR-10: Error contract (RFC 7807)

**Classification**: API_ENDPOINT, SECURITY_CONTROL  
**Active Patterns**: NP-08, NP-09, NP-14

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_fr10_status_to_type_mapping` | trigger="empty_command"; expected_status="422"; expected_type="/errors/validation"; state_mode="isolate_per_test" | 422 with /errors/validation | validation | Q2; AC-10.5 |
| 2 | `test_fr10_status_to_type_mapping_401` | trigger="no_key"; expected_status="401"; expected_type="/errors/unauthenticated"; state_mode="isolate_per_test" | 401 with /errors/unauthenticated | validation | Q2; AC-10.5 |
| 3 | `test_fr10_status_to_type_mapping_403` | trigger="low_scope"; expected_status="403"; expected_type="/errors/forbidden"; state_mode="isolate_per_test" | 403 with /errors/forbidden | validation | Q2; AC-10.5 |
| 4 | `test_fr10_status_to_type_mapping_404` | trigger="unknown_id"; expected_status="404"; expected_type="/errors/not-found"; state_mode="isolate_per_test" | 404 with /errors/not-found | validation | Q2; AC-10.5 |
| 5 | `test_fr10_status_to_type_mapping_409` | trigger="duplicate_name"; expected_status="409"; expected_type="/errors/conflict"; state_mode="isolate_per_test" | 409 with /errors/conflict | validation | Q2; AC-10.5 |
| 6 | `test_fr10_status_to_type_mapping_429` | trigger="burst_exhausted"; expected_status="429"; expected_type="/errors/rate-limited"; state_mode="isolate_per_test" | 429 with /errors/rate-limited | validation | Q2; AC-10.5 |
| 7 | `test_fr10_status_to_type_mapping_503` | trigger="database_unreachable"; path="/v1/tasks"; expected_status="503"; expected_type="/errors/not-ready"; state_mode="isolate_per_test" | 503 with /errors/not-ready | validation | Q2; AC-10.5 |
| 8 | `test_fr10_status_to_type_mapping_500` | trigger="handler_raises"; expected_status="500"; expected_type="/errors/internal"; state_mode="isolate_per_test" | 500 with /errors/internal | validation | Q2; AC-10.5 |
| 9 | `test_fr10_all_non_2xx_responses_are_problem_json` | method="GET"; path="/no-such-route"; expected_status="404"; expected_media="application/problem+json"; state_mode="isolate_per_test" | framework 404 is problem+json | negative_constraint | Q8; AC-10.1 |
| 10 | `test_fr10_all_non_2xx_responses_are_problem_json_405` | method="PUT"; path="/healthz"; expected_status="405"; expected_media="application/problem+json"; state_mode="isolate_per_test" | framework 405 is problem+json | validation | Q2; AC-10.1 |
| 11 | `test_fr10_problem_body_has_required_fields` | trigger="unknown_id"; expected_status="404"; state_mode="isolate_per_test" | six fields present | happy_path | Q1; AC-10.2 |
| 12 | `test_fr10_detail_hides_sql_stack_paths_schema` | exception_text="SELECT * FROM tasks at /srv/app.py Traceback"; expected_status="500"; state_mode="isolate_per_test" | fixed safe detail | negative_constraint | Q8; AC-10.3 |
| 13 | `test_fr10_correlation_id_in_header_body_and_log` | trigger="unknown_id"; expected_status="404"; state_mode="isolate_per_test" | same id in header, body, log | happy_path | Q6/NP-09; AC-10.4 |
| 14 | `test_fr10_unexpected_exception_returns_500_internal` | raised="RuntimeError"; expected_status="500"; expected_type="/errors/internal"; state_mode="isolate_per_test" | 500 /errors/internal | fault_injection | Q5; AC-10.5 |
| 15 | `test_sec_t10_internal_error_body_is_generic` | exception_text="password=hunter2 /var/db"; expected_status="500"; state_mode="isolate_per_test" | body omits exception text | nfr_pattern | Q6/1c/NP-08, NP-14; SEC: T-10 |
| 16 | `test_sec_t12_correlation_id_in_response_and_log` | trigger="handler_raises"; expected_status="500"; state_mode="isolate_per_test" | 500 response and log share the id | nfr_pattern | Q6/1c/NP-09; SEC: T-12 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 |
| AC-10.5-type | `result_type == expected_type` | 1, 2, 3, 4, 5, 6, 7, 8 |
| AC-10.5-body-status | `result_body_status == int(expected_status)` | 1, 2, 3, 4, 5, 6, 7, 8 |
| AC-10.1-media | `expected_media in result_content_type` | 9, 10 |
| AC-10.2-fields | `all(k in result_body for k in ["type", "title", "status", "detail", "instance", "correlation_id"])` | 11 |
| AC-10.3-no-echo | `all(f not in result_detail for f in ["SELECT", "tasks", "/srv/", "Traceback"])` | 12 |
| AC-10.4-header | `result_header_correlation_id == result_body_correlation_id` | 13 |
| AC-10.4-log | `result_body_correlation_id in result_log_text` | 13 |
| AC-10.5-internal | `result_type == expected_type` | 14 |
| T-10-generic | `exception_text not in result_body_text` | 15 |
| T-12-header | `len(result_header_correlation_id) > 0` | 16 |
| T-12-log | `result_header_correlation_id in result_log_text` | 16 |

---

## Non-Functional Requirement Test Cases (Integration level)

### NFR-01: Performance and query efficiency

**Classification**: INFRASTRUCTURE  
**Active Patterns**: NP-06, NP-12

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr01_get_task_p95_under_30ms_with_10k_rows` | rows="10000"; rate_burst="1000000"; state_mode="shared"; p95_budget_ms="30"; rounds="100"; precondition="module fixture seeds 10000 rows; read-only" | p95 below 30 ms | nfr_pattern | Q6/NP-06; AC-N1.1 |
| 2 | `test_nfr01_list_tasks_p95_under_80ms_with_10k_rows` | rows="10000"; rate_burst="1000000"; state_mode="shared"; limit="50"; p95_budget_ms="80"; rounds="100" | p95 below 80 ms | nfr_pattern | Q6/NP-06; AC-N1.2 |
| 3 | `test_nfr01_list_sql_statement_count_constant` | small_rows="1"; large_rows="50"; limit="50"; state_mode="isolate_per_test" | equal statement counts | nfr_pattern | Q6/NP-12; AC-N1.3 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-N1.1-p95 | `result_p95_ms < float(p95_budget_ms)` | 1 |
| AC-N1.2-p95 | `result_p95_ms < float(p95_budget_ms)` | 2 |
| AC-N1.3-constant | `result_statement_count_small == result_statement_count_large` | 3 |

### NFR-02: HTTP and data-layer security

**Classification**: SECURITY_CONTROL  
**Active Patterns**: NP-02, NP-08

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr02_forbidden_response_does_not_leak_existence` | held_scope="write"; method="DELETE"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403"; state_mode="isolate_per_test" | identical 403 for known and unknown id | nfr_pattern | Q6/NP-02; AC-N2.4 |
| 2 | `test_nfr02_internal_error_body_has_no_stack_sql_path` | exception_text="INSERT INTO tasks /opt/x.py"; expected_status="500"; state_mode="isolate_per_test" | no stack, SQL or path | nfr_pattern | Q6/NP-08; AC-N2.5 |
| 3 | `test_nfr02_cors_denies_all_origins_by_default` | cors_origins=""; origin="http://evil.example"; state_mode="isolate_per_test" | no allow-origin header | negative_constraint | Q8; AC-N2.6 |
| 4 | `test_nfr02_cors_allows_only_configured_origins` | cors_origins="http://ok.example"; origin="http://ok.example"; other_origin="http://evil.example"; state_mode="isolate_per_test" | only the configured origin is allowed | happy_path | Q1; AC-N2.6 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2 |
| AC-N2.4-same | `result_detail_existing == result_detail_unknown` | 1 |
| AC-N2.5-clean | `all(f not in result_body_text for f in ["INSERT", "/opt/", "Traceback"])` | 2 |
| AC-N2.6-deny | `"access-control-allow-origin" not in result_headers` | 3 |
| AC-N2.6-allow | `result_allow_origin == origin` | 4 |
| AC-N2.6-other | `result_other_allow_origin != other_origin` | 4 |

### NFR-03: Error handling, transactions, async correctness

**Classification**: INFRASTRUCTURE  
**Active Patterns**: NP-07, NP-13, NP-15

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr03_request_transaction_commit_and_rollback_boundary` | fault="raise_after_insert"; expected_rows="0"; expected_status="500"; state_mode="isolate_per_test" | failed request leaves no row | fault_injection | Q5; AC-N3.1 |
| 2 | `test_nfr03_db_failure_yields_readyz_503_without_endless_retry` | fault="database_unreachable"; max_attempts="1"; deadline_seconds="5"; expected_status="503"; state_mode="isolate_per_test" | one attempt, prompt 503 | fault_injection | Q5/NP-07; AC-N3.4 |
| 3 | `test_nfr03_timeout_leaves_no_orphan_process` | command="sleep 30"; task_timeout="0.2"; loop_count="5"; expected_orphans="0"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | no live child after 5 timeouts | nfr_pattern | Q6/NP-15; AC-N3.5 |
| 4 | `test_nfr03_failed_migration_rolls_back_to_previous_revision` | fault="v3_data_move_raises"; start_revision="v2"; db_kind="sqlite_file"; state_mode="isolate_per_test" | revision stays v2, schema and data unchanged | fault_injection | Q5; AC-N3.6 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1, 2 |
| AC-N3.1-rollback | `result_row_count == int(expected_rows)` | 1 |
| AC-N3.4-attempts | `result_connect_attempts <= int(max_attempts)` | 2 |
| AC-N3.4-prompt | `result_elapsed_seconds < float(deadline_seconds)` | 2 |
| AC-N3.5-none | `result_live_child_count == int(expected_orphans)` | 3 |
| AC-N3.6-revision | `result_current_revision == start_revision` | 4 |
| AC-N3.6-no-partial | `"task_results" not in result_tables` | 4 |

### NFR-04: Sensitive data redaction

**Classification**: SECURITY_CONTROL  
**Active Patterns**: NP-08, NP-09

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr04_secret_lines_redacted_in_logs_and_error_bodies` | secret_line="Bearer abc.def.ghi"; expected_line="[REDACTED]"; state_mode="isolate_per_test" | redacted in log and body | nfr_pattern | Q6/NP-08; AC-N4.1 |
| 2 | `test_nfr04_db_url_password_absent_from_metrics_response` | db_password="s3cretpw"; expected_status="200"; precondition="settings carry a URL with this password while the app uses an injected SQLite engine"; state_mode="isolate_per_test" | password absent from metrics | negative_constraint | Q8; AC-N4.2 |
| 3 | `test_nfr04_api_key_plaintext_never_persisted` | scope="write"; state_mode="isolate_per_test"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | plaintext in no database or log file | negative_constraint | Q8; AC-N4.3 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-N4.1-log | `secret_line not in result_log_text` | 1 |
| AC-N4.1-body | `secret_line not in result_body_text` | 1 |
| AC-N4.1-marker | `expected_line in result_log_text` | 1 |
| status-matches | `result_status_code == int(expected_status)` | 2 |
| AC-N4.2-metrics | `db_password not in result_body_text` | 2 |
| AC-N4.3-absent | `result_plaintext not in result_persisted_bytes` | 3 |

### NFR-05: Documentation coverage

**Classification**: INFRASTRUCTURE  
**Active Patterns**: none

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr05_openapi_operations_have_summary_and_description` | path="/openapi.json"; expected_missing="0"; expected_status="200" | every operation documented | interface_contract | Step 2.5; AC-N5.2 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| status-matches | `result_status_code == int(expected_status)` | 1 |
| AC-N5.2-none | `result_missing_count == int(expected_missing)` | 1 |

### NFR-09: Verification authenticity

**Classification**: INFRASTRUCTURE  
**Active Patterns**: NP-10

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr09_migrations_tested_on_real_sqlite_file` | db_kind="sqlite_file"; state_mode="isolate_per_test" | database file exists on disk after upgrade | integration | Q7/FR-07; AC-N9.5 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-N9.5-file | `result_database_file_size > 0` | 1 |

### NFR-10: Integration coverage

**Classification**: INTEGRATION  
**Active Patterns**: NP-03, NP-10

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_nfr10_crud_full_chain` | name="chain"; command="echo hi"; expected_statuses="201,200,200,204,404"; state_mode="isolate_per_test" | create, get, list, delete, get | integration | Q7/FR-01; AC-N10.3 |
| 2 | `test_nfr10_each_error_code_401_403_404_409_422_429_503` | trigger="no_key"; expected_status="401"; state_mode="isolate_per_test" | 401 end to end | validation | Q2; AC-N10.3 |
| 3 | `test_nfr10_each_error_code_403` | trigger="low_scope"; expected_status="403"; state_mode="isolate_per_test" | 403 end to end | validation | Q2; AC-N10.3 |
| 4 | `test_nfr10_each_error_code_404` | trigger="unknown_id"; expected_status="404"; state_mode="isolate_per_test" | 404 end to end | validation | Q2; AC-N10.3 |
| 5 | `test_nfr10_each_error_code_409` | trigger="duplicate_name"; expected_status="409"; state_mode="isolate_per_test" | 409 end to end | validation | Q2; AC-N10.3 |
| 6 | `test_nfr10_each_error_code_422` | trigger="empty_command"; expected_status="422"; state_mode="isolate_per_test" | 422 end to end | validation | Q2; AC-N10.3 |
| 7 | `test_nfr10_each_error_code_429` | trigger="burst_exhausted"; expected_status="429"; state_mode="isolate_per_test" | 429 end to end | validation | Q2; AC-N10.3 |
| 8 | `test_nfr10_each_error_code_503` | trigger="database_unreachable"; path="/v1/tasks"; expected_status="503"; state_mode="isolate_per_test" | 503 end to end | validation | Q2; AC-N10.3 |
| 9 | `test_nfr10_migration_round_trip` | db_kind="sqlite_file"; downgrade_step="v2"; state_mode="isolate_per_test" | data equal after down and up | integration | Q7/FR-07; AC-N10.3 |
| 10 | `test_nfr10_rate_limit_trigger_and_recovery` | burst="1"; rate_per_sec="0.01"; advance_seconds="100"; precondition="the app uses an injected rate-limit clock that the test advances; no sleeping"; expected_statuses="200,429,200"; state_mode="isolate_per_test" | limited then recovered | integration | Q7/FR-05; AC-N10.3 |
| 11 | `test_nfr10_graceful_drain` | command="sleep 0.3"; drain_timeout="5"; expected_state="done"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | lifespan shutdown waits for the run | integration | Q7/FR-08; AC-N10.3 |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| AC-N10.3-chain | `",".join(result_status_codes) == expected_statuses` | 1 |
| status-matches | `result_status_code == int(expected_status)` | 2, 3, 4, 5, 6, 7, 8 |
| AC-N10.3-media | `result_content_type == "application/problem+json"` | 2, 3, 4, 5, 6, 7, 8 |
| AC-N10.3-rows | `result_rows_after == result_rows_before` | 9 |
| AC-N10.3-recovery | `",".join(result_status_codes) == expected_statuses` | 10 |
| AC-N10.3-drain | `result_task_status == expected_state` | 11 |

---

## Deferred to Downstream Phases

Unit and static NFR tests. P3 implements each one and reads the thresholds declared here.

| # | NFR | Test Function | Layer | Inputs | Title |
|---|---|---|---|---|---|
| 1 | NFR-02 | `test_nfr02_no_shell_true_eval_exec_in_source` | static | shell_true_hits="0"; eval_hits="0"; builtin_exec_hits="0"; precondition="exec matched as the builtin call only, so create_subprocess_exec is excluded (SRS OI-04 open)" | AC-N2.1: no shell true eval exec in source |
| 2 | NFR-02 | `test_nfr02_no_sql_string_concatenation` | static | sql_concat_hits="0" | AC-N2.2: no sql string concatenation |
| 3 | NFR-02 | `test_nfr02_api_key_hashed_and_compared_in_constant_time` | unit | hash_hex_length="64"; min_compare_digest_calls="1" | AC-N2.3: api key hashed and compared in constant time |
| 4 | NFR-02 | `test_nfr02_bandit_reports_no_high_or_medium` | static | bandit_high="0"; bandit_medium="0" | AC-N2.7: bandit reports no high or medium |
| 5 | NFR-03 | `test_nfr03_no_bare_except_or_except_exception_pass` | static | bare_except_hits="0"; except_pass_hits="0" | AC-N3.2: no bare except or except exception pass |
| 6 | NFR-03 | `test_nfr03_cancelled_error_is_reraised` | unit | swallowed_cancellations="0" | AC-N3.3: cancelled error is reraised |
| 7 | NFR-04 | `test_nfr04_secret_lines_redacted_in_output_tails` | unit | unredacted_lines="0"; secret_shapes="4"; sk_line="key sk-abcdefgh12345678"; token_line="token=abc123secret"; bearer_line="Bearer abc.def.ghi"; postgres_line="postgres://user:pgpw@db.example/taskq"; stderr_line="token=errsecret123"; tail_fields="stdout_tail,stderr_tail"; driver_url_line="postgresql+pg8000://user:s3cretpw@db.example/taskq"; password_hits="0" | AC-N4.1: secret lines redacted in output tails |
| 8 | NFR-04 | `test_nfr04_db_url_password_absent_from_logs_and_errors` | unit | password_hits="0" | AC-N4.2: db url password absent from logs and errors |
| 9 | NFR-05 | `test_nfr05_public_symbols_have_docstrings_with_requirement_refs` | static | docstring_coverage_pct="100" | AC-N5.1: public symbols have docstrings with requirement refs |
| 10 | NFR-06 | `test_nfr06_importlinter_declares_layers_contract` | static | layer_count="4" | AC-N6.1: importlinter declares layers contract |
| 11 | NFR-06 | `test_nfr06_config_and_errors_independence_contract` | static | independent_modules="2" | AC-N6.2: config and errors independence contract |
| 12 | NFR-06 | `test_nfr06_forbidden_contract_blocks_sqlalchemy_outside_repository` | static | min_broken_contracts_on_injected_import="1" | AC-N6.3: forbidden contract blocks sqlalchemy outside repository |
| 13 | NFR-06 | `test_nfr06_lint_imports_exits_zero` | static | exit_status="0" | AC-N6.4: lint imports exits zero |
| 14 | NFR-06 | `test_nfr06_importlinter_has_no_wildcard_ignores_or_downgrade` | static | ignore_imports_entries="0" | AC-N6.5: importlinter has no wildcard ignores or downgrade |
| 15 | NFR-07 | `test_nfr07_requirements_pinned_and_lock_complete` | static | unpinned_count="0"; missing_from_lock="0" | AC-N7.1: requirements pinned and lock complete |
| 16 | NFR-07 | `test_nfr07_dependency_licenses_within_allowlist` | static | disallowed_licenses="0" | AC-N7.2: dependency licenses within allowlist |
| 17 | NFR-07 | `test_nfr07_license_scan_covers_full_dependency_tree` | static | unscanned_dependencies="0" | AC-N7.3: scan includes transitive dependencies |
| 18 | NFR-07 | `test_nfr07_sbom_lists_name_version_license_and_direct_flag` | static | required_fields="4"; incomplete_entries="0" | AC-N7.4: sbom lists name version license and direct flag |
| 19 | NFR-08 | `test_nfr08_mutation_testing_enabled_in_harness_config` | static | mutation_flag_count="1" | AC-N8.1: mutation testing enabled in harness config |
| 20 | NFR-08 | `test_nfr08_mutation_scope_service_repository_with_reason` | static | scoped_layers="2"; min_reason_count="1" | AC-N8.3: mutation scope service repository with reason |
| 21 | NFR-09 | `test_nfr09_test_config_excludes_no_tests` | static | exclusion_hits="0" | AC-N9.4: test config excludes no tests |
| 22 | NFR-10 | `test_nfr10_integration_tests_use_asgi_transport_not_handlers` | static | direct_handler_calls="0" | AC-N10.2: integration tests use asgi transport not handlers |
| 23 | NFR-11 | `test_nfr11_maintainability_index_lloc_weighted_at_least_80` | static | mi_floor="80" | AC-N11.1: maintainability index lloc weighted at least 80 |
| 24 | NFR-11 | `test_nfr11_function_cyclomatic_complexity_at_most_10` | static | cc_max="10" | AC-N11.2: function cyclomatic complexity at most 10 |
| 25 | NFR-11 | `test_nfr11_file_line_and_directory_file_limits` | static | max_file_lines="400"; max_dir_files="15" | AC-N11.3: file line and directory file limits |
| 26 | NFR-11 | `test_nfr11_api_handlers_at_most_40_lines` | static | handler_max_lines="40" | AC-N11.4: api handlers at most 40 lines |
| 27 | NFR-12 | `test_nfr12_verify_system_runs_alembic_upgrade_head` | static | min_upgrade_head_steps="1" | AC-N12.1: verify system runs alembic upgrade head |
| 28 | NFR-12 | `test_nfr12_verify_system_runs_full_test_suite` | static | min_full_suite_steps="1" | AC-N12.2: verify system runs full test suite |
| 29 | NFR-12 | `test_nfr12_verify_system_smokes_healthz_and_readyz` | static | smoked_endpoints="2" | AC-N12.3: verify system smokes healthz and readyz |
| 30 | NFR-12 | `test_nfr12_verify_system_runs_downgrade_base_then_upgrade` | static | min_round_trip_steps="1" | AC-N12.4: verify system runs downgrade base then upgrade |
| 31 | NFR-12 | `test_nfr12_env_example_declares_12_taskq_vars_with_comments` | static | taskq_var_count="12"; uncommented_vars="0" | AC-N12.6: env example declares 12 taskq vars with comments |

Criteria with no test function:

Deferred: AC-N8.2 — `mutmut run` mutation score (NFR-08), not a TEST_SPEC case.
Deferred: AC-N9.1, AC-N9.2 — the harness zero-skip check over its own pytest run (phase_truth_verifier), not a TEST_SPEC case.
Deferred: AC-N9.3 — the ast-assertions scanner, not a TEST_SPEC case.
Deferred: AC-N9.6 — the harness traceability check that sets VERIFIED from executed results, not a TEST_SPEC case.
Deferred: AC-N9.7 — the pytest-cov line-coverage run at the gates, not a TEST_SPEC case.
Deferred: AC-N10.1 — the pytest-cov-integration run over tests/integration, not a TEST_SPEC case.
Deferred: AC-N12.5 — `make verify-system` (system-verification tool at Gates 2-4), not a TEST_SPEC case.

---

## Cross-Cutting Test Cases

### Infrastructure and Middleware Integration

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_app_entrypoint_wires_middleware_auth_executor_and_database` | entrypoint="taskq_api.app:app"; command="echo hi"; expected_final_state="done"; state_mode="isolate_per_test"; subprocess_mode="in_process"; shared_TASKQ_HOME="false" | task ends done and the response carries a correlation id | integration | Q7/FR-02; create and run over HTTP, then read the row and correlation header |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| X-final-state | `result_task_status == expected_final_state` | 1 |
| X-correlation-header | `len(result_header_correlation_id) > 0` | 1 |

### Deployment Smoke

| # | Test Function | Inputs | Expected | Type | Derivation |
|---|---|---|---|---|---|
| 1 | `test_app_starts_and_health_endpoint_returns_200` | command="uvicorn taskq_api.app:app"; path="/healthz"; expected_status="200"; subprocess_mode="out_of_process"; shared_TASKQ_HOME="false" | /healthz answers 200 | smoke | Step 2.5; deployment |

**Sub-assertions**:

| rule_id | predicate | applies_to |
|---|---|---|
| X-health-status | `result_status_code == int(expected_status)` | 1 |

### Interfaces without a case

`python -m taskq_api seed` is named in SPEC §1 but its behaviour is undefined (SRS OI-09), so no assertion can be stated for it.

---

## Summary

| Metric | Count |
|---|---|
| FRs covered | 10 |
| NFRs covered | 12 |
| Total test cases | 223 (192 catalogued + 31 deferred) |
| By type: happy_path | 24 |
| By type: validation | 41 |
| By type: boundary | 14 |
| By type: state_transition | 14 |
| By type: fault_injection | 21 |
| By type: nfr_pattern | 32 |
| By type: integration | 9 |
| By type: negative_constraint | 20 |
| By type: interface_contract | 16 |
| By type: smoke | 1 |
| Unit/static NFR declarations (Deferred table) | 31 |
| Property tests (not counted above) | 4 |
| Active NFR patterns applied | NP-01, NP-02, NP-03, NP-04, NP-06, NP-07, NP-08, NP-09, NP-10, NP-11, NP-12, NP-13, NP-14, NP-15 |
