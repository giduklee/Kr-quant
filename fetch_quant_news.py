#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kr-quant 앱 '📰 경제 뉴스' 탭용 데이터 수집기
(KTV 국민방송 · 미국 연준 Federal Reserve · 미국 SEC 공식 XML RSS)

수집 내용 (API 키 없음 · 공개 공식 피드만 사용)
  1. KTV 국민방송 'LIVE 정책 K 1부'   https://www.ktv.go.kr/guide/programRssPage?pCode=PG2260015D
  2. KTV 국민방송 '정책브리핑'         https://www.ktv.go.kr/guide/programRssPage?pCode=PG1110705D
  3. 미국 연준(Federal Reserve) 보도자료 https://www.federalreserve.gov/feeds/press_all.xml
  4. 미국 SEC 보도자료                 https://www.sec.gov/news/pressreleases.rss
     - SEC Fair Access 규칙에 따라 User-Agent(KrQuantBot/1.0 (fulfill8888@gmail.com))를 명시하고
       요청 간격을 둡니다.

저작권 안전 원칙
  - 전문(full text)을 저장하지 않습니다. 제목 + 160자 이내의 짧은 요약 + 발행일 + 원문 링크만 저장합니다.
  - HTML 태그와 KTV 피드에 붙는 안내·저작권 문구는 제거하고 순수 텍스트만 남깁니다.
  - 각 항목에 출처명과 라이선스 배지(공공누리 / US Gov Public Domain)를 붙입니다.

한국어 / English 표시
  - KTV 항목은 원문이 한국어이므로 titleKo·titleEn 모두 한국어 원문 제목을 담습니다(EN 모드에서는
    '한국어 원문' 표시와 함께 원문 제목을 그대로 보여 줍니다).
  - 미국 연준·SEC 항목은 titleEn/summaryEn 에 영문 원문을, titleKo/summaryKo 에 한국어 번역을 담습니다.
    현재 피드에 있는 항목의 한국어 번역은 아래 KO_TRANSLATIONS 표에 사람이 직접 정리해 두었습니다.
    이후 일일 갱신에서 표에 없는 새 항목이 들어오면 임의로 지어내지 않고
    '[연준 · 통화정책] 영문 원문 제목'처럼 출처·태그를 붙인 한국어 접두어 + 영문 원문 제목을
    titleKo 에 넣고, summaryKo 에는 영문 원문 요약을 그대로 둡니다.
    새 항목을 한국어로 다듬고 싶으면 KO_TRANSLATIONS 에 항목 id(예: fed:bcreg20261221a,
    sec:2026-137)를 키로 (한국어 제목, 한국어 요약)을 추가한 뒤 다시 실행하면 됩니다.

사용 예
  python3 downloads/fetch_quant_news.py --out downloads/quant_news_data.json
  python3 downloads/fetch_quant_news.py --out downloads/quant_news_data.json --inline-html downloads/kr-quant-app.html

출력 형식
  { meta: {...}, items: [ { id, source, feedId, market, lang, tags, keywordMatch, sourceKo, sourceEn,
                           date, publishedAt, title, titleKo, titleEn, summary, summaryKo, summaryEn,
                           licenseKo, licenseEn, url } ... ] }
  items 는 발행시각(KST) 내림차순입니다.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "quant_news_data.json"

KST = timezone(timedelta(hours=9))

USER_AGENT = "KrQuantBot/1.0 (fulfill8888@gmail.com)"
HTTP_TIMEOUT = 25
SLEEP_BETWEEN = 0.4

SUMMARY_LIMIT = 160
KTV_TARGET = 26          # KTV 항목 목표 수 (키워드 매칭이 적으면 '정책 일반'으로 채움)
KTV_BACKFILL_MAX = 12    # '정책 일반'으로 채울 최대 건수

INLINE_START = "<!-- QUANT_NEWS_DATA_START -->"
INLINE_END = "<!-- QUANT_NEWS_DATA_END -->"
INLINE_SCRIPT_ID = "quant-news-data"

FEEDS = [
    {
        "id": "ktv_policy",
        "source": "ktv",
        "kind": "ktv",
        "nameKo": "KTV 국민방송 · LIVE 정책 K 1부",
        "nameEn": "KTV · LIVE Policy K",
        "programKo": "LIVE 정책 K 1부",
        "programEn": "LIVE Policy K",
        "feedUrl": "https://www.ktv.go.kr/guide/programRssPage?pCode=PG2260015D",
        "homeUrl": "https://www.ktv.go.kr/program/home/PG2260015D/main",
        "licenseKo": "공공누리",
        "licenseEn": "KOGL (Attribution)",
        "badgeKo": "공공누리",
        "badgeEn": "KOGL",
        "attributionKo": "KTV 국민방송(한국정책방송원) 공식 RSS · 출처 표시",
        "attributionEn": "KTV (Korea Policy Broadcasting) official RSS · attribution",
    },
    {
        "id": "ktv_brief",
        "source": "ktv",
        "kind": "ktv",
        "nameKo": "KTV 국민방송 · 정책브리핑",
        "nameEn": "KTV · Policy Briefing",
        "programKo": "정책브리핑",
        "programEn": "Policy Briefing",
        "feedUrl": "https://www.ktv.go.kr/guide/programRssPage?pCode=PG1110705D",
        "homeUrl": "https://www.ktv.go.kr/program/home/PG1110705D/main",
        "licenseKo": "공공누리",
        "licenseEn": "KOGL (Attribution)",
        "badgeKo": "공공누리",
        "badgeEn": "KOGL",
        "attributionKo": "KTV 국민방송(한국정책방송원) 공식 RSS · 출처 표시",
        "attributionEn": "KTV (Korea Policy Broadcasting) official RSS · attribution",
    },
    {
        "id": "fed",
        "source": "fed",
        "kind": "en",
        "nameKo": "미국 연준 (Federal Reserve)",
        "nameEn": "U.S. Federal Reserve",
        "programKo": "보도자료",
        "programEn": "Press Releases",
        "feedUrl": "https://www.federalreserve.gov/feeds/press_all.xml",
        "homeUrl": "https://www.federalreserve.gov/newsevents/pressreleases.htm",
        "licenseKo": "US Gov Public Domain",
        "licenseEn": "US Gov Public Domain",
        "badgeKo": "US Gov Public Domain",
        "badgeEn": "US Gov Public Domain",
        "attributionKo": "U.S. Federal Reserve Board 보도자료 (미국 정부 공공 데이터)",
        "attributionEn": "U.S. Federal Reserve Board press releases (U.S. government public domain)",
    },
    {
        "id": "sec",
        "source": "sec",
        "kind": "en",
        "nameKo": "미국 SEC (증권거래위원회)",
        "nameEn": "U.S. Securities and Exchange Commission",
        "programKo": "보도자료",
        "programEn": "Press Releases",
        "feedUrl": "https://www.sec.gov/news/pressreleases.rss",
        "homeUrl": "https://www.sec.gov/newsroom/press-releases",
        "licenseKo": "US Gov Public Domain",
        "licenseEn": "US Gov Public Domain",
        "badgeKo": "US Gov Public Domain",
        "badgeEn": "US Gov Public Domain",
        "attributionKo": "U.S. SEC 보도자료 (미국 정부 공공 데이터)",
        "attributionEn": "U.S. SEC press releases (U.S. government public domain)",
    },
]

FEED_BY_ID = {f["id"]: f for f in FEEDS}

# KTV 경제·금융 키워드 태그 (제목 + 요약에서 검색)
KTV_TAG_RULES = [
    ("금리·물가", ["금리", "기준금리", "물가", "인플레이션", "한국은행", "통화정책", "소비자물가"]),
    ("부동산", ["부동산", "주택", "주택공급", "재건축", "재개발", "전세", "월세", "주거", "분양"]),
    ("금융·증시", ["증시", "주식", "코스피", "코스닥", "자본시장", "증권", "은행", "보험업", "보험사",
                 "손해보험", "생명보험", "환율", "외환", "연금", "금융위", "금융시장", "금융대책",
                 "금융정책", "금융권", "금융감독", "금융지원", "금융투자", "투자"]),
    # '재정경제부'(부처 이름)만으로는 매칭하지 않도록 '재정(?!경제부)' 사용
    ("재정·세제", ["재정(?!경제부)", "예산", "세제", "세금", "기획예산", "결산", "국세", "관세"]),
    ("산업·통상", ["산업", "무역", "통상", "수출", "수입", "메가프로젝트", "메가특구", "창업",
                 "반도체", "조선", "자동차", "배터리", "에너지", "유가", "우주항공", "누리호",
                 "규제합리화", "규제개혁", "ISDS", "호르무즈", "고용", "일자리", "경제성장", "물가"]),
    # '인공지능정부실장'(직함)만으로는 매칭하지 않도록 '인공지능(?!정부)' 사용
    ("기술·디지털", ["인공지능(?!정부)", "AI", "디지털 전환", "디지털경제", "데이터산업", "플랫폼"]),
]

def _kv_tag_pattern(keyword: str) -> str:
    if keyword == "AI":
        return r"(?<![A-Za-z])AI(?![A-Za-z])"
    if keyword.endswith("(?!경제부)") or keyword.endswith("(?!정부)"):
        return re.escape(keyword.split("(?!")[0]) + keyword[keyword.index("(?!"):]
    return re.escape(keyword)

KTV_TAG_RES = [
    (tag, re.compile("|".join(_kv_tag_pattern(k) for k in kws)))
    for tag, kws in KTV_TAG_RULES
]
KTV_GENERAL_TAG = "정책 일반"

# 미국 연준 카테고리 → 한국어/영어 태그
FED_CAT_KO = {
    "Monetary Policy": "통화정책",
    "Banking and Consumer Regulatory Policy": "은행 규제",
    "Enforcement Actions": "집행조치",
    "Orders on Banking Applications": "은행 인가",
    "Other Announcements": "기타 발표",
}
SEC_TAG_EN = {
    "집행·제재": "Enforcement",
    "규정·지침": "Rules & Guidance",
    "위원회·기관": "Committee & Agency",
    "시장·보고서": "Markets & Reports",
    "기타": "Other",
}

# ───────────────────────── 미국 연준·SEC 한국어 번역 (현재 피드 항목) ─────────────────────────
# 키: 항목 id (fed:URL 파일명 / sec:보도자료 번호)
# 값: (한국어 제목, 한국어 요약 <= 160자) — 영문 원문(title/summary)을 충실히 옮긴 것.
KO_TRANSLATIONS = {
    # ── Federal Reserve ──
    "fed:bcreg20261221a": (
        "연준, 최대·최복잡 은행 추가자본요건 2027년 말까지 2026년 수준 유지",
        "연준이 개정 최종규칙 발효 전까지 최대·최복잡 은행의 추가 자본요건을 2027년 12월 31일까지 2026년 수준으로 유지한다고 발표했다.",
    ),
    "fed:bcreg20261217a": (
        "연준, 은행 규정 고정 달러 기준 20여 개 갱신 제안… 의견 수렴",
        "연준이 경제 변화를 반영해 은행 관련 규정의 고정 달러 기준 20여 개를 갱신하는 제안을 내놓고 의견을 구한다.",
    ),
    "fed:enforcement20261217a": (
        "연준, Heritage State Bank 전 직원에 집행조치",
        "연준이 Heritage State Bank의 전 직원에 대해 집행조치를 발령했다.",
    ),
    "fed:enforcement20261217b": (
        "연준, Peoples-Marion Bancorp·The Peoples Bank 집행조치 종료",
        "연준이 Peoples-Marion Bancorp, Inc.와 The Peoples Bank에 대한 집행조치 종료를 발표했다.",
    ),
    "fed:enforcement20261211a": (
        "연준, BancFirst·Bank of Hawaii·Frost Bank 전 직원에 집행조치",
        "연준이 BancFirst, Bank of Hawaii, Frost Bank의 전 직원들에 대해 집행조치를 발령했다.",
    ),
    "fed:bcreg20261210a": (
        "미 규제당국, 은행 규제자본 체계 현대화 최종규칙 발표",
        "미 규제당국들이 규제자본 체계를 현대화하고 은행 시스템의 건전성을 유지하기 위한 최종규칙을 발표했다.",
    ),
    "fed:monetary20261209a": (
        "연준, 12월 FOMC 성명 발표",
        "연준이 연방공개시장위원회(FOMC) 회의 결과 성명을 발표했다. 구체적 내용은 원문에서 확인할 수 있다.",
    ),
    "fed:monetary20261209b": (
        "연준·FOMC, 12월 8~9일 회의 경제 전망치 공개",
        "연준과 연방공개시장위원회(FOMC)가 12월 8~9일 회의에서 나온 경제 전망치를 공개했다.",
    ),
    "fed:orders20261204a": (
        "연준, First Bancorp 신청 승인",
        "연준이 First Bancorp의 신청 승인을 발표했다.",
    ),
    "fed:other20261201a": (
        "연준, FedNow 중개기관 경유 자금이체 허용 최종규칙 확정",
        "연준이 미국 은행·신용협동조합이 중개기관을 통해 FedNow 즉시결제 서비스로 자금을 이체할 수 있도록 하는 최종규칙을 확정했다.",
    ),
    "fed:bcreg20261125a": (
        "미 규제당국, 고가 주택담보대출 감정 면제 기준 금액 발표",
        "미 규제당국들이 고가 주택담보대출의 감정 요건에서 소액 대출 면제를 적용하는 달러 기준을 발표했다.",
    ),
    "fed:bcreg20261125b": (
        "미 규제당국, 소비자신용·리스 진실대출법 적용 기준 금액 발표",
        "미 규제당국들이 소비자 신용·리스 거래에 대한 진실대출법(TILA) 및 소비자리스 규정 적용 기준 금액을 발표했다.",
    ),
    "fed:monetary20261124a": (
        "연준, 10월 19·28일 기준할인율 회의 의사록 공개",
        "연준이 2026년 10월 19일과 28일 기준할인율(discount rate) 회의 의사록을 공개했다.",
    ),
    "fed:other20261120b": (
        "연준, 은행 최고재무책임자 지급준비금 운용 설문 결과 공개",
        "연준이 은행 최고재무책임자들을 대상으로 지급준비금 관리 전략과 관행을 설문한 결과를 발표했다.",
    ),
    "fed:other20261120a": (
        "연준, College Fed Challenge 우승팀 발표",
        "연준이 College Fed Challenge 우승자를 발표했다.",
    ),
    "fed:enforcement20261119a": (
        "연준, First Security Bancorp 전 직원에 집행조치",
        "연준이 First Security Bancorp의 전 직원에 대해 집행조치를 발령했다.",
    ),
    "fed:monetary20261118a": (
        "연준, 10월 27~28일 FOMC 의사록 공개",
        "연준이 2026년 10월 27~28일 연방공개시장위원회(FOMC) 회의 의사록을 공개했다.",
    ),
    "fed:bcreg20261113a": (
        "미 규제당국, 제3자 리스크 관리 지침 의견수렴 기간 연장",
        "미 규제당국들이 제3자 리스크 관리 지침 제안에 대한 의견수렴 기간을 연장했다.",
    ),
    "fed:other20261112a": (
        "연준, 2027년 결제서비스 요금·수표 서비스 개편 발표",
        "연준이 2027년 1월 1일부터 적용되는 연방준비은행 결제서비스 요금과 수표 서비스 간소화·조정 내용을 발표했다.",
    ),
    "fed:monetary20261112a": (
        "연준, 2027년 FOMC 회의 일정 수정안 발표",
        "연준이 2027년 연방공개시장위원회(FOMC) 회의 일정 잠정 수정안을 발표했다.",
    ),
    # ── U.S. SEC ──
    "sec:2026-137": (
        "SEC, 6,800만 달러 사기 혐의로 Broad Street Capital·SRN Advisors 등 제소",
        "SEC이 6,800만 달러 규모 사기 혐의로 Broad Street Capital Markets와 CEO·헤드트레이더, SRN Advisors와 공동창업자들을 제소했다.",
    ),
    "sec:2026-136": (
        "SEC, Reg NMS 규칙 611·610(e) 폐지",
        "SEC이 전국시장체계(NMS)의 거래관행 제한 규정인 Rule 611과 호가 고정(locking) 관련 Rule 610(e)를 폐지하는 수정안을 채택했다.",
    ),
    "sec:2026-135": (
        "SEC, IPO·후속공모 조달액 증가 담은 시장통계 갱신",
        "SEC 경제·리스크분석국(DERA)이 미국 자본시장 주요 부문의 통계와 시각화 자료를 갱신하며 IPO·후속공모 조달액 증가를 부각했다.",
    ),
    "sec:2026-134": (
        "SEC, 주주총회 표대결 중 지분공시 반복 위반한 RTW에 제재",
        "SEC이 경합 중인 이사 선거 기간 마시모 지분을 반복해 공시하지 않은 투자자문사 RTW Investments에 합의 제재를 부과했다.",
    ),
    "sec:2026-133": (
        "SEC, CFTC·FINRA·NFA와 검사 서밋 개최",
        "SEC이 규제 조화 노력의 일환으로 CFTC, FINRA, NFA 고위 관계자들과 검사 서밋을 열었다.",
    ),
    "sec:2026-132": (
        "SEC, 2027년 PCAOB 예산 3억 4,990만 달러 승인",
        "SEC이 회계감독위원회(PCAOB)의 2027년 예산(총 3억 4,990만 달러)과 관련 회계지원 분담금을 승인했다.",
    ),
    "sec:2026-131": (
        "SEC, 증권대차·숏 포지션 보고 간소화 제안",
        "SEC이 등록 전국증권협회(RNSA)에 대한 증권대차 정보 보고 부담을 줄이는 Exchange Act Rule 10c-1a 개정안을 제안했다.",
    ),
    "sec:2026-130": (
        "SEC, 투자자자문위원회 위원 후보 모집",
        "SEC이 투자자 보호와 시장 개선을 돕는 투자자자문위원회(Investor Advisory Committee) 위원 후보자를 모집한다.",
    ),
    "sec:2026-129": (
        "SEC, PCAOB 스티븐 D. 로튼 이사 연임 임명",
        "SEC이 공인회계감독위원회(PCAOB) 이사로 스티븐 D. 로튼을 두 번째 임기에 임명했다고 발표했다.",
    ),
    "sec:2026-128": (
        "SEC, 자본조달 동향 직원 보고서 발간",
        "SEC 소기업 자본형성 옹호실이 의회에 2026년 직원 보고서를 제출했다. 자본조달 동향을 데이터 중심으로 정리한 자료다.",
    ),
    "sec:2026-127": (
        "SEC, 투자자문사 기록보관 규정 현대화·비공식 채널 소통 제안",
        "SEC이 투자자문법 기록보관 규정을 현대화하고 투자자문사·브로커딜러 등의 비공식 채널 소통을 다루는 개정안을 제안했다.",
    ),
    "sec:2026-126": (
        "SEC, 가상자산 브로커딜러 재무책임 요건 개정 제안",
        "SEC이 토큰화 증권과 비증권성 가상자산에 브로커딜러 재무책임 요건을 적용하는 포괄적 체계를 제안했다.",
    ),
    "sec:2026-125": (
        "SEC, 국경 넘는 사기 단속… 개인 26명·법인 8곳 제소",
        "SEC이 미국 투자자·시장 보호를 위한 국경 간 단속의 일환으로 개인 26명과 미국 내외 법인 8곳을 제소했다.",
    ),
    "sec:2026-124": (
        "SEC, 4,000만 달러 가짜 CD 투자사기로 러시아인 제소",
        "SEC이 최근 미국으로 송환된 러시아 국적 비아체슬라프 슬라벤코를 가짜 양도성예금증서(CD) 투자사기 혐의로 제소했다.",
    ),
    "sec:2026-123": (
        "SEC, 매출 부풀린 위스키 업체 Uncle Nearest·공동창업자·전 CFO 제소",
        "SEC이 투자 유치를 위해 수억 달러 매출을 부풀린 혐의로 위스키 업체 Uncle Nearest의 공동창업자들과 전 CFO를 제소했다.",
    ),
    "sec:2026-122": (
        "SEC, 소형주 IPO 심사 상장규정 위반으로 나스닥에 800만 달러 과징금",
        "SEC이 소형주 IPO 신청 심사에서 나스닥 상장규정을 준수하지 않은 나스닥에 800만 달러 민사 과징금을 부과해 합의했다.",
    ),
    "sec:2026-121": (
        "SEC, Freedom Holding·CEO 투르로프에 사기 혐의 제소",
        "SEC이 해외 브로커리지 사업과 재무 상태에 대해 투자자를 오도한 혐의로 Freedom Holding과 CEO 티무르 투르로프를 제소했다.",
    ),
    "sec:2026-120": (
        "SEC, 투자자문사 의결권 행사 책임 지침 발표",
        "SEC이 투자자문법상 투자자문사의 의결권 대행(proxy voting) 책임에 관한 보충 지침을 발표했다.",
    ),
    "sec:2026-119": (
        "SEC, 모건스탠리 계열사들에 증권기반스왑 보고 위반 제재",
        "SEC이 증권기반스왑(SBS) 딜러인 모건스탠리 계열사 3곳의 보고 위반에 대해 합의 제재를 발표했다.",
    ),
    "sec:2026-118": (
        "SEC 투자자자문위원회, 12월 3일 화상회의 개최",
        "SEC 투자자자문위원회가 12월 3일 오전 9시 30분(ET) 토큰화 증권 거래, 도산, 회계감독을 논의하는 화상 공개회의를 연다.",
    ),
    "sec:2026-117": (
        "SEC, 통합감사추적(CAT) 개편 제안",
        "SEC이 통합감사추적(CAT)의 거버넌스·자금조달 비효율을 해결하기 위해 Reg NMS Rule 613 폐지 등을 담은 제안을 내놨다.",
    ),
    "sec:2026-116": (
        "SEC, 5억 6,000만 달러 공모사기 혐의로 Backward Hat Capital 제소",
        "SEC이 5억 6,000만 달러 규모 공모사기 혐의로 인디애나폴리스의 Backward Hat Capital과 공동창업자들을 제소하고 긴급 구제조치를 받았다.",
    ),
    "sec:2026-115": (
        "SEC, 가짜 가상자산 거래소로 3,700만 달러 이상 편취한 법인 8곳 제소",
        "SEC이 가짜 가상자산 거래 플랫폼으로 미국 투자자에게서 3,700만 달러 이상을 편취한 콜로라도 소재 법인 8곳을 제소했다.",
    ),
    "sec:2026-114": (
        "SEC, 임원·이사 보상 공시 개혁 제안",
        "SEC이 임원·이사 보상 공시 요건을 원칙 중심·중요성 중심으로 바꿔 더 간결하고 명확하게 하려는 개정안을 제안했다.",
    ),
    "sec:2026-113": (
        "SEC, 2026 회계연도 집행 실적 발표",
        "SEC이 9월 30일 끝난 2026 회계연도 집행 실적을 발표했다. 집행국은 투자자 보호 임무에 집중했다고 밝혔다.",
    ),
}

SOURCE_KO = {"ktv": "KTV 국민방송", "fed": "미국 연준", "sec": "미국 SEC"}
SOURCE_TAG_KO = {"ktv": "정책", "fed": "연준", "sec": "SEC"}


# ────────────────────────────── 공통 도우미 ──────────────────────────────
def log(msg: str) -> None:
    print(msg, flush=True)


def kst_now() -> datetime:
    return datetime.now(KST)


def shorten(text: str, limit: int = SUMMARY_LIMIT) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def strip_html(raw: str) -> str:
    s = raw or ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = s.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", " ", s).strip()


def parse_pub_date(raw: str):
    """RSS pubDate → KST datetime. 시간대 표기가 없으면 KST로 간주."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def clean_ktv_description(raw: str, title: str) -> str:
    """KTV 피드 설명에서 이미지·홍보·저작권 문구를 제거하고 본문 메모만 남긴다."""
    s = raw or ""
    s = re.split(r"\(\s*KTV\s*국민방송", s, maxsplit=1)[0]
    s = re.split(r"KTV\s*국민방송\s*케이블방송", s, maxsplit=1)[0]
    s = re.sub(r"<\s*ⓒ.*$", " ", s)
    s = re.sub(r"ⓒ\s*한국정책방송원.*$", " ", s)
    s = strip_html(s)
    s = re.sub(r"※", " · ", s)
    s = re.sub(r"\s+", " ", s).strip(" ·")
    # 정책브리핑 설명은 제목으로 시작하므로 제목 반복은 뺀다(띄어쓰기 차이는 무시).
    if title:
        tn = re.sub(r"\s+", "", title)
        cnt = 0
        for i, ch in enumerate(s):
            if not ch.isspace():
                cnt += 1
            if cnt >= len(tn):
                if re.sub(r"\s+", "", s[: i + 1]) == tn:
                    s = s[i + 1:]
                break
    s = re.sub(r"^[\s/·:,\-]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def ktv_tags(text: str):
    tags = []
    for tag, rx in KTV_TAG_RES:
        if rx.search(text):
            tags.append(tag)
    return tags


# ────────────────────────────── HTTP·RSS ──────────────────────────────
def http_get(url: str, timeout: int = HTTP_TIMEOUT) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.1",
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_rss(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    # RSS 2.0: rss/channel/item, Atom: feed/entry (방어적 처리)
    items = root.findall("./channel/item")
    if not items:
        items = root.findall(".//item")
    out = []
    for it in items:
        def txt(tag: str) -> str:
            el = it.find(tag)
            return (el.text or "") if el is not None and el.text else ""
        out.append({
            "title": txt("title"),
            "link": txt("link"),
            "description": txt("description"),
            "pubDate": txt("pubDate"),
            "category": txt("category"),
            "guid": txt("guid"),
        })
    return out


# ────────────────────────────── KTV 항목 변환 ──────────────────────────────
def ktv_item_from_raw(feed: dict, raw: dict):
    title = re.sub(r"\s+", " ", strip_html(raw["title"])).strip()
    link = (raw["link"] or raw["guid"] or "").strip()
    if not title or not link:
        return None
    link = link.replace("http://www.ktv.go.kr", "https://www.ktv.go.kr")
    dt = parse_pub_date(raw["pubDate"])
    if dt is None:
        return None
    desc = clean_ktv_description(raw["description"], title)
    summary = shorten(desc)

    m = re.search(r"/content/(\d+)", link)
    item_id = f"{feed['id']}:{m.group(1)}" if m else f"{feed['id']}:{abs(hash(link)) % 10**10}"

    hay = f"{title} {summary}"
    tags = ktv_tags(hay)
    keyword_match = bool(tags)
    if not tags:
        tags = [KTV_GENERAL_TAG]

    return {
        "id": item_id,
        "source": "ktv",
        "feedId": feed["id"],
        "market": "KR",
        "lang": "ko",
        "tags": tags,
        "keywordMatch": keyword_match,
        "sourceKo": feed["nameKo"],
        "sourceEn": feed["nameEn"],
        "date": dt.strftime("%Y-%m-%d"),
        "publishedAt": dt.isoformat(timespec="seconds"),
        "title": title,
        "titleKo": title,
        "titleEn": title,
        "summary": summary,
        "summaryKo": summary,
        "summaryEn": summary,
        "licenseKo": feed["licenseKo"],
        "licenseEn": feed["licenseEn"],
        "url": link,
        "_ts": dt.timestamp(),
        "_hasSummary": bool(summary),
    }


# ────────────────────────────── 미국 연준·SEC 변환 ──────────────────────────────
def fed_tag(category: str):
    cat = (category or "").strip()
    ko = FED_CAT_KO.get(cat, "기타 발표")
    en = {
        "통화정책": "Monetary Policy",
        "은행 규제": "Banking Regulation",
        "집행조치": "Enforcement",
        "은행 인가": "Banking Orders",
        "기타 발표": "Announcements",
    }.get(ko, "Announcements")
    return ko, en


def sec_tag(title: str, desc: str):
    hay = f"{title} {desc}"
    rules = [
        ("집행·제재", r"charg(?:es|ed)\b|fraud|enforcement|penalt|settlement", "Enforcement"),
        ("규정·지침", r"\bproposes?\b|\bproposal\b|rescinds?|\badopts?\b|final rule|amendments?|guidance|\brules?\b", "Rules & Guidance"),
        ("위원회·기관", r"\bbudget\b|appoints?|candidates?|committee|meeting|summit|hosts?", "Committee & Agency"),
        ("시장·보고서", r"statistics|staff report|\breport\b|\bresults\b|publishes", "Markets & Reports"),
    ]
    for ko, pattern, en in rules:
        if re.search(pattern, hay, re.I):
            return ko, en
    return "기타", "Other"


def us_item_from_raw(feed: dict, raw: dict):
    title = re.sub(r"\s+", " ", strip_html(raw["title"])).strip()
    link = (raw["link"] or raw["guid"] or "").strip()
    if not title or not link:
        return None
    dt = parse_pub_date(raw["pubDate"])
    if dt is None:
        return None
    desc_clean = strip_html(raw["description"])
    summary_en = shorten(desc_clean)
    if summary_en.lower() == title.lower():
        summary_en = ""  # 연준 피드는 설명이 제목과 같은 경우가 많음
    if feed["id"] == "fed":
        m = re.search(r"/pressreleases/([A-Za-z0-9]+)\.htm", link)
        key = m.group(1) if m else link.rsplit("/", 1)[-1]
        item_id = f"fed:{key}"
        ko, _en = fed_tag(raw.get("category", ""))
        tags = [ko]
    else:
        m = re.search(r"/press-releases/(\d{4}-\d+)", link)
        key = m.group(1) if m else link.rsplit("/", 1)[-1]
        item_id = f"sec:{key}"
        ko, _en = sec_tag(title, desc_clean)
        tags = [ko]

    tr = KO_TRANSLATIONS.get(item_id)
    if tr:
        title_ko, summary_ko = tr
        summary_ko = shorten(summary_ko)
    else:
        # 표에 없는 새 항목: 지어내지 않고 '한국어 태그 접두어 + 영문 원문 제목'으로 표시
        title_ko = f"[{SOURCE_TAG_KO.get(feed['source'], '')} · {tags[0]}] {title}"
        summary_ko = summary_en

    return {
        "id": item_id,
        "source": feed["source"],
        "feedId": feed["id"],
        "market": "US",
        "lang": "en",
        "tags": tags,
        "keywordMatch": True,
        "sourceKo": feed["nameKo"],
        "sourceEn": feed["nameEn"],
        "date": dt.strftime("%Y-%m-%d"),
        "publishedAt": dt.isoformat(timespec="seconds"),
        "title": title,
        "titleKo": title_ko,
        "titleEn": title,
        "summary": summary_en,
        "summaryKo": summary_ko,
        "summaryEn": summary_en,
        "licenseKo": feed["licenseKo"],
        "licenseEn": feed["licenseEn"],
        "url": link,
        "_ts": dt.timestamp(),
        "_hasSummary": bool(summary_en),
    }


# ────────────────────────────── 수집 ──────────────────────────────
def fetch_feed(feed: dict, timeout: int):
    xml_bytes = http_get(feed["feedUrl"], timeout=timeout)
    raws = parse_rss(xml_bytes)
    items = []
    for raw in raws:
        if feed["kind"] == "ktv":
            it = ktv_item_from_raw(feed, raw)
        else:
            it = us_item_from_raw(feed, raw)
        if it:
            items.append(it)
    return items


def publish_ts(it: dict) -> float:
    pa = it.get("publishedAt") or ""
    try:
        return datetime.fromisoformat(pa).timestamp()
    except Exception:
        return 0.0


def load_existing(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("items") or []
    except Exception:
        return []


def public_item(it: dict) -> dict:
    return {k: v for k, v in it.items() if not k.startswith("_")}


# ────────────────────────────── 출력·인라인 주입 ──────────────────────────────
def inline_html(path: str, payload: dict) -> bool:
    """앱 HTML 의 QUANT_NEWS_DATA_START/END 사이에 <script id="quant-news-data"> 블록을 심는다."""
    with open(path, encoding="utf-8") as f:
        html_text = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    block = (
        f"{INLINE_START}\n"
        f'<script id="{INLINE_SCRIPT_ID}" type="application/json">{blob}</script>\n'
        f"{INLINE_END}"
    )
    pattern = re.compile(
        r"(?:<!--\s*QUANT_NEWS_DATA_START\s*-->|/\*\s*QUANT_NEWS_DATA_START\s*\*/)"
        r".*?"
        r"(?:<!--\s*QUANT_NEWS_DATA_END\s*-->|/\*\s*QUANT_NEWS_DATA_END\s*\*/)",
        re.S,
    )
    new_text, n = pattern.subn(lambda m: block, html_text, count=1)
    if not n:
        print(f"  ! {path} 에서 QUANT_NEWS_DATA_START/END 마커를 찾지 못해 인라인 주입을 건너뜁니다.",
              file=sys.stderr)
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"■ 앱 내장 경제 뉴스 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Kr-quant 경제 뉴스 데이터 수집기 (KTV · Federal Reserve · SEC 공식 RSS)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="저장할 JSON 경로 (기본: downloads/quant_news_data.json)")
    ap.add_argument("--inline-html", default=None,
                    help="앱 HTML 의 QUANT_NEWS_DATA_START/END 블록에 데이터를 함께 주입 (기본: 하지 않음)")
    ap.add_argument("--timeout", type=int, default=HTTP_TIMEOUT, help="요청 타임아웃(초, 기본 25)")
    ap.add_argument("--sleep", type=float, default=SLEEP_BETWEEN, help="피드 간 요청 간격(초, 기본 0.4)")
    ap.add_argument("--ktv-target", type=int, default=KTV_TARGET,
                    help="KTV 항목 목표 수. 경제 키워드 매칭이 이보다 적으면 '정책 일반'으로 채움 (기본 26)")
    ap.add_argument("--no-backfill", action="store_true", help="'정책 일반' 보충 항목을 넣지 않음")
    ap.add_argument("--max-per-feed", type=int, default=0, help="피드별 최대 항목 수 (0이면 제한 없음)")
    args = ap.parse_args(argv)

    out_path = Path(args.out)
    now = kst_now()
    log(f"■ 경제 뉴스 수집 시작 · {now.strftime('%Y-%m-%d %H:%M:%S')} KST")

    existing_items = load_existing(out_path)
    feed_items = {}
    errors = []

    for i, feed in enumerate(FEEDS):
        if i > 0 and args.sleep > 0:
            time.sleep(args.sleep)
        try:
            items = fetch_feed(feed, args.timeout)
            if args.max_per_feed > 0:
                items = items[: args.max_per_feed]
            feed_items[feed["id"]] = items
            log(f"  · {feed['id']:<10} {len(items):>3}건  ({feed['nameKo']})")
        except Exception as e:  # noqa: BLE001 — 한 피드가 실패해도 전체 빌드는 계속
            msg = f"{feed['id']}: {type(e).__name__}: {e}"
            errors.append(msg)
            old = [it for it in existing_items if it.get("feedId") == feed["id"]]
            if old:
                for it in old:
                    if it.get("_ts") is None:
                        it["_ts"] = publish_ts(it)
                    it["_hasSummary"] = bool(it.get("summary") or it.get("summaryEn"))
                feed_items[feed["id"]] = old
                log(f"  ! {feed['id']} 수집 실패 → 이전 데이터 {len(old)}건 유지 ({type(e).__name__}: {e})")
            else:
                feed_items[feed["id"]] = []
                log(f"  ! {feed['id']} 수집 실패 ({type(e).__name__}: {e})")

    # ── KTV: 키워드 매칭 항목 + (부족 시) 최근 '정책 일반' 보충 ──
    ktv_all = feed_items.get("ktv_policy", []) + feed_items.get("ktv_brief", [])
    ktv_all.sort(key=lambda x: x["_ts"], reverse=True)
    ktv_matched = [it for it in ktv_all if it.get("keywordMatch")]
    ktv_unmatched = [it for it in ktv_all if not it.get("keywordMatch")]
    backfilled = []
    if not args.no_backfill and len(ktv_matched) < args.ktv_target:
        need = min(args.ktv_target - len(ktv_matched), KTV_BACKFILL_MAX)
        # 요약이 있는 항목 우선, 그 다음 최신순
        cand = sorted(ktv_unmatched, key=lambda x: (0 if x.get("_hasSummary") else 1, -x["_ts"]))
        backfilled = cand[:need]
    ktv_final = sorted(ktv_matched + backfilled, key=lambda x: x["_ts"], reverse=True)

    fed_final = sorted(feed_items.get("fed", []), key=lambda x: x["_ts"], reverse=True)
    sec_final = sorted(feed_items.get("sec", []), key=lambda x: x["_ts"], reverse=True)

    items = ktv_final + fed_final + sec_final
    items.sort(key=lambda x: x["_ts"], reverse=True)

    if not items:
        print("✗ 수집된 뉴스 항목이 없습니다.", file=sys.stderr)
        return 1

    counts = {
        "ktv": len(ktv_final),
        "fed": len(fed_final),
        "sec": len(sec_final),
    }
    feed_counts = {
        "ktv_policy": sum(1 for x in ktv_final if x["feedId"] == "ktv_policy"),
        "ktv_brief": sum(1 for x in ktv_final if x["feedId"] == "ktv_brief"),
        "fed": len(fed_final),
        "sec": len(sec_final),
    }
    ktv_keyword_count = sum(1 for x in ktv_final if x.get("keywordMatch"))
    ktv_general_count = sum(1 for x in ktv_final if not x.get("keywordMatch"))
    dates = [x["date"] for x in items if x.get("date")]

    note_ko = (
        "KTV 국민방송(LIVE 정책 K 1부·정책브리핑) 공식 RSS, 미국 연준(Federal Reserve) 보도자료 RSS, "
        "미국 SEC 보도자료 RSS만 사용합니다. 제목·발행일·160자 이내 짧은 요약·원문 링크만 표시하며, "
        "전문이나 상업 언론사 기사를 싣지 않습니다. KTV는 공공기관 공공저작물(공공누리) 출처 표시 원칙에 따라 "
        "출처를 밝히고, 연준·SEC 보도자료는 미국 정부 공공 데이터(Public Domain)입니다. "
        "KTV 항목은 경제·금융 키워드 태그가 붙은 항목과 최근 '정책 일반' 항목을 함께 보여 줍니다. "
        "투자 참고용이며 투자 권유가 아닙니다."
    )
    note_en = (
        "Uses only official public RSS feeds: KTV (Korea Policy Broadcasting) 'LIVE Policy K' and 'Policy Briefing', "
        "the U.S. Federal Reserve press releases, and U.S. SEC press releases. Shows headline, publication date, "
        "a short summary (<=160 chars) and a link to the original; no full text or commercial news articles. "
        "KTV items are attributed public-sector material (KOGL attribution); Fed and SEC releases are U.S. government "
        "public domain. KTV items include keyword-tagged economic/finance items and recent general-policy items. "
        "For reference only; not investment advice."
    )

    payload = {
        "meta": {
            "title": "경제·증시·정책 뉴스 (KTV 국민방송 · 미국 연준 · 미국 SEC 공식 RSS)",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "latestDate": dates[0] if dates else None,
            "dateRange": {"from": min(dates), "to": max(dates)} if dates else {"from": None, "to": None},
            "totalCount": len(items),
            "counts": counts,
            "feedCounts": feed_counts,
            "ktvKeywordCount": ktv_keyword_count,
            "ktvGeneralCount": ktv_general_count,
            "sources": [
                {
                    "id": f["id"],
                    "source": f["source"],
                    "nameKo": f["nameKo"],
                    "nameEn": f["nameEn"],
                    "url": f["feedUrl"],
                    "homeUrl": f["homeUrl"],
                    "licenseKo": f["licenseKo"],
                    "licenseEn": f["licenseEn"],
                    "attributionKo": f["attributionKo"],
                    "attributionEn": f["attributionEn"],
                }
                for f in FEEDS
            ],
            "endpoints": [f["feedUrl"] for f in FEEDS],
            "errors": errors,
            "summaryLimit": SUMMARY_LIMIT,
            "translationPolicy": (
                "미국 연준·SEC 항목의 한국어 제목·요약은 KO_TRANSLATIONS 표에 직접 정리한 번역입니다. "
                "표에 없는 새 항목은 '[출처 · 태그] 영문 원문 제목' 접두어 방식으로 표시하며, "
                "요약은 영문 원문을 그대로 둡니다(내용을 임의로 만들지 않음)."
            ),
            "note": note_ko,
            "noteEn": note_en,
        },
        "items": [public_item(x) for x in items],
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    log(f"■ 저장: {out_path}  ({out_path.stat().st_size / 1024:.1f} KB)")

    log("■ 수집 결과")
    log(f"  · 전체 {len(items)}건 — KTV {counts['ktv']}건(정책K {feed_counts['ktv_policy']}·정책브리핑 {feed_counts['ktv_brief']}, "
        f"경제 키워드 {ktv_keyword_count}건 + 정책 일반 {ktv_general_count}건) · 연준(Fed) {counts['fed']}건 · SEC {counts['sec']}건")
    log(f"  · 기간: {payload['meta']['dateRange']['from']} ~ {payload['meta']['dateRange']['to']} (KST 기준)")
    if errors:
        log(f"  ! 오류 {len(errors)}건: " + " | ".join(errors))

    if args.inline_html:
        inline_html(args.inline_html, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
