# tw-freeway-cms

查詢台灣國道 1／2／3／5 號某路段此刻的路況：事故、散落物、壅塞、施工封閉、天候。
腳本向交通部 TDX 取得高公局 CMS（電子看板）訊息，篩選、分類並定位後輸出 JSON，由 Agent 摘要回答。

前身是 `freeway-cms`，其資料來源會拒絕國外與雲端主機連線而停用。本版改接 TDX，判讀規則移植自同作者的 tw-freeway-cms Web App。

## 使用方式

```
/tw-freeway-cms 國3 33K 到 35K
/tw-freeway-cms 國1 南下 汐止到林口有沒有塞車
/tw-freeway-cms 我在國5 北上 30K，前面有塞車嗎
```

## 設定

1. 註冊 [TDX](https://tdx.transportdata.tw) 會員，取得 Client ID 與 Client Secret。
2. 設為環境變數，或寫進 repo 根目錄的 `.env`（已列入 `.gitignore`）：

   ```
   TDX_CLIENT_ID=...
   TDX_CLIENT_SECRET=...
   ```

讀取順序：環境變數 → skill 目錄的 `.env` → 往上到 git repo 根目錄的 `.env`。以 symlink 安裝時會找到原 repo 的 `.env`；
以複製安裝時請改用環境變數，或把 `.env` 放在 skill 目錄。

需要 Python 3.9+，只用標準函式庫。目前以本機 Claude Code 為目標；雲端環境（如手機 App）尚無妥善的金鑰存放方式。

## 組成

| 檔案 | 內容 |
| --- | --- |
| `scripts/tw_freeway_cms.py` | CLI：`query` 查路況、`places` 里程與交流道互查；參數驗證、篩選、輸出 |
| `scripts/boards.py` | 看板文字判讀：分類、國道／方向／層別／里程、合併成事件 |
| `scripts/tdx.py` | 金鑰、token、下載、即時資料快取（`~/.cache/tw-freeway-cms/`，60 秒） |
| `scripts/refresh_static.py` | 重建 `data/static.json` |
| `data/static.json` | 交流道里程、看板位置、國 1 高架範圍（資料來源：交通部運輸資料流通服務平臺（TDX）） |
| `tests/` | 離線測試：`python3 -m unittest discover -s tests` |

## 設計重點

- **靜態資料隨 skill 內建**：TDX 免費會員每分鐘限 5 次。內建後每次查詢只需換 token 與抓一次即時資料。
  表中沒有的新主線看板，會從看板代碼（`CMS-N3-S-34.000-M`）推得位置。交流道異動時執行 `python3 scripts/refresh_static.py` 更新。
- **類別由文字判斷**：TDX 的 `Type` 只有 1（旅行時間）可信，其餘路況幾乎都標 7。
- **以事件里程篩選，不以看板位置**：講 33–35K 壅塞的看板通常設在上游。
- **不相連的里程段分開列**：Web App 會把同一交流道區間的幾段併成一張卡片；這裡分開，避免把別段的封閉車道講成查詢路段的。
- 判讀規則與 Web App 須一致。移植時以 2026-12-14 整日歷史資料（720 個快照、46 萬則訊息）逐則比對分類與定位，並逐段比對事件，無差異。

## 限制

- 只涵蓋國道 1 號（含汐五、五楊高架）、2 號、3 號、5 號主線。
- 只有看板正在顯示的文字，沒有車速偵測資料；沒有訊息不代表順暢。
- 不提供 GPS 定位、旅行時間與政令宣導訊息。
