# freeway-cms

> **已棄用（deprecated）**：不再維護。
> 資料來源 `tisvcloud.freeway.gov.tw` 會切斷國外與雲端主機的連線（實測回 `Connection reset by peer`），
> 但這個 skill 預期在手機 Claude App 上使用，而 App 的 skill 是在雲端主機執行，兩者衝突。
> 後續改以 Web 前端應用實作，不在本 repo 範圍。腳本在台灣網路的本機（例如 Claude Code 本機執行）仍可使用。

查詢台灣國道 1／2／3／5 號的即時路況訊息：壅塞、事故、散落物、施工、封閉、管制、天候。
資料是高公局 CMS（資訊可變標誌，俗稱電子看板）當下顯示的文字，由腳本下載後依位置或路段篩選。

## 使用方式

```
/freeway-cms 國1 南下 汐止到林口有沒有塞車
/freeway-cms 國3 木柵交流道附近
/freeway-cms 我前面有沒有塞車
```

也可以直接用自然語言詢問，由 Claude 依描述判斷使用。

| 問法 | 需要的資訊 | 做法 |
| --- | --- | --- |
| 指定路段、交流道、里程、座標 | 國道＋範圍 | 列出範圍內的事件與看板原文 |
| 「我前面有沒有塞車」 | 目前位置＋行進方向 | 取兩次定位（或一次定位＋方位角）判定國道、里程與方向，查前方一定距離內（預設 1 公里）的事件，並補充前方 20 公里內最近的事件 |

## 定位權限

「前方路況」需要裝置定位。定位由執行這個 skill 的 App 提供並向使用者請求權限，skill 本身無法取得；
環境沒有定位工具、或使用者不允許時，會改問「哪條國道、往哪個方向、目前里程或剛過的交流道」。

## 腳本

`scripts/freeway_cms.py`：Python 3.9+，只用標準函式庫，免金鑰，輸出 JSON。

```bash
python3 scripts/freeway_cms.py ahead --from 25.0745,121.5520 --to 25.0733,121.5397
python3 scripts/freeway_cms.py ahead --road 3 --dir S --place 木柵 --ahead-km 5
python3 scripts/freeway_cms.py section --road 1 --from-place 汐止 --to-place 林口
python3 scripts/freeway_cms.py places --road 5
```

運作方式：

- **資料來源**：`https://tisvcloud.freeway.gov.tw/history/motc20/` 的 `CMSLive.xml`（看板即時訊息，每分鐘更新）、`CMS.xml`（看板位置與里程）、`Section.xml`（交流道名稱與里程）、`VD.xml`（車輛偵測器位置與里程）。
- **快取**：存在 `~/.cache/freeway-cms/`（或 `$XDG_CACHE_HOME`）；即時資料 60 秒、靜態資料 24 小時。下載失敗時沿用舊檔並在輸出標示 `stale`。
- **座標換算里程**：以主線偵測器與看板的「座標＋里程」為錨點連成折線，把定位點投影上去內插里程；兩次定位的里程增減決定行進方向。
- **訊息判讀**：依關鍵字分類（事故／壅塞／施工封閉管制／天候／旅行時間／宣導），並從文字解析國道、方向與里程範圍（例如「國1 平面南向34-35K壅塞」「五股出口壅塞」），同一事件在多面看板上只算一筆，里程範圍重疊的也併成一筆。

## 限制

- 只涵蓋國道 1 號（含汐五、五楊高架）、2 號、3 號、5 號主線；不含國 2 甲、國 3 甲與聯絡道。
- 資料只有看板正在顯示的文字，沒有訊息不代表一定順暢；不含車速偵測資料。
- 座標換算的里程誤差約數百公尺；國 1 平面與高架重疊路段無法由座標分辨，兩者的事件會一併列出；也無法分辨緊鄰國道的平面道路。
- 資料來源可能拒絕台灣以外或雲端主機的連線，腳本需在使用者自己的電腦（台灣網路）執行。

## 替代資料來源：TDX（2026-12 實測）

交通部 TDX（運輸資料流通服務，`https://tdx.transportdata.tw`）提供同一份資料，可做為重新實作時的資料來源。

**海外與雲端主機可連線。** 從美國的雲端機房 IP 測試，同一環境連 `tisvcloud` 在 TLS 交握時被切斷，TDX 則正常回應（未帶 token 回 `401`），網路層沒有擋海外或雲端 IP。帶 token 後是否另依 IP 限制尚未在雲端實測。

**資料對照**：路徑皆在 `https://tdx.transportdata.tw/api/basic/v2/Road/Traffic/` 之下，支援 `$format=JSON` 與 `XML`。

| 本腳本使用的檔案 | TDX 路徑 | 筆數（TDX／tisvcloud，測試當時） |
| --- | --- | --- |
| `CMSLive.xml` | `Live/CMS/Freeway` | 1001／1005 |
| `CMS.xml` | `CMS/Freeway` | 999／1003 |
| `Section.xml` | `Section/Freeway` | 464／464 |
| `VD.xml` | `VD/Freeway` | 3296／3300 |

另有 `SectionShape/Freeway`（路段形狀，可能可取代以 VD 湊折線）與 `Live/News/Freeway`（路況新聞）可用。

**與本腳本的相容性**：

- XML 欄位與本腳本解析的一致，唯一差異是 namespace 為 `https://traffic.transportdata.tw/standard/traffic/schema/`（本腳本寫 `http://`）。
- `Live/CMS` 少了 `RoadID`、`RoadDirection` 等道路欄位；本腳本以 `CMSID` 對應看板位置表，不受影響。
- 把 namespace 改成 `https` 後，以同一時間的兩份資料跑 `section`、`places`、`ahead`（指定位置與座標定位）四種查詢，輸出的事件數、看板數、定位結果與里程完全相同。

**使用條件**：

- 需註冊 TDX 會員取得 Client ID／Secret，以 OIDC client credentials 向 `https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token` 換 access token，呼叫時帶 `Authorization: Bearer <token>`。
- 免費會員限流每分鐘 5 次（超過回 `429`，回應標頭含 `ratelimit-remaining`、`ratelimit-reset`）。靜態三組資料應每日快取一次，即時資料應由後端共用快取，避免多位使用者各自呼叫。
- Client Secret 不能放在前端；Web 應用需由後端或 serverless 函式代為換 token 與呼叫 API。
