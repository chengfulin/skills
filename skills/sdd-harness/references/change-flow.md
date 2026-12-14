# 變更流程（精簡）：已完成 feature 之後的小範圍需求變更與修正

由 SKILL.md 步驟 9 進入時讀取，**全程照本文件執行**。本文件是以下內容的唯一版本：
分流判準、變更 feature 的建立與封口、變更規格的格式、每筆變更的迴圈、程式已先改時
的補救。狀態檔 schema、完成準則與續跑表在 workflow-stages.md（「狀態檔 schema」
「9 變更流程」「續跑演算法」節），commit 訊息在 commit-conventions.md，本文件不重複。
「通用規則 N」「模板」指 SKILL.md 的通用規則。implement-loop.md 不適用，不必讀。

## 1 入口：釐清需求 → 界定影響範圍 → 分流

小修正最常見的做法是直接改程式。本流程不阻止改程式，而是確保每次變更都有：一份
**變更規格**作為依據與憑證（不回頭改已完成 feature 的文件）、事先確認的**影響範圍**、
**實作、驗收、審查分屬不同角色**。小修正**不該需要來回釐清**：需求說不清楚，就不是
小修正。

**1a 釐清需求（只問一輪）**。從使用者的描述整理出下列五項，缺的項目以**一次**
AskUserQuestion 問齊：
- 基準：要修正的是哪一個已完成 feature（以下稱**基準 feature**）；
- 要改什麼：目前的行為 → 期望的行為（能寫成 Given／When／Then）；
- 為什麼：來源（實機回報、使用者裁決、參考資料）；有截圖或紀錄就存證（位置見 §3）；
- 怎麼算完成：驗收的判斷方式；
- 已知的修改位置與做法（選填；有就當成 1b 的初步假設）。
問完一輪仍無法寫出驗收情境、或答案引出新的業務決策 → 不是小修正，改走完整流程
（步驟 3 開新 feature，可走 clarify 把需求問清楚）。

**1b 界定影響範圍**。派 `sdd-impact-analyzer`（依模板：範圍＝`變更提案`；feature 目錄
＝基準 feature 目錄；附件＝1a 整理的五項，及使用者給的修改位置與做法當初步假設）。
報告要列出：預期新增／修改的檔案與 symbol、呼叫端、受影響的測試，以及**受影響的
基準 user story／FR**（也就是要回歸的既有功能）。

**1c 分流**。下列**全部**成立才走精簡流程：
- 1a 一輪內問清楚；
- 只涉及一個基準 feature，且它已 `done`（未完成的 feature 在實作中發現規劃不可行 →
  走 8R；同時改到多個 feature → 開新 feature）；
- 只修正或釐清基準的既有行為，不新增 user story、畫面或資料實體（既有實體加欄位
  可以；改到 API 契約時，登錄須附契約差異）；
- 不需要技術選型，不新增外部依賴；上游來源（`.specify/context/`）沒有升版；
- 1b 報告的預期新增／修改檔案不超過 12 個（以單筆變更計）。
你把五項需求、影響範圍摘要（檔案數、受影響的基準 user story）與逐條判準列給使用者，
以一題 AskUserQuestion 定案，不自行決定。全部成立時選項為：精簡流程／開新 feature
走完整流程／拆成多筆變更。任一不成立時**不提供精簡流程選項**，只問開新 feature 或
拆成多筆變更；拆開的每筆須能獨立驗收，並各自重走 1b、1c。

## 2 變更 feature 的建立、續用與封口

- **粒度**：每個基準 feature 的每個版本一個**累積式**變更 feature（如
  `NNN-requirement-refinement`），之後的每筆變更都登錄在同一份 spec.md。不要每筆
  變更開一個 feature。
- **基準凍結**：基準 feature 的文件（spec、plan、data-model、contracts…）凍結在基準
  版本，**不得修改**；兩者衝突處以變更 feature 為準，並登錄在「對基準的影響」表。
- **首次建立**：inline 執行 speckit-specify（需求描述：「<基準 feature> 於 <基準 ref>
  之後的需求釐清與修正」），由它建立分支、目錄與 `feature.json`。**接著立刻**建立
  狀態檔（`flow=lite`、`baseline`、`changes={}`，schema 見 workflow-stages.md），再依
  §3 的格式改寫 spec.md——狀態檔要先有 `flow=lite`，中斷後的續跑偵測才不會走進完整
  流程。首次建立**不做** `after_specify` commit，這些檔案併入第一筆的登錄 commit。
  基準 ref 取基準版本 tag；沒有 tag 時取基準 feature `after_implement` commit。
- **續用**：同一基準已有未封口的變更 feature → 直接編修其 spec.md 新增登錄，**不重跑
  speckit-specify**（它的 mandatory hook 會另開分支與目錄）。先切到與該 feature 目錄
  同名的分支（不存在就從主分支建），並把 `.specify/feature.json` 改指向該目錄——
  `detect-stage.sh` 在 fresh clone 時以 specs 編號最大者為準，可能選到較新的完整
  feature。
- **封口**：出現比基準 ref 新的版本 tag（`git tag --contains <baseline.ref>` 有其他
  tag），或另一個完整 feature 完成時，這個變更 feature 也凍結；之後的變更以新的版本
  為基準另開。

## 3 變更規格的格式

spec.md 依序包含以下各節。各節名稱照寫，表格欄位照列。「受影響的基準條目」只寫在
「對基準的影響」表，其他各節不重複列：

| 節 | 內容 |
|----|------|
| 標頭 | 標題「需求釐清與修正（<基準 ref> 之後）」、Feature Branch、Created、Status、Input |
| 範圍與基準 | 基準（feature 目錄與 ref）、收錄範圍（基準之後的修正與釐清）、不收錄（新功能另開 feature；不改變使用者可見行為的重構與部署調整）、流程（引用本文件）；有流程例外時另加一段（見 §5） |
| 編號慣例 | 變更 `CR-nn`、需求 `R-nn`、驗收情境 `CR-nn-n`，避免與基準的 FR／SC 混淆；引用基準條目一律加前綴，如 `001 FR-005` |
| 規格來源 | 表：簡稱／來源／權威範圍。實機回報 `RPT-n`（附日期、回報者；截圖等存證放 `<變更 feature 目錄>/evidence/`，寫出路徑）、使用者裁決 `SA-n`、參考資料 `REF-n`、決策 `DEC-n`；需求與情境句尾以 `[簡稱]` 標來源 |
| 變更登錄總表 | 表：ID／標題。**不列狀態與 commit**——狀態只在狀態檔，追溯用 `git log --grep '（NNN, CR-nn）'` |
| User Scenarios & Testing | 每筆變更一節（標題含 `CR-nn` 與 Priority），含 Why this priority、Independent Test、驗收情境 `CR-nn-n`（Given／When／Then） |
| Edge Cases | 各變更的邊界情況，句尾標所屬變更 |
| Requirements | `R-nn`（`CR-nn`）：MUST 句；Key Entities 只列有變動的實體 |
| 對基準的影響 | 表：基準條目／影響／來源（CR-nn）。基準的 FR、AC、data-model、contracts、research 被推翻或擴充的每一條都要列；這是允許的差異清單 |
| 實作影響 | 表：CR／做法／程式／測試／回歸範圍。取自影響範圍報告，登錄時寫；回歸範圍＝受影響的基準 user story 與其測試（validator 據此回歸）。**事後不回填**，實際結果記在驗證紀錄 |
| Success Criteria | 固定一條：基準的既有自動化測試全數通過，差異僅限「對基準的影響」表所列。另有可量測的標準（如實機確認）才加列 |
| 驗證紀錄 | 表：日期／範圍／結果。每筆變更的審查與驗收結論，隨該變更的實作 commit 一起寫入；部署與實機確認由使用者回報後補登 |
| 決策紀錄 | 表：#／日期／議題／決定／決策者／理由與否決的替代方案。前提假設也記在這裡 |

一筆變更太大、要分次實作時，拆成兩個 CR，各自一個實作 commit。

## 4 每筆變更的迴圈

多筆變更可在同一輪一起登錄、檢核與 review（C1–C3 合為一個 commit；派遣範圍寫成
`CR-nn、CR-mm`）；實作一律**一次一筆**（C4–C9）。

進入第一筆的 C4 前做兩項前置：
- **索引準備**（codegraph 可用時）：`.codegraph/` 不存在 → `codegraph init .`；已存在 →
  `codegraph sync`。確認 `.gitignore` 含 `.codegraph/`，沒有就補上（隨下一個 commit
  入版控）。
- **測試工具前置**：依基準 feature plan.md 的技術選型確認測試工具可用；缺工具 → 停下
  回報並給安裝指引。

迴圈：
- **C1 登錄**：依 §3 在 spec.md 新增 CR 與其 R、驗收情境、影響表列、實作影響、決策；
  內容取自 1a 與 1b，不再另外問使用者。狀態檔 `changes.CR-nn` 全部旗標為 false。
- **C2 一致性檢核（一輪）**：派 `sdd-spec-clarifier`（依模板：範圍 `CR-nn`；附件：
  基準 feature 目錄、影響範圍報告）。它只查與基準規格及憲章是否衝突、驗收情境
  是否可驗、「對基準的影響」與回歸範圍是否漏列影響報告指出的條目，不另找模糊處來
  提問。文字性發現由你直接修正，不重派複核；需要業務決策的發現併入 C3 一次問。
  使用者在 C3 也無法決定 → 不是小修正，回 1c 改走完整流程。
- **C3 人為 review（硬閘門）**：不產導覽簡報。在對話中逐筆條列「基準原規則 → 新規則、
  受影響的基準條目、回歸範圍、做法、本輪新增的決策」，接著用 AskUserQuestion 提問：
  C2 留下的決策題最多 3 題，末題固定為「通過／需修改」。需修改 → 改後重走 C3。通過前
  不得把 `approved` 設為 true、不得 commit、不得開始實作。通過 → `approved=true` →
  登錄 commit（訊息見 commit-conventions.md）。
- **C4 影響邊界**：1b（或 §5 的影響範圍）之後只有本流程的登錄 commit、且該報告仍在
  本 session 的 context 中 → 沿用；否則重派 `sdd-impact-analyzer`（範圍 `CR-nn`；初步
  假設＝該 CR 的「實作影響」列）。預期新增／修改檔案超過 12 個 → 停下，回 1c 重新
  分流。
- **C5 實作**：派 `sdd-implementer`（依模板：範圍 `CR-nn`；附邊界報告的約束摘要：
  預期新增／修改檔案、邊界外禁區）。它回報「受阻」或「越界候選」→ 先解決再重派續作。
- **C6 越界檢查**：`git diff HEAD --name-only` 加 untracked 的檔案，對照邊界報告。
  超出的檔案能指出該 CR 的具體需求 ID（R-nn）→ 放行並記入越界放行清單；指不出 →
  停止，回報使用者。spec.md 出現變動＝implementer 越界。
- **C7 驗收**：派 `sdd-feature-validator`（依模板：範圍 `CR-nn`）→ 需 PASS。它逐條驗
  該 CR 的驗收情境，並回歸「實作影響」的回歸範圍與全部既有自動化測試。
- **C8 審查**：派 `sdd-code-reviewer`（依模板：範圍 `CR-nn`；diff 範圍＝`git diff HEAD`
  加 untracked；附件＝邊界報告的「預期修改的既有 symbol」與「邊界外」清單、越界放行
  清單）→ 需 APPROVE。
- **修正迴圈**（C7 FAIL 或 C8 MUST-FIX）：發現表已給檔案與行號的小修正由你直接套用；
  需要重寫或成批變更 → 派 `sdd-implementer` 附前輪發現表。修正後重跑 C6，再重派該
  subagent 複核（附前輪發現表與逐項修正說明，見通用規則 4）。C8 的修正動到產品碼時，
  APPROVE 後須再派 validator 回歸。上限 3 輪，超過即停，問使用者。
- **C9 收尾**：在 spec.md「驗證紀錄」登錄審查與驗收結論 → 狀態檔
  `validated／reviewed／committed=true` → 實作 commit（訊息見 commit-conventions.md）
  → `git status --porcelain` 為空 → `codegraph sync`（可用時）。

## 5 程式已先改的補救

**只在**使用者明確指示先改程式（例如線上急修），或發現程式已在登錄前被改動時適用；
你不得自行選擇走這條路。

1. 照 1b 補做影響範圍（範圍＝`變更提案`；附件另給已改程式的 commit 範圍）。
2. 依 §3 登錄該 CR，並在「範圍與基準」加「流程例外」段：涉及的 CR、違反的條款（先改
   spec 再改程式）、原因、補救方式、之後的防範。照 C2–C3 檢核與 review，通過後登錄
   commit。
3. 補做 C7 驗收與 C8 審查，diff 範圍為先前改程式的那幾個 commit；有修正時照修正迴圈
   處理。**不派 implementer 重做已改的程式**——續跑時 `next_step=implement` 而該 CR
   列在「流程例外」段，就從這一步接續。
4. 照 C9 收尾；先前的程式 commit 不改寫。

## 6 完成

所有登錄的變更都 `committed` 時，`detect-stage.sh` 回 `done`。向使用者報告：本輪處理的
CR 清單與各自的 commit、驗收與審查摘要、待使用者實機確認的項目。push、PR 與部署屬
使用者另行指示的動作，不在本流程內。
