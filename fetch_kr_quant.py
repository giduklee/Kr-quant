#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
국내주식(KOSPI·KOSDAQ) 퀀트 스크리너 데이터 수집기
=====================================================

네이버 금융의 공개 시세/재무 API에서 실제 최신 데이터를 모아
`downloads/kr_quant_data.json` 한 파일로 저장합니다.

수집 항목 (종목별)
  - 종목명, 종목코드, 시장(KOSPI/KOSDAQ)
  - 현재가, 전일대비 등락률, 거래대금(억원), 시가총액(억원)
  - PER, PBR, EPS, BPS, 배당수익률, 주당배당금
  - ROE, 영업이익률, 순이익률 (최근 확정 사업연도)
  - 외국인 보유율, 52주 최고/최저가

사용법
  python3 downloads/fetch_kr_quant.py                 # 기본: KOSPI 65 + KOSDAQ 45 = 110종목
  python3 downloads/fetch_kr_quant.py --kospi 80 --kosdaq 60
  python3 downloads/fetch_kr_quant.py --sleep 0.6     # 요청 간격 조절(차단 회피)
  python3 downloads/fetch_kr_quant.py --out downloads/kr_quant_data.json

데이터 출처: 네이버 금융 (m.stock.naver.com 공개 JSON API)
  - 시가총액 순위: /api/stocks/marketValue/{KOSPI|KOSDAQ}
  - 종목 지표:    /api/stock/{code}/integration
  - 재무제표:     /api/stock/{code}/finance/annual
"""

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import urllib.request
import urllib.error

BASE = "https://m.stock.naver.com/api"
KST = ZoneInfo("Asia/Seoul")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

SOURCE_INFO = {
    "name": "네이버 금융 (Naver Finance)",
    "endpoints": [
        "https://m.stock.naver.com/api/stocks/marketValue/{MARKET}",
        "https://m.stock.naver.com/api/stock/{CODE}/integration",
        "https://m.stock.naver.com/api/stock/{CODE}/finance/annual",
    ],
    "note": "공개 시세·재무 지표. 투자 권유가 아닌 참고용 데이터입니다.",
}

_last_call = 0.0


# ---------------------------------------------------------------- HTTP util
def get_json(path, sleep=0.35, retries=3, timeout=20):
    """JSON GET with polite spacing + exponential backoff."""
    global _last_call
    url = path if path.startswith("http") else BASE + path
    for attempt in range(retries):
        wait = sleep * random.uniform(0.85, 1.25) - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ko-KR,ko;q=0.9",
            "Referer": "https://m.stock.naver.com/",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            _last_call = time.time()
            return json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as e:
            _last_call = time.time()
            if attempt == retries - 1:
                print(f"    ! 실패 {url} ({e})", file=sys.stderr)
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


# ---------------------------------------------------------------- parsing
def num(text):
    """'168,100' / '-2.10' / 'N/A' / '-' -> float|None"""
    if text is None:
        return None
    s = str(text).strip().replace(",", "").replace("%", "").replace("배", "").replace("원", "")
    if s in ("", "-", "N/A", "n/a"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def is_preferred(name):
    """우선주(삼성전자우, LG화학우B ...) 제외용."""
    n = name.strip()
    if n.endswith("우") or n.endswith("우B") or n.endswith("우C"):
        return True
    if len(n) >= 2 and n[-2] in "23" and n[-1] == "우":
        return True
    return False


def fetch_market_list(market, want, sleep):
    """시가총액 상위 종목 목록 (우선주 제외하고 want 개 확보)."""
    out, page, page_size = [], 1, 100
    while len(out) < want and page <= 12:
        data = get_json(f"/stocks/marketValue/{market}?page={page}&pageSize={page_size}", sleep=sleep)
        if not data or not data.get("stocks"):
            break
        for s in data["stocks"]:
            if s.get("stockEndType") not in (None, "stock"):
                continue
            if is_preferred(s.get("stockName", "")):
                continue
            out.append(s)
            if len(out) >= want:
                break
        total = data.get("totalCount") or 0
        if page * page_size >= total:
            break
        page += 1
    return out[:want]


def pick_year(tr_titles, prefer_actual=True):
    """확정 실적(N) 중 최신 연도 키 목록(최신순)."""
    actual = [t["key"] for t in tr_titles if t.get("isConsensus") == "N"]
    est = [t["key"] for t in tr_titles if t.get("isConsensus") == "Y"]
    rows = sorted(actual, reverse=True)
    return (rows, sorted(est, reverse=True)) if not prefer_actual else (rows, sorted(est, reverse=True))


def fetch_financials(code, sleep):
    """최근 확정 사업연도의 ROE·영업이익률·순이익률·EPS·BPS."""
    data = get_json(f"/stock/{code}/finance/annual", sleep=sleep)
    if not data:
        return {}
    info = (data or {}).get("financeInfo") or {}
    titles = info.get("trTitleList") or []
    actual = sorted([t["key"] for t in titles if t.get("isConsensus") == "N"], reverse=True)
    if not actual:
        return {}
    rows = {r.get("title"): r.get("columns", {}) for r in info.get("rowList") or []}

    def value(title, year):
        col = rows.get(title) or {}
        return num((col.get(year) or {}).get("value"))

    for year in actual:                      # 최신 연도부터, 값이 있는 연도 사용
        roe = value("ROE", year)
        if roe is None:
            continue
        label = f"{year[:4]}"                # 202512 -> 2025
        return {
            "roe": roe,
            "opMargin": value("영업이익률", year),
            "netMargin": value("순이익률", year),
            "debtRatio": value("부채비율", year),
            "finYear": label,
            "revenue": value("매출액", year),
            "opProfit": value("영업이익", year),
        }
    return {}


def fetch_stock(code, sleep):
    """종목 지표(현재가·PER·PBR·배당 등)."""
    data = get_json(f"/stock/{code}/integration", sleep=sleep)
    if not data:
        return {}
    infos = {}
    for item in data.get("totalInfos") or []:
        infos[item.get("code")] = item
    def val(key):
        it = infos.get(key) or {}
        return num(it.get("value"))
    def basis(key):
        it = infos.get(key) or {}
        return it.get("valueDesc")
    return {
        # lastClosePrice 는 라벨이 '전일'이라 현재가가 아니라 전일 종가다.
        # 현재가는 시가총액 목록의 closePrice(당일 종가)를 쓰고, 이 값은 prevClose 로만 보관한다.
        "prevClose": val("lastClosePrice"),
        "per": val("per"),
        "eps": val("eps"),
        "pbr": val("pbr"),
        "bps": val("bps"),
        "divYield": val("dividendYieldRatio"),
        "dps": val("dividend"),
        "high52": val("highPriceOf52Weeks"),
        "low52": val("lowPriceOf52Weeks"),
        "foreignRate": val("foreignRate"),
        "perBasis": basis("per"),
        "pbrBasis": basis("pbr"),
        "divBasis": basis("dividendYieldRatio"),
        "marketValueHangeul": (infos.get("marketValue") or {}).get("value"),
        "tradedAt": data.get("localTradedAt") or data.get("localTradedAt"),
    }


# ---------------------------------------------------------------- main
def build(universe_rows, market, sleep, stats):
    stocks = []
    for i, row in enumerate(universe_rows, 1):
        code, name = row.get("itemCode"), row.get("stockName")
        print(f"  [{i:3d}/{len(universe_rows)}] {name} ({code}) ...", end="", flush=True)
        base = {
            "code": code,
            "name": name,
            "market": market,
            "price": num(row.get("closePrice")),
            "change": num(row.get("fluctuationsRatio")),
            "tradedAt": row.get("localTradedAt"),
            "marketCapEok": num(row.get("marketValue")),
            "tradeValueEok": num(row.get("accumulatedTradingValue")),
            "volume": num(row.get("accumulatedTradingVolume")),
        }
        detail = fetch_stock(code, sleep)
        fin = fetch_financials(code, sleep)
        if not detail and not fin:
            print(" 실패(건너뜀)")
            stats["failed"].append(name)
            continue
        if base.get("price") is None:
            # 목록 값이 비었을 때만 전일 종가와 등락률로 당일 종가를 역산한다.
            prev = detail.get("prevClose")
            chg = base.get("change")
            base["price"] = (round(prev * (1 + chg / 100.0), 2)
                             if prev is not None and chg is not None else prev)
        merged = {**base, **{k: v for k, v in detail.items() if v is not None}}
        merged.update({k: v for k, v in fin.items() if v is not None})
        merged["roeSource"] = "reported" if fin.get("roe") is not None else None
        # ROE 누락 시 PBR/PER로 도출 (같은 회계기준의 EPS/BPS 비율)
        if merged.get("roe") is None and merged.get("per") and merged.get("pbr"):
            per, pbr = merged["per"], merged["pbr"]
            if per > 0 and pbr > 0:
                merged["roe"] = round(pbr / per * 100, 2)
                merged["roeSource"] = "derived(PBR/PER)"
        # 52주 위치 (0%=최저, 100%=최고)
        h, l, p = merged.get("high52"), merged.get("low52"), merged.get("price")
        if h and l and p and h > l:
            merged["range52Pos"] = round((p - l) / (h - l) * 100, 1)
        stocks.append(merged)
        print(f" PER {merged.get('per', '-')} PBR {merged.get('pbr', '-')} "
              f"ROE {merged.get('roe', '-')}({merged.get('finYear', '-')})")
    return stocks


def main():
    ap = argparse.ArgumentParser(description="국내주식 퀀트 데이터 수집")
    ap.add_argument("--kospi", type=int, default=65, help="KOSPI 종목 수 (기본 65)")
    ap.add_argument("--kosdaq", type=int, default=45, help="KOSDAQ 종목 수 (기본 45)")
    ap.add_argument("--sleep", type=float, default=0.35, help="요청 간 최소 간격(초)")
    ap.add_argument("--out", default="downloads/kr_quant_data.json", help="저장 경로")
    ap.add_argument("--inline-html", default=None,
                    help="지정하면 이 HTML 파일 안의 내장 데이터도 같이 새 데이터로 바꿔 줍니다")
    args = ap.parse_args()

    t0 = datetime.now(KST)
    print(f"■ 국내주식 퀀트 데이터 수집 시작  {t0:%Y-%m-%d %H:%M:%S} KST")
    print(f"  목표: KOSPI {args.kospi} + KOSDAQ {args.kosdaq} = {args.kospi + args.kosdaq}종목\n")

    stats = {"failed": []}
    stocks = []
    for market, want in (("KOSPI", args.kospi), ("KOSDAQ", args.kosdaq)):
        print(f"[{market}] 시가총액 상위 목록 …")
        rows = fetch_market_list(market, want, args.sleep)
        print(f"  → {len(rows)}종목 확보, 지표 수집 중")
        stocks.extend(build(rows, market, args.sleep, stats))

    # 중복 코드 제거
    seen, uniq = set(), []
    for s in stocks:
        if s["code"] in seen:
            continue
        seen.add(s["code"])
        uniq.append(s)
    stocks = uniq

    t1 = datetime.now(KST)
    markets = {}
    for m in ("KOSPI", "KOSDAQ"):
        sub = [s for s in stocks if s["market"] == m]
        markets[m] = len(sub)

    payload = {
        "meta": {
            "title": "국내주식 퀀트 스크리너 데이터",
            "generatedAt": t1.isoformat(timespec="seconds"),
            "generatedAtKst": t1.strftime("%Y-%m-%d %H:%M:%S"),
            "priceAsOf": max([s.get("tradedAt", "") for s in stocks if s.get("tradedAt")] or [t1.isoformat(timespec="seconds")]),
            "marketStatus": "장중" if 9 <= t1.hour < 16 and t1.weekday() < 5 else "장외",
            "count": len(stocks),
            "byMarket": markets,
            "failed": stats["failed"],
            "elapsedSec": round((t1 - t0).total_seconds(), 1),
            "currency": "KRW",
            "units": {"marketCapEok": "억원", "tradeValueEok": "억원", "price": "원",
                      "per": "배", "pbr": "배", "divYield": "%", "roe": "%"},
            "fields": ["code", "name", "market", "price", "prevClose", "change", "marketCapEok", "tradeValueEok",
                       "per", "pbr", "eps", "bps", "divYield", "dps", "roe", "opMargin", "netMargin",
                       "debtRatio", "finYear", "foreignRate", "high52", "low52", "range52Pos"],
            "source": SOURCE_INFO,
            "disclaimer": "본 데이터는 공개된 시세·재무 지표를 정리한 참고용 자료이며, 특정 종목의 매수·매도를 권유하지 않습니다.",
        },
        "stocks": stocks,
    }

    out = args.out
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    print(f"\n■ 저장 완료: {out}  ({os.path.getsize(out) / 1024:.1f} KB)")
    print(f"■ 종목 수: {len(stocks)}개 (KOSPI {markets['KOSPI']} / KOSDAQ {markets['KOSDAQ']})")
    print(f"■ 기준 시각: {payload['meta']['generatedAtKst']} KST / 시세 {payload['meta']['priceAsOf']}")
    if stats["failed"]:
        print(f"■ 실패 {len(stats['failed'])}건: {', '.join(stats['failed'])}")
    with_per = sum(1 for s in stocks if s.get("per") is not None)
    with_pbr = sum(1 for s in stocks if s.get("pbr") is not None)
    with_roe = sum(1 for s in stocks if s.get("roe") is not None)
    with_div = sum(1 for s in stocks if s.get("divYield") is not None)
    print(f"■ 지표 확보: PER {with_per} / PBR {with_pbr} / ROE {with_roe} / 배당수익률 {with_div}")

    if args.inline_html:
        inline_html(args.inline_html, payload)
    return 0


def inline_html(path, payload):
    """앱 HTML의 <script id="kr-quant-data"> 안에 새 데이터를 심는다."""
    import re
    with open(path, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    new, n = re.subn(
        r'(<script id="kr-quant-data" type="application/json">)(.*?)(</script>)',
        lambda m: m.group(1) + blob + m.group(3),
        html, count=1, flags=re.S)
    if not n:
        print(f"  ! {path} 에서 내장 데이터 위치를 찾지 못했습니다", file=sys.stderr)
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"■ 앱 내장 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")


if __name__ == "__main__":
    sys.exit(main())
