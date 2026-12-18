# AGENTS.md

本 repo 是公開的 Claude Code Skills 與 Agents 集合，內容全是給 agent 讀的 Markdown 與少量輔助腳本，沒有建置步驟，也沒有測試套件。skill 清單、安裝方式與新增 skill 的步驟見 [README.md](README.md)。

## 結構

- `skills/<name>/`：一個 skill 一個資料夾。`SKILL.md` 給 agent 讀，`README.md` 給人讀（用途、設計重點、限制）。
- `skills/<name>/agents/`：該 skill 專用的 subagent 定義，由同資料夾的 `scripts/install.sh` 連到 `~/.claude/agents/`。
- `skills/<name>/references/`：`SKILL.md` 以指標帶出、需要時才讀的細節。
- `docs/lessons.md`：驗證 skill 時踩到的問題，檔頭有條目格式與升格判準。
- `docs/decisions/`：設計決策紀錄。

## 語言

文件、commit message、PR 內容一律用台灣繁體中文與台灣慣用詞；程式碼、指令、識別字維持原文。

## 公開 repo 的內容界線

每一行都會公開，所以只寫任何人都能照著用的通則：

- **服務位置由使用者指定**：需要外部服務的 skill 從環境變數或對話取得網址與金鑰，文件範例用 `localhost` 或佔位值。
- **依賴只指向公開來源**：skill 只引用本 repo、作者的公開 repo 與公開套件。
- **驗證素材留在 repo 外**：拿來驗證 skill 的專案，其名稱、feature 編號、程式碼與業務內容只留在 session 暫存目錄；`docs/lessons.md` 只記通則與能重現判斷的最小證據。

## 修改 skill

改完一個 skill，下列各處要一起對齊才算完成：

- 該 skill 的 `SKILL.md` frontmatter `description`（觸發條件變了就要改）與 `README.md`。
- 根目錄 `README.md` 的「目錄結構」與「Skills 一覽」，包含 subagent 的數量。
- 規則在 `SKILL.md`、`references/`、agent 定義之間只留一處，其他地方用指標帶過去。

驗證中發現的通則問題，依檔頭格式 append 到 `docs/lessons.md` 的「現行」節；寫進 skill 規則後搬到「歸檔」節並標明升格位置。

## Commit、PR 與 release

- Commit 依 [skills/git-commit](skills/git-commit/SKILL.md)：Angular 格式、繁體中文，例如 `feat: sdd-harness 新增步驟 9 變更流程`。
- 所有變更都開分支走 PR 進 `main`，文件修正也一樣。
- Release 的 tag 為 `X.Y.Z`（沒有 `v` 前綴），是打在 `main` 合併 commit 上的 annotated tag；GitHub release 標題同 tag，內容用自動產生的 notes。
