#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
국내주식(KOSPI·KOSDAQ) 퀀트 스크리너 데이터 수집기
=====================================================

공공데이터포털(data.go.kr) 금융위원회 OpenAPI 3종과 금융감독원 OpenDART 전자공시 API를
사용해 실제 최신 데이터를 모아 `downloads/kr_quant_data.json` 한 파일로 저장합니다.
(네이버 금융 등 다른 출처 미사용)

사용 API
  1. 금융위원회_주식시세정보 (15094808)   — 공공누리 제1유형(출처표시)
     일별 종가·등락률·시가총액·거래량·거래대금·상장주식수
  2. 금융위원회_KRX상장종목정보 (15094775) — 공공누리 제1유형(출처표시)
     종목코드 ↔ 법인등록번호(crno) 매핑
  3. 금융위원회_기업 재무정보 (15043459)   — 이용허락범위 제한 없음
     요약재무제표(매출액·영업이익·당기순이익·자산총계·부채총계·자본총계·부채비율)
  4. 금융감독원 OpenDART 전자공시 (상업적 이용 가능, 일 20,000건 한도)
     - corpCode.xml   : 종목코드(6자리) → 고유번호(corp_code, 8자리) 매핑 (7일 캐시)
     - alotMatter.json: 사업보고서 '배당에 관한 사항' → 주당 현금배당금(보통주)
     - fnlttSinglAcntAll.json: 단일회사 전체 재무제표 → 금융업 종목 재무 보완

수집 항목 (종목별)
  - 종목명, 종목코드, 시장(KOSPI/KOSDAQ)
  - 종가, 전일대비 등락률, 거래대금(억원), 거래량, 시가총액(억원), 상장주식수
  - 최근 확정 사업연도(연결 우선, 없으면 별도) 매출액·영업이익·당기순이익·
    자산총계·부채총계·자본총계(이상 억원), 부채비율
  - 위 값에서 계산: ROE(당기순이익/자본총계), 영업이익률, 순이익률,
    PER(시가총액/당기순이익), PBR(시가총액/자본총계), EPS, BPS
  - 배당: OpenDART 사업보고서의 주당 현금배당금(dps), 배당수익률(현재가 기준),
    배당 기준 연도(divBasis)
  - 아직 제공 API가 없어 null 처리하는 항목:
    52주 최고/최저(high52/low52)·52주 범위 위치(range52Pos)·외국인 보유율(foreignRate)

사용법
  DATA_GO_KR_API_KEY=<공공데이터포털 인증키> OPENDART_API_KEY=<OpenDART 인증키> \
      python3 downloads/fetch_kr_quant.py
  python3 downloads/fetch_kr_quant.py --kospi 80 --kosdaq 60
  python3 downloads/fetch_kr_quant.py --date 20261217        # 기준일(YYYYMMDD) 강제 지정
  python3 downloads/fetch_kr_quant.py --out downloads/kr_quant_data.json
  python3 downloads/fetch_kr_quant.py --inline-html downloads/kr-quant-app.html

  ※ 인증키는 환경변수 DATA_GO_KR_API_KEY · OPENDART_API_KEY 에서만 읽으며,
    화면·파일·로그 어디에도 출력하지 않습니다.

데이터 출처: 금융위원회 (공공데이터포털 OpenAPI · 주식시세정보 / KRX상장종목정보 / 기업 재무정보) ·
             금융감독원 (OpenDART 전자공시 · 배당 및 금융업 재무정보)
  - 갱신 주기: 일 1회. 포털 안내상 기준일로부터 영업일 하루 뒤 13시 이후에 반영됩니다.
    (예: 금요일 데이터는 차주 월요일에 제공)
"""

import argparse
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

# 엔드포인트 (2026-12 기준 포털 실제 응답 경로)
PRICE_URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3"
KRX_URL = "https://apis.data.go.kr/1160100/GetKrxListedInfoService_V3/getItemInfo_V3"
FIN_URL = "https://apis.data.go.kr/1160100/service/GetFinaStatInfoService_V2/getSummFinaStat_V2"

# 금융감독원 OpenDART 전자공시
OPENDART_BASE = "https://opendart.fss.or.kr/api/"
OPENDART_CORP_URL = OPENDART_BASE + "corpCode.xml"
OPENDART_ALOT_URL = OPENDART_BASE + "alotMatter.json"
OPENDART_FNLTT_ALL_URL = OPENDART_BASE + "fnlttSinglAcntAll.json"
OPENDART_CORP_CACHE = "downloads/opendart_corp_codes.json"
OPENDART_CACHE_MAX_AGE = timedelta(days=7)
OPENDART_YEARS = ("2025", "2024")
OPENDART_REPRT_CODE = "11011"          # 사업보고서

SOURCE_NAME = "금융위원회 (공공데이터포털 OpenAPI) · 금융감독원 (OpenDART 전자공시)"
ATTRIBUTION = ("데이터 출처: 금융위원회 (공공데이터포털 OpenAPI · "
               "주식시세정보 / KRX상장종목정보 / 기업 재무정보) · "
               "금융감독원 (OpenDART 전자공시 · 배당 및 금융업 재무정보)")

SOURCE_INFO = {
    "name": SOURCE_NAME,
    "attribution": ATTRIBUTION,
    "license": ("주식시세정보·KRX상장종목정보: 공공누리 제1유형(출처표시) / "
                "기업 재무정보: 이용허락범위 제한 없음 / "
                "OpenDART 전자공시: 금융감독원 제공 (상업적 이용 가능)"),
    "datasets": [
        "금융위원회_주식시세정보 (15094808)",
        "금융위원회_KRX상장종목정보 (15094775)",
        "금융위원회_기업 재무정보 (15043459)",
        "금융감독원_OpenDART 전자공시 (배당에 관한 사항 alotMatter · 단일회사 전체 재무제표 fnlttSinglAcntAll)",
    ],
    "endpoints": [PRICE_URL, KRX_URL, FIN_URL,
                  OPENDART_CORP_URL, OPENDART_ALOT_URL, OPENDART_FNLTT_ALL_URL],
    "updateCycle": "일 1회 갱신 (영업일 기준 전일 데이터 · 영업일 하루 뒤 13시 이후 반영)",
    "note": "공개 시세·재무 지표. 투자 권유가 아닌 참고용 데이터입니다.",
}

# 아직 제공 API가 없어 null로 두는 항목 (OpenDART 연동 시) / 연동하지 않았을 때 추가로 비는 항목
UNAVAILABLE_FIELDS = ["foreignRate", "high52", "low52", "range52Pos"]
UNAVAILABLE_FIELDS_NO_OPENDART = ["divYield", "dps"] + UNAVAILABLE_FIELDS

RETRY_CODES = {"01", "04", "05", "22", "99"}       # 일시 오류·트래픽 초과 등 재시도 가능
FATAL_HINTS = {
    "12": "해당 오픈API 서비스가 없거나 폐기됨(엔드포인트 확인 필요)",
    "20": "서비스 접근 거부(활용신청 상태 확인 필요)",
    "30": "등록되지 않은 서비스키(DATA_GO_KR_API_KEY 확인 필요)",
    "31": "만료된 서비스키",
    "32": "등록되지 않은 IP",
}

# OpenDART 결과 코드
OPENDART_OK = "000"
OPENDART_NO_DATA = "013"
OPENDART_RETRY_CODES = {"020", "021", "800", "99"}   # 요청 제한 초과·시스템 점검 등
OPENDART_FATAL_CODES = {"010", "011", "012"}         # 키 오류·IP 오류
OPENDART_FATAL_HINTS = {
    "010": "등록되지 않은 API 키(OPENDART_API_KEY 확인 필요)",
    "011": "사용할 수 없는 API 키",
    "012": "등록되지 않은 IP",
    "020": "요청 제한 횟수 초과(잠시 후 재시도 또는 간격을 늘려 주세요)",
}

_last_call = 0.0
_last_od_call = 0.0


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


class OpendartError(RuntimeError):
    """OpenDART 호출 실패. 메시지에는 인증키나 요청 URL을 넣지 않는다."""

    def __init__(self, service, status, msg):
        self.service = service
        self.status = str(status)
        hint = OPENDART_FATAL_HINTS.get(self.status)
        text = f"[{service}] 상태 {self.status}: {msg}"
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


def opendart_key():
    """OPENDART_API_KEY. 없으면 빈 문자열."""
    return os.environ.get("OPENDART_API_KEY", "").strip()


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


def opendart_request(service, url, sleep=0.1, retries=4, timeout=120, binary=False, **params):
    """OpenDART GET. 분당 1,000회 제한을 넘지 않게 요청 간격을 두고, 일시 오류는 재시도."""
    global _last_od_call
    key = opendart_key()
    if not key:
        raise OpendartError(service, "NO_KEY", "환경변수 OPENDART_API_KEY 가 비어 있습니다")
    p = dict(params)
    p["crtfc_key"] = key
    last_err = None
    for attempt in range(retries):
        wait = sleep * random.uniform(0.8, 1.2) - (time.time() - _last_od_call)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(p), headers={
            "Accept": "*/*",
            "User-Agent": "giduklee-kr-quant-public-api/1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            _last_od_call = time.time()
        except urllib.error.HTTPError as e:
            _last_od_call = time.time()
            last_err = OpendartError(service, "HTTP" + str(e.code), f"HTTP {e.code}")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            _last_od_call = time.time()
            last_err = OpendartError(service, "NETWORK", f"{type(e).__name__} (네트워크 오류)")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        if binary:
            return raw
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            _last_od_call = time.time()
            last_err = OpendartError(service, "BAD_JSON", "응답을 JSON으로 읽지 못했습니다")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err
        status = str(data.get("status", ""))
        if status == OPENDART_OK or status == OPENDART_NO_DATA:
            return data
        last_err = OpendartError(service, status, data.get("message", ""))
        if status in OPENDART_RETRY_CODES and attempt < retries - 1:
            time.sleep(2.0 * (attempt + 1))
            continue
        raise last_err
    raise last_err or OpendartError(service, "UNKNOWN", "요청 실패")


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


def _squash(s):
    return re.sub(r"\s+", "", str(s or ""))


# ---------------------------------------------------------------- 공공데이터 API 수집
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


# ---------------------------------------------------------------- OpenDART 수집
def load_corp_cache(path):
    """(map|None, fetchedAt|None, 신선한가)"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        fetched = datetime.fromisoformat(d["fetchedAt"])
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=KST)
        m = d.get("map") or {}
        age = datetime.now(KST) - fetched
        return (m or None), fetched, (bool(m) and age < OPENDART_CACHE_MAX_AGE)
    except Exception:
        return None, None, False


def fetch_corp_codes(sleep, cache_path, force=False):
    """OpenDART corpCode.xml(ZIP) → {종목코드 6자리: {corp_code, corp_name}}. 7일 캐시 재사용."""
    cached, fetched, fresh = load_corp_cache(cache_path)
    if cached and fresh and not force:
        print(f"  → OpenDART 고유번호 캐시 재사용: {cache_path} "
              f"({len(cached)}종목 · {fetched:%Y-%m-%d %H:%M} 생성)")
        return cached
    try:
        raw = opendart_request("OpenDART 고유번호", OPENDART_CORP_URL, sleep, timeout=180, binary=True)
    except OpendartError as e:
        if cached:
            print(f"  ! 고유번호 재다운로드 실패({e}) — 이전 캐시 {len(cached)}종목 사용")
            return cached
        raise
    zf = zipfile.ZipFile(io.BytesIO(raw))
    xml = zf.read(zf.namelist()[0])
    root = ET.fromstring(xml)
    mp = {}
    for node in root.findall("list"):
        sc = (node.findtext("stock_code") or "").strip()
        if not sc:
            continue
        mp[sc] = {
            "corp_code": (node.findtext("corp_code") or "").strip(),
            "corp_name": (node.findtext("corp_name") or "").strip(),
        }
    os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump({"fetchedAt": datetime.now(KST).isoformat(timespec="seconds"),
                   "count": len(mp), "map": mp}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  → OpenDART 고유번호 {len(mp)}종목 매핑 → 캐시 저장: {cache_path}")
    return mp


def fetch_opendart_dividend(corp_code, price, sleep):
    """OpenDART 사업보고서 '배당에 관한 사항' → {dps, divYield, divBasis} | None.

    주당 현금배당금(원)·보통주 행의 당기(thstrm, 없으면 전기 frmtrm) 값을 쓰고,
    배당수익률은 현재가(price) 기준으로 (dps / price) * 100 을 계산한다.
    """
    for year in OPENDART_YEARS:
        data = opendart_request("OpenDART 배당", OPENDART_ALOT_URL, sleep,
                                corp_code=corp_code, bsns_year=year, reprt_code=OPENDART_REPRT_CODE)
        if str(data.get("status")) != OPENDART_OK:
            continue
        rows = data.get("list") or []
        row = None
        for r in rows:
            se = _squash(r.get("se"))
            knd = _squash(r.get("stock_knd"))
            if "주당" in se and "현금배당금" in se and "보통주" in knd:
                row = r
                break
        if row is None:
            continue
        dps = num(row.get("thstrm"))
        used_year = year
        if dps is None:
            dps = num(row.get("frmtrm"))
            used_year = str(int(year) - 1)
        if dps is None:
            continue
        if dps <= 0:
            return {"dps": 0.0, "divYield": None, "divBasis": None}
        div_yield = round(dps / price * 100, 2) if price and price > 0 else None
        return {"dps": dps, "divYield": div_yield, "divBasis": f"{used_year} 사업연도"}
    return None


def extract_opendart_financials(data, year, fs_div):
    """fnlttSinglAcntAll 응답 → 공통 재무 dict (금액 단위: 원)."""
    rows = data.get("list") or []
    if not rows:
        return None
    cur = (rows[0].get("currency") or "KRW").strip().upper()

    def amount(r):
        return num(r.get("thstrm_amount"))

    def by_id(account_id, sj=("BS", "IS", "CIS")):
        for r in rows:
            if r.get("account_id") == account_id and r.get("sj_div") in sj:
                v = amount(r)
                if v is not None:
                    return v
        return None

    def by_name(pred, sj=("BS", "IS", "CIS")):
        for r in rows:
            if r.get("sj_div") in sj and pred(_squash(r.get("account_nm"))):
                v = amount(r)
                if v is not None:
                    return v
        return None

    assets = by_id("ifrs-full_Assets")
    if assets is None:
        assets = by_name(lambda n: n == "자산총계", ("BS",))
    liab = by_id("ifrs-full_Liabilities")
    if liab is None:
        liab = by_name(lambda n: n == "부채총계", ("BS",))
    eq_parent = by_id("ifrs-full_EquityAttributableToOwnersOfParent")
    eq_total = by_id("ifrs-full_Equity")
    if eq_total is None:
        eq_total = by_name(lambda n: n == "자본총계", ("BS",))
    equity = eq_parent if eq_parent is not None else eq_total

    net_parent = by_id("ifrs-full_ProfitLossAttributableToOwnersOfParent")
    net_total = by_id("ifrs-full_ProfitLoss")
    if net_total is None:
        net_total = by_name(lambda n: "당기순이익" in n, ("IS", "CIS"))
    net = net_parent if net_parent is not None else net_total

    op = by_id("dart_OperatingIncomeLoss", ("IS", "CIS"))
    if op is None:
        op = by_id("ifrs-full_ProfitLossFromOperatingActivities", ("IS", "CIS"))
    if op is None:
        op = by_name(lambda n: ("영업이익" in n) and ("반영전" not in n) and ("률" not in n), ("IS", "CIS"))

    # 매출액(또는 영업수익/보험수익/이자수익): 금융업은 회사마다 계정 이름이 달라 해당 후보 중 큰 값 사용
    cands = []

    def add(v):
        if v is not None and v > 0:
            cands.append(v)

    add(by_id("ifrs-full_Revenue", ("IS", "CIS")))
    add(by_name(lambda n: n in ("매출액", "영업수익", "수익(매출액)"), ("IS", "CIS")))
    insurance = by_id("ifrs-full_InsuranceRevenue", ("IS", "CIS"))
    if insurance is None:
        insurance = by_name(lambda n: ("보험수익" in n) and ("재보험" not in n), ("IS", "CIS"))
    add(insurance)
    add(by_id("ifrs-full_RevenueFromInterest", ("IS", "CIS")))
    if not cands:
        add(by_name(lambda n: n == "이자수익", ("IS", "CIS")))
    revenue = max(cands) if cands else None

    if assets is None and equity is None and net is None:
        return None
    debt_raw = round(liab / equity * 100, 2) if (liab is not None and equity and equity > 0) else None
    return {
        "finYear": year,
        "fnclDcdNm": "연결재무제표" if fs_div == "CFS" else "별도재무제표",
        "curCd": cur,
        "revenue": revenue,
        "opProfit": op,
        "netIncome": net,
        "totalAssets": assets,
        "totalLiab": liab,
        "totalEquity": equity,
        "debtRatioRaw": debt_raw,
        "src": "OpenDART",
    }


def fetch_opendart_financials(corp_code, sleep):
    """OpenDART 단일회사 전체 재무제표: 2025 → 2024 사업연도, 연결(CFS) 우선 → 별도(OFS)."""
    for year in OPENDART_YEARS:
        for fs_div in ("CFS", "OFS"):
            data = opendart_request("OpenDART 재무제표", OPENDART_FNLTT_ALL_URL, sleep,
                                    corp_code=corp_code, bsns_year=year,
                                    reprt_code=OPENDART_REPRT_CODE, fs_div=fs_div)
            if str(data.get("status")) != OPENDART_OK or not data.get("list"):
                continue
            fin = extract_opendart_financials(data, year, fs_div)
            if fin:
                return fin
    return None


# ---------------------------------------------------------------- 조립
def apply_financials(s, fin, mcap, shares, stats):
    """재무 dict(공공데이터 또는 OpenDART)로 파생 지표를 계산해 s에 채운다."""
    if not fin:
        return s
    name = s.get("name")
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
        # OpenDART 배당 공시로 채우는 항목 (연동 전에는 null)
        "divYield": None,
        "dps": None,
        "divBasis": None,
        # 제공 API 없음 → null
        "high52": None,
        "low52": None,
        "range52Pos": None,
        "foreignRate": None,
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

    return apply_financials(s, fin, mcap, shares, stats)


def enrich_with_opendart(stocks, sleep, corp_cache, force_corp_refresh, stats):
    """OpenDART로 (1) 전 종목 배당(주당배당금·배당수익률), (2) 재무 누락 종목 재무제표를 채운다."""
    od_key = opendart_key()
    if not od_key:
        print("\n[경고] OPENDART_API_KEY 환경변수가 비어 있어 OpenDART 배당·금융업 재무 보완을 건너뜁니다. "
              "(공공데이터포털 OpenAPI 데이터만 수집)")
        return False

    print("\n[OpenDART] 고유번호(corp_code) 목록 …")
    try:
        corp_map = fetch_corp_codes(sleep, corp_cache, force=force_corp_refresh)
    except OpendartError as e:
        print(f"  ! OpenDART 고유번호 목록 실패 — OpenDART 보완을 건너뜁니다: {e}", file=sys.stderr)
        return False

    # 1) 배당 정보 (전 종목)
    print(f"[OpenDART] 배당 정보(사업보고서 {OPENDART_YEARS[0]} 우선 → 없으면 {OPENDART_YEARS[1]}) 조회 중 …")
    div_ok = 0
    for i, s in enumerate(stocks, 1):
        code = s["code"]
        info = corp_map.get(code)
        if not info:
            stats["odNoCorp"].append(s["name"])
            continue
        try:
            div = fetch_opendart_dividend(info["corp_code"], s.get("price"), sleep)
        except OpendartError as e:
            if e.status in OPENDART_FATAL_CODES or e.status == "NO_KEY":
                print(f"  ! OpenDART 배당 조회 중단: {e}", file=sys.stderr)
                return False
            print(f"    ! 배당 조회 실패({s['name']}): {e}", file=sys.stderr)
            stats["odDivError"].append(s["name"])
            continue
        if div:
            s["dps"] = div["dps"]
            s["divYield"] = div["divYield"]
            s["divBasis"] = div["divBasis"]
            if s["divYield"] is not None:
                div_ok += 1
        if i % 20 == 0:
            print(f"    … {i}/{len(stocks)}종목 (배당 확보 {div_ok})", flush=True)
    print(f"  → 배당 확보 {div_ok}/{len(stocks)}종목")

    # 2) 재무 누락 종목 → OpenDART 재무제표
    missing = [s for s in stocks if not s.get("finYear")]
    if missing:
        print(f"[OpenDART] 재무 누락 {len(missing)}종목 재무제표 보완 조회 중 …")
        for s in missing:
            code = s["code"]
            info = corp_map.get(code)
            if not info:
                print(f"    ! {s['name']}: OpenDART 고유번호 없음")
                continue
            print(f"    · {s['name']} ({code}) ...", end="", flush=True)
            try:
                fin = fetch_opendart_financials(info["corp_code"], sleep)
            except OpendartError as e:
                print(f" 실패 — {e}")
                stats["odFinError"].append(s["name"])
                continue
            if not fin:
                print(" 재무제표 없음")
                continue
            shares = s.get("shares")
            price = s.get("price")
            mcap = (price * shares) if (price and shares) else (
                s["marketCapEok"] * 1e8 if s.get("marketCapEok") is not None else None)
            apply_financials(s, fin, mcap, shares, stats)
            if s.get("finYear"):
                stats["odFinFilled"].append(s["name"])
                print(f" {s['finYear']} {s.get('finStatement')} PER {s.get('per', '-')} "
                      f"PBR {s.get('pbr', '-')} ROE {s.get('roe', '-')}")
            else:
                print(" 지표 계산 불가(비원화 등)")
    return True


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="국내주식 퀀트 데이터 수집 (공공데이터포털 금융위원회 OpenAPI + 금융감독원 OpenDART)")
    ap.add_argument("--kospi", type=int, default=65, help="KOSPI 종목 수 (기본 65)")
    ap.add_argument("--kosdaq", type=int, default=45, help="KOSDAQ 종목 수 (기본 45)")
    ap.add_argument("--sleep", type=float, default=0.06, help="공공데이터포털 요청 간 최소 간격(초)")
    ap.add_argument("--od-sleep", type=float, default=0.1,
                    help="OpenDART 요청 간 최소 간격(초, 기본 0.1 → 분당 600회 이하)")
    ap.add_argument("--date", default=None, help="기준일 강제 지정 (YYYYMMDD). 생략 시 최근 영업일 자동 탐색")
    ap.add_argument("--out", default="downloads/kr_quant_data.json", help="저장 경로")
    ap.add_argument("--inline-html", default=None,
                    help="지정하면 이 HTML 파일 안의 내장 데이터도 같이 새 데이터로 바꿔 줍니다")
    ap.add_argument("--corp-cache", default=OPENDART_CORP_CACHE,
                    help="OpenDART 고유번호 매핑 캐시 JSON 경로 (7일 이내면 재사용)")
    ap.add_argument("--refresh-corp-cache", action="store_true",
                    help="OpenDART 고유번호 매핑 캐시를 강제로 새로 받습니다")
    args = ap.parse_args()

    t0 = datetime.now(KST)
    print(f"■ 국내주식 퀀트 데이터 수집 시작  {t0:%Y-%m-%d %H:%M:%S} KST")
    print("  출처: 금융위원회 공공데이터포털 OpenAPI (주식시세정보 · KRX상장종목정보 · 기업 재무정보)")
    print("        금융감독원 OpenDART 전자공시 (배당 · 금융업 재무제표)")
    print(f"  목표: KOSPI {args.kospi} + KOSDAQ {args.kosdaq} = {args.kospi + args.kosdaq}종목\n")

    stats = {"failed": [], "noFin": [], "nonKrw": [], "finError": [],
             "odNoCorp": [], "odDivError": [], "odFinError": [], "odFinFilled": []}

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
                      f"{'' if s.get('finYear') else ' [재무 없음 → OpenDART 보완 예정]'}")
    except ApiError as e:
        print(f"\n■ 수집 중단 — {e}", file=sys.stderr)
        return 2

    # 4) OpenDART: 배당 + 금융업 재무 보완
    od_ok = enrich_with_opendart(stocks, args.od_sleep, args.corp_cache,
                                 args.refresh_corp_cache, stats)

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
    no_fin_now = [s["name"] for s in stocks if not s.get("finYear")]
    div_count = sum(1 for s in stocks if s.get("divYield") is not None)
    unavailable = UNAVAILABLE_FIELDS if od_ok else UNAVAILABLE_FIELDS_NO_OPENDART
    if od_ok:
        unavailable_note = "52주 최고/최저·외국인 보유율은 제공 API에 없어 표시하지 않습니다."
        method_note = ("PER·PBR은 시세 기준일 시가총액을 최근 확정 사업연도(연결 우선, 없으면 별도) "
                       "당기순이익·자본총계로 나눠 계산했습니다. ROE=당기순이익/자본총계, "
                       "EPS·BPS는 상장주식수로 나눈 값입니다. 배당수익률은 OpenDART 사업보고서의 "
                       "주당 현금배당금(보통주) ÷ 현재가로 계산했고, 금융업 종목 재무제표는 "
                       "OpenDART 전자공시(연결 우선, 없으면 별도)로 보완했습니다.")
    else:
        unavailable_note = "배당수익률·주당배당금·52주 최고/최저·외국인 보유율은 제공 API에서 제공하지 않아 표시하지 않습니다."
        method_note = ("PER·PBR은 시세 기준일 시가총액을 최근 확정 사업연도(연결요약재무제표 우선) "
                       "당기순이익·자본총계로 나눠 계산했습니다. ROE=당기순이익/자본총계, "
                       "EPS·BPS는 상장주식수로 나눈 값입니다.")

    fields = ["code", "name", "market", "price", "prevClose", "change", "tradedAt",
              "marketCapEok", "marketValueHangeul", "tradeValueEok", "volume", "shares",
              "per", "pbr", "eps", "bps", "roe", "opMargin", "netMargin", "debtRatio",
              "finYear", "finStatement", "revenue", "opProfit", "netIncome",
              "totalAssets", "totalLiab", "totalEquity",
              "divYield", "dps", "divBasis", "high52", "low52", "range52Pos", "foreignRate",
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
            "noFinancials": no_fin_now,
            "opendartFinancials": stats["odFinFilled"],
            "nonKrwFinancials": stats["nonKrw"],
            "dividendCount": div_count,
            "dividendBasis": (f"OpenDART 사업보고서 (bsns_year {OPENDART_YEARS[0]} 우선, "
                              f"없으면 {OPENDART_YEARS[1]}) · 주당 현금배당금(보통주) ÷ 현재가") if od_ok else None,
            "opendartEnabled": bool(od_ok),
            "elapsedSec": round((t1 - t0).total_seconds(), 1),
            "currency": "KRW",
            "units": {"marketCapEok": "억원", "tradeValueEok": "억원", "price": "원",
                      "revenue": "억원", "opProfit": "억원", "netIncome": "억원",
                      "totalAssets": "억원", "totalLiab": "억원", "totalEquity": "억원",
                      "per": "배", "pbr": "배", "roe": "%", "divYield": "%", "dps": "원"},
            "fields": fields,
            "unavailableFields": unavailable,
            "unavailableNote": unavailable_note,
            "methodNote": method_note,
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
    print(f"■ 지표 확보: 재무 {with_fin} / PER {with_per} / PBR {with_pbr} / ROE {with_roe} / 배당 {div_count}")
    if od_ok:
        print(f"■ OpenDART 재무 보완 {len(stats['odFinFilled'])}종목: {', '.join(stats['odFinFilled']) or '-'}")
    if no_fin_now:
        print(f"■ 재무자료 없음 {len(no_fin_now)}종목: {', '.join(no_fin_now)}")
    if stats["nonKrw"]:
        print(f"■ 비원화 재무(비율 미계산) {len(stats['nonKrw'])}종목: {', '.join(stats['nonKrw'])}")
    if stats["finError"]:
        print(f"■ 재무 조회 오류 {len(stats['finError'])}종목: {', '.join(stats['finError'])}")
    if stats["odNoCorp"]:
        print(f"■ OpenDART 고유번호 없음 {len(stats['odNoCorp'])}종목: {', '.join(stats['odNoCorp'])}")
    if stats["odDivError"]:
        print(f"■ OpenDART 배당 조회 오류 {len(stats['odDivError'])}종목: {', '.join(stats['odDivError'])}")
    if stats["odFinError"]:
        print(f"■ OpenDART 재무 조회 오류 {len(stats['odFinError'])}종목: {', '.join(stats['odFinError'])}")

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
