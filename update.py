import os, json, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
import pandas as pd
from google import genai
from google.genai import types

HEADERS = {
    "User-Agent": "thesis-crawler/0.1 (academic use; contact: your.email@example.com)",
    "Referer": "https://ec.ltn.com.tw/list/breakingnews",
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "*/*",
}
DAYS = 7
MAX_PAGES = 100
AI_LIMIT = 60                 # 每次最多送 AI 的則數
MODEL = "gemini-flash-lite-latest"    # 模型名稱
NEWS_FILE = "ltn_ai.csv"
DATA_FILE = "data.json"
COLS = ["來源", "日期", "標題", "網址", "候選", "是否相關", "事件類型", "對京鼎影響", "信心", "理由"]
KEYWORDS = ["半導體", "晶片", "晶圓", "台積電", "封測", "先進製程", "先進封裝",
            "半導體設備", "應材", "應用材料", "ASM", "輝達", "NVIDIA", "記憶體",
            "DRAM", "NAND", "HBM", "聯電", "日月光", "京鼎", "力積電", "英特爾",
            "Intel", "三星", "光罩", "AI晶片", "2奈米", "3奈米", "5奈米"]

PROMPT = """你是半導體產業分析師。京鼎精密是半導體設備的零組件供應商，客戶包括半導體設備廠（如應用材料、ASM）與晶圓廠（如台積電）。
請判斷下面這則新聞標題：
1. relevant：是否與半導體產業相關（晶片、晶圓、設備、材料、封測、先進製程、AI晶片等），填「是」或「否」
2. event_type：擴產、技術、營運、供應鏈、負面事件、其他 之一；若 relevant 為「否」，填空字串
3. impact：對京鼎精密的影響，填「正面」、「負面」或「中性」；若 relevant 為「否」，填「不適用」。不確定就填「中性」
4. confidence：高、中、低
5. reason：一句話理由，先說明對客戶的影響，再推到京鼎；不相關則說明原因
只回覆 JSON 物件，欄位為 relevant、event_type、impact、confidence、reason。

標題：{title}"""


def now_tw():
    return datetime.now(ZoneInfo("Asia/Taipei")).replace(tzinfo=None)


def is_candidate(title):
    t = str(title).lower()
    return any(k.lower() in t for k in KEYWORDS)


def crawl(cutoff):
    rows, seen = [], set()
    for page in range(1, MAX_PAGES + 1):
        r = requests.get(f"https://ec.ltn.com.tw/list_ajax/breakingnews/{page}",
                         headers=HEADERS, timeout=15)
        r.raise_for_status()
        items = r.json()
        if not items:
            break
        oldest = None
        for it in items:
            dt = datetime.strptime(it["createTime"], "%Y%m%d%H%M%S")
            if oldest is None or dt < oldest:
                oldest = dt
            if dt < cutoff:
                continue
            link = f"https://ec.ltn.com.tw/article/{it['LTNA_Group']}/{it['LTNA_No']}"
            if link in seen:
                continue
            seen.add(link)
            rows.append({"來源": "自由時報", "日期": dt.strftime("%Y-%m-%d"),
                         "標題": it["LTNA_Title"], "網址": link})
        if oldest < cutoff:
            break
        time.sleep(3)
    return rows


def classify(client, title):
    for attempt in range(4):
        try:
            resp = client.models.generate_content(
                model=MODEL,
                contents=PROMPT.format(title=title),
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            return json.loads(resp.text)
        except Exception as e:
            if any(k in str(e) for k in ["503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"]):
                time.sleep(5 * (2 ** attempt))
            else:
                print("失敗：", str(e)[:100])
                return None
    return None


def main():
    cutoff = now_tw() - timedelta(days=DAYS)
    cutoff_day = cutoff.strftime("%Y-%m-%d")

    if os.path.exists(NEWS_FILE):
        state = pd.read_csv(NEWS_FILE, encoding="utf-8-sig", dtype=str).fillna("")
    else:
        state = pd.DataFrame(columns=COLS)

    known = set(state["網址"])
    added = []
    for r in crawl(cutoff):
        if r["網址"] in known:
            continue
        cand = "是" if is_candidate(r["標題"]) else "否"
        added.append({**r, "候選": cand,
                      "是否相關": "" if cand == "是" else "否",
                      "事件類型": "", "對京鼎影響": "", "信心": "",
                      "理由": "" if cand == "是" else "關鍵字未命中，未送 AI 判斷"})

    df = pd.concat([state, pd.DataFrame(added, columns=COLS)], ignore_index=True).fillna("")
    df = df[df["日期"] >= cutoff_day].reset_index(drop=True)   # 移除超過七天的舊資料

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    pending = df[(df["候選"] == "是") & (df["是否相關"] == "")].index[:AI_LIMIT]
    done = 0
    for i in pending:
        r = classify(client, df.at[i, "標題"])
        if r is None:
            continue   # 失敗的列保持空白，下次執行會再試
        df.at[i, "是否相關"] = str(r.get("relevant", ""))
        df.at[i, "事件類型"] = str(r.get("event_type", ""))
        df.at[i, "對京鼎影響"] = str(r.get("impact", ""))
        df.at[i, "信心"] = str(r.get("confidence", ""))
        df.at[i, "理由"] = str(r.get("reason", ""))
        done += 1
        time.sleep(4)

    left = ((df["候選"] == "是") & (df["是否相關"] == "")).sum()
    print(f"本次新增 {len(added)} 則，AI 判斷 {done} 則，仍待處理 {left} 則")

    df.to_csv(NEWS_FILE, index=False, encoding="utf-8-sig")
    rel = df[df["是否相關"] == "是"]
    data = (rel[["日期", "標題", "事件類型", "對京鼎影響", "信心", "網址"]]
            .sort_values("日期", ascending=False)
            .to_dict(orient="records"))
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"data.json 已更新，共 {len(data)} 則")
    updated = {"updated_at": now_tw().strftime("%Y-%m-%d %H:%M")}
    with open("updated.json", "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False)
    print("updated.json 已更新：", updated["updated_at"])


if __name__ == "__main__":
    main()
    

