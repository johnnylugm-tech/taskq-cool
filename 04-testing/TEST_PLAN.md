# TEST_PLAN.md — taskq-api (Phase 4)

Sources: `01-requirements/SRS.md`, `.methodology/quality_manifest.json`, `TEST_INVENTORY.yaml`, `02-architecture/TEST_SPEC.md`.

This is a plan. It records no execution result; results belong in `TEST_RESULTS.md`.

## 1. Strategy

- Levels: unit, static and integration, per `TEST_INVENTORY.yaml`. Integration cases under `03-development/tests/integration/` drive the app with `httpx.AsyncClient(transport=ASGITransport(app))`.
- Environment: Python 3.11 project venv; a fresh SQLite file database per test unless the input states otherwise.
- Run: `pytest 03-development/tests -q`; coverage: `pytest 03-development/tests --cov=03-development/src --cov-report=term`.
- Exit criteria: all tests pass with 0 skipped; line coverage 100%; integration coverage >= 80%; mutation score >= 70; `make verify-system` prints `verify-system: PASS`.

## 2. Conventions

- IDs present in `TEST_INVENTORY.yaml` are kept with their test function; all other IDs continue the numbering after the inventory.
- Category: Positive, Negative, Boundary, Edge (fault injection, state transition, attack and concurrency cases).
- Priority: P0 security, data integrity (FR-07), timeout, cancellation, drain and concurrency; P1 other functional and compliance; P2 documentation and readability.
- "PLANNED (not implemented)" marks a case with no test function yet. "suite-level command" is verified by the named command.

## 3. Risks and open points

- R1 (v3 data migration loss) and R5 (N+1) are rated high in SRS section 8: covered under FR-07, FR-06 and NFR-01.
- OI-02: SRS AC-7.2 names `tasks` and `api_keys` for v1; TEST_SPEC also expects `rate_buckets`.
- OI-04: the `exec(` grep is read as the builtin call only, so `create_subprocess_exec` is excluded.
- OI-05, OI-07, OI-08, OI-09: expected values for quantiles, `interrupted`, DELETE/re-run status and CLI subcommands come from design decisions, not from SPEC.md.

## 4. Functional requirement cases

### FR-01: Task resource CRUD API

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR01-01 | `test_fr01_create_task_validated_by_task_create_model` | AC-1.1 | create task validated by task create model | command="echo hi"; name="t1"; expected_model="TaskCreate"; expected_status="201" | 201; body parsed by TaskCreate | Positive | P1 |
| TC-FR01-02 | `test_fr01_create_task_with_write_key_returns_201_and_id` | AC-1.2 | create task with write key returns 201 and id | command="echo hi"; name="t2"; scope="write"; expected_status="201" | 201 with task id | Positive | P1 |
| TC-FR01-03 | `test_fr01_get_task_returns_all_fields` | AC-1.3 | get task returns all fields | command="echo hi"; name="t3"; expected_status="200" | 200 with id, command, name, status, created_at | Positive | P1 |
| TC-FR01-04 | `test_fr01_list_tasks_filters_by_status` | AC-1.4 | list tasks filters by status | pending_count="3"; done_count="2"; status_filter="done"; expected_status="200"; expected_count="2" | only the 2 done tasks | Positive | P1 |
| TC-FR01-05 | `test_fr01_list_tasks_applies_limit_and_cursor` | AC-1.4 | list tasks applies limit and cursor | row_count="5"; limit="2"; expected_status="200"; expected_count="2" | page 1 has 2 items and a cursor; page 2 has the next 2 | Positive | P1 |
| TC-FR01-06 | `test_fr01_delete_task_removes_task_and_results_in_one_transaction` | AC-1.5 | delete task removes task and results in one transaction | seeded_result_rows="2"; seeded_tag_links="1"; scope="admin"; expected_status="204"; expected_remaining="0" | 204; task, results, tag links gone together | Positive | P1 |
| TC-FR01-07 | `test_fr01_empty_command_rejected` | AC-1.6 | empty command rejected | command=""; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-08 | `test_fr01_command_over_1000_chars_rejected` | AC-1.6 | command over 1000 chars rejected | command_char="a"; command_length="1001"; expected_valid="False" | rejected | Boundary | P1 |
| TC-FR01-09 | `test_fr01_command_with_blacklisted_injection_chars_rejected` | AC-1.6 | command with blacklisted injection chars rejected | command="echo a; rm b"; expected_valid="False"; precondition="forbidden set decided under FR-01-deferred (SRS section 7); this row is the semicolon, cases 22-27 are the other six" | rejected | Negative | P1 |
| TC-FR01-10 | `test_fr01_invalid_body_returns_422_problem_json` | AC-1.6 | invalid body returns 422 problem json | command=""; name="bad"; expected_status="422"; expected_media="application/problem+json" | 422 problem+json | Negative | P1 |
| TC-FR01-11 | `test_fr01_duplicate_name_returns_409` | AC-1.7 | duplicate name returns 409 | name="dup"; command="echo hi"; create_count="2"; expected_status="409" | second create is 409 | Negative | P1 |
| TC-FR01-12 | `test_fr01_unknown_task_id_returns_404_problem_json` | AC-1.8 | unknown task id returns 404 problem json | task_id="00000000-0000-0000-0000-000000000000"; expected_status="404"; expected_type="/errors/not-found" | 404 problem+json | Negative | P1 |
| TC-FR01-13 | `test_fr01_list_pagination_is_cursor_based_not_offset` | AC-1.9 | list pagination is cursor based not offset | row_count="6"; limit="2"; inserted_between_pages="1"; expected_status="200" | no item repeats or is skipped; no non-zero SQL OFFSET | Negative | P1 |
| TC-FR01-14 | `test_fr01_list_default_limit_is_50` | AC-1.10 | list default limit is 50 | row_count="60"; expected_status="200"; expected_count="50" | 50 items | Boundary | P1 |
| TC-FR01-15 | `test_fr01_list_limit_200_accepted` | AC-1.10 | list limit 200 accepted | row_count="210"; limit="200"; expected_status="200"; expected_count="200" | 200 items | Boundary | P1 |
| TC-FR01-16 | `test_fr01_list_limit_over_200_returns_422` | AC-1.10 | list limit over 200 returns 422 | limit="201"; expected_status="422" | 422 | Boundary | P1 |
| TC-FR01-17 | `test_fr01_command_at_1000_chars_accepted` | AC-1.6 | command at 1000 chars accepted | command_char="a"; command_length="1000"; expected_valid="True" | accepted | Boundary | P1 |
| TC-FR01-18 | `test_sec_t08_injection_input_treated_as_data` | SEC: T-08 | injection input treated as data | status_filter="done' OR '1'='1"; expected_status="422" | query parameter rejected, tables intact | Edge | P0 |
| TC-FR01-19 | `test_fr01_delete_task_failure_keeps_task_results_and_tag_links` | AC-1.5 | delete task failure keeps task results and tag links | fault="task_row_delete_raises"; seeded_result_rows="2"; seeded_tag_links="1"; scope="admin"; expected_status="500"; precondition="an engine event raises on the DELETE of the tasks row, after the result and tag-link deletes of the SAD 3.3 order have run" | 500; task, both results and the tag link all remain | Edge | P1 |
| TC-FR01-20 | `test_fr01_undecodable_cursor_returns_422` | SEC: T-08 | undecodable cursor returns 422 | cursor="%%%not-a-cursor"; expected_status="422"; expected_type="/errors/validation" | 422 problem+json, tables intact | Negative | P1 |
| TC-FR01-21 | `test_fr01_wrong_typed_cursor_returns_422` | SEC: T-08 | wrong typed cursor returns 422 | cursor_created_at="not-a-timestamp"; cursor_id="not-a-task-id"; expected_status="422"; expected_type="/errors/validation"; precondition="build the cursor with the same encoding as a cursor the API returned, replacing its two keyset values" | decodes but fails the type check: 422 | Negative | P1 |
| TC-FR01-22 | `test_fr01_command_with_blacklisted_injection_chars_rejected_pipe` | AC-1.6 | command with blacklisted injection chars rejected pipe | command="echo a \| rm b"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-23 | `test_fr01_command_with_blacklisted_injection_chars_rejected_ampersand` | AC-1.6 | command with blacklisted injection chars rejected ampersand | command="echo a & rm b"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-24 | `test_fr01_command_with_blacklisted_injection_chars_rejected_dollar` | AC-1.6 | command with blacklisted injection chars rejected dollar | command="echo $HOME"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-25 | `test_fr01_command_with_blacklisted_injection_chars_rejected_greater_than` | AC-1.6 | command with blacklisted injection chars rejected greater than | command="echo a > b"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-26 | `test_fr01_command_with_blacklisted_injection_chars_rejected_less_than` | AC-1.6 | command with blacklisted injection chars rejected less than | command="echo a < b"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-27 | `test_fr01_command_with_blacklisted_injection_chars_rejected_backtick` | AC-1.6 | command with blacklisted injection chars rejected backtick | command="echo `id`"; expected_valid="False" | rejected | Negative | P1 |
| TC-FR01-28 | `test_fr01_pagination_pages_partition_property` | - | property test PROP-FR01-pages-partition | generated inputs (property-based) | invariant holds: `sorted(result_paged_ids) == sorted(result_all_ids)` | Edge | P1 |

### FR-02: Task execution endpoints

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR02-01 | `test_fr02_run_returns_202_with_run_id` | AC-2.1 | run returns 202 with run id | command="echo hi"; expected_status="202" | 202 with run_id | Positive | P1 |
| TC-FR02-02 | `test_fr02_runner_uses_create_subprocess_exec_with_shlex_args_no_shell` | AC-2.2 | runner uses create subprocess exec with shlex args no shell | command="echo 'a b' c"; expected_argc="3"; expected_shell="False" | argv is echo, a b, c; no shell | Negative | P0 |
| TC-FR02-03 | `test_fr02_runner_applies_task_timeout_setting` | AC-2.2 | runner applies task timeout setting | command="sleep 5"; task_timeout="0.2"; expected_state="timeout" | run ends as timeout near 0.2 s | Edge | P0 |
| TC-FR02-04 | `test_fr02_state_pending_running_done` | AC-2.3 | state pending running done | command="true"; initial_state="pending"; expected_state="done" | pending, running, done | Edge | P1 |
| TC-FR02-05 | `test_fr02_state_running_to_failed_on_nonzero_exit` | AC-2.3 | state running to failed on nonzero exit | command="false"; expected_state="failed"; expected_exit="1" | failed, exit_code 1 | Edge | P1 |
| TC-FR02-06 | `test_fr02_state_running_to_timeout` | AC-2.3 | state running to timeout | command="sleep 5"; task_timeout="0.2"; expected_state="timeout" | timeout | Edge | P0 |
| TC-FR02-07 | `test_fr02_run_result_persisted_to_task_results` | AC-2.4 | run result persisted to task results | command="echo hi"; expected_exit="0"; expected_tail="hi" | one task_results row with all five fields | Positive | P1 |
| TC-FR02-08 | `test_fr02_list_runs_returns_history_newest_first` | AC-2.5 | list runs returns history newest first | run_count="3"; command="true"; expected_status="200" | 3 runs, newest first | Positive | P1 |
| TC-FR02-09 | `test_fr02_timed_out_task_reads_200_with_status_timeout` | AC-2.6 | timed out task reads 200 with status timeout | command="sleep 5"; task_timeout="0.2"; expected_status="200"; expected_state="timeout" | GET returns 200, status timeout | Positive | P0 |
| TC-FR02-10 | `test_fr02_run_unknown_task_returns_404` | AC-2.1 | run unknown task returns 404 | task_id="00000000-0000-0000-0000-000000000000"; expected_status="404" | 404, nothing spawned | Negative | P1 |
| TC-FR02-11 | `test_fr02_concurrent_run_requests_single_reservation` | - | concurrent run requests single reservation | command="sleep 1"; concurrent_requests="10"; expected_accepted="1"; expected_conflicts="9"; precondition="SAD 3.3 reserve-before-202; SRS OI-08" | exactly one 202, nine 409, one spawn | Edge | P0 |
| TC-FR02-12 | `test_fr02_rerun_after_finished_task_is_accepted` | AC-2.3 | rerun after finished task is accepted | command="true"; prior_state="done"; expected_status="202"; precondition="run once and wait for done; behaviour derived in SAD OI-08" | 202 and a second history row | Edge | P1 |
| TC-FR02-13 | `test_sec_t05_shell_metacharacters_not_interpreted` | SEC: T-05 | shell metacharacters not interpreted | command="echo hi && touch pwned"; marker_name="pwned"; expected_exists="False"; precondition="seed the task row directly so input validation does not mask the runner" | metacharacters are literal arguments | Edge | P0 |
| TC-FR02-14 | `test_sec_t07_child_env_excludes_taskq_settings` | SEC: T-07 | child env excludes taskq settings | command="awk 'BEGIN{print ENVIRON[ARGV[1]] ENVIRON[ARGV[2]] ENVIRON[ARGV[3]]}' T07_MARKER TASKQ_DB_URL TASKQ_T07_SENTINEL"; marker_value="t07-marker-visible"; db_url_value="sqlite:///sentinel.db"; sentinel_value="t07-secret-sentinel"; precondition="after the app is built, set T07_MARKER, TASKQ_DB_URL and TASKQ_T07_SENTINEL in the parent process to these three values; seed the task row directly so input validation does not mask the runner; the output is one line, far shorter than any tail bound" | child output holds the marker value and neither TASKQ_ value | Edge | P0 |
| TC-FR02-15 | `test_sec_t11_secret_lines_redacted` | SEC: T-11 | secret lines redacted | output_line="token=abc123secret"; expected_line="[REDACTED]" | line replaced before persistence and in logs | Edge | P0 |
| TC-FR02-16 | `test_fr02_driver_qualified_db_url_redacted_in_tail_and_logs` | SEC: T-11 | driver qualified db url redacted in tail and logs | output_line="postgresql+pg8000://user:s3cretpw@db.example/taskq"; db_password="s3cretpw"; expected_line="[REDACTED]"; precondition="seed a task that echoes output_line; after the run, also log output_line once through a taskq_api logger; result_log_text is what the app's configured log handlers emit" | stored tail and log line are [REDACTED]; password in neither | Edge | P1 |
| TC-FR02-17 | `test_fr02_oversize_output_tail_is_bounded` | SEC: T-06 | oversize output tail is bounded | line_count="200000"; last_line="line-199999"; precondition="seed an awk command printing line-0 to line-199999; SPEC gives no tail size, so the bound is the runner's own constant" | stored tail is shorter than the output and keeps its end | Boundary | P1 |
| TC-FR02-18 | `test_fr02_truncation_drops_leading_partial_secret_line` | SEC: T-11 | truncation drops leading partial secret line | secret_prefix="token="; fill_char="Z"; fill_multiple="2"; secret_fragment="ZZZZ"; next_line="after-cut"; precondition="seed a command printing secret_prefix, then fill_char repeated fill_multiple times the runner's tail bound (read from the runner constant), a newline, then next_line" | the cut secret line is dropped; next_line is kept | Boundary | P1 |
| TC-FR02-19 | `test_fr02_truncated_single_long_line_stored_as_redacted` | SEC: T-11 | truncated single long line stored as redacted | secret_prefix="token="; fill_char="Z"; fill_multiple="2"; secret_fragment="ZZZZ"; expected_line="[REDACTED]"; precondition="as the previous case but with no newline anywhere, so the tail holds no complete line start" | stored tail is [REDACTED] | Boundary | P1 |
| TC-FR02-20 | `test_fr02_stderr_secret_line_redacted` | SEC: T-11, AC-N4.1 | stderr secret line redacted | command="ls token=errsecret123 taskq-plain-missing"; secret_value="errsecret123"; plain_fragment="taskq-plain-missing"; expected_line="[REDACTED]"; precondition="seed the task row directly; ls reports each missing operand on its own stderr line" | stored stderr_tail has the secret line replaced and the plain line kept | Edge | P1 |
| TC-FR02-21 | `test_fr02_failed_status_write_is_logged_and_worker_survives` | - | failed status write is logged and the worker survives | missing executable; TaskRepository.finish raises | 202; failure logged; task stays running; a later run exits 0 | Edge | P1 |
| TC-FR02-22 | `test_fr02_stale_reservation_spawns_nothing` | AC-2.3 | stale reservation spawns nothing | executor given a run id that holds no reservation | no spawn; task stays pending; no result row | Edge | P1 |
| TC-FR02-23 | `test_fr02_task_repository_add_list_and_delete` | - | task repository add, list and delete | one task added twice, listed, deleted twice | duplicate add raises ConflictError; second delete returns False | Negative | P1 |
| TC-FR02-24 | `test_fr02_unspawnable_command_marks_task_failed` | AC-2.3 | unspawnable command marks the task failed | command="taskq-no-such-program" | status failed; no result row; task can be run again | Negative | P1 |

### FR-03: API key authentication

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR03-01 | `test_fr03_missing_api_key_returns_401_problem_json` | AC-3.1 | missing api key returns 401 problem json | path="/v1/tasks"; expected_status="401"; expected_type="/errors/unauthenticated" | 401 problem+json | Edge | P0 |
| TC-FR03-02 | `test_fr03_invalid_api_key_returns_401_problem_json` | AC-3.1 | invalid api key returns 401 problem json | path="/v1/tasks"; api_key="not-a-real-key"; expected_status="401"; expected_type="/errors/unauthenticated" | 401 problem+json | Negative | P0 |
| TC-FR03-03 | `test_fr03_api_key_stored_as_sha256_hex_only` | AC-3.2 | api key stored as sha256 hex only | scope="read"; expected_length="64" | key_hash is 64 hex; plaintext absent | Positive | P0 |
| TC-FR03-04 | `test_fr03_key_comparison_uses_hmac_compare_digest` | AC-3.3 | key comparison uses hmac compare digest | presented_key="k-unit-test"; expected_calls="1" | compare_digest called | Negative | P0 |
| TC-FR03-05 | `test_fr03_key_create_cli_prints_plaintext_once` | AC-3.4 | key create cli prints plaintext once | argv="key create --scope write"; expected_occurrences="1" | exit 0; plaintext printed once | Positive | P0 |
| TC-FR03-06 | `test_fr03_revoked_key_returns_401` | AC-3.5 | revoked key returns 401 | revoked_at="2026-01-01T00:00:00Z"; expected_status="401" | 401 | Negative | P0 |
| TC-FR03-07 | `test_fr03_health_endpoints_need_no_api_key` | AC-3.6 | health endpoints need no api key | paths="/healthz,/readyz"; expected_status="200" | both 200 without a key | Positive | P0 |
| TC-FR03-08 | `test_sec_t01_invalid_or_revoked_key_rejected` | SEC: T-01 | invalid or revoked key rejected | forged_key="forged-key"; revoked_key_state="revoked"; expected_status="401" | forged and revoked keys both 401 | Edge | P0 |
| TC-FR03-09 | `test_sec_t09_api_key_stored_only_as_hash` | SEC: T-09 | api key stored only as hash | scope="admin" | no column holds the plaintext | Edge | P0 |
| TC-FR03-10 | `test_fr03_every_v1_route_returns_401_without_key` | AC-3.1 | every v1 route returns 401 without key | route_prefix="/v1"; expected_status="401"; precondition="enumerate every method and path under the prefix from the app routes; fill path parameters with a zero UUID; send no X-API-Key" | every /v1 operation answers 401 | Negative | P0 |
| TC-FR03-11 | `test_fr03_module_entry_point_exits_with_main_status` | AC-3.4 | module entry point exits with the status of main | argv="key create --scope read" via runpy | exit 0; printed key is accepted with 200 | Positive | P0 |
| TC-FR03-12 | PLANNED (not implemented) | AC-3.1 | empty X-API-Key value is treated as invalid | GET /v1/tasks with header X-API-Key: "" | 401 problem+json, type /errors/unauthenticated | Boundary | P0 |

### FR-04: Scope authorization

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR04-01 | `test_fr04_scope_hierarchy_read_write_admin` | AC-4.1 | scope hierarchy read write admin | held_scope="read"; required_scope="read"; expected_allowed="True" | allowed | Boundary | P0 |
| TC-FR04-02 | `test_fr04_insufficient_scope_returns_403_problem_json` | AC-4.2 | insufficient scope returns 403 problem json | held_scope="read"; method="POST"; path="/v1/tasks"; expected_status="403"; expected_type="/errors/forbidden" | 403 problem+json | Edge | P0 |
| TC-FR04-03 | `test_fr04_forbidden_body_identical_for_existing_and_unknown_id` | AC-4.3 | forbidden body identical for existing and unknown id | held_scope="write"; method="DELETE"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403"; precondition="normalized bodies are the response bodies with correlation_id and instance removed" | bodies equal apart from correlation_id and instance | Negative | P0 |
| TC-FR04-04 | `test_fr04_every_v1_route_uses_single_scope_dependency` | AC-4.4 | every v1 route uses single scope dependency | route_prefix="/v1"; expected_dependency="authorize" | every /v1 route declares the one dependency | Negative | P0 |
| TC-FR04-05 | `test_fr04_scope_read_requires_write` | AC-4.1 | scope read requires write | held_scope="read"; required_scope="write"; expected_allowed="False" | denied | Negative | P0 |
| TC-FR04-06 | `test_fr04_scope_read_requires_admin` | AC-4.1 | scope read requires admin | held_scope="read"; required_scope="admin"; expected_allowed="False" | denied | Negative | P0 |
| TC-FR04-07 | `test_fr04_scope_write_requires_read` | AC-4.1 | scope write requires read | held_scope="write"; required_scope="read"; expected_allowed="True" | allowed | Positive | P0 |
| TC-FR04-08 | `test_fr04_scope_write_requires_write` | AC-4.1 | scope write requires write | held_scope="write"; required_scope="write"; expected_allowed="True" | allowed | Boundary | P0 |
| TC-FR04-09 | `test_fr04_scope_write_requires_admin` | AC-4.1 | scope write requires admin | held_scope="write"; required_scope="admin"; expected_allowed="False" | denied | Negative | P0 |
| TC-FR04-10 | `test_fr04_scope_admin_requires_read` | AC-4.1 | scope admin requires read | held_scope="admin"; required_scope="read"; expected_allowed="True" | allowed | Positive | P0 |
| TC-FR04-11 | `test_fr04_scope_admin_requires_write` | AC-4.1 | scope admin requires write | held_scope="admin"; required_scope="write"; expected_allowed="True" | allowed | Positive | P0 |
| TC-FR04-12 | `test_fr04_scope_admin_requires_admin` | AC-4.1 | scope admin requires admin | held_scope="admin"; required_scope="admin"; expected_allowed="True" | allowed | Boundary | P0 |
| TC-FR04-13 | `test_sec_t02_every_v1_route_enforces_scope` | SEC: T-02 | every v1 route enforces scope | held_scope="read"; expected_status="403" | each write and admin route answers 403 | Edge | P0 |
| TC-FR04-14 | `test_sec_t03_forbidden_hides_existence` | SEC: T-03 | forbidden hides existence | held_scope="read"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403" | no task lookup before the 403 | Edge | P0 |
| TC-FR04-15 | `test_fr04_route_without_declared_scope_is_denied` | SEC: T-02 | route without declared scope is denied | held_scope="admin"; declared_scopes=""; expected_allowed="False"; precondition="call authorize with a valid admin key and an empty SecurityScopes" | denied even for admin | Negative | P0 |
| TC-FR04-16 | `test_fr04_scope_monotonicity_property` | - | property test PROP-FR04-monotonic | generated inputs (property-based) | invariant holds: `result_allowed == (result_held_rank >= result_required_rank)` | Edge | P0 |

### FR-05: Rate limiting (per-token bucket)

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR05-01 | `test_fr05_bucket_capacity_limited_to_burst` | AC-5.1 | bucket capacity limited to burst | burst="3"; rate_per_sec="1"; idle_seconds="1000"; expected_admitted="3" | only 3 admitted after a long idle | Boundary | P1 |
| TC-FR05-02 | `test_fr05_bucket_refills_at_rate_per_sec` | AC-5.1 | bucket refills at rate per sec | burst="10"; rate_per_sec="5"; start_tokens="0"; elapsed_seconds="1"; expected_tokens="5" | 5 tokens after 1 s (injected clock) | Positive | P1 |
| TC-FR05-03 | `test_fr05_over_limit_returns_429_with_retry_after` | AC-5.2 | over limit returns 429 with retry after | burst="2"; rate_per_sec="0.01"; request_count="3"; expected_status="429" | third request 429 with Retry-After | Negative | P0 |
| TC-FR05-04 | `test_fr05_bucket_state_persisted_in_database` | AC-5.3 | bucket state persisted in database | burst="2"; rate_per_sec="0.01"; app_instances="2"; first_instance_requests="2"; second_instance_requests="1"; expected_status="429"; precondition="record SQL statements and transaction boundaries of the first admitted request" | the first instance admits both requests; the second instance answers 429; the bucket write precedes or is the token read, in one transaction | Positive | P1 |
| TC-FR05-05 | `test_fr05_concurrent_consume_does_not_over_admit` | AC-5.3 | concurrent consume does not over admit | burst="5"; rate_per_sec="0.01"; concurrent_requests="25"; expected_admitted="5"; precondition="all 25 callers share one bucket row in a fresh SQLite file" | exactly 5 admitted | Edge | P0 |
| TC-FR05-06 | `test_fr05_health_endpoints_not_rate_limited` | AC-5.4 | health endpoints not rate limited | burst="1"; request_count="10"; paths="/healthz,/readyz"; expected_status="200" | all 200 | Negative | P1 |
| TC-FR05-07 | `test_sec_t04_concurrent_requests_do_not_exceed_burst` | SEC: T-04 | concurrent requests do not exceed burst | burst="3"; rate_per_sec="0.01"; concurrent_requests="12"; expected_admitted="3" | 3 pass, 9 are 429 | Edge | P0 |
| TC-FR05-08 | `test_fr05_rate_store_unavailable_fails_closed` | - | rate store unavailable fails closed | fault="database_unreachable"; path="/v1/tasks"; expected_status="503"; expected_type="/errors/not-ready"; precondition="key lookup succeeds, then the bucket write in rate_repo raises a connection error; SAD 3.5 maps database unavailable to 503" | 503 /errors/not-ready; request is not admitted | Edge | P1 |
| TC-FR05-09 | `test_fr05_bucket_is_isolated_per_token` | AC-5.1 | bucket is isolated per token | burst="2"; rate_per_sec="0.01"; key_count="2"; request_count="3"; expected_status="429"; expected_other_status="200"; precondition="exhaust key A with request_count requests, then send one request with key B" | key A is 429; key B is still admitted; one bucket row per key | Positive | P1 |
| TC-FR05-10 | `test_fr05_bucket_tokens_bounded_property` | - | property test PROP-FR05-bounds | generated inputs (property-based) | invariant holds: `0 <= result_tokens <= result_burst` | Edge | P1 |

### FR-06: Persistence layer and transaction boundary

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR06-01 | `test_fr06_service_layer_holds_no_session` | AC-6.1 | service layer holds no session | scanned_dir="taskq_api/service"; expected_hits="0" | no Session import or reference | Negative | P1 |
| TC-FR06-02 | `test_fr06_session_scope_commits_on_success` | AC-6.2 | session scope commits on success | insert_count="1"; expected_rows="1" | row visible from a new session | Positive | P1 |
| TC-FR06-03 | `test_fr06_session_scope_rolls_back_on_exception` | AC-6.2 | session scope rolls back on exception | insert_count="1"; raised="RuntimeError"; expected_rows="0" | no row; exception propagates | Negative | P0 |
| TC-FR06-04 | `test_fr06_no_string_built_sql` | AC-6.3 | no string built sql | scanned_dir="taskq_api"; expected_hits="0" | no f-string, percent or plus built SQL | Negative | P1 |
| TC-FR06-05 | `test_fr06_relationship_queries_eager_load_without_n_plus_1` | AC-6.4 | relationship queries eager load without n plus 1 | small_rows="2"; large_rows="20"; tags_per_task="2" | same statement count for both sizes | Positive | P1 |
| TC-FR06-06 | `test_fr06_engine_pool_size_and_pre_ping_configured` | AC-6.5 | engine pool size and pre ping configured | db_pool_size="7"; expected_pre_ping="True" | engine uses size 7 and pre-ping | Positive | P1 |
| TC-FR06-07 | `test_fr06_concurrent_requests_use_separate_sessions` | - | concurrent requests use separate sessions | concurrent_requests="10"; pool_size="2"; expected_rows="10" | 10 creates all commit with a pool of 2 | Boundary | P0 |
| TC-FR06-08 | `test_fr06_commit_failure_returns_500_and_no_row` | AC-6.2 | commit failure returns 500 and no row | fault="commit_raises"; command="echo hi"; name="commit-fail"; expected_status="500"; expected_rows="0"; precondition="a session before_commit hook raises RuntimeError only for the unit of work that inserts the task, not for the auth and rate-limit transaction" | POST /v1/tasks answers 500, never 2xx; no row | Edge | P1 |
| TC-FR06-09 | `test_fr06_one_session_per_api_request` | AC-6.2 | one Session per API request | parametrized API requests with an admin key | expected status; exactly one Session begins | Positive | P1 |

### FR-07: Schema migration (Alembic v1, v2, v3)

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR07-01 | `test_fr07_each_revision_downgrade_works` | AC-7.1 | each revision downgrade works | from_revision="v1"; to_revision="base"; db_kind="sqlite_file" | downgrade exits cleanly | Positive | P0 |
| TC-FR07-02 | `test_fr07_v1_upgrade_and_downgrade_tasks_api_keys` | AC-7.2 | v1 upgrade and downgrade tasks api keys | db_kind="sqlite_file" | v1 creates tasks, api_keys and rate_buckets; base drops them | Positive | P0 |
| TC-FR07-03 | `test_fr07_v2_adds_tags_and_unique_name_index_downgrade_keeps_v1_data` | AC-7.3 | v2 adds tags and unique name index downgrade keeps v1 data | task_name="keep-me"; db_kind="sqlite_file" | v2 adds tags, task_tags, unique index; downgrade keeps the row | Negative | P0 |
| TC-FR07-04 | `test_fr07_v3_upgrade_moves_result_json_into_task_results` | AC-7.4 | v3 upgrade moves result json into task results | exit_code="3"; stdout_tail="out"; db_kind="sqlite_file" | row moved; result_json column gone | Edge | P0 |
| TC-FR07-05 | `test_fr07_v3_downgrade_restores_result_json_without_loss` | AC-7.5 | v3 downgrade restores result json without loss | results_per_task="2"; expected_count="2"; db_kind="sqlite_file" | result_json array holds both results | Boundary | P0 |
| TC-FR07-06 | `test_fr07_upgrade_head_and_downgrade_base_leave_no_tables` | AC-7.6 | upgrade head and downgrade base leave no tables | expected_exit="0"; expected_tables="0" | both commands exit 0; no application table left | Positive | P0 |
| TC-FR07-07 | `test_fr07_round_trip_preserves_sample_data_column_by_column` | AC-7.7 | round trip preserves sample data column by column | sample_tasks="3"; downgrade_step="-1"; seeded_result_rows="3"; unicode_tail="結果 ok"; precondition="at head, each sample task gets one task_results row before the downgrade"; db_kind="sqlite_file" | every column equal after down and up | Edge | P0 |
| TC-FR07-08 | `test_fr07_migrations_have_no_destructive_drop_table_shortcut` | AC-7.8 | migrations have no destructive drop table shortcut | scanned_dir="migrations/versions"; expected_hits="0" | no op.execute DROP TABLE | Negative | P0 |
| TC-FR07-09 | `test_fr07_migration_offline_sql_generation` | AC-7.9 | migration offline sql generation | revision_range="base:head" | offline SQL names each table | Positive | P0 |
| TC-FR07-10 | `test_fr07_each_revision_downgrade_works_v2` | AC-7.1 | each revision downgrade works v2 | from_revision="v2"; to_revision="v1"; db_kind="sqlite_file" | downgrade exits cleanly | Edge | P0 |
| TC-FR07-11 | `test_fr07_each_revision_downgrade_works_v3` | AC-7.1 | each revision downgrade works v3 | from_revision="v3"; to_revision="v2"; db_kind="sqlite_file" | downgrade exits cleanly | Edge | P0 |
| TC-FR07-12 | `test_fr07_cli_migrate_upgrades_to_head` | - | cli migrate upgrades to head | argv="migrate"; expected_exit="0"; precondition="behaviour derived in SAD OI-09" | exit 0 and revision is head | Positive | P0 |
| TC-FR07-13 | `test_fr07_v3_data_move_failure_keeps_v2_revision_and_data` | AC-7.4 | v3 data move failure keeps v2 revision and data | fault="v3_data_move_raises"; start_revision="v2"; seeded_tasks="2"; db_kind="sqlite_file" | upgrade fails; revision stays v2, result_json data unchanged, no task_results table | Edge | P0 |
| TC-FR07-14 | `test_fr07_round_trip_property` | - | property test PROP-FR07-round-trip | generated inputs (property-based) | invariant holds: `result_rows_after == result_rows_before` | Edge | P0 |

### FR-08: Asynchronous executor

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR08-01 | `test_fr08_shutdown_drains_running_tasks_within_timeout` | AC-8.1 | shutdown drains running tasks within timeout | command="sleep 0.3"; drain_timeout="5"; expected_state="done" | running task finishes before shutdown returns | Positive | P0 |
| TC-FR08-02 | `test_fr08_drain_timeout_marks_task_interrupted` | AC-8.1 | drain timeout marks task interrupted | command="sleep 30"; drain_timeout="0.2"; queued_extra="1"; max_concurrent="1"; expected_state="interrupted" | running and queued tasks interrupted; no child left | Edge | P0 |
| TC-FR08-03 | `test_fr08_concurrency_capped_and_excess_tasks_queued` | AC-8.2 | concurrency capped and excess tasks queued | max_concurrent="2"; submitted="6"; command="sleep 0.3" | peak of 2 children; all 6 complete | Boundary | P1 |
| TC-FR08-04 | `test_fr08_timeout_kills_and_reaps_subprocess` | AC-8.3 | timeout kills and reaps subprocess | command="sleep 30"; task_timeout="0.2"; expected_alive="False" | child killed and waited | Edge | P0 |
| TC-FR08-05 | `test_fr08_cancelled_error_propagates_from_runner` | AC-8.4 | cancelled error propagates from runner | command="sleep 30"; cancel_after_seconds="0.1"; expected_raised="CancelledError" | CancelledError reaches the caller; child killed | Negative | P0 |
| TC-FR08-06 | `test_sec_t06_timeout_kills_process_group` | SEC: T-06 | timeout kills process group | command="sh -c 'sleep 30 & wait'"; task_timeout="0.2"; expected_alive="0"; precondition="argv passed to exec; the grandchild pid is recorded" | child and grandchild dead | Edge | P0 |
| TC-FR08-07 | `test_fr08_submit_after_drain_returns_503_and_marks_interrupted` | AC-8.1 | submit after drain returns 503 and marks interrupted | command="true"; drain_state="started"; expected_status="503"; expected_state="interrupted"; precondition="SAD 3.3 drain rule" | 503; reservation cleared | Negative | P0 |
| TC-FR08-08 | `test_fr08_job_error_marks_failed_and_worker_continues` | AC-8.4 | job error marks failed and worker continues | fault="result_insert_raises_once"; max_concurrent="1"; submitted="2"; expected_first="failed"; expected_second="done" | worker survives a failing job | Edge | P1 |
| TC-FR08-09 | `test_fr08_unbalanced_quote_marks_failed_and_worker_continues` | - | unbalanced quote marks failed and worker continues | bad_command="echo 'unterminated"; next_command="true"; max_concurrent="1"; expected_first="failed"; expected_second="done"; precondition="seed both task rows directly so input validation does not mask the runner" | first failed, the same worker finishes the second | Edge | P1 |
| TC-FR08-10 | `test_fr08_missing_executable_marks_failed_and_worker_continues` | - | missing executable marks failed and worker continues | bad_command="taskq-no-such-binary-xyz"; next_command="true"; max_concurrent="1"; expected_first="failed"; expected_second="done"; precondition="seed both task rows directly" | first failed, the same worker finishes the second | Edge | P1 |
| TC-FR08-11 | `test_fr08_delete_running_task_discards_result` | - | delete running task discards result | command="sleep 0.5"; scope="admin"; expected_status="204"; expected_rows="0"; precondition="DELETE once the task is running, then wait for the worker to finish the job" | 204; no task or result row afterwards | Edge | P1 |
| TC-FR08-12 | `test_fr08_delete_queued_task_skips_claim` | - | delete queued task skips claim | blocker_command="sleep 0.5"; command="true"; max_concurrent="1"; scope="admin"; expected_status="204"; expected_spawns="1"; precondition="DELETE the second task while it waits behind the blocker" | 204; only the blocker is spawned | Edge | P1 |
| TC-FR08-13 | `test_fr08_task_timeout_is_enforced_by_wait_for` | AC-8.3 | task timeout is enforced by asyncio.wait_for | command="sleep 30"; task_timeout="0.2" | timed out; wait_for received 0.2 | Positive | P0 |
| TC-FR08-14 | `test_fr08_workers_run_inside_a_task_group` | AC-8.1, AC-8.2 | workers run inside a TaskGroup | max_concurrent="2"; one run of "true" | 2 workers created by the TaskGroup, all done after shutdown | Positive | P1 |

### FR-09: Health checks and observability

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR09-01 | `test_fr09_healthz_returns_200_ok` | AC-9.1 | healthz returns 200 ok | path="/healthz"; expected_status="200"; expected_value="ok" | body status ok | Positive | P1 |
| TC-FR09-02 | `test_fr09_readyz_200_when_db_up_and_at_head` | AC-9.2 | readyz 200 when db up and at head | path="/readyz"; revision="head"; expected_status="200" | 200 | Positive | P1 |
| TC-FR09-03 | `test_fr09_readyz_503_when_db_unavailable` | AC-9.3 | readyz 503 when db unavailable | fault="database_unreachable"; expected_status="503"; expected_type="/errors/not-ready" | 503; detail names the database | Edge | P1 |
| TC-FR09-04 | `test_fr09_readyz_503_after_downgrade_one_revision` | AC-9.4 | readyz 503 after downgrade one revision | downgrade_step="-1"; expected_status="503" | 503; detail names migration | Boundary | P1 |
| TC-FR09-05 | `test_fr09_metrics_reports_status_counts_latency_quantiles_rejections` | AC-9.5 | metrics reports status counts latency quantiles rejections | done_count="2"; failed_count="1"; rejected_requests="3"; expected_status="200"; fast_rows="60"; fast_ms="100"; mid_rows="37"; mid_ms="200"; slow_rows="3"; slow_ms="1000"; precondition="quantiles p50, p95, p99 derived in SAD OI-05; seed task_results rows under the done tasks with these duration_ms values, chosen so nearest-rank and linear interpolation agree" | counts, quantiles, rejection total | Positive | P1 |
| TC-FR09-06 | `test_fr09_metrics_requires_admin_scope` | AC-9.5 | metrics requires admin scope | held_scope="write"; path="/v1/metrics"; expected_status="403" | 403 | Negative | P1 |
| TC-FR09-07 | `test_fr09_cli_healthcheck_exits_nonzero_when_not_ready` | - | cli healthcheck exits nonzero when not ready | argv="healthcheck"; revision="base"; precondition="behaviour derived in SAD OI-09" | non-zero exit | Positive | P1 |
| TC-FR09-08 | `test_fr09_metrics_latency_is_null_without_runs` | AC-9.5 | metrics latency is null without runs | database at head with no rows | p50, p95, p99 are null; all counts 0 | Boundary | P1 |
| TC-FR09-09 | `test_fr09_upgrade_head_makes_database_ready` | AC-9.2 | upgrade head makes the database ready | fresh database; upgrade_head() | current revision equals head; /readyz 200 | Positive | P1 |

### FR-10: Error contract (RFC 7807)

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-FR10-01 | `test_fr10_all_non_2xx_responses_are_problem_json` | AC-10.1 | all non 2xx responses are problem json | method="GET"; path="/no-such-route"; expected_status="404"; expected_media="application/problem+json" | framework 404 is problem+json | Negative | P1 |
| TC-FR10-02 | `test_fr10_problem_body_has_required_fields` | AC-10.2 | problem body has required fields | trigger="unknown_id"; expected_status="404" | six fields present | Positive | P1 |
| TC-FR10-03 | `test_fr10_detail_hides_sql_stack_paths_schema` | AC-10.3 | detail hides sql stack paths schema | exception_text="SELECT * FROM tasks at /srv/app.py Traceback"; expected_status="500" | fixed safe detail | Negative | P1 |
| TC-FR10-04 | `test_fr10_correlation_id_in_header_body_and_log` | AC-10.4 | correlation id in header body and log | trigger="unknown_id"; expected_status="404" | same id in header, body, log | Positive | P1 |
| TC-FR10-05 | `test_fr10_status_to_type_mapping` | AC-10.5 | status to type mapping | trigger="empty_command"; expected_status="422"; expected_type="/errors/validation" | 422 with /errors/validation | Negative | P1 |
| TC-FR10-06 | `test_fr10_unexpected_exception_returns_500_internal` | AC-10.5 | unexpected exception returns 500 internal | raised="RuntimeError"; expected_status="500"; expected_type="/errors/internal" | 500 /errors/internal | Edge | P1 |
| TC-FR10-07 | `test_fr10_status_to_type_mapping_401` | AC-10.5 | status to type mapping 401 | trigger="no_key"; expected_status="401"; expected_type="/errors/unauthenticated" | 401 with /errors/unauthenticated | Negative | P1 |
| TC-FR10-08 | `test_fr10_status_to_type_mapping_403` | AC-10.5 | status to type mapping 403 | trigger="low_scope"; expected_status="403"; expected_type="/errors/forbidden" | 403 with /errors/forbidden | Negative | P1 |
| TC-FR10-09 | `test_fr10_status_to_type_mapping_404` | AC-10.5 | status to type mapping 404 | trigger="unknown_id"; expected_status="404"; expected_type="/errors/not-found" | 404 with /errors/not-found | Negative | P1 |
| TC-FR10-10 | `test_fr10_status_to_type_mapping_409` | AC-10.5 | status to type mapping 409 | trigger="duplicate_name"; expected_status="409"; expected_type="/errors/conflict" | 409 with /errors/conflict | Negative | P1 |
| TC-FR10-11 | `test_fr10_status_to_type_mapping_429` | AC-10.5 | status to type mapping 429 | trigger="burst_exhausted"; expected_status="429"; expected_type="/errors/rate-limited" | 429 with /errors/rate-limited | Negative | P0 |
| TC-FR10-12 | `test_fr10_status_to_type_mapping_503` | AC-10.5 | status to type mapping 503 | trigger="database_unreachable"; path="/v1/tasks"; expected_status="503"; expected_type="/errors/not-ready" | 503 with /errors/not-ready | Negative | P1 |
| TC-FR10-13 | `test_fr10_status_to_type_mapping_500` | AC-10.5 | status to type mapping 500 | trigger="handler_raises"; expected_status="500"; expected_type="/errors/internal" | 500 with /errors/internal | Negative | P1 |
| TC-FR10-14 | `test_fr10_all_non_2xx_responses_are_problem_json_405` | AC-10.1 | all non 2xx responses are problem json 405 | method="PUT"; path="/healthz"; expected_status="405"; expected_media="application/problem+json" | framework 405 is problem+json | Negative | P1 |
| TC-FR10-15 | `test_sec_t10_internal_error_body_is_generic` | SEC: T-10 | internal error body is generic | exception_text="password=hunter2 /var/db"; expected_status="500" | body omits exception text | Edge | P0 |
| TC-FR10-16 | `test_sec_t12_correlation_id_in_response_and_log` | SEC: T-12 | correlation id in response and log | trigger="handler_raises"; expected_status="500" | 500 response and log share the id | Edge | P0 |
| TC-FR10-17 | PLANNED (not implemented) | AC-10.1 | 2xx response without a body is not turned into a problem document | admin DELETE of an existing task | 204, empty body, no application/problem+json content type | Boundary | P1 |

## 5. Non-functional requirement cases

### NFR-01: Performance and query efficiency

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N01-01 | `test_nfr01_get_task_p95_under_30ms_with_10k_rows` | AC-N1.1 | get task p95 under 30ms with 10k rows | rows="10000"; rate_burst="1000000"; p95_budget_ms="30"; rounds="100"; precondition="module fixture seeds 10000 rows; read-only" | p95 below 30 ms | Boundary | P1 |
| TC-N01-02 | `test_nfr01_list_tasks_p95_under_80ms_with_10k_rows` | AC-N1.2 | list tasks p95 under 80ms with 10k rows | rows="10000"; rate_burst="1000000"; limit="50"; p95_budget_ms="80"; rounds="100" | p95 below 80 ms | Boundary | P1 |
| TC-N01-03 | `test_nfr01_list_sql_statement_count_constant` | AC-N1.3 | list sql statement count constant | small_rows="1"; large_rows="50"; limit="50" | equal statement counts | Edge | P1 |

### NFR-02: HTTP and data-layer security

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N02-01 | `test_nfr02_no_shell_true_eval_exec_in_source` | AC-N2.1 | no shell true eval exec in source | shell_true_hits="0"; eval_hits="0"; builtin_exec_hits="0"; precondition="exec matched as the builtin call only, so create_subprocess_exec is excluded (SRS OI-04 open)" | AC-N2.1 holds at the stated threshold | Negative | P0 |
| TC-N02-02 | `test_nfr02_no_sql_string_concatenation` | AC-N2.2 | no sql string concatenation | sql_concat_hits="0" | AC-N2.2 holds at the stated threshold | Negative | P0 |
| TC-N02-03 | `test_nfr02_api_key_hashed_and_compared_in_constant_time` | AC-N2.3 | api key hashed and compared in constant time | hash_hex_length="64"; min_compare_digest_calls="1" | AC-N2.3 holds at the stated threshold | Positive | P0 |
| TC-N02-04 | `test_nfr02_forbidden_response_does_not_leak_existence` | AC-N2.4 | forbidden response does not leak existence | held_scope="write"; method="DELETE"; unknown_id="00000000-0000-0000-0000-000000000000"; expected_status="403" | identical 403 for known and unknown id | Edge | P0 |
| TC-N02-05 | `test_nfr02_internal_error_body_has_no_stack_sql_path` | AC-N2.5 | internal error body has no stack sql path | exception_text="INSERT INTO tasks /opt/x.py"; expected_status="500" | no stack, SQL or path | Edge | P0 |
| TC-N02-06 | `test_nfr02_cors_denies_all_origins_by_default` | AC-N2.6 | cors denies all origins by default | cors_origins=""; origin="http://evil.example" | no allow-origin header | Negative | P0 |
| TC-N02-07 | `test_nfr02_cors_allows_only_configured_origins` | AC-N2.6 | cors allows only configured origins | cors_origins="http://ok.example"; origin="http://ok.example"; other_origin="http://evil.example" | only the configured origin is allowed | Positive | P0 |
| TC-N02-08 | `test_nfr02_bandit_reports_no_high_or_medium` | AC-N2.7 | bandit reports no high or medium | bandit_high="0"; bandit_medium="0" | AC-N2.7 holds at the stated threshold | Negative | P0 |

### NFR-03: Error handling, transactions, async correctness

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N03-01 | `test_nfr03_request_transaction_commit_and_rollback_boundary` | AC-N3.1 | request transaction commit and rollback boundary | fault="raise_after_insert"; expected_rows="0"; expected_status="500" | failed request leaves no row | Edge | P0 |
| TC-N03-02 | `test_nfr03_no_bare_except_or_except_exception_pass` | AC-N3.2 | no bare except or except exception pass | bare_except_hits="0"; except_pass_hits="0" | AC-N3.2 holds at the stated threshold | Negative | P1 |
| TC-N03-03 | `test_nfr03_cancelled_error_is_reraised` | AC-N3.3 | cancelled error is reraised | swallowed_cancellations="0" | AC-N3.3 holds at the stated threshold | Positive | P0 |
| TC-N03-04 | `test_nfr03_db_failure_yields_readyz_503_without_endless_retry` | AC-N3.4 | db failure yields readyz 503 without endless retry | fault="database_unreachable"; max_attempts="1"; deadline_seconds="5"; expected_status="503" | one attempt, prompt 503 | Edge | P1 |
| TC-N03-05 | `test_nfr03_timeout_leaves_no_orphan_process` | AC-N3.5 | timeout leaves no orphan process | command="sleep 30"; task_timeout="0.2"; loop_count="5"; expected_orphans="0" | no live child after 5 timeouts | Edge | P0 |
| TC-N03-06 | `test_nfr03_failed_migration_rolls_back_to_previous_revision` | AC-N3.6 | failed migration rolls back to previous revision | fault="v3_data_move_raises"; start_revision="v2"; db_kind="sqlite_file" | revision stays v2, schema and data unchanged | Edge | P0 |

### NFR-04: Sensitive data redaction

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N04-01 | `test_nfr04_secret_lines_redacted_in_output_tails` | AC-N4.1 | secret lines redacted in output tails | unredacted_lines="0"; secret_shapes="4"; sk_line="key sk-abcdefgh12345678"; token_line="token=abc123secret"; bearer_line="Bearer abc.def.ghi"; postgres_line="postgres://user:pgpw@db.example/taskq"; stderr_line="token=errsecret123"; tail_fields="stdout_tail,stderr_tail"; driver_url_line="postgresql+pg8000://user:s3cretpw@db.example/taskq"; password_hits="0" | AC-N4.1 holds at the stated threshold | Positive | P0 |
| TC-N04-02 | `test_nfr04_secret_lines_redacted_in_logs_and_error_bodies` | AC-N4.1 | secret lines redacted in logs and error bodies | secret_line="Bearer abc.def.ghi"; expected_line="[REDACTED]" | redacted in log and body | Edge | P0 |
| TC-N04-03 | `test_nfr04_db_url_password_absent_from_logs_and_errors` | AC-N4.2 | db url password absent from logs and errors | password_hits="0" | AC-N4.2 holds at the stated threshold | Positive | P0 |
| TC-N04-04 | `test_nfr04_db_url_password_absent_from_metrics_response` | AC-N4.2 | db url password absent from metrics response | db_password="s3cretpw"; expected_status="200"; precondition="settings carry a URL with this password while the app uses an injected SQLite engine" | password absent from metrics | Negative | P0 |
| TC-N04-05 | `test_nfr04_api_key_plaintext_never_persisted` | AC-N4.3 | api key plaintext never persisted | scope="write" | plaintext in no database or log file | Negative | P0 |
| TC-N04-06 | `test_nfr04_configured_log_format_and_level_apply` | AC-N4.1 | configured log format and level apply | level WARNING; parametrized log format; record "token=abc" | line is redacted; JSON shape only when format is json | Positive | P0 |

### NFR-05: Documentation coverage

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N05-01 | `test_nfr05_public_symbols_have_docstrings_with_requirement_refs` | AC-N5.1 | public symbols have docstrings with requirement refs | docstring_coverage_pct="100" | AC-N5.1 holds at the stated threshold | Positive | P2 |
| TC-N05-02 | `test_nfr05_openapi_operations_have_summary_and_description` | AC-N5.2 | openapi operations have summary and description | path="/openapi.json"; expected_missing="0"; expected_status="200" | every operation documented | Positive | P2 |

### NFR-06: Architecture layering contract

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N06-01 | `test_nfr06_importlinter_declares_layers_contract` | AC-N6.1 | importlinter declares layers contract | layer_count="4" | AC-N6.1 holds at the stated threshold | Positive | P1 |
| TC-N06-02 | `test_nfr06_config_and_errors_independence_contract` | AC-N6.2 | config and errors independence contract | independent_modules="2" | AC-N6.2 holds at the stated threshold | Positive | P1 |
| TC-N06-03 | `test_nfr06_forbidden_contract_blocks_sqlalchemy_outside_repository` | AC-N6.3 | forbidden contract blocks sqlalchemy outside repository | min_broken_contracts_on_injected_import="1" | AC-N6.3 holds at the stated threshold | Negative | P1 |
| TC-N06-04 | `test_nfr06_lint_imports_exits_zero` | AC-N6.4 | lint imports exits zero | exit_status="0" | AC-N6.4 holds at the stated threshold | Positive | P1 |
| TC-N06-05 | `test_nfr06_importlinter_has_no_wildcard_ignores_or_downgrade` | AC-N6.5 | importlinter has no wildcard ignores or downgrade | ignore_imports_entries="0" | AC-N6.5 holds at the stated threshold | Negative | P1 |

### NFR-07: Dependency and license compliance

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N07-01 | `test_nfr07_requirements_pinned_and_lock_complete` | AC-N7.1 | requirements pinned and lock complete | unpinned_count="0"; missing_from_lock="0" | AC-N7.1 holds at the stated threshold | Positive | P1 |
| TC-N07-02 | `test_nfr07_dependency_licenses_within_allowlist` | AC-N7.2 | dependency licenses within allowlist | disallowed_licenses="0" | AC-N7.2 holds at the stated threshold | Positive | P1 |
| TC-N07-03 | `test_nfr07_license_scan_covers_full_dependency_tree` | AC-N7.3 | scan includes transitive dependencies | unscanned_dependencies="0" | AC-N7.3 holds at the stated threshold | Positive | P1 |
| TC-N07-04 | `test_nfr07_sbom_lists_name_version_license_and_direct_flag` | AC-N7.4 | sbom lists name version license and direct flag | required_fields="4"; incomplete_entries="0" | AC-N7.4 holds at the stated threshold | Positive | P1 |

### NFR-08: Mutation testing

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N08-01 | `test_nfr08_mutation_testing_enabled_in_harness_config` | AC-N8.1 | mutation testing enabled in harness config | mutation_flag_count="1" | AC-N8.1 holds at the stated threshold | Positive | P1 |
| TC-N08-02 | `test_nfr08_mutation_scope_service_repository_with_reason` | AC-N8.3 | mutation scope service repository with reason | scoped_layers="2"; min_reason_count="1" | AC-N8.3 holds at the stated threshold | Positive | P1 |
| TC-N08-03 | suite-level command | AC-N8.2 | mutation score | mutmut run; mutmut results (service/, repository/) | score >= 70 | Boundary | P1 |

### NFR-09: Verification authenticity

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N09-01 | `test_nfr09_test_config_excludes_no_tests` | AC-N9.4 | test config excludes no tests | exclusion_hits="0" | AC-N9.4 holds at the stated threshold | Negative | P1 |
| TC-N09-02 | `test_nfr09_migrations_tested_on_real_sqlite_file` | AC-N9.5 | migrations tested on real sqlite file | db_kind="sqlite_file" | database file exists on disk after upgrade | Positive | P1 |
| TC-N09-03 | suite-level command | AC-N9.1, AC-N9.2 | no skip, xfail or stub tests; zero skipped | pytest 03-development/tests -q | all pass; skipped = 0 | Negative | P1 |
| TC-N09-04 | suite-level command | AC-N9.3 | every test function asserts | assertion scan of 03-development/tests | zero_assert = 0 | Negative | P1 |
| TC-N09-05 | suite-level command | AC-N9.6 | VERIFIED only from executed passing tests | TRACEABILITY_MATRIX.md against the pytest results | no VERIFIED entry without a passed test | Negative | P1 |
| TC-N09-06 | suite-level command | AC-N9.7 | total line coverage | pytest 03-development/tests --cov=03-development/src --cov-report=term | TOTAL 100% | Boundary | P1 |

### NFR-10: Integration coverage

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N10-01 | `test_nfr10_integration_tests_use_asgi_transport_not_handlers` | AC-N10.2 | integration tests use asgi transport not handlers | direct_handler_calls="0" | AC-N10.2 holds at the stated threshold | Negative | P1 |
| TC-N10-02 | `test_nfr10_crud_full_chain` | AC-N10.3 | crud full chain | name="chain"; command="echo hi"; expected_statuses="201,200,200,204,404" | create, get, list, delete, get | Positive | P1 |
| TC-N10-03 | `test_nfr10_each_error_code_401_403_404_409_422_429_503` | AC-N10.3 | each error code 401 403 404 409 422 429 503 | trigger="no_key"; expected_status="401" | 401 end to end | Negative | P0 |
| TC-N10-04 | `test_nfr10_migration_round_trip` | AC-N10.3 | migration round trip | db_kind="sqlite_file"; downgrade_step="-1" | data equal after down and up | Positive | P1 |
| TC-N10-05 | `test_nfr10_rate_limit_trigger_and_recovery` | AC-N10.3 | rate limit trigger and recovery | burst="1"; rate_per_sec="0.01"; advance_seconds="100"; precondition="the app uses an injected rate-limit clock that the test advances; no sleeping"; expected_statuses="200,429,200" | limited then recovered | Positive | P1 |
| TC-N10-06 | `test_nfr10_graceful_drain` | AC-N10.3 | graceful drain | command="sleep 0.3"; drain_timeout="5"; expected_state="done" | lifespan shutdown waits for the run | Positive | P0 |
| TC-N10-07 | `test_nfr10_each_error_code_403` | AC-N10.3 | each error code 403 | trigger="low_scope"; expected_status="403" | 403 end to end | Negative | P1 |
| TC-N10-08 | `test_nfr10_each_error_code_404` | AC-N10.3 | each error code 404 | trigger="unknown_id"; expected_status="404" | 404 end to end | Negative | P1 |
| TC-N10-09 | `test_nfr10_each_error_code_409` | AC-N10.3 | each error code 409 | trigger="duplicate_name"; expected_status="409" | 409 end to end | Negative | P1 |
| TC-N10-10 | `test_nfr10_each_error_code_422` | AC-N10.3 | each error code 422 | trigger="empty_command"; expected_status="422" | 422 end to end | Negative | P1 |
| TC-N10-11 | `test_nfr10_each_error_code_429` | AC-N10.3 | each error code 429 | trigger="burst_exhausted"; expected_status="429" | 429 end to end | Negative | P0 |
| TC-N10-12 | `test_nfr10_each_error_code_503` | AC-N10.3 | each error code 503 | trigger="database_unreachable"; path="/v1/tasks"; expected_status="503" | 503 end to end | Negative | P1 |
| TC-N10-13 | suite-level command | AC-N10.1 | integration line coverage | pytest 03-development/tests/integration --cov=03-development/src --cov-report=term | TOTAL >= 80% | Boundary | P1 |

### NFR-11: Readability

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N11-01 | `test_nfr11_maintainability_index_lloc_weighted_at_least_80` | AC-N11.1 | maintainability index lloc weighted at least 80 | mi_floor="80" | AC-N11.1 holds at the stated threshold | Positive | P2 |
| TC-N11-02 | `test_nfr11_function_cyclomatic_complexity_at_most_10` | AC-N11.2 | function cyclomatic complexity at most 10 | cc_max="10" | AC-N11.2 holds at the stated threshold | Positive | P2 |
| TC-N11-03 | `test_nfr11_file_line_and_directory_file_limits` | AC-N11.3 | file line and directory file limits | max_file_lines="400"; max_dir_files="15" | AC-N11.3 holds at the stated threshold | Positive | P2 |
| TC-N11-04 | `test_nfr11_api_handlers_at_most_40_lines` | AC-N11.4 | api handlers at most 40 lines | handler_max_lines="40" | AC-N11.4 holds at the stated threshold | Positive | P2 |

### NFR-12: System verification target

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-N12-01 | `test_nfr12_verify_system_runs_alembic_upgrade_head` | AC-N12.1 | verify system runs alembic upgrade head | min_upgrade_head_steps="1" | AC-N12.1 holds at the stated threshold | Positive | P1 |
| TC-N12-02 | `test_nfr12_verify_system_runs_full_test_suite` | AC-N12.2 | verify system runs full test suite | min_full_suite_steps="1" | AC-N12.2 holds at the stated threshold | Positive | P1 |
| TC-N12-03 | `test_nfr12_verify_system_smokes_healthz_and_readyz` | AC-N12.3 | verify system smokes healthz and readyz | smoked_endpoints="2" | AC-N12.3 holds at the stated threshold | Positive | P1 |
| TC-N12-04 | `test_nfr12_verify_system_runs_downgrade_base_then_upgrade` | AC-N12.4 | verify system runs downgrade base then upgrade | min_round_trip_steps="1" | AC-N12.4 holds at the stated threshold | Positive | P1 |
| TC-N12-05 | `test_nfr12_env_example_declares_12_taskq_vars_with_comments` | AC-N12.6 | env example declares 12 taskq vars with comments | taskq_var_count="12"; uncommented_vars="0" | AC-N12.6 holds at the stated threshold | Positive | P1 |
| TC-N12-06 | suite-level command | AC-N12.5 | system verification target | make verify-system | exit 0; stdout contains "verify-system: PASS" | Positive | P1 |

## 6. Cross-cutting cases

### X: Cross-cutting

| TC ID | Test function | AC / ref | Description | Input | Expected output | Category | Priority |
|---|---|---|---|---|---|---|---|
| TC-X-01 | `test_app_entrypoint_wires_middleware_auth_executor_and_database` | - | app entrypoint wires middleware auth executor and database | entrypoint="taskq_api.app:app"; command="echo hi"; expected_final_state="done" | task ends done and the response carries a correlation id | Positive | P1 |
| TC-X-02 | `test_app_starts_and_health_endpoint_returns_200` | - | app starts and health endpoint returns 200 | command="uvicorn taskq_api.app:app"; path="/healthz"; expected_status="200" | /healthz answers 200 | Positive | P1 |

## 7. Coverage summary

| Requirement | Cases | Positive | Negative | Boundary | Edge |
|---|---|---|---|---|---|
| FR-01 | 28 | 6 | 14 | 5 | 3 |
| FR-02 | 24 | 4 | 4 | 3 | 13 |
| FR-03 | 12 | 4 | 4 | 1 | 3 |
| FR-04 | 16 | 3 | 6 | 3 | 4 |
| FR-05 | 10 | 3 | 2 | 1 | 4 |
| FR-06 | 9 | 4 | 3 | 1 | 1 |
| FR-07 | 14 | 5 | 2 | 1 | 6 |
| FR-08 | 14 | 3 | 2 | 1 | 8 |
| FR-09 | 9 | 5 | 1 | 2 | 1 |
| FR-10 | 17 | 2 | 11 | 1 | 3 |
| NFR-01 | 3 | 0 | 0 | 2 | 1 |
| NFR-02 | 8 | 2 | 4 | 0 | 2 |
| NFR-03 | 6 | 1 | 1 | 0 | 4 |
| NFR-04 | 6 | 3 | 2 | 0 | 1 |
| NFR-05 | 2 | 2 | 0 | 0 | 0 |
| NFR-06 | 5 | 3 | 2 | 0 | 0 |
| NFR-07 | 4 | 4 | 0 | 0 | 0 |
| NFR-08 | 3 | 2 | 0 | 1 | 0 |
| NFR-09 | 6 | 1 | 4 | 1 | 0 |
| NFR-10 | 13 | 4 | 8 | 1 | 0 |
| NFR-11 | 4 | 4 | 0 | 0 | 0 |
| NFR-12 | 6 | 6 | 0 | 0 | 0 |
| X | 2 | 2 | 0 | 0 | 0 |

Total: 221 cases; FR-01..FR-10 and NFR-01..NFR-12 each have at least one.
