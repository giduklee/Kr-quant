#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
국내주식(KOSPI·KOSDAQ) 퀀트 스크리너 데이터 수집기
=====================================================

공공데이터포털(data.go.kr) 금융위원회 OpenAPI 3종만 사용해 실제 최신 데이터를 모아
`downloads/kr_quant_data.json` 한 파일로 저장합니다. (네이버 금융 등 다른 출처 미사용)

사용 API
  1. 금융위원회_주식시세정보 (15094808)   — 공공누리 제1유형(출처표시)
     일별 종가·등락률·시가총액·거래량·거래대금·상장주식수
  2. 금융위원회_KRX상장종목정보 (15094775) — 공공누리 제1유형(출처표시)
     종목코드 ↔ 법인등록번호(crno) 매핑
  3. 금융위원회_기업 재무정보 (15043459)   — 이용허락범위 제한 없음
     요약재무제표(매출액·영업이익·당기순이익·자산총계·부채총계·자본총계·부채비율)

수집 항목 (종목별)
  - 종목명, 종목코드, 시장(KOSPI/KOSDAQ)
  - 종가, 전일대비 등락률, 거래대금(억원), 거래량, 시가총액(억원), 상장주식수
  - 최근 확정 사업연도(연결요약재무제표 우선, 없으면 별도) 매출액·영업이익·당기순이익·
    자산총계·부채총계·자본총계(이상 억원), 부채비율
  - 위 값에서 계산: ROE(당기순이익/자본총계), 영업이익률, 순이익률,
    PER(시가총액/당기순이익), PBR(시가총액/자본총계), EPS, BPS
  - 공공데이터 API가 제공하지 않아 null 처리하는 항목:
    배당수익률(divYield)·주당배당금(dps)·52주 최고/최저(high52/low52)·52주 범위 위치(range52Pos)·
    외국인 보유율(foreignRate)

사용법
  DATA_GO_KR_API_KEY=<공공데이터포털 인증키> python3 downloads/fetch_kr_quant.py
  python3 downloads/fetch_kr_quant.py --kospi 80 --kosdaq 60
  python3 downloads/fetch_kr_quant.py --date 20261217        # 기준일(YYYYMMDD) 강제 지정
  python3 downloads/fetch_kr_quant.py --out downloads/kr_quant_data.json
  python3 downloads/fetch_kr_quant.py --inline-html downloads/kr-quant-app.html

  ※ 인증키는 환경변수 DATA_GO_KR_API_KEY 에서만 읽으며, 화면·파일·로그 어디에도 출력하지 않습니다.

데이터 출처: 금융위원회 (공공데이터포털 OpenAPI · 주식시세정보 / KRX상장종목정보 / 기업 재무정보)
  - 갱신 주기: 일 1회. 포털 안내상 기준일로부터 영업일 하루 뒤 13시 이후에 반영됩니다.
    (예: 금요일 데이터는 차주 월요일에 제공)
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

# 엔드포인트 (2026-12 기준 포털 실제 응답 경로)
PRICE_URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3"
KRX_URL = "https://apis.data.go.kr/1160100/GetKrxListedInfoService_V3/getItemInfo_V3"
FIN_URL = "https://apis.data.go.kr/1160100/service/GetFinaStatInfoService_V2/getSummFinaStat_V2"

SOURCE_NAME = "금융위원회 (공공데이터포털 OpenAPI)"
ATTRIBUTION = ("데이터 출처: 금융위원회 (공공데이터포털 OpenAPI · "
               "주식시세정보 / KRX상장종목정보 / 기업 재무정보)")

SOURCE_INFO = {
    "name": SOURCE_NAME,
    "attribution": ATTRIBUTION,
    "license": ("주식시세정보·KRX상장종목정보: 공공누리 제1유형(출처표시) / "
                "기업 재무정보: 이용허락범위 제한 없음"),
    "datasets": [
        "금융위원회_주식시세정보 (15094808)",
        "금융위원회_KRX상장종목정보 (15094775)",
        "금융위원회_기업 재무정보 (15043459)",
    ],
    "endpoints": [PRICE_URL, KRX_URL, FIN_URL],
    "updateCycle": "일 1회 갱신 (영업일 기준 전일 데이터 · 영업일 하루 뒤 13시 이후 반영)",
    "note": "공개 시세·재무 지표. 투자 권유가 아닌 참고용 데이터입니다.",
}

# API가 제공하지 않아 null로 두는 항목
UNAVAILABLE_FIELDS = ["divYield", "dps", "foreignRate", "high52", "low52", "range52Pos"]

RETRY_CODES = {"01", "04", "05", "22", "99"}       # 일시 오류·트래픽 초과 등 재시도 가능
FATAL_HINTS = {
    "12": "해당 오픈API 서비스가 없거나 폐기됨(엔드포인트 확인 필요)",
    "20": "서비스 접근 거부(활용신청 상태 확인 필요)",
    "30": "등록되지 않은 서비스키(DATA_GO_KR_API_KEY 확인 필요)",
    "31": "만료된 서비스키",
    "32": "등록되지 않은 IP",
}

_last_call = 0.0


class ApiError(RuntimeError):
    """API 호출 실패. 메시지에는 인증키나 요청 URL을 넣지 않는다."""

    def __init__(self, service, code, msg):
        self.service = service
        self.code = str(code)
        hint = FATAL_HINTS.get(self.code)
        text = f"[{service}] 오류코드 {self.code}: {msg}"
        if hint:
            text += f" — {hint}"
        super().__init__(text)


# ---------------------------------------------------------------- HTTP util
def api_key():
    key = os.environ.get("DATA_GO_KR_API_KEY", "").strip()
    if not key:
        raise ApiError("공통", "NO_KEY",
                       "환경변수 DATA_GO_KR_API_KEY 가 비어 있습니다. 공공데이터포털 인증키를 환경변수로 넣어 주세요.")
    return key


def _build_url(url, params):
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


def _http_error_info(e):
    code, msg = str(e.code), f"HTTP {e.code}"
    try:
        body = e.read().decode("utf-8", "replace")
        j = json.loads(body)
        hdr = (j.get("OpenAPI_ServiceResponse") or {}).get("cmmMsgHeader") or {}
        code = str(hdr.get("returnReasonCode") or code)
        msg = hdr.get("returnAuthMsg") or hdr.get("errMsg") or msg
    except Exception:
        pass
    return code, msg


def api_get(service, url, sleep=0.06, retries=4, timeout=60, **params):
    """공공데이터포털 OpenAPI GET (JSON). 요청 간격 조절 + 일시 오류 재시도."""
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
        req = urllib.request.Request(_build_url(url, p), headers={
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
            code, msg = _http_error_info(e)
            last_err = ApiError(service, code, msg)
            if code in RETRY_CODES and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            _last_call = time.time()
            last_err = ApiError(service, "NETWORK", f"{type(e).__name__} (네트워크 오류)")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        except ValueError:
            _last_call = time.time()
            last_err = ApiError(service, "BAD_JSON", "응답을 JSON으로 읽지 못했습니다")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err

        hdr = (data.get("response") or {}).get("header") or {}
        code = str(hdr.get("resultCode", ""))
        if code not in ("00", "0"):
            last_err = ApiError(service, code, hdr.get("resultMsg", ""))
            if code in RETRY_CODES and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        return data["response"]["body"]
    raise last_err or ApiError(service, "UNKNOWN", "요청 실패")


def items_of(body):
    items = (body or {}).get("items")
    if not items:
        return []
    item = items.get("item", []) if isinstance(items, dict) else items
    if isinstance(item, dict):
        item = [item]
    return item or []


# ---------------------------------------------------------------- parsing helpers
def num(v):
    """문자열/숫자 -> float | None"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "N/A", "n/a", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def norm_code(code):
    """KRX상장종목정보의 'A005930' 형태를 6자리 종목코드로."""
    c = (code or "").strip()
    if len(c) == 7 and c[0].isalpha():
        c = c[1:]
    return c


def is_preferred(code, name):
    """우선주(삼성전자우, 현대차2우B …) 제외. 보통주 코드는 끝자리가 0."""
    c = (code or "").strip()
    if not c.endswith("0"):
        return True
    n = (name or "").strip()
    if re.search(r"(우|우B|우C|\d우[A-Z]?)$", n):
        return True
    return False


def hangeul_cap(eok):
    """억원 숫자 -> '1,046조 4,800억'"""
    if eok is None:
        return None
    eok = int(round(eok))
    jo, rem = divmod(eok, 10000)
    if jo and rem:
        return f"{jo:,}조 {rem:,}억"
    if jo:
        return f"{jo:,}조"
    return f"{rem:,}억"


# ---------------------------------------------------------------- API 수집
def latest_trading_date(sleep):
    """오늘(KST)부터 거꾸로 훑어 가장 최근 거래일(basDt)을 찾는다."""
    now = datetime.now(KST)
    for back in range(0, 15):
        d = (now - timedelta(days=back)).date()
        if d.weekday() >= 5:            # 토·일은 시세 데이터 없음 → 호출 생략
            continue
        ds = d.strftime("%Y%m%d")
        body = api_get("주식시세정보", PRICE_URL, sleep,
                       basDt=ds, mrktCls="KOSPI", numOfRows=1, pageNo=1)
        if int(body.get("totalCount") or 0) > 0:
            return ds
    raise ApiError("주식시세정보", "NO_DATE", "최근 15일 안에 시세 데이터가 있는 영업일을 찾지 못했습니다")


def fetch_price_rows(bas_dt, market, sleep):
    """기준일의 시장(KOSPI/KOSDAQ) 전체 주식 시세 행."""
    out, page = [], 1
    while True:
        body = api_get("주식시세정보", PRICE_URL, sleep, basDt=bas_dt,
                       mrktCls=market, numOfRows=1000, pageNo=page)
        got = items_of(body)
        out.extend(got)
        total = int(body.get("totalCount") or 0)
        if not got or len(out) >= total or page >= 20:
            break
        page += 1
    return out


def fetch_listed(bas_dt, sleep):
    """기준일 KRX상장종목정보 전체 -> {종목코드: {crno, corpNm, itmsNm, mrktCtg}}"""
    out, page = [], 1
    while True:
        body = api_get("KRX상장종목정보", KRX_URL, sleep, basDt=bas_dt,
                       numOfRows=1000, pageNo=page)
        got = items_of(body)
        out.extend(got)
        total = int(body.get("totalCount") or 0)
        if not got or len(out) >= total or page >= 20:
            break
        page += 1
    mapping = {}
    for it in out:
        code = norm_code(it.get("srtnCd"))
        if code and code not in mapping:
            mapping[code] = {
                "crno": (it.get("crno") or "").strip(),
                "corpNm": it.get("corpNm"),
                "itmsNm": it.get("itmsNm"),
                "mrktCtg": it.get("mrktCtg"),
            }
    return mapping


def lookup_listed_one(code, bas_dt, sleep):
    """기준일 목록에 없는 종목 보조 조회: 단축코드로 최근(≤기준일) 행에서 crno 찾기."""
    body = api_get("KRX상장종목정보", KRX_URL, sleep, likeSrtnCd=code, numOfRows=100, pageNo=1)
    rows = [r for r in items_of(body) if norm_code(r.get("srtnCd")) == code and (r.get("basDt") or "") <= bas_dt]
    if not rows:
        return None
    rows.sort(key=lambda r: r.get("basDt") or "")
    r = rows[-1]
    return {"crno": (r.get("crno") or "").strip(), "corpNm": r.get("corpNm"),
            "itmsNm": r.get("itmsNm"), "mrktCtg": r.get("mrktCtg")}


def fetch_financials(crno, sleep):
    """법인등록번호로 요약재무제표 전체를 받아 최신 사업연도 1개를 고른다(연결 110 우선, 없으면 별도 120)."""
    if not crno or set(crno) == {"0"}:
        return {}
    body = api_get("기업재무정보", FIN_URL, sleep, crno=crno, numOfRows=100, pageNo=1)
    items = items_of(body)
    if not items:
        return {}
    by_year = {}
    for it in items:
        y = str(it.get("bizYear") or "").strip()
        if y:
            by_year.setdefault(y, []).append(it)
    for year in sorted(by_year, reverse=True):
        cands = by_year[year]
        pick = None
        for pref in ("110", "120"):
            for c in cands:
                if str(c.get("fnclDcd")) == pref:
                    pick = c
                    break
            if pick:
                break
        if pick is None:
            pick = cands[0]
        rec = {
            "finYear": year,
            "fnclDcdNm": pick.get("fnclDcdNm"),
            "curCd": (pick.get("curCd") or "KRW").strip(),
            "revenue": num(pick.get("enpSaleAmt")),
            "opProfit": num(pick.get("enpBzopPft")),
            "netIncome": num(pick.get("enpCrtmNpf")),
            "totalAssets": num(pick.get("enpTastAmt")),
            "totalLiab": num(pick.get("enpTdbtAmt")),
            "totalEquity": num(pick.get("enpTcptAmt")),
            "debtRatioRaw": num(pick.get("fnclDebtRto")),
        }
        if rec["revenue"] is None and rec["netIncome"] is None and rec["totalEquity"] is None:
            continue
        return rec
    return {}


# ---------------------------------------------------------------- 조립
def build_stock(row, market, bas_dt, crno_info, sleep, stats):
    code = (row.get("srtnCd") or "").strip()
    name = (row.get("itmsNm") or "").strip()
    price = num(row.get("clpr"))
    vs = num(row.get("vs"))
    flt = num(row.get("fltRt"))
    shares = num(row.get("lstgStCnt"))
    mcap = num(row.get("mrktTotAmt"))
    tr_prc = num(row.get("trPrc"))
    tr_qu = num(row.get("trqu"))

    iso_date = f"{bas_dt[:4]}-{bas_dt[4:6]}-{bas_dt[6:8]}"
    prev_close = None
    if price is not None and vs is not None:
        prev_close = round(price - vs, 2)

    s = {
        "code": code,
        "name": name,
        "market": market,
        "price": price,
        "prevClose": prev_close,
        "change": round(flt, 2) if flt is not None else None,
        "tradedAt": iso_date,
        "marketCapEok": round(mcap / 1e8) if mcap is not None else None,
        "marketValueHangeul": hangeul_cap(mcap / 1e8) if mcap is not None else None,
        "tradeValueEok": round(tr_prc / 1e8) if tr_prc is not None else None,
        "volume": tr_qu,
        "shares": shares,
        # 공공데이터 API 미제공 항목 → null
        "divYield": None,
        "dps": None,
        "high52": None,
        "low52": None,
        "range52Pos": None,
        "foreignRate": None,
        "divBasis": None,
        # 재무에서 계산하는 항목
        "per": None, "pbr": None, "eps": None, "bps": None,
        "roe": None, "opMargin": None, "netMargin": None, "debtRatio": None,
        "finYear": None, "revenue": None, "opProfit": None, "netIncome": None,
        "totalAssets": None, "totalLiab": None, "totalEquity": None,
        "perBasis": None, "pbrBasis": None, "finStatement": None,
        "roeSource": None,
        "crno": None,
        "corpName": None,
    }

    info = crno_info.get(code)
    if info is None:
        try:
            info = lookup_listed_one(code, bas_dt, sleep)
        except ApiError as e:
            print(f"    ! 상장종목 보조조회 실패: {e}", file=sys.stderr)
            info = None
    if info:
        s["crno"] = info.get("crno") or None
        s["corpName"] = info.get("corpNm")

    fin = {}
    try:
        fin = fetch_financials(s.get("crno"), sleep)
    except ApiError as e:
        # 개별 종목 재무 조회 실패는 건너뛰고 계속 진행
        print(f"    ! 재무 조회 실패: {e}", file=sys.stderr)
        stats["finError"].append(name)

    if not fin:
        stats["noFin"].append(name)
        return s

    if (fin.get("curCd") or "KRW").upper() != "KRW":
        # 재무제표 통화가 원화가 아니면 시가총액(원화)과 섞어 비율을 낼 수 없어 재무 지표를 비운다.
        stats["nonKrw"].append(f"{name}({fin.get('curCd')})")
        return s

    rev, op, net = fin.get("revenue"), fin.get("opProfit"), fin.get("netIncome")
    ast, liab, eq = fin.get("totalAssets"), fin.get("totalLiab"), fin.get("totalEquity")
    year = fin.get("finYear")
    stmt = fin.get("fnclDcdNm") or ""
    stmt_short = "연결" if "연결" in stmt else ("별도" if "별도" in stmt else None)

    def eok(v):
        return round(v / 1e8, 1) if v is not None else None

    s["finYear"] = year
    s["finStatement"] = stmt or None
    s["revenue"] = eok(rev)
    s["opProfit"] = eok(op)
    s["netIncome"] = eok(net)
    s["totalAssets"] = eok(ast)
    s["totalLiab"] = eok(liab)
    s["totalEquity"] = eok(eq)

    if net is not None and eq is not None and eq > 0:
        s["roe"] = round(net / eq * 100, 2)
        s["roeSource"] = "calculated(당기순이익/자본총계)"
    if rev is not None and rev > 0:
        if op is not None:
            s["opMargin"] = round(op / rev * 100, 2)
        if net is not None:
            s["netMargin"] = round(net / rev * 100, 2)
    if mcap is not None and net is not None and net > 0:
        s["per"] = round(mcap / net, 2)
    if mcap is not None and eq is not None and eq > 0:
        s["pbr"] = round(mcap / eq, 2)
    if shares and shares > 0:
        if net is not None:
            s["eps"] = round(net / shares, 0)
        if eq is not None:
            s["bps"] = round(eq / shares, 0)
    if fin.get("debtRatioRaw") is not None:
        s["debtRatio"] = round(fin["debtRatioRaw"], 2)

    basis = f"{year} 사업연도" + (f" {stmt_short}" if stmt_short else "")
    s["perBasis"] = basis
    s["pbrBasis"] = basis
    return s


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="국내주식 퀀트 데이터 수집 (공공데이터포털 금융위원회 OpenAPI)")
    ap.add_argument("--kospi", type=int, default=65, help="KOSPI 종목 수 (기본 65)")
    ap.add_argument("--kosdaq", type=int, default=45, help="KOSDAQ 종목 수 (기본 45)")
    ap.add_argument("--sleep", type=float, default=0.06, help="요청 간 최소 간격(초)")
    ap.add_argument("--date", default=None, help="기준일 강제 지정 (YYYYMMDD). 생략 시 최근 영업일 자동 탐색")
    ap.add_argument("--out", default="downloads/kr_quant_data.json", help="저장 경로")
    ap.add_argument("--inline-html", default=None,
                    help="지정하면 이 HTML 파일 안의 내장 데이터도 같이 새 데이터로 바꿔 줍니다")
    args = ap.parse_args()

    t0 = datetime.now(KST)
    print(f"■ 국내주식 퀀트 데이터 수집 시작  {t0:%Y-%m-%d %H:%M:%S} KST")
    print("  출처: 금융위원회 공공데이터포털 OpenAPI (주식시세정보 · KRX상장종목정보 · 기업 재무정보)")
    print(f"  목표: KOSPI {args.kospi} + KOSDAQ {args.kosdaq} = {args.kospi + args.kosdaq}종목\n")

    try:
        api_key()
        if args.date:
            bas_dt = args.date.strip()
            chk = api_get("주식시세정보", PRICE_URL, args.sleep, basDt=bas_dt, mrktCls="KOSPI", numOfRows=1, pageNo=1)
            if int(chk.get("totalCount") or 0) <= 0:
                raise ApiError("주식시세정보", "NO_DATA", f"{bas_dt} 기준 시세 데이터가 없습니다")
        else:
            bas_dt = latest_trading_date(args.sleep)
        iso_date = f"{bas_dt[:4]}-{bas_dt[4:6]}-{bas_dt[6:8]}"
        print(f"[기준일] 최근 영업일 시세: {iso_date} (basDt={bas_dt})")

        stats = {"failed": [], "noFin": [], "nonKrw": [], "finError": []}
        stocks = []

        # 1) KRX상장종목정보 — 기준일 전체 종목코드 ↔ 법인등록번호
        print("[KRX상장종목정보] 상장종목·법인등록번호 목록 …")
        crno_info = fetch_listed(bas_dt, args.sleep)
        print(f"  → {len(crno_info)}종목 매핑")

        # 2) 시장별 시가총액 상위 종목 선정 + 3) 재무정보 조회
        for market, want in (("KOSPI", args.kospi), ("KOSDAQ", args.kosdaq)):
            print(f"\n[{market}] 주식시세정보 시가총액 상위 {want}종목 …")
            rows = fetch_price_rows(bas_dt, market, args.sleep)
            common = [r for r in rows if not is_preferred(r.get("srtnCd", ""), r.get("itmsNm", ""))]
            common.sort(key=lambda r: -(num(r.get("mrktTotAmt")) or 0))
            picked = common[:want]
            print(f"  → 전체 {len(rows)}종목(보통주 {len(common)}) 중 {len(picked)}종목 선정, 재무정보 조회 중")
            for i, row in enumerate(picked, 1):
                name = (row.get("itmsNm") or "").strip()
                code = (row.get("srtnCd") or "").strip()
                print(f"  [{i:3d}/{len(picked)}] {name} ({code}) ...", end="", flush=True)
                try:
                    s = build_stock(row, market, bas_dt, crno_info, args.sleep, stats)
                except ApiError as e:
                    print(f" 실패(건너뜀) — {e}")
                    stats["failed"].append(name)
                    continue
                stocks.append(s)
                print(f" PER {s.get('per', '-')} PBR {s.get('pbr', '-')} "
                      f"ROE {s.get('roe', '-')}({s.get('finYear', '-')})"
                      f"{'' if s.get('finYear') else ' [재무 없음]'}")
    except ApiError as e:
        print(f"\n■ 수집 중단 — {e}", file=sys.stderr)
        return 2

    # 중복 코드 제거
    seen, uniq = set(), []
    for s in stocks:
        if s["code"] in seen:
            continue
        seen.add(s["code"])
        uniq.append(s)
    stocks = uniq

    t1 = datetime.now(KST)
    markets = {m: len([s for s in stocks if s["market"] == m]) for m in ("KOSPI", "KOSDAQ")}

    fields = ["code", "name", "market", "price", "prevClose", "change", "tradedAt",
              "marketCapEok", "marketValueHangeul", "tradeValueEok", "volume", "shares",
              "per", "pbr", "eps", "bps", "roe", "opMargin", "netMargin", "debtRatio",
              "finYear", "finStatement", "revenue", "opProfit", "netIncome",
              "totalAssets", "totalLiab", "totalEquity",
              "divYield", "dps", "high52", "low52", "range52Pos", "foreignRate",
              "perBasis", "pbrBasis", "crno", "corpName"]

    payload = {
        "meta": {
            "title": "국내주식 퀀트 스크리너 데이터",
            "generatedAt": t1.isoformat(timespec="seconds"),
            "generatedAtKst": t1.strftime("%Y-%m-%d %H:%M:%S"),
            "baseDate": iso_date,
            "priceAsOf": iso_date,
            "marketStatus": f"시세 기준일 {iso_date} (영업일 전일 데이터)",
            "updateCycle": "일 1회 갱신 · 영업일 기준 전일 데이터 (영업일 하루 뒤 13시 이후 반영)",
            "count": len(stocks),
            "byMarket": markets,
            "failed": stats["failed"],
            "noFinancials": stats["noFin"],
            "nonKrwFinancials": stats["nonKrw"],
            "elapsedSec": round((t1 - t0).total_seconds(), 1),
            "currency": "KRW",
            "units": {"marketCapEok": "억원", "tradeValueEok": "억원", "price": "원",
                      "revenue": "억원", "opProfit": "억원", "netIncome": "억원",
                      "totalAssets": "억원", "totalLiab": "억원", "totalEquity": "억원",
                      "per": "배", "pbr": "배", "roe": "%"},
            "fields": fields,
            "unavailableFields": UNAVAILABLE_FIELDS,
            "unavailableNote": ("배당수익률·주당배당금·52주 최고/최저·외국인 보유율은 "
                                "금융위원회 공공데이터 OpenAPI에서 제공하지 않아 표시하지 않습니다."),
            "methodNote": ("PER·PBR은 시세 기준일 시가총액을 최근 확정 사업연도(연결요약재무제표 우선) "
                           "당기순이익·자본총계로 나눠 계산했습니다. ROE=당기순이익/자본총계, "
                           "EPS·BPS는 상장주식수로 나눈 값입니다."),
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
    print(f"■ 기준: 시세 {iso_date} / 데이터 생성 {payload['meta']['generatedAtKst']} KST")
    if stats["failed"]:
        print(f"■ 실패 {len(stats['failed'])}건: {', '.join(stats['failed'])}")
    with_per = sum(1 for s in stocks if s.get("per") is not None)
    with_pbr = sum(1 for s in stocks if s.get("pbr") is not None)
    with_roe = sum(1 for s in stocks if s.get("roe") is not None)
    with_fin = sum(1 for s in stocks if s.get("finYear"))
    print(f"■ 지표 확보: 재무 {with_fin} / PER {with_per} / PBR {with_pbr} / ROE {with_roe}")
    if stats["noFin"]:
        print(f"■ 재무자료 없음 {len(stats['noFin'])}종목: {', '.join(stats['noFin'])}")
    if stats["nonKrw"]:
        print(f"■ 비원화 재무(비율 미계산) {len(stats['nonKrw'])}종목: {', '.join(stats['nonKrw'])}")
    if stats["finError"]:
        print(f"■ 재무 조회 오류 {len(stats['finError'])}종목: {', '.join(stats['finError'])}")

    if args.inline_html:
        inline_html(args.inline_html, payload)
    return 0


def inline_html(path, payload):
    """앱 HTML의 <script id="kr-quant-data"> 안에 새 데이터를 심는다."""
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
