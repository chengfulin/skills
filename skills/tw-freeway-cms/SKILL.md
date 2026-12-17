---
name: tw-freeway-cms
description: 查詢台灣國道 1／2／3／5 號指定路段此刻的路況（事故、散落物、壅塞、施工封閉、天候），資料為交通部 TDX 提供的高公局 CMS 電子看板訊息。可用里程（如 33K–35K）或交流道指定路段。當使用者問國道某段有沒有塞車／事故／施工、某交流道附近的路況、或告知所在國道與里程問前方路況時使用。
argument-hint: <路段，例如「國3 33K-35K」「國1 汐止到林口」「國5 坪林附近」>
allowed-tools: Bash
---

用 `scripts/tw_freeway_cms.py`（與本檔同目錄；Python 3.9+，只用標準函式庫）查一次，依輸出的 JSON 摘要回答。

查詢對象：$ARGUMENTS

## 1. 把問題轉成參數

```bash
S="<本 skill 目錄>/scripts/tw_freeway_cms.py"
python3 "$S" query --road 3 --from-km 33 --to-km 35          # 里程範圍；沒給 --dir 就查雙向
python3 "$S" query --road 3 --from-km 33 --to-km 35 --dir S
python3 "$S" query --from-place 汐止 --to-place 林口           # 依起迄順序推定方向；雙向加 --both-dirs
python3 "$S" query --road 1 --place 台中 --radius-km 5         # 某點前後（--place 或 --km，預設 3 公里）
python3 "$S" places --road 3 --km 33                          # 里程前後的交流道（離線）
python3 "$S" places --name 竹                                 # 以名稱查里程（離線）
```

- 方向：國 1／3／5 為 `N`（北上）、`S`（南下），國 2 為 `E`、`W`。里程往南、往東遞增。
- 「我前面有沒有塞車」：需要國道、方向、目前里程（或剛過的交流道）。起點用目前里程，終點往行進方向推 10 公里，或使用者指定的距離。
- 只講里程沒講國道，或問前方路況但缺方向時，先問使用者，不要猜。
- 名稱與里程由 script 驗證，不必先查 `places`。TDX 每分鐘限 5 次，60 秒內重複查詢走快取。

## 2. 讀輸出

- `query`：實際查的國道、方向、里程與起迄附近的交流道。
- `data`：資料時間；`stale: true` 表示資料超過 10 分鐘，或下載失敗沿用舊資料。
- `events`：里程落在查詢範圍內的事件，依類別重要性、再依遠近排列。
  - `category`：`accident` 事故、`obstacle` 散落物或故障車、`congestion` 壅塞、`work` 施工／封閉／管制、`weather` 天候。
  - `direction: null` 為雙向或未寫明。`level` 只用於國 1 汐止–楊梅：`surface` 平面、`elevated` 高架。
  - `km_from`→`km_to` 依行進方向排列，`near` 是起迄最近的交流道。
  - `texts` 是看板原文，車速、車道等細節從這裡讀；`boards` 是顯示這件事的看板數。
- `messages`：沒有里程可定位、或只提到出入口的訊息。`board_km` 是看板位置，**不是**事情發生的位置；
  `place_km` 才是文字所指地點的里程；`about_road` 表示講的是別條路。

`status` 不是 `ok` 時，`message` 寫明原因，`candidates`、`range`、`found_on_other_roads` 可用來修正參數：

- 能從使用者原話判斷正確參數就修正後重查，否則問使用者。
- `missing_credentials`、`invalid_credentials`：請使用者在環境變數或 repo 根目錄的 `.env` 設定 `TDX_CLIENT_ID`、`TDX_CLIENT_SECRET`。不要讀出或顯示 `.env` 內容。
- `rate_limited`、`upstream_unavailable`：直接告知查不到，不要用其他來源或記憶臆測路況。

## 3. 回答

- 第一句直接回答：這段有沒有狀況、最嚴重的是什麼。
- 接著每件事一句：方向、里程（附交流道）、什麼事、車速或封閉車道。把看板文字改成口語，同一件事的多則原文只講一次。
  同一處同時有壅塞與施工事件時，併成一句（「32–33K（五股附近）內側兩線施工，造成壅塞」）。
- 使用者正在開車時最多講三件，用兩三句純文字，不用表格與條列。查行程時可以列完整清單。
- 夜間封閉這類帶日期時段的訊息，對照 `data.time` 判斷：正在生效的要講，未到的只在使用者問行程時講。
- `messages` 只講會影響行車的，略過 `about_road` 的訊息。
- 沒有事件時說「看板目前沒有顯示狀況」，不要說「順暢」：看板沒有訊息不代表沒有塞車。
- `stale` 為 true 時說明這是幾點幾分的資料。
- 最後一行標示「資料來源：交通部 TDX」（授權條款要求）。
