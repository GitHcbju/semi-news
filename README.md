# semi-news

| 檔案 | 說明 |
|---|---|
| `index.html` | 網頁本體，使用 Highcharts 繪製圖表 |
| `data.json` | 半導體相關新聞（七天內），供網頁讀取 |
| `updated.json` | 資料更新時間 |
| `ltn_ai.csv` | 完整處理紀錄，包含未相關與未送 AI 判斷的新聞 |
| `update.py` | 抓取、篩選、AI 初判與產生 JSON 的程式 |
| `.github/workflows/update.yml` | GitHub Actions 排程設定 |

- 排程：每日台灣時間 06:30 與 12:30 自動執行（實際完成可能延後數分鐘）
- 網頁上的「資料更新時間」為實際產生資料的時間
- 手動執行（Run workflow）也會更新資料與時間