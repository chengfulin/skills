# tw-freeway-cms

查詢台灣國道 1／2／3／5 號某路段此刻的路況：事故、散落物、壅塞、施工、封閉、管制、天候。
Agent 以 `curl` 呼叫 [tw-freeway-cms](https://github.com/chengfulin/tw-freeway-cms) 服務的 agent API，取得已分類、定位的高公局 CMS（電子看板）訊息後摘要回答。資料來源為交通部運輸資料流通服務平臺（TDX）。

舊版由 skill 內建的腳本直接向 TDX 取資料並判讀。現在判讀只在服務端做，skill 不再需要 TDX 金鑰與 Python，但需要一個可連線的服務。

## 使用方式

```
/tw-freeway-cms 國3 33K 到 35K
/tw-freeway-cms 國1 南下 汐止到林口有沒有塞車
/tw-freeway-cms 我在國5 北上 30K，前面有塞車嗎
```

## 設定

本 skill 沒有預設服務，請指定你自己部署、在本機啟動，或你信任的服務。服務的架設方式見上述 repo 的 README，版本須為 0.5.0 以上。

把服務根網址（不含路徑）設為環境變數 `TW_FREEWAY_CMS_API_URL`，擇一：

- shell 設定檔：`export TW_FREEWAY_CMS_API_URL=http://localhost:8080`
- Claude Code 的 `settings.json`：

  ```json
  { "env": { "TW_FREEWAY_CMS_API_URL": "http://localhost:8080" } }
  ```

也可以在對話中直接告訴 Agent 這次要用的網址，對話中指定的優先於環境變數。

查詢的國道、里程與交流道名稱會送到該服務；不會送出座標、金鑰或其他資料。遠端服務請使用 https。

## 組成

只有 `SKILL.md`：服務位置的取得、問題與 API 參數的對應、回應欄位、錯誤處理與回答方式。
API 契約在服務 repo 的 `specs/008-conditions-api/contracts/openapi.yaml`。

## 設計重點

- **不寫死服務位置**：skill 與服務都是開源專案，位置由使用者指定。
- **只用 agent API**：`/api/agent/v1/conditions` 與 `/api/agent/v1/places`。不相連的里程段分開列，避免把別段的封閉車道講成查詢路段的。
- **用詞依看板原文**：`work` 類別是施工、封閉、管制的合稱，原文沒有寫封閉就不說封閉。
- **查不到就說查不到**：服務連不上或取不到資料時，不改用其他來源或憑記憶回答。

## 限制

- 需要可連線的 tw-freeway-cms 服務。
- 只涵蓋國道 1 號（含汐五、五楊高架）、2 號、3 號、5 號主線。
- 只有看板正在顯示的文字，沒有車速偵測資料；沒有訊息不代表順暢。
- 不提供 GPS 定位、旅行時間與政令宣導訊息。
