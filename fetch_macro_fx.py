#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kr-quant 앱 '💱 환율·거시' 탭용 데이터 수집기
– API 키 없이 무료·상업적 이용 가능한 공개 데이터만 사용합니다.

수집 내용
  1. 환율 (Frankfurter API v2 · ECB 일별 기준환율)
     - USD/KRW, JPY(100)/KRW, EUR/KRW, CNY/KRW, GBP/KRW, HKD/KRW 6개 통화
     - 최신 기준환율 + 최근 30일 일별 추이(history) + 전일/7일/30일 변동률 + 30일 최고/최저
     - 엔드포인트: https://api.frankfurter.dev/v2/rates?base={base}&quotes=KRW&from=...&to=...
     - Frankfurter API: 무료 · API 키 없음 · 상업적 이용 가능 (ECB 일별 기준환율 기반)
  2. 글로벌 금리·거시 (실패·차단 시 건너뛰고 meta.macroErrors 에 솔직히 기록)
     - 유럽중앙은행(ECB) 정책금리 — 예치금리(DFR) · 기준금리(MRR_FR)
       https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.{SERIES}.LEV?format=csvdata
     - 미국 국채 수익률 — U.S. Treasury Daily Treasury Par Yield Curve Rates (2Y·10Y·30Y + 국고채 10Y−2Y 금리차)
       https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value={YYYY}
       (미국 정부 공공 데이터 · Public Domain)
  3. 한국은행 ECOS 거시지표 (환경변수 ECOS_API_KEY 가 있을 때만)
     - 한국은행이 직접 작성한 통계만 수집하며, 통계표 목록(StatisticTableList)의 ORG_NAME 이
       '한국은행'인 것만 허용한다. 타 기관 작성 표(서울외국환중개 원/달러 환율, 한국거래소 지표 등)는
       상업적 이용에 별도 승인이 필요하므로 수집하지 않는다. 환율은 계속 Frankfurter API 를 사용한다.
     - 한국은행 기준금리 (722Y001 · 0101000 · 일별)
     - 시장금리 (817Y002 · 국고채 3년 010200000 · 국고채 10년 010210000 · CD 91일 010502000 · 일별)
     - 소비자심리지수 CSI (511Y002 · FME · 월별) · 기대인플레이션율 1년 (511Y003 · FMB · 월별)
     - ECOS_API_KEY 는 os.environ 에서만 읽고 로그·에러·파일·JSON·HTML 어디에도 출력하지 않는다.
       요청 URL 에 키가 들어가므로 오류 메시지는 URL 없이 타입·상태코드만 기록한다.

출력 (기본 downloads/macro_fx_data.json)
  { meta: {...}, fxOrder: [...], fx: { id: {...} }, macro: [...], ecos: [...] }

인라인 주입 (--inline-html <path>)
  대상 HTML 의 <!-- MACRO_FX_DATA_START --> ~ <!-- MACRO_FX_DATA_END --> 사이를
  <script id="macro-fx-data" type="application/json">…</script> 블록으로 교체합니다.
  기존 kr-quant-data · us-quant-data · crypto-quant-data · disclosures-data 블록은 건드리지 않습니다.

사용 예
  python3 downloads/fetch_macro_fx.py
  ECOS_API_KEY=<한국은행 ECOS 인증키> python3 downloads/fetch_macro_fx.py --out downloads/macro_fx_data.json --inline-html downloads/kr-quant-app.html

참고
  - ECB Data Portal 은 응답이 느려(10~60초) 최근 400개 영업일만 요청하고 타임아웃·재시도를 넉넉히 둡니다.
    실패하면 meta.macroErrors 에 적고 해당 지표만 건너뜁니다.
  - ECOS_API_KEY 가 없거나 ECOS 요청이 실패하면 ECOS 항목만 건너뛰고 meta.ecosErrors 에 기록합니다.

보안
  - API 키는 ECOS_API_KEY 환경변수에서만 읽습니다. 환경변수·보관함 키를 로그·파일·JSON·HTML·커밋에 남기지 않으며,
    오류 출력 시 키와 URL 을 마스킹합니다.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "macro_fx_data.json"

KST = timezone(timedelta(hours=9))

FRANKFURTER_URL = "https://api.frankfurter.dev/v2/rates"
ECB_CSV_URL = "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.{series}.LEV"
UST_YIELD_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
)

INLINE_START = "<!-- MACRO_FX_DATA_START -->"
INLINE_END = "<!-- MACRO_FX_DATA_END -->"
INLINE_SCRIPT_ID = "macro-fx-data"

USER_AGENT = "KrQuantMacroFX/1.0 (+https://giduklee.github.io/Kr-quant/)"

HISTORY_DAYS = 30
# ECB Data Portal 은 응답이 느린 편이라 최근 400개 영업일(약 1.5년)만 받아 현재 금리·직전 금리·변경일을 찾는다.
ECB_LAST_OBSERVATIONS = 400

FX_PAIRS = [
    {"id": "usd_krw",    "base": "USD", "quote": "KRW", "unit": 1,   "pair": "USD/KRW",      "nameKo": "미국 달러",          "nameEn": "US Dollar"},
    {"id": "jpy100_krw", "base": "JPY", "quote": "KRW", "unit": 100, "pair": "JPY(100)/KRW", "nameKo": "일본 엔 (100엔당)",  "nameEn": "Japanese Yen (per 100)"},
    {"id": "eur_krw",    "base": "EUR", "quote": "KRW", "unit": 1,   "pair": "EUR/KRW",      "nameKo": "유로",              "nameEn": "Euro"},
    {"id": "cny_krw",    "base": "CNY", "quote": "KRW", "unit": 1,   "pair": "CNY/KRW",      "nameKo": "중국 위안",          "nameEn": "Chinese Yuan"},
    {"id": "gbp_krw",    "base": "GBP", "quote": "KRW", "unit": 1,   "pair": "GBP/KRW",      "nameKo": "영국 파운드",        "nameEn": "British Pound"},
    {"id": "hkd_krw",    "base": "HKD", "quote": "KRW", "unit": 1,   "pair": "HKD/KRW",      "nameKo": "홍콩 달러",          "nameEn": "Hong Kong Dollar"},
]

ECB_SERIES = [
    {"series": "DFR",    "id": "ecb_dfr", "nameKo": "ECB 예치금리", "nameEn": "ECB Deposit Rate"},
    {"series": "MRR_FR", "id": "ecb_mrr", "nameKo": "ECB 기준금리", "nameEn": "ECB Main Refi Rate"},
]

# ── 한국은행 ECOS (한국은행이 직접 작성한 통계만) ──
ECOS_KEY_ENV = "ECOS_API_KEY"
ECOS_BASE = "https://ecos.bok.or.kr/api"
ECOS_TABLE_LIST_TMPL = "StatisticTableList/{key}/json/kr/1/1000/"

# allow_null_org: ECOS 통계표 목록 응답에서 ORG_NAME 이 비어 있게 내려오는 한국은행 자체 작성 표.
# 722Y001 은 표·항목 이름이 '한국은행 기준금리'인 한국은행 정책금리 통계다.
ECOS_INDICATORS = [
    {"id": "kr_base_rate", "stat": "722Y001", "cycle": "D", "item": "0101000", "group": "policy",
     "nameKo": "한국은행 기준금리", "nameEn": "BOK Base Rate", "unit": "%", "decimals": 2,
     "allow_null_org": True, "lookback_days": 1500},
    {"id": "kr_ktb3y", "stat": "817Y002", "cycle": "D", "item": "010200000", "group": "bond",
     "nameKo": "국고채 3년", "nameEn": "KTB 3Y Yield", "unit": "%", "decimals": 2,
     "lookback_days": 45},
    {"id": "kr_ktb10y", "stat": "817Y002", "cycle": "D", "item": "010210000", "group": "bond",
     "nameKo": "국고채 10년", "nameEn": "KTB 10Y Yield", "unit": "%", "decimals": 2,
     "lookback_days": 45},
    {"id": "kr_cd91", "stat": "817Y002", "cycle": "D", "item": "010502000", "group": "bond",
     "nameKo": "CD 91일", "nameEn": "CD 91D Rate", "unit": "%", "decimals": 2,
     "lookback_days": 45},
    {"id": "kr_csi", "stat": "511Y002", "cycle": "M", "item": "FME", "group": "index",
     "nameKo": "소비자심리지수(CSI)", "nameEn": "Consumer Sentiment (CSI)", "unit": "", "decimals": 1,
     "lookback_months": 14},
    {"id": "kr_infl_exp", "stat": "511Y003", "cycle": "M", "item": "FMB", "group": "inflation",
     "nameKo": "기대인플레이션율(1년)", "nameEn": "Inflation Exp. (1Y)", "unit": "%", "decimals": 1,
     "lookback_months": 14},
]

UST_FIELDS = [
    ("BC_2YEAR",  "ust_2y",  "미국 국채 2년물",  "U.S. 2Y Treasury"),
    ("BC_10YEAR", "ust_10y", "미국 국채 10년물", "U.S. 10Y Treasury"),
    ("BC_30YEAR", "ust_30y", "미국 국채 30년물", "U.S. 30Y Treasury"),
]


# ────────────────────────────── 공통 유틸 ──────────────────────────────
def kst_now() -> datetime:
    return datetime.now(KST)


def log(msg: str) -> None:
    print(msg, flush=True)


def http_get(url: str, timeout: int = 30, retries: int = 2) -> bytes:
    """GET 요청 (User-Agent 명시 · 실패 시 짧게 재시도)."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json, text/csv, application/xml, */*",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"요청 실패: {url.split('?')[0]} :: {last_err}")


def at_or_before(hist, target: str):
    """날짜 오름차순 history 에서 target 이하인 가장 최근 (date, value) 반환."""
    best = None
    for d, v in hist:
        if d <= target:
            best = (d, v)
        else:
            break
    return best


def pct_change(cur: float, prev):
    if prev is None or not prev:
        return None
    return round((cur / prev - 1.0) * 100.0, 2)


# ────────────────────────────── 환율 (Frankfurter) ──────────────────────────────
def fetch_fx_pair(pair: dict, days: int, today: date) -> dict:
    start = (today - timedelta(days=days)).isoformat()
    params = urllib.parse.urlencode(
        {"base": pair["base"], "quotes": pair["quote"], "from": start, "to": today.isoformat()}
    )
    url = f"{FRANKFURTER_URL}?{params}"
    raw = http_get(url)
    rows = json.loads(raw.decode("utf-8"))
    if not isinstance(rows, list):
        raise RuntimeError(f"예상하지 못한 Frankfurter 응답 형식: {type(rows).__name__}")

    by_date = {}
    for r in rows:
        d = r.get("date")
        rate = r.get("rate")
        if d and rate is not None:
            by_date[d] = float(rate)

    hist = [
        [d, round(by_date[d] * pair["unit"], 4)]
        for d in sorted(by_date.keys())
    ]
    if len(hist) < 2:
        raise RuntimeError(f"{pair['pair']} 일별 데이터가 부족합니다 ({len(hist)}건)")

    last_date, last_rate = hist[-1]
    prev_date, prev_rate = hist[-2]
    last_dt = date.fromisoformat(last_date)

    d7 = (last_dt - timedelta(days=7)).isoformat()
    d30 = (last_dt - timedelta(days=30)).isoformat()
    p7 = at_or_before(hist, d7) or hist[0]
    p30 = at_or_before(hist, d30) or hist[0]

    rates = [v for _, v in hist]
    hi_idx = max(range(len(hist)), key=lambda i: hist[i][1])
    lo_idx = min(range(len(hist)), key=lambda i: hist[i][1])

    return {
        "id": pair["id"],
        "pair": pair["pair"],
        "base": pair["base"],
        "quote": pair["quote"],
        "unit": pair["unit"],
        "nameKo": pair["nameKo"],
        "nameEn": pair["nameEn"],
        "rate": last_rate,
        "date": last_date,
        "prevDate": prev_date,
        "prev": prev_rate,
        "chg1d": pct_change(last_rate, prev_rate),
        "chg7d": pct_change(last_rate, p7[1]),
        "chg30d": pct_change(last_rate, p30[1]),
        "high30": max(rates),
        "highDate": hist[hi_idx][0],
        "low30": min(rates),
        "lowDate": hist[lo_idx][0],
        "history": hist,
    }


def fetch_fx(days: int, today: date) -> dict:
    out = {}
    for pair in FX_PAIRS:
        try:
            item = fetch_fx_pair(pair, days, today)
            out[pair["id"]] = item
            log(
                f"  · {pair['pair']:<14} {item['rate']:>10,.2f}  ({item['date']})"
                f"  1d {item['chg1d']:+.2f}% · 7d {item['chg7d']:+.2f}% · 30d {item['chg30d']:+.2f}%"
            )
        except Exception as e:  # noqa: BLE001 — 통화 하나가 실패해도 나머지는 계속
            log(f"  ! {pair['pair']} 수집 실패 — {e}")
        time.sleep(0.15)
    return out


# ────────────────────────────── ECB 정책금리 ──────────────────────────────
def fetch_ecb_series(spec: dict) -> dict:
    params = urllib.parse.urlencode({"lastNObservations": str(ECB_LAST_OBSERVATIONS), "format": "csvdata"})
    url = f"{ECB_CSV_URL.format(series=spec['series'])}?{params}"
    # ECB Data Portal 은 응답이 느려(수십 초) 넉넉한 타임아웃과 재시도를 쓴다.
    raw = http_get(url, timeout=75, retries=4).decode("utf-8")
    reader = csv.DictReader(io.StringIO(raw))
    obs = []
    for row in reader:
        d = (row.get("TIME_PERIOD") or "").strip()
        v = (row.get("OBS_VALUE") or "").strip()
        if not d or not v:
            continue
        try:
            obs.append((d, float(v)))
        except ValueError:
            continue
    if not obs:
        raise RuntimeError("ECB 응답에 관측값이 없습니다")
    obs.sort(key=lambda x: x[0])
    last_date, last_val = obs[-1]

    # 현재 값이 시작된 날짜와 그 직전 값 찾기
    run_start = last_date
    prev_val = None
    for i in range(len(obs) - 1, -1, -1):
        if abs(obs[i][1] - last_val) < 1e-9:
            run_start = obs[i][0]
        else:
            prev_val = obs[i][1]
            break

    return {
        "id": spec["id"],
        "region": "EU",
        "group": "policy",
        "nameKo": spec["nameKo"],
        "nameEn": spec["nameEn"],
        "value": round(last_val, 4),
        "unit": "%",
        "date": last_date,
        # 조회 기간 안에 직전 값을 못 찾으면 변경일을 단정하지 않는다.
        "lastChangeDate": (run_start if prev_val is not None else None),
        "prevValue": (round(prev_val, 4) if prev_val is not None else None),
        "chgBp": (round((last_val - prev_val) * 100, 1) if prev_val is not None else None),
    }


def fetch_ecb() -> list:
    items = []
    for spec in ECB_SERIES:
        item = fetch_ecb_series(spec)
        items.append(item)
        log(
            f"  · {item['nameKo']:<12} {item['value']:.2f}%  (최근 변경 {item['lastChangeDate']}"
            f"{', ' + format(item['chgBp'], '+.1f') + 'bp' if item['chgBp'] is not None else ''})"
        )
        time.sleep(0.15)
    return items


# ────────────────────────────── 미국 국채 수익률 (U.S. Treasury) ──────────────────────────────
_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
}


def _parse_ust_xml(text: str) -> list:
    root = ET.fromstring(text)
    rows = []
    for entry in root.findall("a:entry", _NS):
        props = entry.find("a:content/m:properties", _NS)
        if props is None:
            continue
        vals = {}
        for el in list(props):
            tag = el.tag.split("}")[-1]
            if el.text is None:
                continue
            vals[tag] = el.text.strip()
        d = (vals.get("NEW_DATE") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            continue
        rows.append((d, vals))
    return rows


def fetch_ust(today: date) -> list:
    rows_by_date = {}
    for year in (today.year, today.year - 1, today.year - 2):
        params = urllib.parse.urlencode(
            {"data": "daily_treasury_yield_curve", "field_tdr_date_value": str(year)}
        )
        try:
            text = http_get(f"{UST_YIELD_URL}?{params}").decode("utf-8", errors="replace")
            rows = _parse_ust_xml(text)
        except Exception as e:  # noqa: BLE001
            log(f"  ! U.S. Treasury {year}년 응답 처리 실패 — {e}")
            rows = []
        for d, vals in rows:
            rows_by_date[d] = vals
        if len(rows_by_date) >= 5 and year == today.year:
            latest = max(rows_by_date.keys())
            if (today - date.fromisoformat(latest)).days <= 14:
                break
        time.sleep(0.15)

    if not rows_by_date:
        raise RuntimeError("U.S. Treasury 수익률 데이터를 받지 못했습니다")

    dates = sorted(rows_by_date.keys())
    latest_d, prev_d = dates[-1], dates[-2] if len(dates) > 1 else dates[-1]
    latest_dt = date.fromisoformat(latest_d)
    wk_target = (latest_dt - timedelta(days=7)).isoformat()
    mo_target = (latest_dt - timedelta(days=30)).isoformat()

    def pick(d: str, field: str):
        v = rows_by_date.get(d, {}).get(field)
        try:
            return float(v) if v not in (None, "") else None
        except ValueError:
            return None

    def find_row_at_or_before(target: str):
        cand = None
        for d in dates:
            if d <= target:
                cand = d
            else:
                break
        return cand or dates[0]

    wk_d = find_row_at_or_before(wk_target)
    mo_d = find_row_at_or_before(mo_target)

    items = []
    for field, mid, name_ko, name_en in UST_FIELDS:
        v = pick(latest_d, field)
        p = pick(prev_d, field)
        vw = pick(wk_d, field)
        vm = pick(mo_d, field)
        if v is None:
            continue
        items.append({
            "id": mid,
            "region": "US",
            "group": "bond",
            "nameKo": name_ko,
            "nameEn": name_en,
            "value": round(v, 3),
            "unit": "%",
            "date": latest_d,
            "prevDate": prev_d,
            "prev": (round(p, 3) if p is not None else None),
            "chg": (round(v - p, 3) if p is not None else None),
            "chgBp": (round((v - p) * 100, 1) if p is not None else None),
            "chg1wBp": (round((v - vw) * 100, 1) if vw is not None else None),
            "chg1mBp": (round((v - vm) * 100, 1) if vm is not None else None),
        })

    # 장단기 금리차 10Y − 2Y
    v2, v10 = pick(latest_d, "BC_2YEAR"), pick(latest_d, "BC_10YEAR")
    p2, p10 = pick(prev_d, "BC_2YEAR"), pick(prev_d, "BC_10YEAR")
    if v2 is not None and v10 is not None:
        spread = round(v10 - v2, 3)
        prev_spread = round(p10 - p2, 3) if (p2 is not None and p10 is not None) else None
        items.append({
            "id": "ust_10y2y",
            "region": "US",
            "group": "spread",
            "nameKo": "미 장단기 금리차",
            "nameEn": "U.S. 10Y−2Y Spread",
            "value": spread,
            "unit": "%p",
            "date": latest_d,
            "prevDate": prev_d,
            "prev": prev_spread,
            "chg": (round(spread - prev_spread, 3) if prev_spread is not None else None),
            "chgBp": (round((spread - prev_spread) * 100, 1) if prev_spread is not None else None),
        })

    for it in items:
        if it["group"] == "bond":
            log(
                f"  · {it['nameKo']:<14} {it['value']:.2f}%  ({it['date']}"
                f"{', 전일 ' + format(it['chgBp'], '+.1f') + 'bp' if it['chgBp'] is not None else ''})"
            )
    return items


# ────────────────────────────── 한국은행 ECOS (환경변수 ECOS_API_KEY) ──────────────────────────────
def _redact(msg: str, key: str) -> str:
    """메시지에 키(원문·URL 인코딩형)가 섞이면 가린다."""
    if not key:
        return msg
    for variant in (key, urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key)):
        if variant:
            msg = msg.replace(variant, "[redacted]")
    return msg


def ecos_get(tmpl: str, key: str, timeout: int = 40, retries: int = 2) -> dict:
    """ECOS Open API GET. URL 에 키가 들어가므로 오류에는 URL·키를 넣지 않는다.
    tmpl 예: 'StatisticSearch/{key}/json/kr/1/2000/722Y001/D/20260101/20260301/0101000'
    """
    service = tmpl.split("/", 1)[0]
    url = f"{ECOS_BASE}/" + tmpl.format(key=urllib.parse.quote(key, safe=""))
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                raise RuntimeError(f"ECOS {service} 응답을 JSON 으로 읽지 못함")
            if isinstance(data, dict) and "RESULT" in data:
                r = data.get("RESULT") or {}
                code = str(r.get("CODE") or "")
                msg = _redact(str(r.get("MESSAGE") or ""), key)
                raise RuntimeError(f"ECOS {service} 오류 {code}: {msg}")
            return data
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
        except urllib.error.URLError as e:
            last_err = f"URLError/{type(e.reason).__name__}"
        except RuntimeError as e:
            # ECOS RESULT 오류는 재시도 의미가 적으므로 바로 전달
            raise RuntimeError(_redact(str(e), key))
        except Exception as e:  # noqa: BLE001
            last_err = type(e).__name__
        if attempt < retries:
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"ECOS {service} 요청 실패({last_err})")


def fetch_ecos_tables(key: str) -> dict:
    """통계표 코드 → 작성기관(ORG_NAME) 맵."""
    data = ecos_get(ECOS_TABLE_LIST_TMPL, key)
    node = data.get("StatisticTableList") or {}
    rows = node.get("row") or []
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("ECOS 통계표 목록이 비어 있음")
    return {str(r.get("STAT_CODE") or ""): str(r.get("ORG_NAME") or "").strip() for r in rows}


def ecos_org_allowed(spec: dict, tables: dict, errors: list) -> bool:
    """한국은행이 직접 작성한 통계인지 검증. 타 기관 작성 표는 상업 이용 승인이 필요해 제외."""
    code = spec["stat"]
    if code not in tables:
        errors.append(f"ECOS {code}: 통계표 목록에서 찾지 못함 → 건너뜀")
        return False
    org = tables[code]
    if "한국은행" in org:
        return True
    if org == "" and spec.get("allow_null_org"):
        return True
    errors.append(f"ECOS {code}: 작성기관이 한국은행이 아님({org or '비어 있음'}) → 건너뜀")
    return False


def _month_range(today: date, months: int) -> tuple:
    y, m = today.year, today.month
    tot = y * 12 + (m - 1) - (months - 1)
    sy, sm = divmod(tot, 12)
    return f"{sy:04d}{sm + 1:02d}", f"{y:04d}{m:02d}"


def _ecos_date(t: str, cycle: str) -> str:
    t = str(t or "").strip()
    if cycle == "D" and len(t) == 8:
        return f"{t[:4]}-{t[4:6]}-{t[6:8]}"
    if cycle == "M" and len(t) == 6:
        return f"{t[:4]}-{t[4:6]}"
    if cycle == "Q" and len(t) == 6:  # YYYYQn
        return t
    if cycle == "A" and len(t) == 4:
        return t
    return t


def fetch_ecos_indicator(spec: dict, key: str, today: date) -> dict:
    if spec["cycle"] == "D":
        start = today - timedelta(days=int(spec.get("lookback_days", 45)))
        s, e = start.strftime("%Y%m%d"), today.strftime("%Y%m%d")
    else:
        s, e = _month_range(today, int(spec.get("lookback_months", 14)))

    tmpl = f"StatisticSearch/{{key}}/json/kr/1/2000/{spec['stat']}/{spec['cycle']}/{s}/{e}/{spec['item']}"
    data = ecos_get(tmpl, key)
    node = data.get("StatisticSearch") or {}
    rows = node.get("row") or []
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("관측값이 없음")

    by_time = {}
    for r in rows:
        t = str(r.get("TIME") or "").strip()
        v = r.get("DATA_VALUE")
        if not t or v in (None, ""):
            continue
        try:
            by_time[t] = float(v)
        except (TypeError, ValueError):
            continue
    if not by_time:
        raise RuntimeError("숫자 관측값이 없음")
    times = sorted(by_time.keys())
    obs = [(t, by_time[t]) for t in times]

    last_t, last_v = obs[-1]
    dec = int(spec.get("decimals", 2))
    date_str = _ecos_date(last_t, spec["cycle"])
    item = {
        "id": spec["id"],
        "region": "KR",
        "group": spec["group"],
        "source": "한국은행 ECOS",
        "statCode": spec["stat"],
        "itemCode": spec["item"],
        "cycle": spec["cycle"],
        "nameKo": spec["nameKo"],
        "nameEn": spec["nameEn"],
        "value": round(last_v, 4),
        "unit": spec.get("unit", ""),
        "decimals": dec,
        "date": date_str,
    }

    if spec["group"] == "policy":
        # 현재 금리가 시작된 날짜와 직전 금리(변경 폭) 찾기
        run_start = last_t
        prev_val = None
        for i in range(len(obs) - 1, -1, -1):
            if abs(obs[i][1] - last_v) < 1e-9:
                run_start = obs[i][0]
            else:
                prev_val = obs[i][1]
                break
        item["lastChangeDate"] = (_ecos_date(run_start, spec["cycle"]) if prev_val is not None else None)
        item["prevValue"] = (round(prev_val, 4) if prev_val is not None else None)
        item["chgBp"] = (round((last_v - prev_val) * 100, 1) if prev_val is not None else None)
        if prev_val is None:
            item["date"] = date_str
        return item

    prev_t, prev_v = obs[-2] if len(obs) > 1 else (last_t, last_v)
    item["prevDate"] = _ecos_date(prev_t, spec["cycle"])
    item["prev"] = round(prev_v, 4)
    item["chg"] = round(last_v - prev_v, 4)

    if spec["cycle"] == "D":
        last_dt = date.fromisoformat(date_str)
        def at_or_before_d(target_d: date):
            tt = target_d.strftime("%Y%m%d")
            cand = None
            for t, v in obs:
                if t <= tt:
                    cand = (t, v)
                else:
                    break
            return cand or obs[0]
        p7 = at_or_before_d(last_dt - timedelta(days=7))
        p30 = at_or_before_d(last_dt - timedelta(days=30))
        item["chgBp"] = round((last_v - prev_v) * 100, 1)
        item["chg1wBp"] = round((last_v - p7[1]) * 100, 1)
        item["chg1mBp"] = round((last_v - p30[1]) * 100, 1)
    else:
        # 월별 지표: 전월 대비 변화 (지수는 포인트, 비율은 %p)
        item["chgUnit"] = "p" if spec["group"] == "index" else "%p"
        if len(obs) >= 13:
            item["chgYoY"] = round(last_v - obs[-13][1], 4)
    return item


# ────────────────────────────── 인라인 HTML 주입 ──────────────────────────────
def inline_html(path: str, payload: dict) -> bool:
    """앱 HTML 의 MACRO_FX_DATA_START/END 사이에 <script id="macro-fx-data"> 블록을 심는다."""
    with open(path, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    block = (
        f"{INLINE_START}\n"
        f'<script id="{INLINE_SCRIPT_ID}" type="application/json">{blob}</script>\n'
        f"{INLINE_END}"
    )
    pattern = re.compile(
        r"<!--\s*MACRO_FX_DATA_START\s*-->.*?<!--\s*MACRO_FX_DATA_END\s*-->", re.S
    )
    new, n = pattern.subn(lambda m: block, html, count=1)
    if not n:
        print(
            f"  ! {path} 에서 MACRO_FX_DATA_START/END 마커를 찾지 못해 인라인 주입을 건너뜁니다.",
            file=sys.stderr,
        )
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"■ 앱 내장 환율·거시 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True


# ────────────────────────────── main ──────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Kr-quant 환율·거시지표 데이터 수집기 (Frankfurter · ECB · U.S. Treasury · 한국은행 ECOS)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="저장할 JSON 경로 (기본: downloads/macro_fx_data.json)")
    ap.add_argument("--inline-html", default=None,
                    help="앱 HTML 의 MACRO_FX_DATA_START/END 블록에 데이터를 함께 주입 (기본: 하지 않음)")
    ap.add_argument("--days", type=int, default=HISTORY_DAYS, help="환율 일별 추이 기간(일, 기본 30)")
    ap.add_argument("--skip-macro", action="store_true", help="ECB·미국 재무부 거시지표 수집 건너뛰기")
    ap.add_argument("--skip-ecos", action="store_true", help="한국은행 ECOS 거시지표 수집 건너뛰기")
    args = ap.parse_args(argv)

    now = kst_now()
    today = now.date()
    log(f"■ 환율·거시지표 수집 시작 · {now.strftime('%Y-%m-%d %H:%M:%S')} KST")

    fx = {}
    macro = []
    macro_errors = []
    ecos = []
    ecos_errors = []
    ecos_enabled = False

    log("1) 환율 — Frankfurter API (ECB 기준환율 · API 키 없음)")
    fx = fetch_fx(args.days, today)
    if not fx:
        print("✗ 환율 데이터를 하나도 수집하지 못했습니다.", file=sys.stderr)
        return 1

    if not args.skip_macro:
        log("2) ECB 정책금리 — ECB Data Portal")
        try:
            macro.extend(fetch_ecb())
        except Exception as e:  # noqa: BLE001
            msg = f"ECB 정책금리 수집 실패: {e}"
            macro_errors.append(msg)
            log(f"  ! {msg}")

        log("3) 미국 국채 수익률 — U.S. Treasury (Daily Treasury Par Yield Curve Rates)")
        try:
            macro.extend(fetch_ust(today))
        except Exception as e:  # noqa: BLE001
            msg = f"미국 국채 수익률 수집 실패: {e}"
            macro_errors.append(msg)
            log(f"  ! {msg}")

    # 4) 한국은행 ECOS — 환경변수 ECOS_API_KEY 가 있을 때만. 값은 절대 출력하지 않는다.
    ecos_key = os.environ.get(ECOS_KEY_ENV, "").strip()
    if args.skip_ecos:
        log("4) 한국은행 ECOS — --skip-ecos 옵션 → 건너뜀")
    elif not ecos_key:
        log("4) 한국은행 ECOS — ECOS_API_KEY 환경변수가 없어 건너뜀")
    else:
        ecos_enabled = True
        log("4) 한국은행 ECOS 거시지표 — 한국은행 Open API (한국은행 작성 통계만)")
        try:
            tables = fetch_ecos_tables(ecos_key)
        except Exception as e:  # noqa: BLE001
            msg = _redact(f"ECOS 통계표 목록 조회 실패: {e}", ecos_key)
            ecos_errors.append(msg)
            log(f"  ! {msg}")
            tables = None
        if tables is not None:
            for spec in ECOS_INDICATORS:
                if not ecos_org_allowed(spec, tables, ecos_errors):
                    log("  ! " + ecos_errors[-1])
                    continue
                try:
                    item = fetch_ecos_indicator(spec, ecos_key, today)
                    ecos.append(item)
                    log(f"  · {item['nameKo']:<16} {item['value']:>9,.2f}{item.get('unit','')}  ({item['date']})")
                except Exception as e:  # noqa: BLE001
                    msg = _redact(f"ECOS {spec['id']} 수집 실패: {e}", ecos_key)
                    ecos_errors.append(msg)
                    log(f"  ! {msg}")
                time.sleep(0.15)

    fx_order = [p["id"] for p in FX_PAIRS if p["id"] in fx]
    base_dates = [fx[i]["date"] for i in fx_order if fx[i].get("date")]
    base_date = max(base_dates) if base_dates else today.isoformat()

    note = (
        "환율은 Frankfurter API v2(ECB 일별 기준환율)에서 API 키 없이 무료로 수집한 값입니다. "
        "ECB 정책금리(예치금리·기준금리)는 ECB Data Portal 공개 통계, 미국 국채 수익률은 "
        "U.S. Treasury Daily Treasury Par Yield Curve Rates(미국 정부 공공 데이터)입니다. "
        "한국 지표는 한국은행 ECOS Open API에서 한국은행이 직접 작성한 통계(기준금리·시장금리·소비자심리지수·기대인플레이션율)만 수집했습니다. "
        "변동률은 전일·7일 전·30일 전 기준환율 대비이며, 실제 은행·카드사 환전 고시와 차이가 있을 수 있습니다. "
        "투자 참고용 자료이며 투자 권유가 아닙니다."
    )
    note_en = (
        "Exchange rates are collected from the Frankfurter API v2 (ECB daily reference rates), free with no API key. "
        "ECB policy rates come from the ECB Data Portal, and U.S. Treasury yields from the U.S. Treasury "
        "Daily Treasury Par Yield Curve Rates (U.S. government public data). "
        "Korean indicators come from the Bank of Korea ECOS Open API and include only statistics compiled by the Bank of Korea "
        "(base rate, market rates, consumer sentiment index, inflation expectations). "
        "Changes are measured against the previous day, 7 days ago and 30 days ago. Actual bank/card exchange rates may differ. "
        "For reference only; not investment advice."
    )
    ecos_note = (
        "한국은행 ECOS Open API에서 수집한 한국은행이 직접 작성한 통계만 표시합니다"
        "(한국은행 기준금리 · 국고채 3년/10년 · CD 91일 · 소비자심리지수 · 기대인플레이션율). "
        "한국은행 통계정보이용지침상 출처를 표시하면 상업적 이용이 가능하며, 타 기관 작성 통계(서울외국환중개 환율·한국거래소 지표 등)는 수집하지 않습니다. "
        "환율은 Frankfurter API(ECB 기준환율)를 사용합니다."
    )
    ecos_note_en = (
        "Shows only statistics compiled by the Bank of Korea, collected via the Bank of Korea ECOS Open API "
        "(BOK Base Rate · KTB 3Y/10Y yields · CD 91D · Consumer Sentiment Index · Inflation Expectations). "
        "Under the BOK's statistics terms of use, commercial use is allowed with attribution; statistics compiled by other institutions "
        "(e.g. SMBS exchange rates, KRX indices) are not collected. Exchange rates come from the Frankfurter API (ECB reference rates)."
    )

    payload = {
        "meta": {
            "title": "환율·거시지표 데이터 (Frankfurter API · ECB · U.S. Treasury · 한국은행 ECOS)",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "baseDate": base_date,
            "historyDays": args.days,
            "fxCount": len(fx_order),
            "macroCount": len(macro),
            "ecosEnabled": ecos_enabled,
            "ecosCount": len(ecos),
            "fxOrder": fx_order,
            "sources": [
                {
                    "id": "frankfurter",
                    "name": "Frankfurter API",
                    "nameEn": "Frankfurter API",
                    "url": "https://frankfurter.dev/",
                    "license": "무료 · API 키 없음 · 상업적 이용 가능 (ECB 일별 기준환율 기반)",
                    "licenseEn": "Free · no API key · commercial use allowed (ECB daily reference rates)",
                },
                {
                    "id": "ecb",
                    "name": "유럽중앙은행(ECB) Data Portal",
                    "nameEn": "European Central Bank (ECB) Data Portal",
                    "url": "https://data.ecb.europa.eu/",
                    "license": "공개 통계 · 무료 · 출처 표시 조건 이용",
                    "licenseEn": "Public statistics · free · reuse with attribution",
                },
                {
                    "id": "ust",
                    "name": "U.S. Department of the Treasury",
                    "nameEn": "U.S. Department of the Treasury",
                    "url": "https://home.treasury.gov/",
                    "license": "미국 정부 공공 데이터 (Public Domain)",
                    "licenseEn": "U.S. government public data (public domain)",
                },
                {
                    "id": "ecos",
                    "name": "한국은행 ECOS",
                    "nameEn": "Bank of Korea ECOS",
                    "url": "https://ecos.bok.or.kr/",
                    "license": "한국은행이 직접 작성한 통계 · 출처 표시 조건 상업적 이용 가능",
                    "licenseEn": "Statistics compiled by the Bank of Korea · commercial use allowed with attribution",
                },
            ],
            "endpoints": [
                FRANKFURTER_URL + "?base={base}&quotes=KRW&from={YYYY-MM-DD}&to={YYYY-MM-DD}",
                ECB_CSV_URL.format(series="{DFR|MRR_FR}") + "?lastNObservations=400&format=csvdata",
                UST_YIELD_URL + "?data=daily_treasury_yield_curve&field_tdr_date_value={YYYY}",
                ECOS_BASE + "/StatisticTableList/{ECOS_API_KEY}/json/kr/1/1000/",
                ECOS_BASE + "/StatisticSearch/{ECOS_API_KEY}/json/kr/1/2000/{statCode}/{cycle}/{start}/{end}/{itemCode}",
            ],
            "macroErrors": macro_errors,
            "ecosErrors": ecos_errors,
            "ecosNote": ecos_note,
            "ecosNoteEn": ecos_note_en,
            "note": note,
            "noteEn": note_en,
        },
        "fxOrder": fx_order,
        "fx": fx,
        "macro": macro,
        "ecos": ecos,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write("\n")

    log(f"■ 저장 완료: {out_path}  ({os.path.getsize(out_path) / 1024:.1f} KB · "
        f"환율 {len(fx_order)}개 · 글로벌 거시 {len(macro)}개 · 한국은행 ECOS {len(ecos)}개 · 기준일 {base_date})")
    if macro_errors:
        log("  ! 건너뛴 거시지표 있음: " + " / ".join(macro_errors))
    if ecos_errors:
        log("  ! 건너뛴 ECOS 지표 있음: " + " / ".join(ecos_errors))

    rc = 0
    if args.inline_html:
        if not inline_html(args.inline_html, payload):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
