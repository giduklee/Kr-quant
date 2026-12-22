#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
미국주식 SEC EDGAR 재무·실적 퀀트 데이터 수집기
================================================

U.S. SEC EDGAR 의 공개 XBRL API 만 사용해 미국 대형주 45종목의 10-K(연간) /
10-Q(분기) 재무·실적 지표를 모아 `downloads/us_quant_data.json` 한 파일로 저장합니다.
(야후 파이낸스·Stooq·Alpha Vantage 등 비상업용 주가 API, 웹 스크래핑은 사용하지 않습니다.)

사용 API
  1. https://www.sec.gov/files/company_tickers.json       — 티커 ↔ CIK 매핑
  2. https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json
     — SEC EDGAR companyfacts (us-gaap XBRL 태그: 10-K/10-Q 공시 값)

SEC Fair Access 규칙 준수
  - User-Agent 헤더에 앱 이름과 연락처를 명시합니다: `KrQuantScreener fulfill8888@gmail.com`
  - 요청 간격 0.2초 이상(초당 5회 이하)을 유지합니다.
  - companyfacts 응답은 로컬 캐시에 저장해 재실행 시 불필요한 재요청을 줄입니다.

수집 항목 (종목별)
  - 매출액(Revenue) / 전년 동기 대비 매출성장률(YoY %) / 최근 분기 매출
  - 영업이익(OperatingIncomeLoss) · 영업이익률(%)
  - 순이익(NetIncomeLoss) · 순이익률(%)
  - 자기자본(StockholdersEquity) · ROE(%)
  - 부채총계(Liabilities, 없으면 Assets−Equity / 부채 합계 / LongTermDebt 대체) · 부채비율(%)
  - 희석 EPS(EarningsPerShareDiluted)
  - 주당 현금배당(CommonStockDividendsPerShareDeclared / CashPaid, 없으면 null)
  - 최신 공시 양식(10-K/10-Q) · 기준일(end) · 공시일(filed) · 회계연도(fy, fp)
  - 펀더멘털 종합 점수(0~100점): ROE·영업이익률·순이익률·매출성장률·부채안정성 백분위 가중평균
  - 주가 시세(PER/PBR/배당수익률)는 포함하지 않습니다.

사용법
  python3 downloads/fetch_us_quant.py
  python3 downloads/fetch_us_quant.py --out downloads/us_quant_data.json
  python3 downloads/fetch_us_quant.py --inline-html downloads/kr-quant-app.html
  python3 downloads/fetch_us_quant.py --refresh-cache            # 캐시 무시하고 새로 받기
  python3 downloads/fetch_us_quant.py --tickers AAPL,MSFT,JPM    # 일부만 테스트

데이터 출처: U.S. SEC EDGAR (data.sec.gov companyfacts · 10-K/10-Q XBRL)
  - U.S. 정부 공개 데이터 · 무료 및 상업적 이용 가능
"""

import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

# 오래된 태그(예: 수년 전까지만 쓰인 XBRL 태그)를 잘못 채택하지 않도록 최신성 기준을 둔다.
_END_CUTOFF_DATE = (datetime.now(KST).date() - timedelta(days=900)).isoformat()
_DIV_CUTOFF_DATE = (datetime.now(KST).date() - timedelta(days=550)).isoformat()
END_CUTOFF = _END_CUTOFF_DATE        # 재무제표 항목: 약 2.5년 이내 기준일만 사용
DIV_END_CUTOFF = _DIV_CUTOFF_DATE    # 배당: 약 1.5년 이내 기준일만 사용

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
SEC_FILING_INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/{accn}-index.htm"
SEC_BROWSE_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik10}&type=&dateb=&owner=include&count=40"

USER_AGENT = "KrQuantScreener fulfill8888@gmail.com"
MIN_INTERVAL_SEC = 0.2          # 초당 5회 이하 (SEC Fair Access)

SOURCE_INFO = {
    "name": "U.S. SEC EDGAR (companyfacts XBRL · 10-K/10-Q)",
    "attribution": "데이터 출처: U.S. SEC EDGAR (data.sec.gov companyfacts · 10-K/10-Q)",
    "license": "U.S. SEC EDGAR 공개 데이터 · 무료/상업적 이용 가능 (SEC Fair Access 준수: 초당 5회 이하 · User-Agent 명시)",
    "datasets": [
        "SEC company_tickers.json (티커 ↔ CIK)",
        "SEC EDGAR companyfacts XBRL (us-gaap · 10-K/10-Q)",
    ],
    "endpoints": [
        SEC_TICKERS_URL,
        "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json",
    ],
    "note": "미국 상장기업 10-K/10-Q 공시 재무·실적 지표 전용입니다. 주가 시세(PER·PBR·배당수익률)는 포함하지 않습니다.",
}

# 수집 대상: 미국 대표 대형주 45종목 (티커, 섹터)
UNIVERSE = [
    ("AAPL", "정보기술"),
    ("MSFT", "정보기술"),
    ("NVDA", "정보기술"),
    ("AVGO", "정보기술"),
    ("ORCL", "정보기술"),
    ("CRM", "정보기술"),
    ("AMD", "정보기술"),
    ("ADBE", "정보기술"),
    ("CSCO", "정보기술"),
    ("INTC", "정보기술"),
    ("QCOM", "정보기술"),
    ("TXN", "정보기술"),
    ("IBM", "정보기술"),
    ("GOOGL", "커뮤니케이션"),
    ("META", "커뮤니케이션"),
    ("NFLX", "커뮤니케이션"),
    ("DIS", "커뮤니케이션"),
    ("AMZN", "임의소비재"),
    ("TSLA", "임의소비재"),
    ("HD", "임의소비재"),
    ("MCD", "임의소비재"),
    ("NKE", "임의소비재"),
    ("WMT", "필수소비재"),
    ("PG", "필수소비재"),
    ("COST", "필수소비재"),
    ("KO", "필수소비재"),
    ("PEP", "필수소비재"),
    ("BRK-B", "금융"),
    ("JPM", "금융"),
    ("V", "금융"),
    ("MA", "금융"),
    ("BAC", "금융"),
    ("GS", "금융"),
    ("MS", "금융"),
    ("LLY", "헬스케어"),
    ("UNH", "헬스케어"),
    ("JNJ", "헬스케어"),
    ("ABBV", "헬스케어"),
    ("MRK", "헬스케어"),
    ("PFE", "헬스케어"),
    ("TMO", "헬스케어"),
    ("XOM", "에너지"),
    ("CVX", "에너지"),
    ("CAT", "산업재"),
    ("HON", "산업재"),
]
FINANCIAL_SECTORS = {"금융"}

# 지주회사 재편 등으로 새 CIK 가 생겨 새 CIK 의 공시가 일부 기간만 있을 때,
# 전신(구 CIK)의 companyfacts 를 합쳐 기간을 이어 붙인다. (티커: 전신 CIK 10자리)
PREDECESSOR_CIKS = {
    "XOM": "0000034088",   # Exxon Mobil Corporation → ExxonMobil Holdings Corporation (2026 지주회사 재편)
}

# XBRL 태그 후보 (우선순위 순)
REVENUE_TAGS = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "InterestAndDividendIncomeOperating",
    "InterestIncomeExpenseNet",
    "RegulatedAndUnregulatedOperatingRevenue",
]
OP_INCOME_TAGS = ["OperatingIncomeLoss"]
NET_INCOME_TAGS = ["NetIncomeLoss", "ProfitLoss"]
EPS_TAGS = ["EarningsPerShareDiluted"]
EQUITY_TAGS = [
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
]
ASSET_TAGS = ["Assets"]
LIABILITY_TAGS = ["Liabilities"]
DIVIDEND_TAGS = [
    "CommonStockDividendsPerShareDeclared",
    "CommonStockDividendsPerShareCashPaid",
]

ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "20-F/A", "40-F")
QUARTER_FORMS = ("10-Q", "10-Q/A")
FILING_FORMS = ANNUAL_FORMS + QUARTER_FORMS

# 종합 점수 가중치 (0~100 백분위 가중평균)
SCORE_WEIGHTS = {
    "roe": 0.25,
    "opMargin": 0.20,
    "netMargin": 0.20,
    "revGrowth": 0.20,
    "debt": 0.15,
}
SCORE_LABELS = {
    "roe": "ROE",
    "opMargin": "영업이익률",
    "netMargin": "순이익률",
    "revGrowth": "매출성장률",
    "debt": "부채안정성",
}


# ────────────────────────────── HTTP ──────────────────────────────
class SecClient:
    def __init__(self, cache_dir, cache_max_age_hours=12.0, refresh=False, min_interval=MIN_INTERVAL_SEC):
        self.cache_dir = cache_dir
        self.cache_max_age = cache_max_age_hours * 3600.0
        self.refresh = refresh
        self.min_interval = max(MIN_INTERVAL_SEC, float(min_interval))
        self.last_request = 0.0
        os.makedirs(cache_dir, exist_ok=True)

    def _wait(self):
        gap = time.time() - self.last_request
        if gap < self.min_interval:
            time.sleep(self.min_interval - gap)
        self.last_request = time.time()

    def get_json(self, url, cache_name=None, use_cache=True):
        cache_path = os.path.join(self.cache_dir, cache_name) if cache_name else None
        if use_cache and cache_path and os.path.exists(cache_path):
            age = time.time() - os.path.getmtime(cache_path)
            if age <= self.cache_max_age:
                try:
                    with open(cache_path, "rb") as f:
                        return json.loads(f.read().decode("utf-8"))
                except Exception:
                    pass
        last_err = None
        for attempt in range(5):
            self._wait()
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip, deflate",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    raw = resp.read()
                    if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8"))
                if cache_path:
                    tmp = cache_path + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(raw)
                    os.replace(tmp, cache_path)
                return data
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code in (403, 429, 500, 502, 503, 504):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
            except Exception as e:  # 네트워크 일시 오류
                last_err = e
                time.sleep(1.0 * (attempt + 1))
        raise last_err


# ────────────────────────────── 날짜·XBRL 도우미 ──────────────────────────────
def _d(s):
    y, m, d = s.split("-")
    return date(int(y), int(m), int(d))


def days_between(a, b):
    return (_d(b) - _d(a)).days


def duration(e):
    if "start" not in e or not e.get("start"):
        return None
    try:
        return days_between(e["start"], e["end"])
    except Exception:
        return None


def is_form(e, prefixes):
    return str(e.get("form") or "").startswith(prefixes)


class Facts:
    def __init__(self, payload):
        facts = payload.get("facts") or {}
        self.gaap = facts.get("us-gaap") or {}
        self.dei = facts.get("dei") or {}
        self.entity_name = payload.get("entityName")
        self.cik = payload.get("cik")

    def entries(self, tag, unit, namespace="us-gaap"):
        src = self.gaap if namespace == "us-gaap" else self.dei
        f = src.get(tag)
        if not f:
            return []
        return f.get("units", {}).get(unit) or []


def dedupe_by_end(entries):
    """같은 end 날짜(기간/시점) 항목이 여러 공시에 중복되면 가장 나중에 제출된 것을 쓴다."""
    by_end = {}
    for e in entries:
        end = e.get("end")
        if not end:
            continue
        cur = by_end.get(end)
        if cur is None or (e.get("filed") or "") >= (cur.get("filed") or ""):
            by_end[end] = e
    return [by_end[k] for k in sorted(by_end)]


def find_prior(entries, latest_end):
    """전년 동기(약 365일 전) 항목을 찾는다."""
    cands = [e for e in entries if 330 <= days_between(e["end"], latest_end) <= 400]
    if not cands:
        return None
    cands.sort(key=lambda e: (e["end"], e.get("filed") or ""))
    return cands[-1]


def duration_entries(facts, tag, unit, forms, min_days, max_days, fp=None):
    out = []
    for e in facts.entries(tag, unit):
        if "start" not in e or not e.get("start"):
            continue
        if (e.get("end") or "") < END_CUTOFF:
            continue
        d = duration(e)
        if d is None or not (min_days <= d <= max_days):
            continue
        if not is_form(e, forms):
            continue
        if fp and e.get("fp") != fp:
            continue
        out.append(e)
    return out


def pick_concept(facts, tags, unit, forms, min_days, max_days, fp=None):
    """후보 태그 중 가장 최근 기간까지 데이터가 있는 태그를 고르고 (태그, 항목목록) 반환."""
    best = None
    for prio, tag in enumerate(tags):
        arr = dedupe_by_end(duration_entries(facts, tag, unit, forms, min_days, max_days, fp))
        if not arr:
            continue
        latest_end = arr[-1]["end"]
        if best is None or latest_end > best[1] or (latest_end == best[1] and prio < best[2]):
            best = (tag, latest_end, prio, arr)
    if not best:
        return None, []
    return best[0], best[3]


def pick_instant(facts, tags, unit="USD"):
    """시점(instant) 태그 중 가장 최근 기준일의 (태그, 항목목록) 반환."""
    best = None
    for prio, tag in enumerate(tags):
        arr = []
        for e in facts.entries(tag, unit):
            if e.get("start"):
                continue
            if not e.get("end") or not is_form(e, FILING_FORMS):
                continue
            if e["end"] < END_CUTOFF:
                continue
            arr.append(e)
        arr = dedupe_by_end(arr)
        if not arr:
            continue
        latest_end = arr[-1]["end"]
        if best is None or latest_end > best[1] or (latest_end == best[1] and prio < best[2]):
            best = (tag, latest_end, prio, arr)
    if not best:
        return None, []
    return best[0], best[3]


def value_at(entries, end):
    for e in entries:
        if e.get("end") == end:
            return e
    return None


def latest_of(entries):
    if not entries:
        return None
    return max(entries, key=lambda e: (e.get("end") or "", e.get("filed") or ""))


# ────────────────────────────── TTM / 연간·분기 구성 ──────────────────────────────
YTD_WINDOWS = {
    "Q1": (70, 110, None),      # Q1 자체가 3개월 누적
    "Q2": (140, 220, 70),
    "Q3": (230, 310, 140),
}


def build_series(facts, tags, unit):
    """
    연간(10-K)과 최신 분기(10-Q)를 뽑고, 최신 분기가 연간보다 최신이면
    '최근 회계연도 + 당기 YTD − 전년 동기 YTD' 로 TTM 을 구성한다.
    반환: dict(annual=..., annual_prev=..., quarter=..., ttm=..., ttm_prev=..., tag=..., basis=...)
    """
    ann_tag, ann = pick_concept(facts, tags, unit, ANNUAL_FORMS, 300, 400, fp="FY")
    result = {
        "tag": ann_tag, "annual": None, "annual_prev": None,
        "quarter": None, "quarter_prev": None,
        "ttm": None, "ttm_prev": None, "ttm_kind": None, "period_end": None,
    }
    if ann:
        result["annual"] = ann[-1]
        result["annual_prev"] = find_prior(ann, ann[-1]["end"])

    q_tag, q = pick_concept(facts, tags, unit, QUARTER_FORMS, 70, 110)
    if q:
        latest_q = q[-1]
        result["quarter"] = latest_q
        result["quarter_prev"] = find_prior(q, latest_q["end"])
        if not result["tag"]:
            result["tag"] = q_tag
        # 최신 분기(10-Q)가 최신 연간(10-K)보다 최신이면 TTM 구성 시도
        annual = result["annual"]
        if annual and latest_q["end"] > annual["end"]:
            fp = latest_q.get("fp")
            win = YTD_WINDOWS.get(fp)
            if win:
                lo, hi, _ = win
                tag_for_ytd = q_tag or ann_tag
                ytd_entries = dedupe_by_end(duration_entries(facts, tag_for_ytd, unit, QUARTER_FORMS, lo, hi))
                cur = value_at(ytd_entries, latest_q["end"])
                prev = find_prior(ytd_entries, latest_q["end"]) if cur else None
                if cur and prev:
                    result["ttm"] = {"val": annual["val"] + cur["val"] - prev["val"],
                                     "end": latest_q["end"], "method": f"{fp} YTD ({latest_q['end']})"}
                    result["ttm_kind"] = fp
                    result["period_end"] = latest_q["end"]
                    prev_ann = result["annual_prev"]
                    if prev_ann:
                        prev_ytd = find_prior(ytd_entries, prev["end"])
                        if prev_ytd:
                            result["ttm_prev"] = {"val": prev_ann["val"] + prev["val"] - prev_ytd["val"],
                                                  "end": prev["end"]}
                        else:
                            result["ttm_prev"] = {"val": prev_ann["val"], "end": prev_ann["end"]}
    if result["ttm"] is None and ann:
        result["period_end"] = ann[-1]["end"]
    return result


def primary_value(series):
    """TTM 이 있으면 TTM, 없으면 최근 연간 값을 (값, 전년 동기, 기준종류, 기준일)로 반환."""
    if series["ttm"] is not None:
        cur = series["ttm"]["val"]
        prev = series["ttm_prev"]["val"] if series["ttm_prev"] else None
        return cur, prev, "ttm", series["ttm"]["end"]
    if series["annual"] is not None:
        cur = series["annual"]["val"]
        prev = series["annual_prev"]["val"] if series["annual_prev"] else None
        return cur, prev, "annual", series["annual"]["end"]
    return None, None, None, None


def dividend_info(facts):
    """주당 현금배당(연간/분기/TTM). 오래되거나 0 이하면 None."""
    series = build_series(facts, DIVIDEND_TAGS, "USD/shares")
    val, _prev, kind, end = primary_value(series)
    q = series.get("quarter")
    # 연간 값이 최신 분기 값과 같은 경우(예: Visa — 연간 기간에 분기 배당액을 그대로 태깅)
    # → 연간 배당은 최신 분기 배당 × 4 로 환산한다.
    if kind == "annual" and q and val and q.get("val") and abs(val - q["val"]) < 0.005 and end and q.get("end") and days_between(q["end"], end) <= 400:
        annualized = round(float(q["val"]) * 4, 4)
        return annualized, f"최신 분기 배당 ${q['val']} × 4 (연환산 · {q['end']} 기준)"
    if val is not None and end is not None:
        if end < DIV_END_CUTOFF or val <= 0:
            return None, None
        if kind == "ttm":
            basis = f"최근 4개 분기 누적(TTM) · {end} 기준"
        else:
            e = series["annual"]
            basis = f"최근 회계연도 (FY{e.get('fy') or end[:4]}, {end})"
        return round(float(val), 4), basis
    # 기간(start) 없이 지급일(end)만 태깅된 배당(디즈니 등): 최근 1년 지급액 합계
    for tag in DIVIDEND_TAGS:
        arr = [e for e in facts.entries(tag, "USD/shares")
               if "start" not in e and is_form(e, FILING_FORMS) and (e.get("end") or "") >= END_CUTOFF]
        arr = dedupe_by_end(arr)
        if not arr:
            continue
        latest_end = arr[-1]["end"]
        if latest_end < DIV_END_CUTOFF:
            continue
        recent = [e for e in arr if days_between(e["end"], latest_end) <= 340]
        total = sum(e["val"] for e in recent)
        if total > 0:
            return round(float(total), 4), f"최근 1년 지급 배당 합계 ({recent[0]['end']} ~ {latest_end})"
    return None, None


def pct(a, b):
    """(a - b) / |b| * 100 (b가 0이면 None)"""
    if a is None or b is None or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return None
    if b == 0:
        return None
    return (a - b) / abs(b) * 100.0


def round_or_none(v, nd=2):
    if v is None or not isinstance(v, (int, float)):
        return None
    r = round(float(v), nd)
    return r


def money_big(v):
    """큰 금액을 사람이 읽기 쉬운 문자열로 (로그용)."""
    if v is None:
        return "–"
    a = abs(v)
    if a >= 1e12:
        return f"${v / 1e12:.2f}T"
    if a >= 1e9:
        return f"${v / 1e9:.1f}B"
    if a >= 1e6:
        return f"${v / 1e6:.0f}M"
    return f"${v:,.0f}"


# ────────────────────────────── 종목별 추출 ──────────────────────────────
def filing_url(cik10, accn):
    """SEC EDGAR 공시 원문 인덱스 URL. accn 앞 10자리가 제출인 CIK이므로 그것을 우선 사용한다."""
    if not accn:
        return None
    accn_cik = accn.split("-")[0]
    cik_int = int(accn_cik) if accn_cik.isdigit() and len(accn_cik) == 10 else int(cik10)
    return SEC_FILING_INDEX_URL.format(cik_int=cik_int, accn_nodash=accn.replace("-", ""), accn=accn)


def extract_stock(ticker, sector, cik, facts_payload, predecessor=None):
    F = Facts(facts_payload)
    cik10 = f"{int(cik):010d}"
    name = F.entity_name or ticker
    is_financial = sector in FINANCIAL_SECTORS

    # 1) 손익 항목 (연간 / 최신 분기 / TTM)
    rev = build_series(F, REVENUE_TAGS, "USD")
    opi = build_series(F, OP_INCOME_TAGS, "USD")
    ni = build_series(F, NET_INCOME_TAGS, "USD")
    eps = build_series(F, EPS_TAGS, "USD/shares")

    rev_val, rev_prev, rev_kind, rev_end = primary_value(rev)
    opi_val, opi_prev, _, opi_end = primary_value(opi)
    ni_val, ni_prev, _, ni_end = primary_value(ni)
    eps_val, eps_prev, _, eps_end = primary_value(eps)

    # 기준 기간: 매출 기준 종류 사용 (없으면 순이익)
    period_kind = rev_kind
    period_end = rev_end
    basis_notes = []

    # TTM 성장률이 최신 분기 YoY와 크게 어긋나면(스핀오프·중단영업 재작성 등으로 연간과 분기 기준이 다름)
    # 최근 회계연도(10-K) 기준으로 되돌린다.
    if period_kind == "ttm" and rev["quarter"] is not None and rev["quarter_prev"] is not None and rev["annual"] is not None:
        q_yoy = pct(rev["quarter"]["val"], rev["quarter_prev"]["val"])
        ttm_yoy = pct(rev_val, rev_prev)
        if q_yoy is not None and ttm_yoy is not None and abs(ttm_yoy - q_yoy) > 25:
            period_kind = "annual"
            period_end = rev["annual"]["end"]
            rev_val = rev["annual"]["val"]
            rev_prev = rev["annual_prev"]["val"] if rev["annual_prev"] else None
            opi_val = opi["annual"]["val"] if opi["annual"] else None
            ni_val = ni["annual"]["val"] if ni["annual"] else None
            ni_prev = ni["annual_prev"]["val"] if ni["annual_prev"] else None
            eps_val = eps["annual"]["val"] if eps["annual"] else None
            basis_notes.append("최신 분기(10-Q)와 최근 회계연도(10-K)의 기준이 달라(스핀오프·중단영업 재작성 등) 최근 회계연도 기준으로 표시")
    if period_kind is None and ni["annual"] is not None:
        period_kind = "annual"
        period_end = ni["annual"]["end"]
        rev_val, rev_prev = None, None

    # 기간이 서로 다른 항목(예: 영업이익 TTM 실패)은 연간 값으로 대체하고 표시에 basisNote
    if period_kind == "ttm":
        if opi_val is not None and opi_end != period_end:
            if opi["annual"] is not None:
                opi_val = opi["annual"]["val"]
                basis_notes.append("영업이익은 최근 회계연도 기준")
        if ni_val is not None and ni_end != period_end:
            if ni["annual"] is not None:
                ni_val = ni["annual"]["val"]
                ni_prev = ni["annual_prev"]["val"] if ni["annual_prev"] else None
                basis_notes.append("순이익은 최근 회계연도 기준")
        if eps_val is not None and eps_end != period_end:
            if eps["annual"] is not None:
                eps_val = eps["annual"]["val"]
                basis_notes.append("EPS는 최근 회계연도 기준")
    if predecessor:
        basis_notes.append(
            f"지주회사 재편으로 새 CIK({cik10})의 최근 10-Q와 전신 CIK({predecessor['cik']}, {predecessor['name']})의 10-K/10-Q 를 합쳐 계산"
        )

    annual = None
    if rev["annual"] or ni["annual"]:
        ann = rev["annual"] or ni["annual"]
        ann_eps = eps["annual"]
        ann_rev_prev = rev["annual_prev"]
        annual = {
            "fy": ann.get("fy"),
            "end": ann.get("end"),
            "filed": ann.get("filed"),
            "form": ann.get("form"),
            "revenue": round_or_none(rev["annual"]["val"], 0) if rev["annual"] else None,
            "revenueYoY": round_or_none(pct(rev["annual"]["val"], ann_rev_prev["val"]) if (rev["annual"] and ann_rev_prev) else None, 2),
            "operatingIncome": round_or_none(opi["annual"]["val"], 0) if opi["annual"] else None,
            "netIncome": round_or_none(ni["annual"]["val"], 0) if ni["annual"] else None,
            "epsDiluted": round_or_none(ann_eps["val"], 2) if ann_eps else None,
        }

    # 2) 최신 분기(10-Q)
    q = rev["quarter"] or ni["quarter"]
    quarter = None
    if q:
        q_rev = value_at(rev["quarter"] and [rev["quarter"]] or [], q["end"])
        # build_series 의 quarter_prev 는 각 시리즈의 최신 분기 기준
        q_ni = ni["quarter"] if (ni["quarter"] and ni["quarter"]["end"] == q["end"]) else None
        q_opi = opi["quarter"] if (opi["quarter"] and opi["quarter"]["end"] == q["end"]) else None
        q_eps = eps["quarter"] if (eps["quarter"] and eps["quarter"]["end"] == q["end"]) else None
        q_rev_e = rev["quarter"] if (rev["quarter"] and rev["quarter"]["end"] == q["end"]) else None
        q_rev_prev = rev["quarter_prev"] if q_rev_e else None
        quarter = {
            "end": q["end"],
            "fy": q.get("fy"),
            "fp": q.get("fp"),
            "form": q.get("form"),
            "filed": q.get("filed"),
            "revenue": round_or_none(q_rev_e["val"], 0) if q_rev_e else None,
            "revenueYoY": round_or_none(pct(q_rev_e["val"], q_rev_prev["val"]) if (q_rev_e and q_rev_prev) else None, 2),
            "operatingIncome": round_or_none(q_opi["val"], 0) if q_opi else None,
            "netIncome": round_or_none(q_ni["val"], 0) if q_ni else None,
            "epsDiluted": round_or_none(q_eps["val"], 2) if q_eps else None,
        }

    ttm = None
    if period_kind == "ttm":
        ttm = {
            "end": period_end,
            "revenue": round_or_none(rev_val, 0),
            "revenueYoY": round_or_none(pct(rev_val, rev_prev), 2),
            "operatingIncome": round_or_none(opi_val, 0) if opi_end == period_end else None,
            "netIncome": round_or_none(ni_val, 0) if ni_end == period_end else None,
            "epsDiluted": round_or_none(eps_val, 2) if eps_end == period_end else None,
        }

    # 3) 재무상태: 자기자본 · 부채 · 자산
    _, eq_arr = pick_instant(F, EQUITY_TAGS, "USD")
    _, asset_arr = pick_instant(F, ASSET_TAGS, "USD")
    _, liab_arr = pick_instant(F, LIABILITY_TAGS, "USD")

    bal_end = None
    for arr in (eq_arr, asset_arr, liab_arr):
        if arr and (bal_end is None or arr[-1]["end"] > bal_end):
            bal_end = arr[-1]["end"]

    def inst_val(arr, end):
        if not arr:
            return None
        e = value_at(arr, end) if end else None
        if e is None:
            e = arr[-1]
        return e

    eq_e = inst_val(eq_arr, bal_end)
    asset_e = inst_val(asset_arr, bal_end)
    liab_e = inst_val(liab_arr, bal_end)

    equity = round_or_none(eq_e["val"], 0) if eq_e else None
    assets = round_or_none(asset_e["val"], 0) if asset_e else None
    equity_end = eq_e["end"] if eq_e else None
    if equity_end:
        bal_end = equity_end if not liab_e or liab_e["end"] == equity_end else max(bal_end or equity_end, equity_end)

    liabilities = round_or_none(liab_e["val"], 0) if liab_e else None
    liabilities_basis = "Liabilities (부채총계)" if liab_e else None
    if liabilities is None and assets is not None and equity is not None:
        liabilities = round_or_none(assets - equity, 0)
        liabilities_basis = "Assets − StockholdersEquity (계산)"
    if liabilities is None:
        # LiabilitiesCurrent + LiabilitiesNoncurrent 합계 대체
        _, lc_arr = pick_instant(F, ["LiabilitiesCurrent"], "USD")
        _, lnc_arr = pick_instant(F, ["LiabilitiesNoncurrent"], "USD")
        lc = inst_val(lc_arr, bal_end)
        lnc = inst_val(lnc_arr, bal_end)
        if lc and lnc and lc["end"] == lnc["end"]:
            liabilities = round_or_none(lc["val"] + lnc["val"], 0)
            liabilities_basis = "LiabilitiesCurrent + LiabilitiesNoncurrent (계산)"
    if liabilities is None:
        _, ltd_arr = pick_instant(F, ["LongTermDebt", "LongTermDebtNoncurrent"], "USD")
        ltd = inst_val(ltd_arr, bal_end)
        if ltd:
            liabilities = round_or_none(ltd["val"], 0)
            liabilities_basis = "LongTermDebt (장기차입금)"
    if liabilities is not None and not is_financial and liabilities_basis is None:
        liabilities_basis = "계산"

    debt_ratio = None
    if liabilities is not None and equity is not None and equity > 0:
        debt_ratio = round((liabilities / equity) * 100.0, 2)

    roe = None
    if ni_val is not None and equity is not None and equity > 0:
        roe = round((ni_val / equity) * 100.0, 2)

    op_margin = None
    if opi_val is not None and rev_val is not None and rev_val > 0:
        op_margin = round((opi_val / rev_val) * 100.0, 2)

    net_margin = None
    if ni_val is not None and rev_val is not None and rev_val > 0:
        net_margin = round((ni_val / rev_val) * 100.0, 2)

    rev_growth = None
    if rev_val is not None and rev_prev is not None:
        rev_growth = round(pct(rev_val, rev_prev), 2)

    # 4) 주당 현금배당 (연간/분기/TTM 구성; 최근 1.5년 내 기준일만)
    dps, dps_basis = dividend_info(F)

    # 5) 최신 공시 정보: 주요 재무 항목 항목 중 최신 (공시일, 기준일) 항목에서 추출
    #    (dei 주식수 항목은 기준일이 공시 직전일로 잡혀 회계 기준일과 달라 제외)
    def max_filed(entries):
        best = None
        for e in entries:
            if not is_form(e, FILING_FORMS) or not e.get("filed"):
                continue
            if (e.get("end") or "") < END_CUTOFF:
                continue
            if best is None or (e["filed"], e.get("end") or "") > (best["filed"], best.get("end") or ""):
                best = e
        return best

    cand_pool = []
    for tag in REVENUE_TAGS + ["OperatingIncomeLoss"] + NET_INCOME_TAGS:
        cand_pool += F.entries(tag, "USD")
    for tag in EQUITY_TAGS + ASSET_TAGS + LIABILITY_TAGS:
        cand_pool += F.entries(tag, "USD")
    latest_filing_entry = max_filed(cand_pool)

    latest_filing = None
    if latest_filing_entry:
        accn = latest_filing_entry.get("accn")
        latest_filing = {
            "form": latest_filing_entry.get("form"),
            "filed": latest_filing_entry.get("filed"),
            "end": latest_filing_entry.get("end"),
            "fy": latest_filing_entry.get("fy"),
            "fp": latest_filing_entry.get("fp"),
            "accn": accn,
            "url": filing_url(cik10, accn),
        }

    annual_filing = None
    if rev["annual"]:
        a = rev["annual"]
        annual_filing = {
            "form": a.get("form"), "filed": a.get("filed"), "end": a.get("end"),
            "fy": a.get("fy"), "fp": a.get("fp"), "accn": a.get("accn"),
            "url": filing_url(cik10, a.get("accn")),
        }
    elif ni["annual"]:
        a = ni["annual"]
        annual_filing = {
            "form": a.get("form"), "filed": a.get("filed"), "end": a.get("end"),
            "fy": a.get("fy"), "fp": a.get("fp"), "accn": a.get("accn"),
            "url": filing_url(cik10, a.get("accn")),
        }

    # 기준 설명 문구
    if period_kind == "ttm":
        qfp = rev.get("ttm_kind") or (quarter or {}).get("fp") or ""
        period_basis = f"TTM ({period_end} 기준 · 최근 회계연도 + {qfp} 누적 − 전년 동기 누적)"
    elif period_kind == "annual" and rev["annual"]:
        period_basis = f"FY{rev['annual'].get('fy') or str(rev['annual']['end'])[:4]} ({rev['annual']['end']} 기준)"
    elif period_kind == "annual" and ni["annual"]:
        period_basis = f"FY{ni['annual'].get('fy') or str(ni['annual']['end'])[:4]} ({ni['annual']['end']} 기준)"
    else:
        period_basis = None

    stock = {
        "ticker": ticker,
        "cik": cik10,
        "name": name,
        "sector": sector,
        "isFinancial": is_financial,
        "periodKind": period_kind,
        "periodEnd": period_end,
        "periodBasis": period_basis,
        "basisNotes": basis_notes,
        "fy": (rev["annual"] or ni["annual"] or {}).get("fy"),
        "revenue": round_or_none(rev_val, 0),
        "revenuePrev": round_or_none(rev_prev, 0),
        "revenueGrowth": rev_growth,
        "operatingIncome": round_or_none(opi_val, 0),
        "opMargin": op_margin,
        "netIncome": round_or_none(ni_val, 0),
        "netMargin": net_margin,
        "equity": equity,
        "equityEnd": equity_end,
        "liabilities": liabilities,
        "liabilitiesBasis": liabilities_basis,
        "assets": assets,
        "debtRatio": debt_ratio,
        "roe": roe,
        "epsDiluted": round_or_none(eps_val, 2),
        "dps": dps,
        "dpsBasis": dps_basis,
        "annual": annual,
        "quarter": quarter,
        "ttm": ttm,
        "latestFiling": latest_filing,
        "annualFiling": annual_filing,
        "filingUrl": (latest_filing or {}).get("url"),
        "edgarUrl": SEC_BROWSE_URL.format(cik10=cik10),
        "predecessorCik": predecessor["cik"] if predecessor else None,
    }
    return stock


# ────────────────────────────── 점수 계산 ──────────────────────────────
def pct_rank(values, v):
    n = len(values)
    if n == 0 or v is None:
        return None
    if n == 1:
        return 50.0
    below = sum(1 for x in values if x < v)
    same = sum(1 for x in values if x == v)
    return (below + same / 2.0 - 0.5) / (n - 1) * 100.0


def compute_scores(stocks):
    metric = {
        "roe": lambda s: s.get("roe") if (not s.get("isFinancial") or True) else None,
        "opMargin": lambda s: s.get("opMargin"),
        "netMargin": lambda s: s.get("netMargin"),
        "revGrowth": lambda s: s.get("revenueGrowth"),
        "debt": lambda s: s.get("debtRatio") if (not s.get("isFinancial") and s.get("debtRatio") is not None) else None,
    }
    dists = {}
    for key, fn in metric.items():
        vals = [fn(s) for s in stocks if isinstance(fn(s), (int, float))]
        dists[key] = sorted(vals)

    for s in stocks:
        parts = {}
        for key, fn in metric.items():
            v = fn(s)
            if not isinstance(v, (int, float)):
                parts[key] = None
                continue
            if key == "debt":
                # 부채비율은 낮을수록 안정 → 역백분위
                parts[key] = round(100.0 - pct_rank(dists[key], v), 1)
            else:
                parts[key] = round(pct_rank(dists[key], v), 1)
        tot, wsum = 0.0, 0.0
        for key, w in SCORE_WEIGHTS.items():
            if parts.get(key) is not None:
                tot += parts[key] * w
                wsum += w
        s["parts"] = parts
        s["coverage"] = round(wsum, 2)
        s["score"] = round(tot / wsum, 1) if wsum > 0 else None

    ranked = sorted(stocks, key=lambda s: (s.get("score") is None, -(s.get("score") or -1)))
    for i, s in enumerate(ranked):
        s["rank"] = i + 1 if s.get("score") is not None else None
    return stocks


def _merge_us_gaap(main_payload, pred_payload):
    """새 CIK(주)와 전신 CIK 의 us-gaap facts 를 태그·단위별로 합친다 (정확히 같은 항목은 한 번만)."""
    merged = {"cik": main_payload.get("cik"), "entityName": main_payload.get("entityName"), "facts": {"us-gaap": {}}}
    sources = [pred_payload.get("facts", {}).get("us-gaap", {}), main_payload.get("facts", {}).get("us-gaap", {})]
    for src in sources:
        for tag, f in src.items():
            tgt = merged["facts"]["us-gaap"].setdefault(tag, {"units": {}})
            for unit, arr in (f.get("units") or {}).items():
                tgt["units"].setdefault(unit, []).extend(arr)
    for f in merged["facts"]["us-gaap"].values():
        for unit, arr in f["units"].items():
            seen, ded = set(), []
            for e in arr:
                k = (e.get("accn"), e.get("start"), e.get("end"), e.get("val"), e.get("form"))
                if k in seen:
                    continue
                seen.add(k)
                ded.append(e)
            f["units"][unit] = ded
    return merged


# ────────────────────────────── 인라인 HTML 주입 ──────────────────────────────
US_INLINE_START = "<!-- US_QUANT_DATA_START -->"
US_INLINE_END = "<!-- US_QUANT_DATA_END -->"


def inline_html(path, payload):
    """앱 HTML의 US_QUANT_DATA_START/END 사이 <script id="us-quant-data"> 안에 데이터를 심는다."""
    with open(path, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    pattern = re.compile(
        r'(<!-- US_QUANT_DATA_START -->\s*<script id="us-quant-data" type="application/json">)(.*?)(</script>\s*<!-- US_QUANT_DATA_END -->)',
        re.S,
    )
    new, n = pattern.subn(lambda m: m.group(1) + blob + m.group(3), html, count=1)
    if not n:
        print(f"  ! {path} 에서 미국주식 내장 데이터 위치(US_QUANT_DATA_START/END)를 찾지 못했습니다", file=sys.stderr)
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"■ 앱 내장 미국주식 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True


# ────────────────────────────── 메인 ──────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="미국주식 SEC EDGAR 재무·실적 퀀트 데이터 수집기")
    ap.add_argument("--out", default="downloads/us_quant_data.json", help="저장할 JSON 경로")
    ap.add_argument("--inline-html", default=None, help="내장 데이터를 함께 갱신할 앱 HTML 경로")
    ap.add_argument("--cache-dir", default=None, help="companyfacts 캐시 디렉터리")
    ap.add_argument("--cache-max-age-hours", type=float, default=12.0, help="캐시 유효 시간(시간)")
    ap.add_argument("--refresh-cache", action="store_true", help="캐시를 무시하고 다시 받기")
    ap.add_argument("--min-interval", type=float, default=MIN_INTERVAL_SEC, help="요청 최소 간격(초, 0.2 이상)")
    ap.add_argument("--tickers", default=None, help="쉼표로 구분한 일부 티커만 테스트 수집")
    args = ap.parse_args()

    started = time.time()
    now = datetime.now(KST)
    here = os.path.dirname(os.path.abspath(__file__))
    cache_dir = args.cache_dir or os.path.join(here, ".us_sec_cache")
    client = SecClient(cache_dir, args.cache_max_age_hours, args.refresh_cache, args.min_interval)

    print("[SEC EDGAR] 미국주식 재무·실적 데이터 수집 시작")
    print(f"  · User-Agent: {USER_AGENT}  (요청 간격 ≥ {client.min_interval:.2f}s)")

    universe = UNIVERSE
    if args.tickers:
        want = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
        known = {t: sec for t, sec in UNIVERSE}
        universe = [(t, known.get(t, "기타")) for t in want]

    # 1) 티커 → CIK 매핑
    tickers_raw = client.get_json(SEC_TICKERS_URL, cache_name="company_tickers.json", use_cache=not args.refresh_cache)
    ticker_map = {}
    for v in tickers_raw.values():
        tk = str(v.get("ticker") or "").upper()
        if tk:
            ticker_map[tk] = v

    stocks = []
    failed = []
    missing_tickers = []
    for i, (ticker, sector) in enumerate(universe):
        info = ticker_map.get(ticker.upper())
        if not info:
            missing_tickers.append(ticker)
            print(f"  [{i + 1}/{len(universe)}] {ticker}: company_tickers.json 에 없음 → 건너뜀")
            continue
        cik = int(info["cik_str"])
        cik10 = f"{cik:010d}"
        url = SEC_FACTS_URL.format(cik10=cik10)
        try:
            payload = client.get_json(url, cache_name=f"CIK{cik10}.json", use_cache=not args.refresh_cache)
        except Exception as e:
            failed.append({"ticker": ticker, "cik": cik10, "reason": f"{type(e).__name__}: {e}"})
            print(f"  [{i + 1}/{len(universe)}] {ticker}: companyfacts 실패 ({type(e).__name__}: {e})")
            continue
        try:
            pred_info = None
            pred_cik = PREDECESSOR_CIKS.get(ticker)
            if pred_cik and pred_cik != cik10:
                try:
                    pred_url = SEC_FACTS_URL.format(cik10=pred_cik)
                    pred_payload = client.get_json(pred_url, cache_name=f"CIK{pred_cik}.json", use_cache=not args.refresh_cache)
                    pred_info = {"cik": pred_cik, "name": pred_payload.get("entityName") or pred_cik}
                    payload = _merge_us_gaap(payload, pred_payload)
                except Exception as e:
                    print(f"  ! {ticker}: 전신 CIK {pred_cik} 공시를 합치지 못했습니다 ({type(e).__name__}: {e})")
            stock = extract_stock(ticker, sector, cik, payload, predecessor=pred_info)
        except Exception as e:
            failed.append({"ticker": ticker, "cik": cik10, "reason": f"extract {type(e).__name__}: {e}"})
            print(f"  [{i + 1}/{len(universe)}] {ticker}: 추출 실패 ({type(e).__name__}: {e})")
            continue
        stocks.append(stock)
        lf = stock.get("latestFiling") or {}
        print(
            f"  [{i + 1}/{len(universe)}] {ticker:5s} {stock['name'][:28]:28s} "
            f"매출 {money_big(stock.get('revenue')):>9s} ROE {stock.get('roe')} "
            f"영업이익률 {stock.get('opMargin')} 성장 {stock.get('revenueGrowth')} "
            f"배당 {stock.get('dps')} 공시 {lf.get('form')} {lf.get('filed')}"
        )

    compute_scores(stocks)
    stocks.sort(key=lambda s: (s.get("rank") is None, s.get("rank") or 9999))

    filing_dates = [s["latestFiling"]["filed"] for s in stocks if s.get("latestFiling") and s["latestFiling"].get("filed")]
    filing_ends = [s["latestFiling"]["end"] for s in stocks if s.get("latestFiling") and s["latestFiling"].get("end")]

    def avg(key):
        vals = [s[key] for s in stocks if isinstance(s.get(key), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else None

    by_sector = {}
    for s in stocks:
        by_sector[s["sector"]] = by_sector.get(s["sector"], 0) + 1
    dividend_count = sum(1 for s in stocks if isinstance(s.get("dps"), (int, float)) and s["dps"] > 0)
    missing_metrics = {
        "opMargin": [s["ticker"] for s in stocks if s.get("opMargin") is None],
        "roe": [s["ticker"] for s in stocks if s.get("roe") is None],
        "revenue": [s["ticker"] for s in stocks if s.get("revenue") is None],
        "revenueGrowth": [s["ticker"] for s in stocks if s.get("revenueGrowth") is None],
        "debtRatio": [s["ticker"] for s in stocks if s.get("debtRatio") is None],
        "epsDiluted": [s["ticker"] for s in stocks if s.get("epsDiluted") is None],
    }

    payload = {
        "meta": {
            "title": "미국주식 SEC EDGAR 재무·실적 퀀트 데이터",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "requestedCount": len(universe),
            "count": len(stocks),
            "latestFilingDate": max(filing_dates) if filing_dates else None,
            "latestFilingEnd": max(filing_ends) if filing_ends else None,
            "avgRoe": avg("roe"),
            "avgOpMargin": avg("opMargin"),
            "dividendCount": dividend_count,
            "bySector": by_sector,
            "failed": failed,
            "skipped": missing_tickers,
            "missingMetrics": missing_metrics,
            "elapsedSec": round(time.time() - started, 1),
            "currency": "USD",
            "units": {
                "revenue": "USD", "operatingIncome": "USD", "netIncome": "USD",
                "equity": "USD", "liabilities": "USD", "assets": "USD",
                "epsDiluted": "USD/share", "dps": "USD/share",
                "roe": "%", "opMargin": "%", "netMargin": "%", "revenueGrowth": "%", "debtRatio": "%",
            },
            "fields": [
                "ticker", "name", "sector", "score", "rank", "parts", "isFinancial",
                "periodKind", "periodEnd", "periodBasis", "fy",
                "revenue", "revenueGrowth", "operatingIncome", "opMargin",
                "netIncome", "netMargin", "equity", "liabilities", "debtRatio",
                "roe", "epsDiluted", "dps", "annual", "quarter", "ttm",
                "latestFiling", "annualFiling", "filingUrl", "edgarUrl",
            ],
            "scoreWeights": SCORE_WEIGHTS,
            "scoreLabels": SCORE_LABELS,
            "methodNote": (
                "미국증권거래위원회(SEC) EDGAR companyfacts XBRL의 10-K(연간)·10-Q(분기) 공시 값을 사용했습니다. "
                "최신 10-Q가 최신 10-K보다 최근이면 '최근 회계연도 + 당기 누적(YTD) − 전년 동기 누적'으로 TTM을 구성합니다. "
                "매출성장률은 최신 기간과 전년 동기 비교(YoY), ROE=최신 순이익 ÷ 최신 자기자본, "
                "영업이익률·순이익률=각 이익 ÷ 매출, 부채비율=총부채 ÷ 자기자본입니다. "
                "주당 현금배당은 최근 4개 분기 합계(TTM)를 우선 사용하고 없으면 최근 회계연도 값을 씁니다. "
                "종합 점수(0~100)는 ROE 25%·영업이익률 20%·순이익률 20%·매출성장률 20%·부채안정성 15% 백분위 가중평균이며, "
                "값이 없는 항목은 빼고 남은 가중치를 다시 나눠 계산합니다. "
                "금융업(은행·보험·증권·결제·지주)은 부채비율이 사업모델상 크므로 부채안정성 항목을 점수에서 제외하고, "
                "영업이익 태그(OperatingIncomeLoss)가 없는 종목은 영업이익률을 제외합니다. "
                "주가 시세(PER·PBR·배당수익률)는 이 데이터에 포함하지 않습니다."
            ),
            "source": SOURCE_INFO,
        },
        "stocks": stocks,
    }

    out = args.out
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print(f"\n■ 저장 완료: {out}  ({os.path.getsize(out) / 1024:.1f} KB)")

    print(f"■ 수집 종목: {len(stocks)}/{len(universe)}  (요청 {len(universe)})")
    if missing_tickers:
        print(f"■ 티커 매핑 없음: {', '.join(missing_tickers)}")
    if failed:
        print(f"■ 실패 {len(failed)}건: " + ", ".join(f"{x['ticker']}({x['reason']})" for x in failed))
    print(f"■ 최신 공시 기준일(end): {payload['meta']['latestFilingEnd']} / 최신 공시일(filed): {payload['meta']['latestFilingDate']}")
    print(f"■ 평균 ROE: {payload['meta']['avgRoe']}% / 평균 영업이익률: {payload['meta']['avgOpMargin']}% / 배당 지급: {dividend_count}종목")
    for k, v in missing_metrics.items():
        if v:
            print(f"■ {k} 없음 {len(v)}종목: {', '.join(v)}")
    print("■ 상위 5종목:")
    for s in stocks[:5]:
        print(f"   {s['rank']}. {s['ticker']:5s} {s['name'][:30]:30s} 점수 {s['score']}  ROE {s['roe']}%  "
              f"영업이익률 {s['opMargin']}%  매출성장 {s['revenueGrowth']}%  배당 ${s['dps']}")
    print(f"■ 소요 시간: {payload['meta']['elapsedSec']}초")

    if args.inline_html:
        inline_html(args.inline_html, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
