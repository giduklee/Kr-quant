#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kr-quant 앱 '📰 공식 공시' 탭용 데이터 수집기
(국내 OpenDART 전자공시 + 미국 SEC EDGAR)

수집 내용
  1. 국내 (KR · OpenDART)
     - 보관함의 환경변수 OPENDART_API_KEY 를 사용해 https://opendart.fss.or.kr/api/list.json 을 호출.
     - downloads/kr_quant_data.json 의 퀀트 110종목(6자리 코드)과 corpCode 매핑
       (downloads/opendart_corp_codes.json, 없으면 corpCode.xml 새로 내려받아 생성)으로
       최근 30일 공시를 종목별로 조회하고, 임원 소유상황·주주명부폐쇄·일괄신고·특수관계인 거래 등
       정형 공시를 제외한 핵심 공시를 최신순으로 최대 60건 뽑습니다.
  2. 미국 (US · SEC EDGAR)
     - API 키 없이 User-Agent 헤더(KrQuantScreener fulfill8888@gmail.com)만으로
       data.sec.gov/submissions/CIK{cik10}.json 을 종목별로 순차 호출(요청 간 0.15초 대기).
     - downloads/us_quant_data.json 의 45종목에서 최근 90일 내 10-K·10-Q·8-K 공시를 모아
       최신순으로 최대 55건 뽑습니다.
  3. 출력 (기본 downloads/disclosures_data.json)
     - { meta: { generatedAtKst, krCount, usCount, totalCount, sources, note, ... }, items: [...] }
     - items 는 날짜 내림차순(KR+US 혼합). KR 항목에는 rceptNo, US 항목에는 form·accessionNo 가 있습니다.
  4. --inline-html <path>
     - 대상 HTML 의 <!-- DISCLOSURES_DATA_START --> ~ <!-- DISCLOSURES_DATA_END --> 사이를
       <script id="disclosures-data" type="application/json">…</script> 블록으로 교체합니다.
     - 이 옵션을 주지 않으면 HTML 은 전혀 건드리지 않습니다.

사용 예
  python3 downloads/fetch_disclosures.py --out downloads/disclosures_data.json
  python3 downloads/fetch_disclosures.py --out downloads/disclosures_data.json --inline-html downloads/kr-quant-app.html

보안
  - OPENDART_API_KEY 값은 요청 파라미터로만 쓰이며 화면·로그·파일에 절대 출력하지 않습니다.
    오류 메시지에도 요청 URL(키 포함)을 넣지 않습니다.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KR_DATA_PATH = HERE / "kr_quant_data.json"
US_DATA_PATH = HERE / "us_quant_data.json"
CORP_CACHE_PATH = HERE / "opendart_corp_codes.json"
DEFAULT_OUT = HERE / "disclosures_data.json"

KST = timezone(timedelta(hours=9))

OPENDART_LIST_URL = "https://opendart.fss.or.kr/api/list.json"
OPENDART_CORP_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
DART_VIEW_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
SEC_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{int_cik}/{acc_nodash}/{doc}"

SEC_USER_AGENT = "KrQuantScreener fulfill8888@gmail.com"
DART_USER_AGENT = "giduklee-kr-quant-public-api/1.0"

KR_WINDOW_DAYS = 30
US_WINDOW_DAYS = 90
KR_LIMIT = 60
US_LIMIT = 55
US_FORMS = ("10-K", "10-Q", "8-K")

DART_SLEEP = 0.12      # OpenDART 분당 1,000회 제한 대비 충분한 간격
SEC_SLEEP = 0.15       # SEC EDGAR 초당 요청 제한 준수 (0.12~0.15초)

OPENDART_OK = "000"
OPENDART_NO_DATA = "013"
OPENDART_RETRY_CODES = {"020", "021", "800", "99"}
OPENDART_FATAL_HINTS = {
    "010": "등록되지 않은 API 키(OPENDART_API_KEY 확인 필요)",
    "011": "사용할 수 없는 API 키",
    "012": "접근이 제한된 IP",
    "100": "요청 필드 값 오류",
    "101": "조회된 데이터 없음",
}

INLINE_START = "<!-- DISCLOSURES_DATA_START -->"
INLINE_END = "<!-- DISCLOSURES_DATA_END -->"
INLINE_SCRIPT_ID = "disclosures-data"


# ────────────────────────────── 공통 유틸 ──────────────────────────────
def kst_now():
    return datetime.now(KST)


def clean_title(raw) -> str:
    """보고서명 공백 정리 (DART report_nm 은 중간에 긴 공백이 섞여 옴)."""
    return re.sub(r"\s+", " ", str(raw or "")).strip()


def date8_to_iso(raw) -> str:
    """rcept_dt 'YYYYMMDD' → 'YYYY-MM-DD'."""
    s = str(raw or "").strip()
    if len(s) >= 8 and s[:8].isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


# ────────────────────────────── OpenDART ──────────────────────────────
class DartError(RuntimeError):
    """OpenDART 호출 실패. 메시지에는 인증키나 요청 URL 을 넣지 않는다."""


_last_dart_call = 0.0


def opendart_key() -> str:
    return os.environ.get("OPENDART_API_KEY", "").strip()


def _opendart_get(service: str, url: str, params: dict, *, binary: bool = False,
                  timeout: int = 30, retries: int = 4):
    """OpenDART GET. 일시 오류·요청 제한은 재시도, 인증 오류는 즉시 실패."""
    global _last_dart_call
    key = opendart_key()
    if not key:
        raise DartError(f"{service}: 환경변수 OPENDART_API_KEY 가 비어 있습니다")
    p = dict(params)
    p["crtfc_key"] = key
    full_url = url + "?" + urllib.parse.urlencode(p)
    last_err = None
    for attempt in range(retries):
        wait = DART_SLEEP - (time.monotonic() - _last_dart_call)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(full_url, headers={
            "Accept": "*/*",
            "User-Agent": DART_USER_AGENT,
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            _last_dart_call = time.monotonic()
        except urllib.error.HTTPError as e:
            _last_dart_call = time.monotonic()
            last_err = DartError(f"{service}: HTTP {e.code}")
            if attempt < retries - 1:
                time.sleep(1.2 * (attempt + 1))
                continue
            raise last_err
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            _last_dart_call = time.monotonic()
            last_err = DartError(f"{service}: 네트워크 오류({type(e).__name__})")
            if attempt < retries - 1:
                time.sleep(1.2 * (attempt + 1))
                continue
            raise last_err
        if binary:
            return raw
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            last_err = DartError(f"{service}: 응답을 JSON으로 읽지 못했습니다")
            if attempt < retries - 1:
                time.sleep(1.0)
                continue
            raise last_err
        status = str(data.get("status", ""))
        if status in (OPENDART_OK, OPENDART_NO_DATA):
            return data
        hint = OPENDART_FATAL_HINTS.get(status)
        msg = str(data.get("message", "") or "").strip()
        detail = hint or msg
        last_err = DartError(f"{service}: OpenDART status {status}" + (f" ({detail})" if detail else ""))
        if status in OPENDART_RETRY_CODES and attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
            continue
        raise last_err
    raise last_err or DartError(f"{service}: 요청 실패")


def load_corp_map(log):
    """{종목코드 6자리: {corp_code, corp_name}}. downloads/opendart_corp_codes.json 캐시 우선,
    없으면 OpenDART corpCode.xml(ZIP)을 내려받아 파싱·저장."""
    if CORP_CACHE_PATH.exists():
        try:
            cached = json.loads(CORP_CACHE_PATH.read_text(encoding="utf-8"))
            mp = cached.get("map") or {}
            if mp:
                log(f"  → 고유번호 매핑 캐시 사용: {CORP_CACHE_PATH.name} ({len(mp)}종목 · {cached.get('fetchedAt', '?')})")
                return mp
        except Exception:
            pass
    log("  → OpenDART corpCode.xml 다운로드·파싱")
    raw = _opendart_get("OpenDART 고유번호", OPENDART_CORP_URL, {}, binary=True, timeout=180)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = zf.namelist()
        xml_name = next((n for n in names if n.lower().endswith(".xml")), names[0])
        root = ET.fromstring(zf.read(xml_name))
    mp = {}
    for node in root.findall("list"):
        sc = (node.findtext("stock_code") or "").strip()
        if not sc:
            continue
        mp[sc] = {
            "corp_code": (node.findtext("corp_code") or "").strip(),
            "corp_name": (node.findtext("corp_name") or "").strip(),
        }
    try:
        payload = {
            "fetchedAt": kst_now().isoformat(timespec="seconds"),
            "count": len(mp),
            "map": mp,
        }
        CORP_CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                                   encoding="utf-8")
    except Exception:
        pass
    log(f"  → 고유번호 매핑 {len(mp)}종목 생성")
    return mp


# 정형·저신호 공시 제외 키워드 (최신 40~60건을 '핵심 공시'로 추리기 위함)
KR_NOISE_KEYWORDS = (
    "소유상황보고서",              # 임원ㆍ주요주주특정증권등소유상황보고서 (지배구조 변동 아님, 빈번)
    "주주명부폐쇄기간또는기준일설정",
    "증권발행실적보고서",
    "투자설명서",
    "일괄신고",                    # 일괄신고서·추가서류 (증권사 ELW/ELS 등 정형 발행)
    "대규모기업집단현황공시",
    "특수관계인",                  # 내부거래·보험거래·임대·증여 등 그룹 내 정형 거래
    "동일인등출자계열회사와의",
    "기업설명회",                  # IR 개최 안내
    "공정거래자율준수",
    "조회공시요구",                # 요구 자체 (답변 공시는 남김)
)


def is_noise_kr(title: str) -> bool:
    # 기본 최대주주 소유주식 변동 신고는 제외하되, 최대주주 변경을 수반하는 건은 남긴다.
    if "최대주주등소유주식변동신고서" in title and "최대주주변경" not in title:
        return True
    return any(k in title for k in KR_NOISE_KEYWORDS)


def classify_kr(title: str) -> str:
    """국내 공시 보고서명 → 실적/배당/자사주/증자·채권/계약·투자/지분/기타."""
    t = title
    if "배당" in t:
        return "배당"
    if any(k in t for k in ("자기주식", "주식소각", "자사주", "신탁계약")):
        return "자사주"
    if any(k in t for k in ("잠정실적", "사업보고서", "분기보고서", "반기보고서",
                            "감사보고서", "재무제표", "실적")):
        return "실적"
    if any(k in t for k in ("유상증자", "무상증자", "전환사채", "신주인수권", "교환사채",
                            "회사채", "채무증권", "조건부자본증권", "자본으로인정되는채무증권",
                            "증권신고서", "일괄신고서", "전환가액", "증권발행결과",
                            "차입금", "사채")):
        return "증자·채권"
    if any(k in t for k in ("단일판매", "공급계약", "수주", "타법인주식", "출자",
                            "신규시설투자", "유형자산취득", "투자판단", "기술이전", "임상시험")):
        return "계약·투자"
    if any(k in t for k in ("대량보유", "최대주주", "지분", "소유주식변동",
                            "주식교환", "주식담보제공", "주식의양수", "주식의취득", "주식의처분")):
        return "지분"
    return "기타"


def _fetch_corp_rows(corp_code: str, bgn_de: str, end_de: str, log=None):
    """한 회사의 기간 내 공시 목록(페이지 순회, 최대 5페이지)."""
    rows = []
    page = 1
    while page <= 5:
        data = _opendart_get("OpenDART 공시목록", OPENDART_LIST_URL, {
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
            "page_count": 100,
            "page_no": page,
            "sort": "date",
            "sort_mth": "desc",
        })
        lst = data.get("list") or []
        rows.extend(lst)
        try:
            total_page = int(data.get("total_page") or 1)
        except (TypeError, ValueError):
            total_page = 1
        if page >= total_page or len(lst) < 100:
            break
        page += 1
    return rows


def fetch_kr_disclosures(log, kr_days: int = KR_WINDOW_DAYS, kr_limit: int = KR_LIMIT):
    kr = json.loads(KR_DATA_PATH.read_text(encoding="utf-8"))
    stocks = kr.get("stocks") or []
    name_by_code = {str(s.get("code") or "").zfill(6): str(s.get("name") or "") for s in stocks}

    today = kst_now().date()
    bgn = today - timedelta(days=kr_days)
    bgn_s, end_s = bgn.strftime("%Y%m%d"), today.strftime("%Y%m%d")
    log(f"[국내 OpenDART] 퀀트 {len(stocks)}종목 · 최근 {kr_days}일 ({bgn.isoformat()} ~ {today.isoformat()})")

    corp_map = load_corp_map(log)
    mapped = 0
    raw_rows = []
    failed = []
    for s in stocks:
        code = str(s.get("code") or "").zfill(6)
        info = corp_map.get(code) or {}
        corp_code = info.get("corp_code")
        if not corp_code:
            failed.append(f"{code}(고유번호 없음)")
            continue
        mapped += 1
        try:
            rows = _fetch_corp_rows(corp_code, bgn_s, end_s, log)
        except DartError as e:
            failed.append(f"{code}({e})")
            continue
        for r in rows:
            if (r.get("stock_code") or "").strip() != code:
                continue
            raw_rows.append(r)

    # 접수번호 기준 중복 제거
    seen = set()
    uniq = []
    for r in raw_rows:
        rc = (r.get("rcept_no") or "").strip()
        if not rc or rc in seen:
            continue
        seen.add(rc)
        uniq.append(r)

    core = [r for r in uniq if not is_noise_kr(clean_title(r.get("report_nm")))]
    core.sort(key=lambda r: ((r.get("rcept_dt") or ""), (r.get("rcept_no") or "")), reverse=True)
    picked = core[:kr_limit]

    items = []
    for r in picked:
        rc = str(r.get("rcept_no") or "").strip()
        code = (r.get("stock_code") or "").strip()
        title = clean_title(r.get("report_nm"))
        items.append({
            "market": "KR",
            "ticker": code,
            "company": name_by_code.get(code) or clean_title(r.get("corp_name")),
            "title": title,
            "category": classify_kr(title),
            "date": date8_to_iso(r.get("rcept_dt")),
            "source": "OpenDART",
            "url": DART_VIEW_URL.format(rcept_no=rc),
            "rceptNo": rc,
        })

    stats = {
        "mapped": mapped,
        "failed": failed,
        "rawCount": len(uniq),
        "coreCount": len(core),
        "range": {"from": bgn.isoformat(), "to": today.isoformat()},
    }
    if failed:
        log(f"  ! 일부 종목 조회 실패 {len(failed)}건: {', '.join(failed[:5])}")
    if items:
        log(f"  → 원시 {len(uniq)}건 → 핵심 공시 {len(core)}건 → 최신 {len(items)}건 선택 "
            f"({min(i['date'] for i in items)} ~ {max(i['date'] for i in items)})")
    else:
        log("  ! 국내 공시를 한 건도 찾지 못했습니다")
    return items, stats


# ────────────────────────────── SEC EDGAR ──────────────────────────────
# Form 8-K Item 번호 → 짧은 영문 설명 (title/카테고리 분류에 사용)
SEC_ITEM_LABELS = {
    "1.01": "Material Definitive Agreement",
    "1.02": "Termination of Material Agreement",
    "1.03": "Bankruptcy or Receivership",
    "2.01": "Completion of Acquisition or Disposition",
    "2.02": "Results of Operations / Financial Condition",
    "2.03": "Direct Financial Obligation",
    "2.04": "Triggering Events / Acceleration",
    "2.05": "Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Delisting / Listing Rule Notice",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Change in Certifying Accountant",
    "4.02": "Non-Reliance on Financial Statements",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Director or Officer Changes",
    "5.03": "Articles / Bylaws Amendment",
    "5.04": "Employee Benefit Plan Trading Suspension",
    "5.05": "Code of Ethics Amendment / Waiver",
    "5.06": "Shell Company Status Change",
    "5.07": "Shareholder Vote Results",
    "5.08": "Shareholder Director Nominations",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}
SEC_EARN_ITEMS = {"2.02", "4.02"}
SEC_GOVERNANCE_ITEMS = {"5.01", "5.02", "5.03", "5.04", "5.05", "5.07", "5.08", "4.01", "3.03"}


def _sec_item_codes(raw) -> list:
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def _sec_title(form: str, raw_items) -> str:
    if form == "10-K":
        return "10-K · Annual Report"
    if form == "10-Q":
        return "10-Q · Quarterly Report"
    codes = _sec_item_codes(raw_items)
    core = [c for c in codes if c != "9.01"] or codes   # 9.01(첨부)은 단독일 때만 설명으로 사용
    labels = []
    for c in core:
        lab = SEC_ITEM_LABELS.get(c) or f"Item {c}"
        if lab not in labels:
            labels.append(lab)
    return "8-K · " + (", ".join(labels) if labels else "Current Report")


def classify_us(form: str, raw_items) -> str:
    """미국 공시 → 실적/지배구조/주요공시/지분/기타."""
    if form in ("10-K", "10-Q"):
        return "실적"
    codes = [c for c in _sec_item_codes(raw_items) if c != "9.01"]
    if any(c in SEC_EARN_ITEMS for c in codes):
        return "실적"
    if any(c in SEC_GOVERNANCE_ITEMS for c in codes):
        return "지배구조"
    if "3.02" in codes:
        return "지분"
    if not codes:
        return "기타"
    return "주요공시"


def _sec_get_submissions(ticker: str, cik: str, retries: int = 4, timeout: int = 30) -> dict:
    cik10 = str(cik).strip().zfill(10)
    url = SEC_SUBMISSIONS_URL.format(cik10=cik10)
    req = urllib.request.Request(url, headers={
        "User-Agent": SEC_USER_AGENT,
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
    })
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
            return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (403, 429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise RuntimeError(f"{ticker}: SEC {last}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = type(e).__name__
            if attempt < retries - 1:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise RuntimeError(f"{ticker}: SEC 요청 실패({last})") from None
    raise RuntimeError(f"{ticker}: SEC 요청 실패({last})")


def fetch_us_disclosures(log, us_days: int = US_WINDOW_DAYS, us_limit: int = US_LIMIT):
    us = json.loads(US_DATA_PATH.read_text(encoding="utf-8"))
    stocks = us.get("stocks") or []
    today = kst_now().date()
    cutoff_date = today - timedelta(days=us_days)
    cutoff = cutoff_date.isoformat()
    log(f"[미국 SEC EDGAR] {len(stocks)}종목 · 최근 {us_days}일 ({cutoff} ~ {today.isoformat()}) · "
        f"요청 간 {SEC_SLEEP}초 대기")

    entries = []
    errors = []
    scanned_rows = 0
    for idx, s in enumerate(stocks):
        ticker = str(s.get("ticker") or "").strip()
        cik = str(s.get("cik") or "").strip()
        if not ticker or not cik:
            errors.append(f"{ticker or '?'}(CIK 없음)")
            continue
        try:
            data = _sec_get_submissions(ticker, cik)
        except RuntimeError as e:
            errors.append(str(e))
            time.sleep(SEC_SLEEP)
            continue
        recent = (data.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        dates = recent.get("filingDate") or []
        accs = recent.get("accessionNumber") or []
        docs = recent.get("primaryDocument") or []
        raw_items = recent.get("items") or []
        accepted = recent.get("acceptanceDateTime") or []
        company = str(s.get("name") or data.get("name") or ticker)
        int_cik = str(int(cik))
        for j, form_val in enumerate(forms):
            form = str(form_val or "").strip().upper()
            if form not in US_FORMS:
                continue
            d = str(dates[j] if j < len(dates) else "").strip()
            if not d or d < cutoff:
                continue
            acc = str(accs[j] if j < len(accs) else "").strip()
            if not acc:
                continue
            scanned_rows += 1
            doc = str(docs[j] if j < len(docs) else "").strip()
            its = str(raw_items[j] if j < len(raw_items) else "")
            acc_nodash = acc.replace("-", "")
            base = SEC_ARCHIVE_URL.format(int_cik=int_cik, acc_nodash=acc_nodash, doc="")
            url = base + doc.lstrip("/") if doc else base
            accepted_dt = str(accepted[j] if j < len(accepted) else "")
            entries.append({
                "market": "US",
                "ticker": ticker,
                "company": company,
                "title": _sec_title(form, its),
                "form": form,
                "category": classify_us(form, its),
                "date": d,
                "source": "SEC EDGAR",
                "url": url,
                "accessionNo": acc,
                "_sort": (d, accepted_dt, acc),
            })
        if (idx + 1) % 15 == 0:
            log(f"  … {idx + 1}/{len(stocks)}종목 조회 완료 ({len(entries)}건 후보)")
        time.sleep(SEC_SLEEP)

    entries.sort(key=lambda e: e["_sort"], reverse=True)
    picked = entries[:us_limit]
    items = []
    for e in picked:
        items.append({
            "market": "US",
            "ticker": e["ticker"],
            "company": e["company"],
            "title": e["title"],
            "form": e["form"],
            "category": e["category"],
            "date": e["date"],
            "source": "SEC EDGAR",
            "url": e["url"],
            "accessionNo": e["accessionNo"],
        })

    stats = {
        "universe": len(stocks),
        "errors": errors,
        "rawCount": scanned_rows,
        "range": {"from": cutoff, "to": today.isoformat()},
    }
    if errors:
        log(f"  ! 일부 종목 조회 실패 {len(errors)}건: {', '.join(errors[:5])}")
    if items:
        log(f"  → 원시 {scanned_rows}건 → 최신 {len(items)}건 선택 "
            f"({min(i['date'] for i in items)} ~ {max(i['date'] for i in items)})")
    else:
        log("  ! 미국 공시를 한 건도 찾지 못했습니다")
    return items, stats


# ────────────────────────────── 출력·인라인 주입 ──────────────────────────────
def inline_html(path, payload) -> bool:
    """앱 HTML 의 DISCLOSURES_DATA_START/END 사이에 <script id="disclosures-data"> 블록을 심는다."""
    with open(path, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    block = (
        f"{INLINE_START}\n"
        f'<script id="{INLINE_SCRIPT_ID}" type="application/json">{blob}</script>\n'
        f"{INLINE_END}"
    )
    pattern = re.compile(
        r"<!--\s*DISCLOSURES_DATA_START\s*-->.*?<!--\s*DISCLOSURES_DATA_END\s*-->", re.S)
    new, n = pattern.subn(lambda m: block, html, count=1)
    if not n:
        print(f"  ! {path} 에서 DISCLOSURES_DATA_START/END 마커를 찾지 못해 인라인 주입을 건너뜁니다.",
              file=sys.stderr)
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"■ 앱 내장 공시 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True


def _date_range(items):
    ds = [i["date"] for i in items if i.get("date")]
    return {"from": min(ds), "to": max(ds)} if ds else {"from": None, "to": None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Kr-quant 공식 공시 데이터 수집기 (OpenDART · SEC EDGAR)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="저장할 JSON 경로 (기본: downloads/disclosures_data.json)")
    ap.add_argument("--inline-html", default=None,
                    help="앱 HTML 의 DISCLOSURES_DATA_START/END 블록에 데이터를 함께 주입 (기본: 하지 않음)")
    ap.add_argument("--kr-days", type=int, default=KR_WINDOW_DAYS, help="국내 공시 조회 기간(일, 기본 30)")
    ap.add_argument("--us-days", type=int, default=US_WINDOW_DAYS, help="미국 공시 조회 기간(일, 기본 90)")
    ap.add_argument("--kr-limit", type=int, default=KR_LIMIT, help="국내 최신 공시 건수 (기본 60)")
    ap.add_argument("--us-limit", type=int, default=US_LIMIT, help="미국 최신 공시 건수 (기본 55)")
    args = ap.parse_args(argv)

    def log(msg):
        print(msg, flush=True)

    log(f"■ 공식 공시 수집 시작 · {kst_now().strftime('%Y-%m-%d %H:%M:%S')} KST")
    try:
        kr_items, kr_stats = fetch_kr_disclosures(log, kr_days=args.kr_days, kr_limit=args.kr_limit)
    except DartError as e:
        print(f"✗ 국내 공시 수집 실패: {e}", file=sys.stderr)
        return 1
    us_items, us_stats = fetch_us_disclosures(log, us_days=args.us_days, us_limit=args.us_limit)

    if not kr_items and not us_items:
        print("✗ 수집된 공시가 없습니다.", file=sys.stderr)
        return 1

    # 날짜 내림차순 (같은 날짜 안에서는 KR → US, 각 시장 내 최신순 유지)
    items = kr_items + us_items
    items.sort(key=lambda it: it.get("date") or "", reverse=True)

    now = kst_now()
    kr_count = sum(1 for i in items if i["market"] == "KR")
    us_count = sum(1 for i in items if i["market"] == "US")
    note = (
        f"KR: OpenDART 최근 {args.kr_days}일 퀀트 {kr_stats['mapped']}종목 핵심 공시 최신 {kr_count}건"
        f"(정정 포함, 임원·주주 소유상황·주주명부폐쇄·일괄신고·특수관계인 거래 등 정형 공시 제외). "
        f"US: SEC EDGAR 최근 {args.us_days}일 10-K·10-Q·8-K 최신 {us_count}건. "
        "공개 공시 원문 링크를 정리한 참고용 자료이며 투자 권유가 아닙니다."
    )
    payload = {
        "meta": {
            "title": "공식 공시 데이터 (국내 OpenDART · 미국 SEC EDGAR)",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "latestDate": items[0]["date"] if items else None,
            "krCount": kr_count,
            "usCount": us_count,
            "totalCount": len(items),
            "krWindowDays": args.kr_days,
            "usWindowDays": args.us_days,
            "krUniverseCount": kr_stats["mapped"],
            "usUniverseCount": us_stats["universe"],
            "krDateRange": _date_range(kr_items),
            "usDateRange": _date_range(us_items),
            "sources": ["OpenDART", "SEC EDGAR"],
            "note": note,
        },
        "items": items,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write("\n")

    kr_cats = Counter(i["category"] for i in kr_items)
    us_cats = Counter(i["category"] for i in us_items)
    log(f"■ 저장 완료: {out_path}  ({len(items)}건 · KR {kr_count} · US {us_count} · "
        f"{os.path.getsize(out_path) / 1024:.1f} KB)")
    if kr_items:
        log(f"  · KR {min(i['date'] for i in kr_items)} ~ {max(i['date'] for i in kr_items)} · "
            f"카테고리 {dict(kr_cats)}")
    if us_items:
        log(f"  · US {min(i['date'] for i in us_items)} ~ {max(i['date'] for i in us_items)} · "
            f"카테고리 {dict(us_cats)}")
    log(f"  · 최신 공시일: {payload['meta']['latestDate']}")

    rc = 0
    if args.inline_html:
        if not inline_html(args.inline_html, payload):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
