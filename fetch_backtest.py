#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kr-quant 🧪 백테스트 실험실 일별 종가 수집기
- 공공데이터포털 금융위원회 주식시세정보 OpenAPI V3 (getStockPriceInfo_V3) 에서
  대표 15종목의 실제 일별 종가(clpr)를 종목당 1~2회 호출로 가져옵니다.
- 가짜·임의 시뮬레이션 주가는 만들지 않으며, API가 준 실제 종가만 저장합니다.
- 인증키는 환경변수 DATA_GO_KR_API_KEY 에서만 읽고 로그·파일·커밋에 남기지 않습니다.

사용 예)
  DATA_GO_KR_API_KEY="$DATA_GO_KR_API_KEY" python3 downloads/fetch_backtest.py \
      --out downloads/backtest_data.json --inline-html downloads/kr-quant-app.html
"""
import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
PRICE_URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3"
INLINE_START = "<!-- BACKTEST_DATA_START -->"
INLINE_END = "<!-- BACKTEST_DATA_END -->"
INLINE_SCRIPT_ID = "backtest-data"

DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data.json")
DEFAULT_DAYS = 570          # 약 1년 6개월치 달력 일수 (영업일 약 380일)
PAGE_ROWS = 1000            # 종목당 한 페이지 최대 행 수 (실제 응답 확인)

# 대표 15종목 (KOSPI 12 · KOSDAQ 3) — 국내주식 탭 110종목 목록과 같은 코드·이름
STOCKS = [
    ("005930", "삼성전자", "KOSPI"),
    ("000660", "SK하이닉스", "KOSPI"),
    ("373220", "LG에너지솔루션", "KOSPI"),
    ("207940", "삼성바이오로직스", "KOSPI"),
    ("005380", "현대차", "KOSPI"),
    ("000270", "기아", "KOSPI"),
    ("068270", "셀트리온", "KOSPI"),
    ("105560", "KB금융", "KOSPI"),
    ("035420", "NAVER", "KOSPI"),
    ("035720", "카카오", "KOSPI"),
    ("012450", "한화에어로스페이스", "KOSPI"),
    ("034020", "두산에너빌리티", "KOSPI"),
    ("196170", "알테오젠", "KOSDAQ"),
    ("247540", "에코프로비엠", "KOSDAQ"),
    ("086520", "에코프로", "KOSDAQ"),
]

SOURCE_INFO = {
    "name": "금융위원회 (공공데이터포털 OpenAPI · 주식시세정보)",
    "attribution": "데이터 출처: 금융위원회 (공공데이터포털 OpenAPI · 주식시세정보 일별 종가)",
    "license": "주식시세정보: 공공누리 제1유형(출처표시 · 상업적 이용 가능)",
    "datasets": ["금융위원회_주식시세정보 (15094808)"],
    "endpoints": [PRICE_URL],
    "updateCycle": "일 1회 갱신 (영업일 기준 전일 데이터 · 영업일 하루 뒤 13시 이후 반영)",
    "note": "실제 일별 종가(장 마감 종가)만 사용합니다. 투자 권유가 아닌 학습·참고용 데이터입니다.",
}

RETRY_CODES = {"01", "04", "05", "22", "99"}
FATAL_HINTS = {
    "12": "오픈API 서비스 경로 확인 필요",
    "20": "서비스 접근 거부(활용신청 상태 확인 필요)",
    "30": "등록되지 않은 서비스키(DATA_GO_KR_API_KEY 확인 필요)",
    "31": "만료된 서비스키",
    "32": "등록되지 않은 IP",
}


class ApiError(RuntimeError):
    """API 호출 실패. 메시지에는 인증키나 요청 URL을 넣지 않는다."""

    def __init__(self, code, msg):
        self.code = str(code)
        hint = FATAL_HINTS.get(self.code)
        text = f"주식시세정보 오류코드 {self.code}: {msg}"
        if hint:
            text += f" — {hint}"
        super().__init__(text)


def api_key():
    key = os.environ.get("DATA_GO_KR_API_KEY", "").strip()
    if not key:
        raise SystemExit("환경변수 DATA_GO_KR_API_KEY 가 비어 있습니다. 인증키를 환경변수로 넣어 주세요.")
    return key


def build_url(url, params):
    """serviceKey는 값에 '%'가 있으면 이미 URL 인코딩된 키로 보고 그대로 붙인다."""
    parts = []
    for k, v in params.items():
        if v is None:
            continue
        if k == "serviceKey" and "%" in str(v):
            parts.append("serviceKey=" + str(v))
        else:
            parts.append(urllib.parse.urlencode({k: str(v)}))
    return url + "?" + "&".join(parts)


_last_call = 0.0


def api_get(url, sleep=0.25, retries=4, timeout=60, **params):
    global _last_call
    key = api_key()
    p = dict(params)
    p["serviceKey"] = key
    p.setdefault("resultType", "json")
    last_err = None
    for attempt in range(retries):
        wait = sleep * random.uniform(0.8, 1.2) - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(build_url(url, p), headers={
            "Accept": "application/json",
            "User-Agent": "giduklee-kr-quant-public-api/1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            _last_call = time.time()
            data = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            _last_call = time.time()
            code, msg = str(e.code), f"HTTP {e.code}"
            try:
                j = json.loads(e.read().decode("utf-8", "replace"))
                hdr = (j.get("OpenAPI_ServiceResponse") or {}).get("cmmMsgHeader") or {}
                code = str(hdr.get("returnReasonCode") or code)
                msg = hdr.get("returnAuthMsg") or hdr.get("errMsg") or msg
            except Exception:
                pass
            last_err = ApiError(code, msg)
            if code in RETRY_CODES and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            _last_call = time.time()
            last_err = ApiError("NETWORK", f"{type(e).__name__} (네트워크 오류)")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        except ValueError:
            _last_call = time.time()
            last_err = ApiError("BAD_JSON", "응답을 JSON으로 읽지 못했습니다")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err

        hdr = (data.get("response") or {}).get("header") or {}
        code = str(hdr.get("resultCode", ""))
        if code not in ("00", "0"):
            last_err = ApiError(code, hdr.get("resultMsg", ""))
            if code in RETRY_CODES and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        return data["response"]["body"]
    raise last_err or ApiError("UNKNOWN", "요청 실패")


def items_of(body):
    it = (body.get("items") or {}).get("item")
    if it is None:
        return []
    if isinstance(it, dict):
        return [it]
    return list(it)


def fetch_stock(code, begin, end, sleep):
    """종목 하나의 (basDt -> 종가) 사전. 페이지를 넘겨 전체를 가져온다."""
    closes = {}
    names = set()
    page = 1
    while True:
        body = api_get(PRICE_URL, sleep=sleep, likeSrtnCd=code, beginBasDt=begin, endBasDt=end,
                       numOfRows=PAGE_ROWS, pageNo=page)
        rows = items_of(body)
        for r in rows:
            if str(r.get("srtnCd") or "").strip() != code:
                continue
            d = str(r.get("basDt") or "").strip()
            c = r.get("clpr")
            if not d or c is None:
                continue
            try:
                closes[d] = int(round(float(c)))
            except (TypeError, ValueError):
                continue
            names.add(str(r.get("itmsNm") or "").strip())
        total = int(body.get("totalCount") or 0)
        if not rows or page * PAGE_ROWS >= total:
            break
        page += 1
        if page > 5:
            break
    return closes, names


def iso(d8):
    return f"{d8[0:4]}-{d8[4:6]}-{d8[6:8]}"


def build_payload(series, names, begin_iso, end_iso, elapsed):
    """series: {code: {basDt: close}} — 공통 날짜 축으로 정렬하고, 빠진 날은 직전 종가로 채운다."""
    all_dates = sorted(set().union(*[set(v.keys()) for v in series.values()]))
    if not all_dates:
        raise SystemExit("API가 종가 데이터를 하나도 돌려주지 않았습니다.")
    # 공통 축: 종목 과반이 거래된 날만 사용 (시장별 휴장 차이는 사실상 없음)
    date_count = {}
    for cd in series.values():
        for d in cd:
            date_count[d] = date_count.get(d, 0) + 1
    axis = [d for d in all_dates if date_count[d] >= max(1, (len(series) + 1) // 2)]
    # 모든 종목에 데이터가 있는 가장 늦은 첫 거래일부터 공통 구간을 시작한다
    common_start = max(min(v.keys()) for v in series.values())
    axis = [d for d in axis if d >= common_start]

    stocks = []
    filled = {}
    for code, name, market in STOCKS:
        if code not in series:
            continue
        src = series[code]
        out = []
        last = None
        miss = 0
        for d in axis:
            if d in src:
                last = src[d]
            else:
                # 거래정지 등으로 행이 없는 날은 직전 거래일 종가를 그대로 쓴다 (새 값이 아님)
                miss += 1
            if last is None:
                raise SystemExit(f"{code} 종목이 공통 시작일 {iso(axis[0])} 이전에 종가가 없습니다.")
            out.append(last)
        if miss:
            filled[code] = miss
        stocks.append({
            "code": code,
            "name": names.get(code) or name,
            "market": market,
            "close": out,
        })
    dates = [iso(d) for d in axis]

    now = datetime.now(KST)
    payload = {
        "meta": {
            "title": "Kr-quant 백테스트 실험실 일별 종가 데이터",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "from": dates[0] if dates else None,
            "to": dates[-1] if dates else None,
            "requestedFrom": begin_iso,
            "requestedTo": end_iso,
            "tradingDays": len(dates),
            "stockCount": len(stocks),
            "portfolio": {"key": "PORTFOLIO", "labelKo": "대표 15종목 동일비중", "labelEn": "Equal-weight top 15"},
            "filledMissingDays": filled,
            "priceBasis": "일별 종가(clpr) · 원화 · 액면 분할 등은 API 원자료 그대로",
            "costs": {"buyPct": 0.015, "sellPct": 0.20},
            "elapsedSec": round(elapsed, 1),
            "source": SOURCE_INFO,
            "disclaimer": "과거 데이터로 계산한 모의 실험 결과이며, 미래 수익을 보장하지 않습니다. 투자 참고·학습용입니다.",
        },
        "dates": dates,
        "stocks": stocks,
    }
    return payload


def inline_html(path, payload):
    """앱 HTML의 BACKTEST_DATA_START/END 사이에 <script id="backtest-data"> 블록을 심는다."""
    with open(path, encoding="utf-8") as f:
        html_text = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    block = (
        f"{INLINE_START}\n"
        f'<script id="{INLINE_SCRIPT_ID}" type="application/json">{blob}</script>\n'
        f"{INLINE_END}"
    )
    pattern = re.compile(
        r"<!--\s*BACKTEST_DATA_START\s*-->.*?<!--\s*BACKTEST_DATA_END\s*-->", re.S)
    if not pattern.search(html_text):
        print(f"  ! {path} 에서 BACKTEST_DATA_START/END 마커를 찾지 못해 인라인 주입을 건너뜁니다.",
              file=sys.stderr)
        return False
    new_text = pattern.sub(lambda m: block, html_text, count=1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"■ 앱 내장 백테스트 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kr-quant 백테스트 일별 종가 수집기 (금융위원회 주식시세정보 OpenAPI V3)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="저장할 JSON 경로")
    ap.add_argument("--inline-html", default=None, help="앱 HTML의 BACKTEST_DATA_START/END 블록에 데이터를 함께 주입")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS, help="오늘부터 거슬러 받을 달력 일수 (기본 570)")
    ap.add_argument("--sleep", type=float, default=0.25, help="요청 간 간격(초)")
    ap.add_argument("--timeout", type=int, default=60, help="요청 타임아웃(초)")
    args = ap.parse_args(argv)

    api_key()  # 키가 없으면 즉시 안내하고 종료
    now = datetime.now(KST)
    begin = (now - timedelta(days=args.days)).strftime("%Y%m%d")
    end = now.strftime("%Y%m%d")
    t0 = time.time()
    print(f"[백테스트] 실제 일별 종가 수집: {len(STOCKS)}종목 · {iso(begin)} ~ {iso(end)} (요청 기준일 {now:%Y-%m-%d})")

    series, names, failed = {}, {}, []
    for i, (code, name, market) in enumerate(STOCKS, 1):
        try:
            closes, api_names = fetch_stock(code, begin, end, args.sleep)
        except ApiError as e:
            print(f"  ! {name}({code}) 실패: {e}", file=sys.stderr)
            failed.append({"code": code, "name": name, "error": str(e)})
            continue
        if not closes:
            print(f"  ! {name}({code}) 응답에 종가가 없습니다.", file=sys.stderr)
            failed.append({"code": code, "name": name, "error": "no rows"})
            continue
        series[code] = closes
        names[code] = (api_names.pop() if api_names else name)
        ds = sorted(closes.keys())
        print(f"  [{i:2d}/{len(STOCKS)}] {code} {names[code]}: {len(closes)}일  {iso(ds[0])}~{iso(ds[-1])}  종가 {closes[ds[-1]]:,}원")

    if not series:
        print("모든 종목 수집에 실패해 저장하지 않습니다.", file=sys.stderr)
        return 1

    elapsed = time.time() - t0
    payload = build_payload(series, names, iso(begin), iso(end), elapsed)
    if failed:
        payload["meta"]["failed"] = failed
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    m = payload["meta"]
    print(f"■ 저장: {args.out}  ({os.path.getsize(args.out) / 1024:.1f} KB) · {m['from']} ~ {m['to']} · "
          f"영업일 {m['tradingDays']}일 · 종목 {m['stockCount']}개 · 경과 {m['elapsedSec']}초")
    if m.get("filledMissingDays"):
        print(f"  · 일부 거래일 누락(직전 종가로 채움): {m['filledMissingDays']}")
    if args.inline_html:
        inline_html(args.inline_html, payload)
    print("완료. 인증키는 파일·로그에 기록하지 않았습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
