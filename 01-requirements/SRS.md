# Software Requirements Specification (SRS) — `taskq-api`

Canonical source: `SPEC.md` v1.0.0 (project root). Citations are `SPEC.md:<line>`. Acceptance criteria keep the canonical wording; `DERIVED:` marks an interpretation choice.

## 1. Introduction

- **專案名稱**:`taskq-api`
- **目的**:任務佇列的 HTTP 服務化 — 以 REST API 提交、查詢、執行任務;資料持久化於關聯式資料庫;schema 隨版本演進;支援認證、授權與流量控制 (SPEC.md:52)
- **語言**:Python 3.11 (SPEC.md:53)
- **形態**:ASGI 服務,`uvicorn taskq_api.app:app` 啟動;另提供 `python -m taskq_api` 管理入口(migrate / seed / healthcheck) (SPEC.md:54)

## 2. Constraints

### 2.1 技術架構 (SPEC.md:58-74)

| 元件 | 技術 |
|------|------|
| HTTP 框架 | FastAPI(ASGI) |
| 資料驗證 | `pydantic` v2 request/response 模型 |
| ORM | SQLAlchemy 2.x(declarative + `Session` 明確交易邊界) |
| 資料庫 | SQLite(開發/測試)、PostgreSQL(生產)——同一份 ORM 模型 |
| Migration | Alembic(v1 → v2 → v3 → v4,每步都有 `downgrade`) |
| 非同步 | `async def` 端點 + `asyncio.TaskGroup` 背景執行器 |
| 認證 | `X-API-Key` header,金鑰雜湊後比對(不存明文) |
| 授權 | per-token scope:`read` / `write` / `admin` |
| 流量控制 | per-token 令牌桶(token bucket) |
| 錯誤契約 | RFC 7807 `application/problem+json` |
| 任務執行 | `asyncio.create_subprocess_exec`(禁 `shell=True`) |
| 分層約束 | `import-linter` layers contract(NFR-06) |

### 2.2 環境變數 (SPEC.md §5.1) — `config.py` 讀取;`.env.example` 完整宣告

| 變數 | 預設 | 說明 |
|------|------|------|
| `TASKQ_DB_URL` | `sqlite:///./taskq.db` | 資料庫連線字串(**不得**出現在日誌 — NFR-04) |
| `TASKQ_DB_POOL_SIZE` | `5` | 連線池大小(FR-06) |
| `TASKQ_TASK_TIMEOUT` | `10.0` | 單任務 subprocess timeout(秒) |
| `TASKQ_MAX_CONCURRENT` | `8` | 背景執行併發上限(FR-08) |
| `TASKQ_DRAIN_TIMEOUT` | `30.0` | 關閉時 graceful drain 上限(秒) |
| `TASKQ_RATE_BURST` | `20` | 令牌桶容量(FR-05) |
| `TASKQ_RATE_PER_SEC` | `5.0` | 令牌補充速率(FR-05) |
| `TASKQ_CORS_ORIGINS` | (空字串) | CORS 允許來源,逗號分隔;空 = 全拒(NFR-02) |
| `TASKQ_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `TASKQ_LOG_FORMAT` | `json` | `json` / `text` |
| `TASKQ_HOST` | `127.0.0.1` | 監聽位址(預設**不**對外) |
| `TASKQ_PORT` | `8000` | 監聽埠 |

### 2.3 資料庫 Schema (SPEC.md §5.2,由 FR-07 的 Alembic revision 定義)

| 表 | revision | 主要欄位 |
|---|---|---|
| `tasks` | v1 | `id`(uuid)、`command`、`name`、`status`、`created_at`;`lease_until`(v4) |
| `api_keys` | v1 | `id`、`key_hash`(sha256)、`scope`、`created_at`、`revoked_at` |
| `tags` | v2 | `id`、`label` |
| `task_tags` | v2 | `task_id`、`tag_id`(複合主鍵) |
| `task_results` | **v3** | `id`、`task_id`(FK)、`exit_code`、`stdout_tail`、`stderr_tail`、`duration_ms`、`finished_at` |
| `rate_buckets` | v1 | `key_id`(FK)、`tokens`、`updated_at` |

> `tasks.result_json` 在 v1 建立、v3 移除(資料搬遷至 `task_results`)。這一步是 FR-07 往返可逆性驗收的重點。

See OI-02 for the v1 `rate_buckets` conflict.

### 2.4 專案側必備設定檔(非可選) (SPEC.md §5.3)

| 檔案 | 用途 | 對應 |
|------|------|------|
| `.importlinter` | 分層契約 + `sqlalchemy` 禁令 | NFR-06 |
| `requirements.txt` + `requirements.lock` | 釘版 + transitive 鎖定 | NFR-07 |
| `requirements-dev.txt` | `import-linter` / `pip-licenses` / `mutmut` / `pytest-benchmark` / `httpx` | NFR-06/07/08/10 |
| `alembic.ini` + `migrations/versions/` | 四個 revision(FR-07) | FR-07 |
| `.env.example` | 全部 12 個 `TASKQ_*` 逐一宣告並附註解 | §5.1 |
| `.methodology/harness_config.json` | `features.mutation_testing: true`;不得調降 `crg_cohesion_healthy` | NFR-08 |
| `Makefile` | `verify-system`(含 migration 往返) | NFR-12 |

### 2.5 錯誤處理對照 (SPEC.md §7)

| 情況 | HTTP | `type` |
|------|------|--------|
| 請求 body 驗證失敗 | 422 | `/errors/validation` |
| 缺少或無效 API key | 401 | `/errors/unauthenticated` |
| scope 不足 | 403 | `/errors/forbidden`(**不洩漏資源是否存在**) |
| 未知 task id | 404 | `/errors/not-found` |
| 任務名稱衝突 | 409 | `/errors/conflict` |
| 超過 rate limit | 429 | `/errors/rate-limited`(附 `Retry-After`) |
| DB 不可用 / migration 未到 head | 503 | `/errors/not-ready` |
| 任務 timeout | 200(任務狀態 `timeout`) | — |
| 其他未預期例外 | 500 | `/errors/internal`(**detail 不含堆疊/SQL/路徑**) |

`asyncio.CancelledError` **不屬於**上表任何一列 —— 它必須向上傳播,不得轉成 500(NFR-03)。

### 2.6 Framework constraints (SPEC.md §10)

- `linting` / `type_safety` / `test_coverage`:ruff / pyright / pytest-cov,框架預設門檻;`secrets_scanning`:gitleaks,框架預設門檻 100;`architecture`:code-review-graph,NFR-06 四層 + FR-07 migrations。
- **CRG 校準鐵律**:`crg_cohesion_healthy` 保持預設值,不得為了讓專案通過而調降。
- **高風險模組**:`taskq_api.service.runner`、`taskq_api.service.auth`、`taskq_api.repository.session`、`migrations/versions/v3_split_results.py`。四者需 per-module TDD 覆蓋。
- **async 為本輪新變數**:框架的 `ast-error-handling` / `ast-assertions` 掃描器若在 async 語法上出現誤判或漏判,應記入 Phase 4 的 bug hunt,不得靜默繞過。

## 3. Functional Requirements

### FR-01: 任務資源 CRUD API

Citation: SPEC.md:79-91

**Acceptance criteria**

- **AC-1.1** `POST /v1/tasks`(scope `write`):建立任務;body 由 `TaskCreate` pydantic 模型驗證。
- **AC-1.2** `POST /v1/tasks`(有效 write key)→ 201 + task id。 (SPEC.md:360)
- **AC-1.3** `GET /v1/tasks/{id}`(scope `read`):取得單一任務全欄位。
- **AC-1.4** `GET /v1/tasks`(scope `read`):分頁列表,支援 `?status=`、`?limit=`、`?cursor=`。
- **AC-1.5** `DELETE /v1/tasks/{id}`(scope `admin`):刪除任務(連同結果列,同一交易)。

DERIVED: SPEC.md lines 168 — SPEC.md:88 lists 名稱唯一 under 422 while SPEC.md:168 and SPEC.md:364 give 409 for 名稱衝突; duplicate name is assigned to AC-1.7 (OI-03).

- **AC-1.6** 驗證規則同第 1 輪 FR-01(非空 / ≤1000 字元 / 不得含 NUL 或無法以 UTF-8 編碼的字元 / 注入字元黑名單);違反 → **HTTP 422** + problem+json。黑名單字元集合見 OI-01。
- **AC-1.7** `POST /v1/tasks` 重複 name → **409**。 (SPEC.md:364)
- **AC-1.8** 未知 id → **HTTP 404** + problem+json。
- **AC-1.9** 分頁為 **cursor-based**(不得用 offset)。
- **AC-1.10** 列表端點的預設 `limit` 為 50,上限 200;超過上限 → 422。

### FR-02: 任務執行端點

Citation: SPEC.md:93-99

**Acceptance criteria**

- **AC-2.1** `POST /v1/tasks/{id}/run`(scope `write`)→ **HTTP 202 Accepted**,body 含 `run_id`。
- **AC-2.2** 實際執行以 `asyncio.create_subprocess_exec(*shlex.split(command))` 進行,**禁 `shell=True`**,timeout 為 `TASKQ_TASK_TIMEOUT`。
- **AC-2.3** 狀態機:`pending → running → done | failed | timeout`。
- **AC-2.4** 執行結果寫入 `task_results` 表(FR-07 的 v3 schema),欄位:`exit_code` / `stdout_tail` / `stderr_tail` / `duration_ms` / `finished_at`。
- **AC-2.5** `GET /v1/tasks/{id}/runs`(scope `read`)→ 該任務的歷史執行紀錄,新到舊排序。
- **AC-2.6** 任務 timeout → 200(任務狀態 `timeout`)。 (SPEC.md §7)
- **AC-2.7** 任務的占用附 30 秒租約,持有它的伺服器程序每 10 秒以資料庫時鐘續約;租約過期後任務可再次 `/run`;秒數固定。 (SPEC.md:97)
### FR-03: API Key 認證

Citation: SPEC.md:101-107

**Acceptance criteria**

- **AC-3.1** 全部 `/v1/*` 端點要求 `X-API-Key` header;缺少或無效 → **HTTP 401** + problem+json。
- **AC-3.2** 金鑰**以 SHA-256 雜湊儲存**於 `api_keys` 表,**不得存明文**;`key_hash` 為 64 hex。 (SPEC.md:104, 374)
- **AC-3.3** 比對用 `hmac.compare_digest`(常數時間)。
- **AC-3.4** 金鑰由 `python -m taskq_api key create --scope <scope>` 產生,明文**只在建立當下印出一次**。
- **AC-3.5** 停用金鑰:`revoked_at` 非空的金鑰一律視為無效。
- **AC-3.6** `/healthz`、`/readyz` 不要求認證(FR-09)。

### FR-04: Scope 授權

Citation: SPEC.md:109-113

**Acceptance criteria**

- **AC-4.1** 每把金鑰帶一個 scope:`read` < `write` < `admin`(階層包含)。
- **AC-4.2** 端點所需 scope 見 FR-01/02 表;不足 → **HTTP 403** + problem+json。
- **AC-4.3** 403 的 **body 不得洩漏該資源是否存在**(例:`DELETE /v1/tasks/{id}` 以 write key → 403,body 不透露該 id 是否存在)。 (SPEC.md:112, 362)
- **AC-4.4** 授權判定必須在**單一中介層(dependency)**完成,不得散落於各 handler —— 以測試斷言「每個 `/v1` 路由都經過同一個 dependency」。

### FR-05: 流量控制

Citation: SPEC.md:115-120

**Acceptance criteria**

- **AC-5.1** per-token 令牌桶:容量 `TASKQ_RATE_BURST`,補充速率 `TASKQ_RATE_PER_SEC`。
- **AC-5.2** 超限 → **HTTP 429** + problem+json + `Retry-After` header(秒)。
- **AC-5.3** 令牌桶狀態存於資料庫(跨 worker 一致),更新必須在單一交易內以 row-level lock 進行 — decided by the Phase 2 TEST_SPEC case bound to AC-5.3, per SPEC.md:119.
- **AC-5.4** `/healthz`、`/readyz` 不受限。

### FR-06: 持久化層與交易邊界

Citation: SPEC.md:122-128

**Acceptance criteria**

- **AC-6.1** 全部資料存取經由 `repository/` 層,**業務層不得直接持有 `Session`**。
- **AC-6.2** 每個 API 請求一個 `Session`,交易邊界明確:成功 commit、例外 rollback(以 context manager 保證)。
- **AC-6.3** **禁止字串拼接 SQL**;一律使用 ORM 或參數化查詢(NFR-02)。
- **AC-6.4** 關聯查詢必須用 `selectinload` / `joinedload` 顯式預載 —— **N+1 為驗收失敗條件**(NFR-01)。
- **AC-6.5** 連線池:`pool_size=TASKQ_DB_POOL_SIZE`,`pool_pre_ping=True`。

### FR-07: Schema Migration(Alembic 四步演進)

Citation: SPEC.md:130-143

**Acceptance criteria**

- **AC-7.1** 四個 revision,每一步都必須有可運作的 `downgrade`。
- **AC-7.2** **v1** upgrade:建立 `tasks`、`api_keys` 兩表;downgrade:drop 兩表。
- **AC-7.3** **v2** upgrade:新增 `tags`、`task_tags`(多對多)+ `tasks.name` 唯一索引;downgrade:drop 新表與索引,不影響 v1 資料。
- **AC-7.4** **v3** upgrade(**含資料搬遷**):把 `tasks.result_json` 拆為獨立的 `task_results` 表,搬遷既有資料後移除原欄位。
- **AC-7.5** **v3** downgrade:反向搬遷回 `tasks.result_json` 後 drop `task_results`,**資料不得遺失**。
- **AC-7.6** `alembic upgrade head` 與 `alembic downgrade base` 必須都成功;`alembic downgrade base` → exit 0,無殘留表。 (SPEC.md:140, 369)
- **AC-7.7** **往返可逆性驗收**:`upgrade head` → 寫入樣本資料 → `downgrade v2` → `upgrade head`,樣本資料的欄位值必須逐欄相同。
- **AC-7.8** 禁止以 `op.execute("DROP TABLE ...")` 之類的破壞性捷徑取代真正的 downgrade。
- **AC-7.9** migration 檔本身納入測試覆蓋(以 `alembic` 的 offline SQL 產生 + 斷言)。
- **AC-7.10** **v4** upgrade:新增 `tasks.lease_until`,既有占用視為已過期;downgrade:drop 該欄位。 (SPEC.md:139)
### FR-08: 非同步執行器

Citation: SPEC.md:145-150

**Acceptance criteria**

- **AC-8.1** 背景執行以 `asyncio.TaskGroup` 管理;服務關閉時必須 **graceful drain**(等待進行中的任務至 `TASKQ_DRAIN_TIMEOUT`,逾時則標記 `interrupted`)。
- **AC-8.2** 併發上限 `TASKQ_MAX_CONCURRENT`;超過時新任務排隊,不得無限制生成 coroutine。
- **AC-8.3** 任務 timeout 以 `asyncio.wait_for` 實作;逾時必須**確實終止子進程**(`process.kill()` 後 `await process.wait()`),不得留下孤兒進程。
- **AC-8.4** 取消語意:`asyncio.CancelledError` 必須向上傳播,**不得被 `except Exception` 吞掉**(NFR-03)。
- **AC-8.5** 每個伺服器程序配一個看守程序(每程序多占一條資料庫連線做續約);伺服器程序結束,或指令超過 25 秒未獲續約(含資料庫中斷),看守程序終止該指令的 process group;伺服器仍在時任務標記 `interrupted`;升級至 v4 前必須停止所有伺服器程序。 (SPEC.md:147)
### FR-09: 健康檢查與可觀測性

Citation: SPEC.md:152-160

**Acceptance criteria**

- **AC-9.1** `GET /healthz`(無認證):進程存活 → 200 `{"status":"ok"}`。
- **AC-9.2** `GET /readyz`(無認證):DB 連線可用 **且** `alembic current` == head → 200。
- **AC-9.3** `GET /readyz`:否則 **503** 並在 body 說明哪一項失敗;停掉 DB 後 detail 指明 DB 不可用。 (SPEC.md:157, 366)
- **AC-9.4** `alembic downgrade -1` 後 `GET /readyz` → **503**,detail 指明 migration 未到 head(**fail closed**)。 (SPEC.md:160, 367)
- **AC-9.5** `GET /v1/metrics`(scope `admin`):任務計數(按狀態)、執行延遲分位數、rate-limit 拒絕數。分位數集合見 OI-05。

### FR-10: 錯誤契約(RFC 7807)

Citation: SPEC.md:162-168

**Acceptance criteria**

- **AC-10.1** 全部非 2xx 回應的 `Content-Type` 為 `application/problem+json`。
- **AC-10.2** body 欄位:`type`(URI)、`title`、`status`、`detail`、`instance`、`correlation_id`。
- **AC-10.3** **`detail` 不得洩漏內部細節**:不得含 SQL 陳述、堆疊追蹤、檔案路徑、資料庫結構描述。
- **AC-10.4** `correlation_id` 同時出現在回應 header `X-Correlation-Id` 與伺服器日誌,可用於串接。
- **AC-10.5** 錯誤碼對照:422 驗證 / 401 未認證 / 403 scope 不足 / 404 未知資源 / 409 名稱衝突 / 429 超限 / 503 未就緒 / 500 其他;各 `type` 值依 §2.5。

## 4. Non-Functional Requirements

Every `dimension` below is a `### <dimension>` header in the current `evaluate_dimension.md` roster.

### NFR-01: 效能與查詢效率

- **dimension**: `performance`
- Citation: SPEC.md:177-183

DERIVED: SPEC.md lines 177-183 — canonical bullets verbatim; the coverage note is a harness annotation

**Acceptance criteria**

- **AC-N1.1** `GET /v1/tasks/{id}` 在 10,000 筆資料下 **p95 < 30ms**(不含網路,以 ASGI transport 量測);量測方式:`pytest-benchmark`。
- **AC-N1.2** `GET /v1/tasks?limit=50` 在 10,000 筆資料下 **p95 < 80ms**;量測方式:`pytest-benchmark`。
- **AC-N1.3** **N+1 為失敗條件**:列表端點回應一次請求所發出的 SQL 陳述數必須是 **常數**(與回傳筆數無關),以 SQLAlchemy event listener 計數斷言。
  _coverage note_: The performance dimension scores benchmark latency only; SQL statement counting needs a dedicated test.

### NFR-02: HTTP 與資料層安全

- **dimension**: `security`
- Citation: SPEC.md:185-194

DERIVED: SPEC.md lines 185-194 — canonical bullets verbatim; coverage notes are harness annotations

**Acceptance criteria**

- **AC-N2.1** 全 codebase 禁用 `shell=True`、`eval(`、`exec(`(grep 0 命中):`grep -rn "shell=True\|eval(\|exec(" 03-development/src/`。See OI-04.
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.2** **禁止字串拼接 SQL**:不得出現 f-string / `%` / `+` 組成的 SQL;一律 ORM 或參數化(以 grep + code review 雙重驗證)。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.3** API key **雜湊儲存**,比對用 `hmac.compare_digest`(FR-03)。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.4** 403 回應不得洩漏資源存在性(FR-04)。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.5** 錯誤 body 不得含堆疊/SQL/路徑(FR-10);觸發 500 後檢查回應 body。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.6** CORS 預設**拒絕所有來源**;允許清單由 `TASKQ_CORS_ORIGINS` 明示。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N2.7** `bandit -r 03-development/src/`:**0 HIGH、0 MEDIUM**。
  _coverage note_: The dimension score deducts per finding; the zero HIGH/MEDIUM condition must be read from the bandit output itself.

### NFR-03: 錯誤處理、交易與非同步正確性

- **dimension**: `error_handling`
- Citation: SPEC.md:196-204

**Acceptance criteria**

- **AC-N3.1** 每個請求的交易邊界明確:成功 commit、例外 rollback,以 context manager 保證(FR-06)。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.
- **AC-N3.2** **不得**出現裸 `except:`、`except Exception: pass`。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.
- **AC-N3.3** **`asyncio.CancelledError` 不得被吞掉** —— 必須重新拋出。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.
- **AC-N3.4** 資料庫連線失敗 → `/readyz` 503 + 明確 detail;不得靜默重試至無限。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.
- **AC-N3.5** 任務 timeout 必須確實終止子進程,不留孤兒(FR-08)。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.
- **AC-N3.6** migration 失敗 → 交易 rollback,資料庫維持在前一個 revision(FR-07)。
  _coverage note_: The error_handling dimension checks handler presence per file and a few anti-patterns; this behaviour needs a dedicated test.

### NFR-04: 敏感資料遮蔽

- **dimension**: `security`
- Citation: SPEC.md:206-212

DERIVED: SPEC.md lines 206-212 — canonical bullets verbatim; coverage notes are harness annotations

**Acceptance criteria**

- **AC-N4.1** `stdout_tail` / `stderr_tail` / 日誌 / 錯誤 body 落盤或送出前,匹配 `(sk-[A-Za-z0-9_-]{8,}|token=\S+|Bearer\s+\S+|postgres(ql)?://[^\s]+)` 的行整行以 `[REDACTED]` 取代。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N4.2** **資料庫連線字串**(含密碼)不得出現在任何日誌、錯誤訊息或 `/v1/metrics` 回應中。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.
- **AC-N4.3** API key 明文只在 `key create` 當下輸出一次,不得寫入任何持久化位置。
  _coverage note_: The security dimension runs bandit only; this needs a dedicated test or check.

### NFR-05: 文件覆蓋

- **dimension**: `documentation`
- Citation: SPEC.md:214-218

**Acceptance criteria**

- **AC-N5.1** 全部公開函式/類別有 docstring 且含 `[FR-XX]` 或 `[NFR-XX]` 引用,覆蓋率 **100%**。
  _coverage note_: The documentation dimension checks docstring presence, not the `[FR-XX]`/`[NFR-XX]` reference.
- **AC-N5.2** 每個 API 端點在 OpenAPI schema 中有 `summary` 與 `description`(FastAPI 自動產生的 `/openapi.json` 以測試斷言)。
  _coverage note_: Not checked by the documentation dimension.

### NFR-06: 架構分層契約

- **dimension**: `architecture_constraints`
- Citation: SPEC.md:220-232

DERIVED: SPEC.md lines 220-232 — canonical bullets verbatim (plus line 377); coverage notes are harness annotations

**Acceptance criteria**

- **AC-N6.1** 專案根目錄**必須存在 `.importlinter`**,宣告 layers contract `api > service > repository > models`;上層可 import 下層,**下層不得 import 上層**。
- **AC-N6.2** `config` 與 `errors` 為 independence 模組。
- **AC-N6.3** **額外禁令(forbidden contract)**:`repository` 以外的任何層**不得 import `sqlalchemy`**;`service`/`api` 層 import `sqlalchemy` 會被擋。 (SPEC.md:230, 377) See OI-06.
  _coverage note_: The dimension reads only the `lint-imports` exit code; a test must show the forbidden contract exists and blocks.
- **AC-N6.4** `lint-imports` 必須 **exit 0**。
- **AC-N6.5** 禁止以刪除 `.importlinter`、萬用字元 `ignore_imports`、或降級 contract 的方式取得通過。
  _coverage note_: Wildcard or downgraded contracts are not detected by the exit code.

### NFR-07: 依賴與授權合規

- **dimension**: `license_compliance`
- Citation: SPEC.md:234-240

DERIVED: SPEC.md lines 234-240 — canonical bullets verbatim; coverage notes are harness annotations

**Acceptance criteria**

- **AC-N7.1** 全部 runtime 依賴在 `requirements.txt` 以 `==` 釘版;**transitive 依賴以 lock 檔(`requirements.lock`)完整鎖定**。
  _coverage note_: The license_compliance section runs scancode on `src/` only; it does not scan the dependency tree, lock file or SBOM.
- **AC-N7.2** 允許的 license:MIT / MIT-0 / BSD-2-Clause / BSD-3-Clause / Apache-2.0 / PSF;出現其他 → 該依賴不得使用。
  _coverage note_: The license_compliance section runs scancode on `src/` only; it does not scan the dependency tree, lock file or SBOM.
- **AC-N7.3** **掃描範圍必須包含完整依賴樹**(直接 + transitive),證據命令:`pip-licenses --format=json --with-system`。
  _coverage note_: The license_compliance section runs scancode on `src/` only; it does not scan the dependency tree, lock file or SBOM.
- **AC-N7.4** 產出 SBOM 於 `08-config/SBOM.json`,含每個依賴的 `name` / `version` / `license` / `direct|transitive`。
  _coverage note_: The license_compliance section runs scancode on `src/` only; it does not scan the dependency tree, lock file or SBOM.

### NFR-08: 變異測試

- **dimension**: `mutation_testing`
- Citation: SPEC.md:242-247

DERIVED: SPEC.md lines 242-247 — canonical bullets verbatim; coverage notes are harness annotations

**Acceptance criteria**

- **AC-N8.1** `.methodology/harness_config.json` 設 `features.mutation_testing: true`。
  _coverage note_: Configuration presence needs its own check.
- **AC-N8.2** **mutation score ≥ 70**(`mutmut run` 後 `mutmut results`)。
- **AC-N8.3** 範圍限定於 `service/` 與 `repository/` 兩層,並在 `harness_config.json` 註記限定理由(執行時間預算)。
  _coverage note_: The score does not verify the scope restriction or the recorded reason.

### NFR-09: 驗證真實性(零 skip 鐵律)

- **dimension**: `test_assertion_quality`
- Citation: SPEC.md:249-257

DERIVED: SPEC.md lines 249-257 — canonical bullets verbatim; the 100% line-coverage row (line 358) is placed here because SPEC.md names no NFR for it

**Acceptance criteria**

- **AC-N9.1** **任何 FR / NFR 的驗證測試不得是 `pytest.skip` / `skipif` / `xfail` / 無斷言的 stub**。
  _coverage note_: The test_assertion_quality dimension scores asserted/total test functions only; this needs a dedicated check.
- **AC-N9.2** `pytest 03-development/tests -q` 全綠,**skipped 計數為 0**。
  _coverage note_: The test_assertion_quality dimension scores asserted/total test functions only; this needs a dedicated check.
- **AC-N9.3** 每個測試函式至少一個 `assert`(`zero_assert == 0`)。
- **AC-N9.4** **反造假條款**:不得以 `--ignore` / `-k` / `--deselect` / `collect_ignore` / 從 `testpaths` 移除目錄的方式排除測試。
  _coverage note_: The test_assertion_quality dimension scores asserted/total test functions only; this needs a dedicated check.
- **AC-N9.5** `FR-07` 的四步 migration 必須以**真實資料庫**測試(SQLite 檔案,非 in-memory mock),往返可逆性以實際資料比對驗證;**不得**降級為 skip。
  _coverage note_: The test_assertion_quality dimension scores asserted/total test functions only; this needs a dedicated check.
- **AC-N9.6** `TRACEABILITY_MATRIX.md` 的 `VERIFIED` 只能在測試實際執行並通過時給出。
  _coverage note_: The test_assertion_quality dimension scores asserted/total test functions only; this needs a dedicated check.
- **AC-N9.7** `pytest 03-development/tests --cov=03-development/src --cov-report=term` → TOTAL **100%**。 (SPEC.md:358)
  _coverage note_: Line coverage is measured by the test_coverage dimension, not this one.

### NFR-10: 整合覆蓋

- **dimension**: `integration_coverage`
- Citation: SPEC.md:259-264

DERIVED: SPEC.md lines 259-264 — canonical bullets verbatim; coverage notes are harness annotations

**Acceptance criteria**

- **AC-N10.1** `03-development/tests/integration/` 行覆蓋 **≥ 80%**。
- **AC-N10.2** 整合測試以 `httpx.AsyncClient(transport=ASGITransport(app))` 驅動,**不得直接呼叫 handler 函式**。
  _coverage note_: The integration_coverage dimension measures line coverage only.
- **AC-N10.3** 至少涵蓋:CRUD 全鏈、401/403/404/409/422/429/503 每個錯誤碼各一例、migration 往返、rate limit 觸發與恢復、graceful drain。
  _coverage note_: The integration_coverage dimension measures line coverage only.

### NFR-11: 可讀性

- **dimension**: `readability`
- Citation: SPEC.md:266-271

**Acceptance criteria**

- **AC-N11.1** 專案 MI(LLOC 加權)**≥ 80**。
  _coverage note_: The readability section averages radon MI per file without LLOC weighting.
- **AC-N11.2** 單一函式 CC **≤ 10**。
  _coverage note_: The readability dimension averages radon MI per file (not LLOC-weighted) and does not check this limit.
- **AC-N11.3** 單一檔案 ≤ 400 行;單一目錄 ≤ 15 檔。
  _coverage note_: The readability dimension averages radon MI per file (not LLOC-weighted) and does not check this limit.
- **AC-N11.4** 每個 API handler ≤ 40 行(業務邏輯必須下沉到 `service/`)。
  _coverage note_: The readability dimension averages radon MI per file (not LLOC-weighted) and does not check this limit.

### NFR-12: 系統驗證目標

- **dimension**: `execute_verification_target`
- Citation: SPEC.md:273-281

DERIVED: SPEC.md lines 273-281 — canonical steps verbatim; the .env.example row (line 382) is placed here because SPEC.md names no NFR for it

**Acceptance criteria**

- **AC-N12.1** `Makefile` 的 `verify-system` target 串接 `alembic upgrade head`。
  _coverage note_: The dimension reads only the `make verify-system` exit code; a test must assert this step or output.
- **AC-N12.2** `verify-system` 串接全套測試。
  _coverage note_: The dimension reads only the `make verify-system` exit code; a test must assert this step or output.
- **AC-N12.3** `verify-system` 串接服務啟動 + `/healthz`、`/readyz` 冒煙。
  _coverage note_: The dimension reads only the `make verify-system` exit code; a test must assert this step or output.
- **AC-N12.4** `verify-system` 串接 `alembic downgrade base` 後再 `upgrade head`(往返驗證)。
  _coverage note_: The dimension reads only the `make verify-system` exit code; a test must assert this step or output.
- **AC-N12.5** `make verify-system` 必須 **exit 0** 並在 stdout 印出 `verify-system: PASS`。
  _coverage note_: The exit code is checked; the PASS string is not.
- **AC-N12.6** `.env.example` 全部 12 個 `TASKQ_*` 逐一宣告並附註解;`grep -c "^TASKQ_" .env.example` → **12**。 (SPEC.md:326, 382)
  _coverage note_: The dimension reads only the `make verify-system` exit code; a test must assert this step or output.

## 5. Acceptance Criteria Summary

SPEC.md §8(每條都是可機器判定的單一命令 + 期望輸出)對應:

| # | 命令 | 期望 | AC |
|---|------|------|----|
| 1 | `pytest 03-development/tests -q` | 全綠,**skipped 計數為 0**(NFR-09) | AC-N9.2 |
| 2 | `pytest 03-development/tests --cov=03-development/src --cov-report=term` | TOTAL **100%** | AC-N9.7 |
| 3 | `pytest 03-development/tests/integration --cov=03-development/src --cov-report=term` | TOTAL **≥ 80%**(NFR-10) | AC-N10.1 |
| 4 | `POST /v1/tasks`(有效 write key) | 201 + task id | AC-1.2 |
| 5 | `POST /v1/tasks`(無 `X-API-Key`) | **401** + problem+json | AC-3.1 |
| 6 | `DELETE /v1/tasks/{id}`(write key,非 admin) | **403**,body 不透露該 id 是否存在 | AC-4.3 |
| 7 | `GET /v1/tasks/{unknown}` | **404** + problem+json | AC-1.8 |
| 8 | `POST /v1/tasks` 重複 name | **409** | AC-1.7 |
| 9 | 連續請求超過 `TASKQ_RATE_BURST` | **429** + `Retry-After` header | AC-5.2 |
| 10 | 停掉 DB 後 `GET /readyz` | **503**,detail 指明 DB 不可用 | AC-9.3 |
| 11 | `alembic downgrade -1` 後 `GET /readyz` | **503**,detail 指明 migration 未到 head | AC-9.4 |
| 12 | `alembic upgrade head` → 寫樣本 → `downgrade v2` → `upgrade head` | 樣本資料逐欄相同(**v3 資料搬遷可逆** — FR-07) | AC-7.7 |
| 13 | `alembic downgrade base` | exit 0,無殘留表 | AC-7.6 |
| 14 | `GET /v1/tasks?limit=50`(10,000 筆)的 SQL 陳述計數 | **常數**(與筆數無關 — N+1 防護,NFR-01) | AC-N1.3 |
| 15 | `GET /v1/tasks/{id}` p95(10,000 筆) | **< 30ms**(NFR-01) | AC-N1.1 |
| 16 | `grep -rn "shell=True\|eval(\|exec(" 03-development/src/` | **0 命中** | AC-N2.1 |
| 17 | 掃描 SQL 字串拼接(f-string / `%` / `+` 組 SQL) | **0 命中**(NFR-02) | AC-N2.2 |
| 18 | 查 `api_keys` 表 | 無明文金鑰;`key_hash` 為 64 hex(NFR-02) | AC-3.2 |
| 19 | 觸發 500 後檢查回應 body | 不含堆疊 / SQL / 檔案路徑(FR-10 / NFR-02) | AC-N2.5 |
| 20 | 日誌與 `/v1/metrics` 全文 | 不含 `TASKQ_DB_URL` 的密碼片段(NFR-04) | AC-N4.2 |
| 21 | `lint-imports` | **exit 0**,且 `service`/`api` 層 import `sqlalchemy` 會被擋(NFR-06) | AC-N6.3, AC-N6.4 |
| 22 | `pip-licenses --format=json --with-system` | 每個依賴 license ∈ allowlist(NFR-07) | AC-N7.2, AC-N7.3 |
| 23 | `bandit -r 03-development/src/` | 0 HIGH,0 MEDIUM | AC-N2.7 |
| 24 | `mutmut run` 後 `mutmut results` | mutation score **≥ 70**(NFR-08) | AC-N8.2 |
| 25 | 服務關閉時有進行中的任務 | graceful drain;逾時者標記 `interrupted`,無孤兒進程(FR-08) | AC-8.1, AC-8.3 |
| 26 | `grep -c "^TASKQ_" .env.example` | **12**(§5.1 全部宣告) | AC-N12.6 |
| 27 | `make verify-system` | exit 0 且 stdout 含 `verify-system: PASS`(NFR-12) | AC-N12.5 |

SPEC.md §11 監控門檻另列:零斷言測試函式數 0(AC-N9.3)、migration 往返逐欄一致 100%(AC-7.7)、SQL 字串拼接命中 0(AC-N2.2)、錯誤 body 洩漏 0(AC-10.3)、DB 連線字串出現於日誌 0(AC-N4.2,unit test)、孤兒子進程 0(AC-8.3,integration test)、`GET /v1/tasks?limit=50` p95 < 80ms(AC-N1.2)。

## 6. Out-of-Scope

SPEC.md declares no out-of-scope list. No feature beyond FR-01..FR-10 and NFR-01..NFR-12 is in scope.

## 7. Open Issues

| ID | Tag | Issue | Citation |
|----|-----|-------|----------|
| OI-01 | FR-01-deferred | 「注入字元黑名單」的字元集合與「同第 1 輪 FR-01」的其他細節未在 SPEC.md 定義; stakeholder to supply the set. | SPEC.md:88 |
| OI-02 | NFR-99 | Resolve SPEC.md:313 ambiguity in FR-07 — `rate_buckets` is listed as v1, while FR-07 v1 creates only `tasks`、`api_keys`; test harness to confirm with stakeholder. | SPEC.md:136, 313 |
| OI-03 | NFR-99 | Resolve SPEC.md:88 ambiguity in FR-01 — duplicate name is 422 (SPEC.md:88) or 409 (SPEC.md:168, 364). SRS carries 409 (AC-1.7); stakeholder to confirm. | SPEC.md:88 |
| OI-04 | NFR-99 | Resolve SPEC.md:372 ambiguity in NFR-02 — the grep pattern `exec(` also matches `create_subprocess_exec(` required by FR-02 (SPEC.md:96); between "literal grep 0 hits" and "builtin `exec(` 0 hits". | SPEC.md:96, 188, 372 |
| OI-05 | NFR-99 | 「執行延遲分位數」 does not name the quantiles. | SPEC.md:158 |
| OI-06 | NFR-99 | Resolve SPEC.md:230 ambiguity in NFR-06 — only `repository` may import `sqlalchemy`, but the ORM is SQLAlchemy declarative and `models` is a separate layer below `repository`. | SPEC.md:64, 226, 230 |
| OI-07 | NFR-99 | `interrupted` (FR-08) is not in the FR-02 state machine; SPEC.md:147 defines the transition into it only for drain timeout and a command stopped by the watchdog. | SPEC.md:97, 147 |
| OI-08 | NFR-99 | Success status of `DELETE`, and behaviour of `POST .../run` on a non-`pending` task, are not specified. | SPEC.md:86, 95-97 |
| OI-09 | NFR-99 | The `python -m taskq_api` subcommands `migrate` / `seed` / `healthcheck` (§1) are named but belong to no FR and have no AC; the behaviour of `seed` is not defined, nor is the behaviour or exit status of `migrate` / `healthcheck`. `key create` is covered by AC-3.4. Stakeholder to define. | SPEC.md:54 |

FR-01-deferred: resolved — 注入字元黑名單為 `;` `|` `&` `$` `>` `<` 與反引號(共 7 個);`command` 含任一字元 → HTTP 422(沿用第 1 輪 taskq SPEC 的定義;2026-12-25 stakeholder 決定)。

Prompt-injection scan of SPEC.md: no hit.

## 8. Risks

| ID | 風險 | 影響 | 可能性 | 緩解 |
|----|------|------|--------|------|
| R1 | **v3 資料搬遷遺失資料** | **高** | 中 | 往返可逆性測試以真實 DB 逐欄比對(FR-07 / §8 #12) |
| R2 | SQL injection | 高 | 低 | 禁字串拼接 + ORM/參數化 + grep gate(NFR-02) |
| R3 | API key 洩漏 | 高 | 中 | 雜湊儲存 + 常數時間比對 + 明文只印一次(FR-03) |
| R4 | 403 洩漏資源存在性 | 中 | 中 | 授權判定在資源查詢之前(FR-04 / §8 #6) |
| R5 | N+1 查詢在大表上崩潰 | 高 | 高 | 顯式預載 + SQL 計數斷言(NFR-01 / §8 #14) |
| R6 | 錯誤 body 洩漏內部結構 | 中 | 高 | RFC 7807 固定欄位 + detail 白名單(FR-10) |
| R7 | **`CancelledError` 被吞 → 關閉時卡死** | 中 | 中 | 明文禁令 + 測試斷言(NFR-03) |
| R8 | 任務 timeout 留下孤兒進程 | 中 | 中 | `kill()` + `await wait()`(FR-08 / §8 #25) |
| R9 | 部署後忘記跑 migration | 高 | 中 | `/readyz` fail closed(FR-09 / §8 #11) |
| R10 | 連線池耗盡 | 中 | 中 | `pool_pre_ping` + 併發上限(FR-06/08) |
| R11 | transitive 依賴引入不相容 license | 中 | 中 | lock 檔 + 全樹掃描(NFR-07) |
| R12 | rate bucket 競態導致超放行 | 低 | 中 | 單一交易 + row-level lock(FR-05) |

## 9. Glossary

| Term | Definition |
|------|------------|
| scope | API key 權限層級:`read` < `write` < `admin` |
| token bucket | per-token 令牌桶流量控制 |
| problem+json | RFC 7807 `application/problem+json` 錯誤格式 |
| graceful drain | 關閉時等待進行中任務至 `TASKQ_DRAIN_TIMEOUT` |
| revision | Alembic migration 版本(v1 / v2 / v3 / v4) |
| N+1 | SQL 陳述數隨回傳筆數成長 |

## FR Block (machine-readable)

```json
{
  "version": "1.0",
  "created_at": "2026-12-25",
  "phase": 1,
  "project": "taskq-api",
  "functional_requirements": [
    {
      "id": "FR-01",
      "description": "任務資源 CRUD API",
      "implementation_functions": [
        "create_task",
        "get_task",
        "list_tasks",
        "delete_task"
      ],
      "verification_method": "integration tests via ASGITransport"
    },
    {
      "id": "FR-02",
      "description": "任務執行端點",
      "implementation_functions": [
        "run_task",
        "list_runs"
      ],
      "verification_method": "integration tests"
    },
    {
      "id": "FR-03",
      "description": "API Key 認證",
      "implementation_functions": [
        "authenticate",
        "create_key"
      ],
      "verification_method": "unit and integration tests"
    },
    {
      "id": "FR-04",
      "description": "Scope 授權",
      "implementation_functions": [
        "require_scope"
      ],
      "verification_method": "integration tests and route dependency assertion"
    },
    {
      "id": "FR-05",
      "description": "流量控制",
      "implementation_functions": [
        "consume_token"
      ],
      "verification_method": "integration tests"
    },
    {
      "id": "FR-06",
      "description": "持久化層與交易邊界",
      "implementation_functions": [
        "session_scope"
      ],
      "verification_method": "unit tests and SQL statement count"
    },
    {
      "id": "FR-07",
      "description": "Schema Migration",
      "implementation_functions": [
        "upgrade",
        "downgrade"
      ],
      "verification_method": "real SQLite file round-trip tests"
    },
    {
      "id": "FR-08",
      "description": "非同步執行器",
      "implementation_functions": [
        "submit",
        "drain"
      ],
      "verification_method": "async integration tests"
    },
    {
      "id": "FR-09",
      "description": "健康檢查與可觀測性",
      "implementation_functions": [
        "healthz",
        "readyz",
        "metrics"
      ],
      "verification_method": "integration tests"
    },
    {
      "id": "FR-10",
      "description": "錯誤契約(RFC 7807)",
      "implementation_functions": [
        "problem_response"
      ],
      "verification_method": "integration tests"
    }
  ],
  "non_functional_requirements": [
    {
      "id": "NFR-01",
      "type": "performance",
      "description": "效能與查詢效率",
      "test_method": "pytest-benchmark; SQL statement count",
      "targets": [
        {
          "ac": "AC-N1.1",
          "statistic": "p95",
          "op": "<",
          "value": 30,
          "unit": "ms",
          "spec_ref": "SPEC.md:180"
        },
        {
          "ac": "AC-N1.2",
          "statistic": "p95",
          "op": "<",
          "value": 80,
          "unit": "ms",
          "spec_ref": "SPEC.md:181"
        }
      ]
    },
    {
      "id": "NFR-02",
      "type": "security",
      "description": "HTTP 與資料層安全",
      "test_method": "bandit, grep, integration tests"
    },
    {
      "id": "NFR-03",
      "type": "reliability",
      "description": "錯誤處理、交易與非同步正確性",
      "test_method": "ast-error-handling and dedicated tests"
    },
    {
      "id": "NFR-04",
      "type": "security",
      "description": "敏感資料遮蔽",
      "test_method": "unit and integration tests"
    },
    {
      "id": "NFR-05",
      "type": "documentation",
      "description": "文件覆蓋",
      "test_method": "ast-docstrings and OpenAPI test"
    },
    {
      "id": "NFR-06",
      "type": "layering",
      "description": "架構分層契約",
      "test_method": "lint-imports"
    },
    {
      "id": "NFR-07",
      "type": "licensing",
      "description": "依賴與授權合規",
      "test_method": "pip-licenses and SBOM check"
    },
    {
      "id": "NFR-08",
      "type": "mutation",
      "description": "變異測試",
      "test_method": "mutmut"
    },
    {
      "id": "NFR-09",
      "type": "verifiability",
      "description": "驗證真實性(零 skip 鐵律)",
      "test_method": "pytest, ast-assertions"
    },
    {
      "id": "NFR-10",
      "type": "integration",
      "description": "整合覆蓋",
      "test_method": "pytest-cov on tests/integration"
    },
    {
      "id": "NFR-11",
      "type": "maintainability",
      "description": "可讀性",
      "test_method": "radon MI/CC and size checks"
    },
    {
      "id": "NFR-12",
      "type": "deployability",
      "description": "系統驗證目標",
      "test_method": "make verify-system"
    }
  ]
}
```
