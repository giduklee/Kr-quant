#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
코인 퀀트 데이터 수집기 (CoinMarketCap Basic API)
=================================================

CoinMarketCap Pro API 의 무료 Basic 플랜(v1)으로 시가총액 상위 50개 코인의
시세·거래대금·등락률·공급량을 모아 `downloads/crypto_quant_data.json` 으로
저장하고, `--inline-html` 을 주면 앱 HTML 안의 코인 내장 데이터 블록도 갱신합니다.

사용 API (요청 1회 = 1크레딧)
  GET https://pro-api.coinmarketcap.com/v1/cryptocurrency/listings/latest
      ?start=1&limit=50&convert=USD&sort=market_cap
      헤더: X-CMC_PRO_API_KEY: $CMC_API_KEY  (환경변수로만 읽고 파일·로그에 남기지 않음)

수집 항목 (코인별)
  - rank(CMC 시가총액 순위), symbol, name, slug, cmcUrl
  - priceUsd, marketCapUsd, volume24hUsd, volumeToMcapPct(24h 거래대금 ÷ 시가총액 %)
  - pctChange1h / 24h / 7d / 30d / 60d / 90d
  - circulatingSupply, totalSupply, maxSupply, supplyRatioPct(유통량 ÷ 최대(없으면 총)공급량 %)
  - isStablecoin(스테이블코인 여부), lastUpdated
  - 퀀트 모멘텀·안정성 종합 점수(0~100점, 비-스테이블코인 기준 백분위 가중평균)
      · 중기 모멘텀(30일 등락률) 25%
      · 단기 모멘텀(7일 등락률)  20%
      · 장기 추세(90일 등락률)   15%
      · 유동성(24h 거래회전율)   20%
      · 규모 안정성(log 시가총액) 20%
      스테이블코인은 score=null, grade='스테이블' 로 점수에서 제외합니다.
  - parts(항목별 백분위 점수), coverage, scoreRank, grade

사용법
  CMC_API_KEY=... python3 downloads/fetch_crypto_quant.py
  CMC_API_KEY=... python3 downloads/fetch_crypto_quant.py --inline-html downloads/kr-quant-app.html
  python3 downloads/fetch_crypto_quant.py --input-json <저장해 둔 CMC 응답 JSON>   # 크레딧 추가 소비 없음

주의
  - `--input-json` 없이 실행하면 CoinMarketCap API 를 1회 호출(1크레딧)합니다.
  - API 키는 환경변수 CMC_API_KEY 에서만 읽으며 어떤 파일·로그·출력에도 쓰지 않습니다.
"""

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

CMC_LISTINGS_URL = "https://pro-api.coinmarketcap.com/v1/cryptocurrency/listings/latest"
CMC_QUOTE_URL = "https://coinmarketcap.com/currencies/{slug}/"

REQUEST_START = 1
REQUEST_LIMIT = 50
REQUEST_CONVERT = "USD"
REQUEST_SORT = "market_cap"

# 종합 점수 가중치 (비-스테이블코인 기준 백분위 가중평균, 합계 1.0)
SCORE_WEIGHTS = {
    "mid": 0.25,        # 중기 모멘텀: 30일 등락률
    "short": 0.20,      # 단기 모멘텀: 7일 등락률
    "long": 0.15,       # 장기 추세: 90일 등락률
    "liquidity": 0.20,  # 유동성: 24h 거래대금 ÷ 시가총액(거래회전율)
    "size": 0.20,       # 규모 안정성: log10(시가총액)
}
SCORE_LABELS = {
    "mid": "중기 모멘텀(30일 등락률)",
    "short": "단기 모멘텀(7일 등락률)",
    "long": "장기 추세(90일 등락률)",
    "liquidity": "유동성(24h 거래회전율)",
    "size": "규모 안정성(로그 시가총액)",
}

# tags 에 stablecoin 이 없는 경우를 대비한 명확한 달러/유로 스테이블코인 티커
STABLE_SYMBOLS = {
    "USDT", "USDC", "USDS", "DAI", "FDUSD", "USDE", "PYUSD", "USD1",
    "TUSD", "USDP", "GUSD", "BUSD", "FRAX", "LUSD", "USDD", "USDG",
    "RLUSD", "EURC", "EURT", "USDX", "USDL",
}
STABLE_TAGS = {
    "stablecoin", "usd-stablecoin", "fiat-stablecoin",
    "asset-backed-stablecoin", "algorithmic-stablecoin",
}

SOURCE_INFO = {
    "name": "CoinMarketCap API (Basic · v1 listings/latest)",
    "attribution": "데이터 출처: CoinMarketCap API (Basic) · 시가총액 상위 50종목",
    "license": "CoinMarketCap Basic 플랜 무료 API (월 15,000크레딧) · 출처 표시",
    "endpoints": [CMC_LISTINGS_URL],
    "note": "시가총액 상위 50개 코인의 시세·거래대금·등락률·공급량을 정리한 참고용 데이터입니다. 투자 권유가 아닙니다.",
}

CRYPTO_INLINE_START = "<!-- CRYPTO_QUANT_DATA_START -->"
CRYPTO_INLINE_END = "<!-- CRYPTO_QUANT_DATA_END -->"


# ────────────────────────────── 도우미 ──────────────────────────────
def num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    return None


def round_or_none(v, nd=2):
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return round(float(v), nd)


def to_kst(iso_ts):
    """CMC 의 UTC ISO 시각(예: 2026-12-22T02:21:06.184Z)을 KST datetime 으로."""
    if not iso_ts:
        return None
    try:
        s = str(iso_ts).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST)
    except Exception:
        return None


def is_stablecoin(c):
    symbol = str(c.get("symbol") or "").upper()
    tags = {str(t).lower() for t in (c.get("tags") or [])}
    if tags & STABLE_TAGS:
        return True
    if symbol in STABLE_SYMBOLS:
        return True
    return False


def pct_rank(vals, v):
    """0~100 백분위(최솟값 0, 최댓값 100, 동일값은 중간)."""
    n = len(vals)
    if v is None or n == 0:
        return None
    if n == 1:
        return 50.0
    below = sum(1 for x in vals if x < v)
    same = sum(1 for x in vals if x == v)
    # 최솟값 0점, 최댓값 100점이 되도록 0.5를 빼서 0~100 범위로 맞춘다.
    return max(0.0, min(100.0, (below + same / 2.0 - 0.5) / (n - 1) * 100.0))


def grade_for(score):
    if score is None:
        return "스테이블"
    if score >= 80:
        return "매우 우수"
    if score >= 70:
        return "우수"
    if score >= 55:
        return "양호"
    if score >= 40:
        return "보통"
    return "낮음"


# ────────────────────────────── 수집 ──────────────────────────────
def fetch_listings(api_key, start=REQUEST_START, limit=REQUEST_LIMIT):
    """CoinMarketCap listings/latest 1회 호출 (1크레딧). 키는 로그·예외문에 쓰지 않는다."""
    params = {
        "start": start,
        "limit": limit,
        "convert": REQUEST_CONVERT,
        "sort": REQUEST_SORT,
    }
    url = CMC_LISTINGS_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "X-CMC_PRO_API_KEY": api_key,
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"CoinMarketCap HTTP {e.code}: {body}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"CoinMarketCap 연결 실패: {e.reason}") from None


def extract_coin(c):
    q = (c.get("quote") or {}).get("USD") or {}
    price = num(q.get("price"))
    mcap = num(q.get("market_cap"))
    vol = num(q.get("volume_24h"))
    circ = num(c.get("circulating_supply"))
    total = num(c.get("total_supply"))
    max_s = num(c.get("max_supply"))

    vol_to_mcap = round_or_none((vol / mcap * 100.0) if (vol is not None and mcap and mcap > 0) else None, 2)
    denom = max_s if (max_s and max_s > 0) else (total if (total and total > 0) else None)
    supply_ratio = round_or_none(min(100.0, circ / denom * 100.0) if (circ is not None and denom) else None, 2)

    slug = c.get("slug") or ""
    last_upd = q.get("last_updated") or c.get("last_updated")
    return {
        "rank": int(c.get("cmc_rank")) if c.get("cmc_rank") is not None else None,
        "scoreRank": None,
        "symbol": c.get("symbol"),
        "name": c.get("name"),
        "slug": slug,
        "cmcUrl": CMC_QUOTE_URL.format(slug=slug) if slug else None,
        "priceUsd": round_or_none(price, 10),
        "marketCapUsd": round_or_none(mcap, 2),
        "volume24hUsd": round_or_none(vol, 2),
        "volumeToMcapPct": vol_to_mcap,
        "pctChange1h": round_or_none(num(q.get("percent_change_1h")), 2),
        "pctChange24h": round_or_none(num(q.get("percent_change_24h")), 2),
        "pctChange7d": round_or_none(num(q.get("percent_change_7d")), 2),
        "pctChange30d": round_or_none(num(q.get("percent_change_30d")), 2),
        "pctChange60d": round_or_none(num(q.get("percent_change_60d")), 2),
        "pctChange90d": round_or_none(num(q.get("percent_change_90d")), 2),
        "circulatingSupply": round_or_none(circ, 2),
        "totalSupply": round_or_none(total, 2),
        "maxSupply": round_or_none(max_s, 2),
        "supplyRatioPct": supply_ratio,
        "isStablecoin": is_stablecoin(c),
        "lastUpdated": last_upd,
        "score": None,
        "grade": "스테이블",
        "parts": {k: None for k in SCORE_WEIGHTS},
        "coverage": 0.0,
    }


def compute_scores(coins):
    """비-스테이블코인 40종목 안의 백분위 가중평균으로 종합 점수(0~100)를 계산."""
    pool = [c for c in coins if not c.get("isStablecoin")]
    metric_fns = {
        "mid": lambda c: c.get("pctChange30d"),
        "short": lambda c: c.get("pctChange7d"),
        "long": lambda c: c.get("pctChange90d"),
        "liquidity": lambda c: c.get("volumeToMcapPct"),
        "size": lambda c: math.log10(c["marketCapUsd"]) if (num(c.get("marketCapUsd")) and c["marketCapUsd"] > 0) else None,
    }
    dists = {}
    for key, fn in metric_fns.items():
        dists[key] = sorted(v for v in (fn(c) for c in pool) if isinstance(v, (int, float)))

    for c in coins:
        if c.get("isStablecoin"):
            c["parts"] = {k: None for k in SCORE_WEIGHTS}
            c["coverage"] = 0.0
            c["score"] = None
            c["grade"] = "스테이블"
            continue
        parts, tot, wsum = {}, 0.0, 0.0
        for key, fn in metric_fns.items():
            v = fn(c)
            p = pct_rank(dists[key], v) if isinstance(v, (int, float)) else None
            parts[key] = round(p, 1) if p is not None else None
            if p is not None:
                w = SCORE_WEIGHTS[key]
                tot += p * w
                wsum += w
        c["parts"] = parts
        c["coverage"] = round(wsum, 2)
        c["score"] = round(tot / wsum, 1) if wsum > 0 else None
        c["grade"] = grade_for(c["score"])

    ranked = sorted(
        [c for c in coins if c.get("score") is not None],
        key=lambda c: (-(c["score"] or 0), c.get("rank") or 9999),
    )
    for i, c in enumerate(ranked):
        c["scoreRank"] = i + 1
    return coins


def build_payload(raw, started, credit_count_hint=1):
    status = raw.get("status") or {}
    if status.get("error_code") not in (0, None):
        raise RuntimeError(f"CoinMarketCap 오류 {status.get('error_code')}: {status.get('error_message')}")
    data = raw.get("data") or []
    if not data:
        raise RuntimeError("CoinMarketCap 응답에 data 가 없습니다.")

    now = datetime.now(KST)
    coins = [extract_coin(c) for c in data]
    compute_scores(coins)
    # 기본 정렬: 종합점수 순(스테이블은 뒤) → 원래 CMC 순위 보존용으로 rank 순 정렬하지 않고 그대로 두되,
    # coins 배열은 CMC 순위 순으로 유지한다(앱에서 정렬).
    coins.sort(key=lambda c: c.get("rank") or 9999)

    non_stable = [c for c in coins if not c.get("isStablecoin")]
    stable = [c for c in coins if c.get("isStablecoin")]
    by_rank = sorted(coins, key=lambda c: c.get("rank") or 9999)
    btc = next((c for c in coins if c.get("symbol") == "BTC"), None)
    top10_non_stable = [c for c in by_rank if (c.get("rank") or 9999) <= 10 and not c.get("isStablecoin")]

    def avg7(lst):
        vals = [c["pctChange7d"] for c in lst if isinstance(c.get("pctChange7d"), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else None

    snap_dt = to_kst(status.get("timestamp")) or now
    upd_dts = [to_kst(c.get("lastUpdated")) for c in coins if c.get("lastUpdated")]
    upd_dts = [d for d in upd_dts if d is not None]
    latest_upd = max(upd_dts) if upd_dts else None

    payload = {
        "meta": {
            "title": "코인 퀀트 데이터 (CoinMarketCap Basic API)",
            "generatedAt": now.isoformat(timespec="seconds"),
            "generatedAtKst": now.strftime("%Y-%m-%d %H:%M:%S"),
            "dataAsOf": snap_dt.isoformat(timespec="seconds"),
            "dataAsOfKst": snap_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "dataAsOfKstShort": snap_dt.strftime("%m-%d %H:%M"),
            "cmcTimestampUtc": status.get("timestamp"),
            "latestCoinUpdatedKst": latest_upd.strftime("%Y-%m-%d %H:%M:%S") if latest_upd else None,
            "requestedCount": REQUEST_LIMIT,
            "count": len(coins),
            "nonStableCount": len(non_stable),
            "stableCount": len(stable),
            "stableSymbols": [c["symbol"] for c in stable],
            "btcSymbol": btc["symbol"] if btc else None,
            "btcPriceUsd": btc["priceUsd"] if btc else None,
            "btcPctChange24h": btc["pctChange24h"] if btc else None,
            "avgChange7dTop10": avg7(top10_non_stable),
            "avgChange7dNonStable": avg7(non_stable),
            "top10NonStableCount": len(top10_non_stable),
            "up7dCount": sum(1 for c in non_stable if isinstance(c.get("pctChange7d"), (int, float)) and c["pctChange7d"] > 0),
            "activeTurnoverCount": sum(1 for c in non_stable if isinstance(c.get("volumeToMcapPct"), (int, float)) and c["volumeToMcapPct"] >= 5),
            "creditCount": status.get("credit_count") if status.get("credit_count") is not None else credit_count_hint,
            "elapsedSec": round(time.time() - started, 1),
            "currency": "USD",
            "units": {
                "priceUsd": "USD", "marketCapUsd": "USD", "volume24hUsd": "USD",
                "volumeToMcapPct": "%", "supplyRatioPct": "%",
                "pctChange1h": "%", "pctChange24h": "%", "pctChange7d": "%",
                "pctChange30d": "%", "pctChange60d": "%", "pctChange90d": "%",
                "circulatingSupply": "coin", "totalSupply": "coin", "maxSupply": "coin",
            },
            "fields": [
                "rank", "scoreRank", "symbol", "name", "slug", "cmcUrl",
                "priceUsd", "marketCapUsd", "volume24hUsd", "volumeToMcapPct",
                "pctChange1h", "pctChange24h", "pctChange7d", "pctChange30d", "pctChange60d", "pctChange90d",
                "circulatingSupply", "totalSupply", "maxSupply", "supplyRatioPct",
                "isStablecoin", "lastUpdated", "score", "grade", "parts", "coverage",
            ],
            "scoreWeights": SCORE_WEIGHTS,
            "scoreLabels": SCORE_LABELS,
            "scoreGradeScale": {"매우 우수": ">=80", "우수": ">=70", "양호": ">=55", "보통": ">=40", "낮음": "<40", "스테이블": "점수 제외"},
            "methodNote": (
                "CoinMarketCap API Basic(v1 listings/latest)의 시가총액 상위 50개 코인 데이터입니다. "
                "종합 점수(0~100)는 스테이블코인을 뺀 코인 안에서의 백분위 가중평균으로, "
                "중기 모멘텀(30일 등락률) 25% · 단기 모멘텀(7일 등락률) 20% · 장기 추세(90일 등락률) 15% · "
                "유동성(24h 거래대금 ÷ 시가총액, 거래회전율) 20% · 규모 안정성(log10 시가총액) 20% 입니다. "
                "값이 없는 항목은 빼고 남은 가중치를 다시 나눠 계산하며, 스테이블코인은 score=null·grade='스테이블'로 점수에서 제외합니다."
            ),
            "source": SOURCE_INFO,
            "disclaimer": "본 데이터는 CoinMarketCap 공개 시세·공급량 지표를 정리한 참고용 자료이며, 특정 코인의 매수·매도를 권유하지 않습니다.",
        },
        "coins": coins,
    }
    return payload


# ────────────────────────────── 인라인 HTML 주입 ──────────────────────────────
def inline_html(path, payload):
    """앱 HTML의 CRYPTO_QUANT_DATA_START/END 사이 <script id=\"crypto-quant-data\"> 안에 데이터를 심는다."""
    with open(path, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    pattern = re.compile(
        r'(<!-- CRYPTO_QUANT_DATA_START -->\s*<script id="crypto-quant-data" type="application/json">)(.*?)(</script>\s*<!-- CRYPTO_QUANT_DATA_END -->)',
        re.S,
    )
    new, n = pattern.subn(lambda m: m.group(1) + blob + m.group(3), html, count=1)
    if not n:
        print(f"  ! {path} 에서 코인 내장 데이터 위치(CRYPTO_QUANT_DATA_START/END)를 찾지 못했습니다", file=sys.stderr)
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"■ 앱 내장 코인 데이터 갱신: {path}  ({os.path.getsize(path) / 1024:.1f} KB)")
    return True



# ────────────────────────────── 메인 ──────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="코인 퀀트 데이터 수집기 (CoinMarketCap Basic API)")
    ap.add_argument("--out", default="downloads/crypto_quant_data.json", help="저장할 JSON 경로")
    ap.add_argument("--inline-html", default=None, help="내장 데이터를 함께 갱신할 앱 HTML 경로")
    ap.add_argument("--input-json", default=None, help="저장해 둔 CoinMarketCap 원본 응답 JSON (API 호출·크레딧 소비 없음)")
    ap.add_argument("--save-raw", default=None, help="이번에 받은 CoinMarketCap 원본 응답을 저장할 경로(선택)")
    args = ap.parse_args()

    started = time.time()
    raw = None
    if args.input_json:
        with open(args.input_json, encoding="utf-8") as f:
            raw = json.load(f)
        print(f"[CoinMarketCap] 저장된 응답 사용: {args.input_json} (API 호출 0회)")
    else:
        api_key = os.environ.get("CMC_API_KEY")
        if not api_key:
            print("! 환경변수 CMC_API_KEY 가 없습니다. (보관함 비밀값 CMC_API_KEY 를 셸에서 읽어야 합니다)", file=sys.stderr)
            return 2
        print("[CoinMarketCap] listings/latest 1회 호출 (limit=50, convert=USD, sort=market_cap · 1크레딧)")
        raw = fetch_listings(api_key)
        if args.save_raw:
            with open(args.save_raw, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False)
            print(f"  · 원본 응답 저장: {args.save_raw}")

    payload = build_payload(raw, started)
    meta = payload["meta"]

    out = args.out
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print(f"\n■ 저장 완료: {out}  ({os.path.getsize(out) / 1024:.1f} KB)")

    print(f"■ 수집 코인: {meta['count']}종목 (스테이블코인 {meta['stableCount']}개 제외 → 점수 대상 {meta['nonStableCount']}종목)")
    print(f"■ 스테이블코인: {', '.join(meta['stableSymbols'])}")
    print(f"■ 데이터 기준 시각(KST): {meta['dataAsOfKst']} (CMC {meta['cmcTimestampUtc']})")
    print(f"■ 소비 크레딧(CMC 응답 기준): {meta['creditCount']}  · 소요 {meta['elapsedSec']}초")
    print(f"■ 비트코인: ${meta['btcPriceUsd']:,} / 24h {meta['btcPctChange24h']}%")
    print(f"■ 상위 10(스테이블 제외 {meta['top10NonStableCount']}종목) 평균 7일 등락률: {meta['avgChange7dTop10']}%  · 비-스테이블 전체 평균: {meta['avgChange7dNonStable']}%")
    ranked = sorted([c for c in payload["coins"] if c.get("score") is not None], key=lambda c: c["score"], reverse=True)
    print("■ 종합점수 상위 5코인:")
    for i, c in enumerate(ranked[:5]):
        print(f"   {i + 1}. CMC #{c['rank']:>2} {c['symbol']:<5} {c['name'][:22]:22s} 점수 {c['score']:>5} ({c['grade']})  "
              f"가격 ${c['priceUsd']:,g}  시총 ${c['marketCapUsd']:,.0f}  7d {c['pctChange7d']}%  30d {c['pctChange30d']}%")
    print("■ 시가총액 상위 5코인:")
    for c in sorted(payload["coins"], key=lambda c: c["rank"] or 9999)[:5]:
        print(f"   CMC #{c['rank']:>2} {c['symbol']:<5} {c['name'][:22]:22s} 점수 {c['score']} ({c['grade']})  "
              f"가격 ${c['priceUsd']:,g}  시총 ${c['marketCapUsd']:,.0f}  7d {c['pctChange7d']}%  30d {c['pctChange30d']}%")

    if args.inline_html:
        ok = inline_html(args.inline_html, payload)
        if not ok:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
