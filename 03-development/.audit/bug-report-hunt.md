# taskq-cool Bug Hunt 報告

掃描基準 `f811c3a`，報告產生於 2026-12-27。原始發現 32 筆，確認 14 筆，駁回 18 筆。14 筆確認項合併重複後為 8 個缺陷：已解決 3 個，未解決 5 個。

路徑省略前綴 `03-development/src/taskq_api/`。已解決項的行號為掃描基準的行號；未解決項的行號已對照目前 HEAD（`b793555`）。

## 摘要（確認筆數，含重複）

| 模組 | Critical | High | Medium | Low | 合計 | 未解決 |
|---|---|---|---|---|---|---|
| service/executor | 1 | 2 | 0 | 0 | 3 | 0 |
| service/runner | 0 | 3 | 2 | 0 | 5 | 2 |
| service/ratelimit | 0 | 0 | 3 | 0 | 3 | 3 |
| api/middleware | 0 | 0 | 0 | 1 | 1 | 1 |
| logging_setup | 0 | 0 | 0 | 1 | 1 | 1 |
| service/metrics | 0 | 0 | 0 | 1 | 1 | 1 |
| 合計 | 1 | 5 | 5 | 3 | 14 | 8 |

## 確認缺陷

### Critical

**C1. DB 寫入競爭使成功的 run 變成 FAILED，結果遺失**（executor#2）
- 位置：`service/executor.py:114-135`、`repository/session.py:76-77`
- 問題：終態寫入遇到暫時性 DB 鎖時，結果不會保存。
- 證據：`OperationalError` 被轉為 `NotReadyError`，再被 `_run_job` 的 `except Exception`（`executor.py:116-120`）接住，以 `run=None` 改寫為 FAILED。`session.py:47` 未設定 busy_timeout，`max_concurrent` 預設 8。
- 建議修法：暫時性錯誤重試寫入，不降級為 FAILED；設定 busy_timeout。
- 狀態：**resolved**，`b793555`，重現測試 `03-development/tests/test_bughunt_executor.py`。現行程式在 `executor.py:147-163` 重試。

### High

**H1. Drain 逾時覆蓋剛完成的 run**（executor#1、executor.py#1）
- 位置：`service/executor.py:86-89,129-135`
- 問題：已完成的 run 可能被標為 INTERRUPTED，且沒有 result row。
- 證據：取消 worker 無法中止 `to_thread` 內的 `_finish`；該 run 仍在 `_unfinished`，drain 另發 INTERRUPTED 寫入。`repository/task_repo.py:138-149` 只允許先提交者成功。
- 建議修法：終態寫入使用 shield，或讓 drain 略過寫入中的 run。
- 狀態：**resolved**，`b793555`，測試同 C1。現行做法是寫入前先 pop（`executor.py:141-145`）。

**H2. 回收子行程的 await 沒有上限，worker 永久卡住**（runner#1、runner.py#1、runner.py#4）
- 位置：`service/runner.py:86-89`
- 問題：脫離 process group 的後代持有 stdout/stderr，EOF 不會到達。
- 證據：`killpg`（`runner.py:47`）只涵蓋原 group；`finally` 內的 `await completion` 沒有 timeout。重複觸發可耗盡 worker pool。
- 建議修法：回收設上限，逾時後取消 readers。
- 狀態：**resolved**，`ab118d2`，重現測試 `03-development/tests/test_bughunt_runner.py`。現行程式在 `runner.py:22,93-100`。

### Medium

**M1. `TASKQ_RATE_PER_SEC=0` 時超限請求回 500，而非 429**（ratelimit#1、#2、#3）
- 位置：`service/ratelimit.py:31`、`config.py:47`
- 問題：拒絕分支除以 `rate_per_sec`，違反 FR-05 的 429 + Retry-After。
- 證據：`config.py:47` 只做 `float()`，沒有範圍檢查；bucket 耗盡後觸發 `ZeroDivisionError`，由 `api/problems.py:61` 的通用處理器回 500。負值會產生無意義的 Retry-After。`tests/test_fr05.py:372` 的下限是 0.001，未覆蓋 0。
- 建議修法：`load_settings` 拒絕 `<= 0`，啟動即失敗。
- 狀態：**open**

**M2. Reader 例外時跳過 `_kill`，子行程未回收**（runner#2、runner.py#2）
- 位置：`service/runner.py:79-92`
- 問題：讀取端出錯後子行程繼續執行。
- 證據：`gather` 預設 `return_exceptions=False`，任一 reader 例外即讓 `completion.done()` 為真，`runner.py:91` 因此不呼叫 `_kill`；`process.wait()` 仍 pending。`ab118d2` 未改變此條件。現有測試未注入 reader 例外。
- 建議修法：以 `process.returncode is None` 決定是否 kill，並清理剩餘的 gather 子任務。
- 狀態：**open**

### Low

**L1. 500 錯誤日誌的 `correlation_id` 欄位為 `-`**（middleware.py#1）
- 位置：`api/middleware.py:64-68`、`api/problems.py:61-69`
- 證據：`finally` 在外層 500 處理器執行前已 reset ContextVar；真實 id 只出現在 message 字串，回應 body/header 不受影響。
- 建議修法：`_handle_unexpected` 記錄日誌前重新設定 ContextVar。
- 狀態：**open**

**L2. 遮蔽過濾器未處理 `stack_info`**（logging_setup#1）
- 位置：`logging_setup.py:22-28`
- 證據：第 26 行清除 `exc_info`/`exc_text`，未清 `stack_info`；text formatter 會原樣附加。目前沒有呼叫端使用 `stack_info=True`，屬潛在缺口。
- 建議修法：併入 message 後一起遮蔽，再清空欄位。
- 狀態：**open**

**L3. `/v1/metrics` 將全部 duration 載入記憶體**（metrics.py#1）
- 位置：`service/metrics.py:29-32`、`repository/result_repo.py:64-67`
- 證據：查詢沒有 LIMIT。端點限 ADMIN scope。
- 建議修法：在 SQL 端按名次取百分位。
- 狀態：**open**
- 注意：同一行為在 result_repo.py#1 被駁回（影響屬推測），兩個判定不一致，需人工裁定。

## 駁回項

- v3_split_results#1：copy 後 drop 前未鎖表；SQLite 會序列化寫入，PostgreSQL 缺 driver，情境不可達。
- v3_split_results#2：未知 dialect 拋 `KeyError`；僅支援兩種 dialect，且在破壞性操作前中止。
- redaction#1（models/redaction）：regex 區分大小寫；與 SPEC.md:209-210 指定的 pattern 一致。
- executor#3：drain 提早返回；所述的 serve task 終止路徑不可達。
- app#1：engine 未 dispose；單一長駐 engine，測試自行 dispose。
- errors#1：非標準 status 拋 `ValueError`；程式內沒有產生此類狀態碼的路徑。
- result_repo.py#1：`durations()` 無上限；判定影響屬推測（見 L3）。
- auth.py#1：T-01 驗證閘有效。
- deps.py#1：T-02 授權閘有效，`/v1` 路由皆宣告 scope。
- deps.py#2：T-03 有效，403 與 task id 無關。
- ratelimit.py#4：T-04 bucket 交易有效；`rate_per_sec=0` 的殘留問題即 M1。
- runner.py#3：T-05 無 shell，metacharacter 不會被解譯。
- runner.py#5：T-07 子行程環境已移除 `TASKQ_*`。
- task_repo.py#1：T-08 查詢皆使用綁定參數。
- auth.py#2：T-09 僅儲存 key 的 SHA-256。
- problems.py#1：T-10 500 回應不含例外文字。
- redaction.py#1：無標記的 secret 不遮蔽；判定未構成缺陷（`models/redaction.py:9-12`）。
- middleware.py#2：correlation id 由伺服器產生，`setdefault` 無實際危害。

## 修復優先序

1. M1：觸發條件是一個設定值，結果是超限請求全部 500。
2. M2：子行程洩漏，突破執行時間上限。
3. L1：影響 500 錯誤的追查。
4. L2：潛在的 secret 外洩。
5. L3：先裁定是否成立，再決定是否處理。

### 修復後殘留風險（本報告撰寫時讀碼推論，未重現，不在掃描結果內）

`executor.py:144` 在終態寫入前就移除 `_unfinished`。若 drain 在重試等待（`executor.py:163`）中取消 worker，或被取消時仍在執行的寫入失敗，該 run 可能停在 RUNNING。建議為此補測試。

## 方法

- 範圍：`.methodology/bug_hunt_targets.json` 指定的非測試程式碼，報告記錄 42 個檔案雜湊。
- 視角：threat-model、correctness、concurrency、resilience、general。
- 驗證：每筆發現經對抗式查證，分為 confirmed 或 refuted。
- 來源：`.methodology/bug_hunt_report.json`。解決狀態與 fix commit 取自該檔；本次撰寫未執行任何測試。
