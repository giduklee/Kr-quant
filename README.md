# 국내주식·미국주식·코인·공식 공시·환율·거시지표·경제 뉴스·백테스트 퀀트 스크리너 (프로토타입)

코스피·코스닥 주요 110종목의 **실제 시세·재무·배당 지표**, 미국 대형주 45종목의 **SEC EDGAR 재무·실적 지표**, 코인마켓캡 시가총액 상위 50개 코인의 **시세·모멘텀 지표**, OpenDART·SEC EDGAR의 **공식 공시 115건**, Frankfurter API·ECB·미국 재무부·한국은행 ECOS의 **환율·거시지표**(6개 통화 환율·30일 추이·환율 계산기·글로벌 금리·한국은행 ECOS 지표), 정책브리핑(문화체육관광부)·미국 연준·미국 SEC의 **경제·정책 뉴스**, 그리고 실제 과거 일별 종가로 이동평균·RSI·적립식 규칙을 돌려 보는 **🧪 백테스트 실험실**을 모아, 전략별로 골라 보는 모바일 웹앱입니다.
상단의 시장 전환 탭에서 **🇰🇷 국내주식**, **🇺🇸 미국주식 (SEC 재무)**, **🪙 코인**, **🏛️ 공식 공시**, **💱 환율·거시**, **📰 경제 뉴스**, **🧪 백테스트** 7개 탭을 오갈 수 있습니다(모바일 760px 이하에서는 짧은 라벨).
안드로이드 WebView 앱에 넣거나 GitHub Pages에 그대로 올릴 수 있게 **파일 한 장짜리 HTML**로 만들었습니다.
한국어 / EN 전환 버튼으로 7개 탭 전체가 새로고침 없이 바뀌며, 한국어 모드에서는 미국 SEC 공시 제목(8-K·10-Q·10-K 항목)과 미국 연준·SEC 보도자료 제목·요약을 한국어로 보여 줍니다. 코인·미국주식 카드와 상세 창에는 최신 USD/KRW 기준환율로 계산한 **원화 환산 참고가**도 표시합니다.

## 바로 보기

**https://giduklee.github.io/Kr-quant/**

휴대폰이나 PC 브라우저에서 위 주소를 열면 됩니다. 설치할 것도, 로그인할 것도 없습니다.
저장소 이름이 `Kr-quant`라서 주소의 `K`가 대문자입니다. 소문자로 치면 404가 나니 복사해서 쓰는 게 편합니다.
데이터가 파일 안에도 들어 있어서 인터넷이 느려도 화면은 바로 뜹니다.

## 파일

| 파일 | 설명 |
|---|---|
| `index.html` | **앱 본체.** 국내주식 110종목·미국주식 45종목·코인 50종목·공식 공시 115건 데이터가 안에 들어 있어 파일 하나만 열어도 바로 동작합니다. (GitHub Pages 첫 화면) |
| `kr_quant_data.json` | 국내주식 데이터 원본. 기준일시·출처·지표가 함께 들어 있습니다. 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_kr_quant.py` | 국내주식 데이터 수집 스크립트 (공공데이터포털 금융위원회 OpenAPI 3종 + 금융감독원 OpenDART 전자공시, 요청 간격 자동 조절) |
| `us_quant_data.json` | 미국주식 데이터 원본 (U.S. SEC EDGAR companyfacts XBRL · 10-K/10-Q). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_us_quant.py` | 미국주식 데이터 수집 스크립트 (SEC EDGAR companyfacts, 요청 간격 0.2초 이상 · User-Agent 명시) |
| `crypto_quant_data.json` | 코인 데이터 원본 (CoinMarketCap API Basic · 시가총액 상위 50종목). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_crypto_quant.py` | 코인 데이터 수집 스크립트 (CoinMarketCap v1 listings/latest 1회 호출=1크레딧, API 키는 환경변수 `CMC_API_KEY`로만 읽음) |
| `disclosures_data.json` | 공식 공시 데이터 원본 (국내 OpenDART 60건 · 미국 SEC EDGAR 55건, 총 115건). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_disclosures.py` | 공식 공시 수집 스크립트 (OpenDART 전자공시 · SEC EDGAR 10-K/10-Q/8-K, API 키는 환경변수로만 읽음) |
| `macro_fx_data.json` | 환율·거시지표 원본 (Frankfurter API 환율 6개 통화·30일 추이 · ECB 정책금리 · 미국 국채 수익률 · 한국은행 ECOS 6개 지표). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_macro_fx.py` | 환율·거시지표 수집 스크립트 (Frankfurter API · ECB Data Portal · U.S. Treasury · 한국은행 ECOS, ECOS_API_KEY는 환경변수로만 읽음) |
| `quant_news_data.json` | 경제 뉴스 원본 (정책브리핑 정책뉴스 API · 미국 연준 보도자료 RSS · 미국 SEC 보도자료 RSS, 제목·승인일·160자 이내 짧은 요약·원문 링크). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_quant_news.py` | 경제 뉴스 수집 스크립트 (문화체육관광부 정책브리핑 정책뉴스 API · U.S. Federal Reserve · U.S. SEC, 인증키는 환경변수 `DATA_GO_KR_API_KEY`로만 읽음, 실패 시 이전 데이터 유지) |
| `backtest_data.json` | 백테스트 실험실 원본 (대표 15종목의 실제 일별 종가 382거래일 · 2025-06-04 ~ 2026-12-23, 금융위원회 주식시세정보 OpenAPI). 앱이 이 파일을 먼저 읽어 최신 데이터로 바꿔 줍니다. |
| `fetch_backtest.py` | 백테스트 일별 종가 수집 스크립트 (금융위원회 주식시세정보 OpenAPI V3, 종목당 1~2회 호출, 인증키는 환경변수 `DATA_GO_KR_API_KEY`로만 읽음) |

## 데이터 새로 고치기 (영업일 다음 날 13시 이후에 돌리면 전날 종가 기준)

```bash
DATA_GO_KR_API_KEY=<공공데이터포털 인증키> OPENDART_API_KEY=<OpenDART 인증키> python3 fetch_kr_quant.py
DATA_GO_KR_API_KEY=<공공데이터포털 인증키> OPENDART_API_KEY=<OpenDART 인증키> python3 fetch_kr_quant.py --inline-html index.html
```

이 명령은 ① `kr_quant_data.json`을 새로 저장하고 ② `--inline-html`을 주면 앱 HTML(`index.html`) 안의 내장 데이터도 같이 바꿔 줍니다.
인증키는 환경변수 `DATA_GO_KR_API_KEY` · `OPENDART_API_KEY`로만 넘기고 파일·로그에는 남기지 않습니다.
OpenDART 고유번호 매핑(`corpCode.xml`)은 `downloads/opendart_corp_codes.json`에 7일 캐시로 재사용하며, `--refresh-corp-cache`로 강제로 새로 받을 수 있습니다.
종목 수를 늘리려면 `--kospi 100 --kosdaq 60` 처럼 주면 됩니다.
`--date 20261217` 처럼 기준일을 고정하거나, `--sleep 0.2`(공공데이터)·`--od-sleep 0.15`(OpenDART)처럼 요청 간격을 늘릴 수 있습니다.

공공데이터포털 금융위원회 API는 일 1회 갱신이며 **영업일 기준 전일 데이터**입니다(기준일로부터 영업일 하루 뒤 13시 이후 반영, 금요일 데이터는 차주 월요일 제공). 그래서 어느 날 돌려도 가장 최근에 공개된 영업일 종가가 들어갑니다.
OpenDART는 일 20,000건 한도이며, 스크립트가 요청 간격(기본 0.1초 → 분당 600회 이하)을 스스로 조절합니다.

고친 파일을 저장소에 올리면(`git push`) 1~2분 뒤 위 주소에 그대로 반영됩니다.

## 미국주식(SEC 재무) 데이터 새로 고치기

```bash
python3 fetch_us_quant.py --out us_quant_data.json --inline-html index.html
```

U.S. SEC EDGAR 의 `company_tickers.json` 으로 티커↔CIK 를 맞추고, `data.sec.gov/api/xbrl/companyfacts/CIK##########.json` 에서 10-K(연간)·10-Q(분기) XBRL 값을 읽습니다.
SEC Fair Access 규칙에 따라 User-Agent(`KrQuantScreener fulfill8888@gmail.com`)를 명시하고 요청 간격을 0.2초 이상(초당 5회 이하)으로 유지합니다. companyfacts 응답은 `.us_sec_cache/`에 캐시하며 `--refresh-cache`로 새로 받을 수 있습니다.
미국주식 인라인 데이터는 HTML 안 `<!-- US_QUANT_DATA_START -->` ~ `<!-- US_QUANT_DATA_END -->` 사이의 `<script id="us-quant-data">` 에 들어가고, 국내주식 스크립트(`fetch_kr_quant.py --inline-html index.html`)는 `<script id="kr-quant-data">` 만 바꾸므로 **국내주식을 갱신해도 미국주식 데이터는 그대로 남습니다.**
주가 시세(PER·PBR·배당수익률)는 포함하지 않으며, 재무·실적 공시 값만 사용합니다. 미국주식 종합 점수는 ROE 25% · 영업이익률 20% · 순이익률 20% · 매출성장률 20% · 부채안정성 15%의 백분위 가중평균입니다(없는 항목은 가중치 재정규화, 금융업은 부채안정성 제외).

## 코인(CoinMarketCap) 데이터 새로 고치기

```bash
CMC_API_KEY=<CoinMarketCap Basic API 키> python3 fetch_crypto_quant.py --out crypto_quant_data.json --inline-html index.html
```

CoinMarketCap Pro API 의 무료 Basic 플랜(v1) `cryptocurrency/listings/latest` 를 `start=1&limit=50&convert=USD&sort=market_cap` 으로 **1회 호출(1크레딧)** 해 시가총액 상위 50개 코인의 시세·거래대금·등락률·공급량을 받아옵니다.
API 키는 환경변수 `CMC_API_KEY` 에서만 읽고 파일·로그·커밋에는 남기지 않습니다.
`--input-json <저장한 CMC 원본 응답 JSON>` 을 주면 API 를 다시 부르지 않고(크레딧 추가 소비 없이) 같은 처리를 다시 할 수 있습니다.
코인 인라인 데이터는 HTML 안 `<!-- CRYPTO_QUANT_DATA_START -->` ~ `<!-- CRYPTO_QUANT_DATA_END -->` 사이의 `<script id="crypto-quant-data">` 에 들어가고, 국내주식(`<script id="kr-quant-data">`)·미국주식(`US_QUANT_DATA_START/END`) 스크립트는 이 블록을 건드리지 않도록 분리되어 있어 **국내주식·미국주식을 갱신해도 코인 데이터는 그대로 남습니다.**
코인 종합 점수(0~100)는 스테이블코인을 뺀 40종목 안에서의 백분위 가중평균입니다: 중기 모멘텀(30일 등락률) 25% · 단기 모멘텀(7일 등락률) 20% · 장기 추세(90일 등락률) 15% · 유동성(24h 거래대금 ÷ 시가총액, 거래회전율) 20% · 규모 안정성(log10 시가총액) 20%. 값이 없는 항목은 빼고 남은 가중치를 다시 나누며, 스테이블코인은 `score=null` · `grade='스테이블'` 로 점수에서 제외합니다.

## 공식 공시(OpenDART · SEC EDGAR) 데이터 새로 고치기

```bash
OPENDART_API_KEY=<OpenDART 인증키> python3 fetch_disclosures.py --out disclosures_data.json --inline-html index.html
```

- 국내 공시는 금융감독원 **OpenDART** 전자공시에서 최근 30일 · 퀀트 110종목의 핵심 공시(단일판매·공급계약, 실적/공정공시, 배당, 자사주, 지배구조, 주요사항보고 등 정정 포함) 최신 60건을 모읍니다. 임원·주주 소유상황, 주주명부폐쇄, 일괄신고, 특수관계인 거래 같은 정형 공시는 제외합니다.
- 미국 공시는 **U.S. SEC EDGAR**에서 최근 90일 · 45종목(미국주식 탭 유니버스)의 10-K·10-Q·8-K 최신 55건을 모읍니다. SEC Fair Access 규칙(초당 5회 이하 · User-Agent 명시)을 지켜 수집합니다.
- 인증키는 환경변수 `OPENDART_API_KEY`로만 읽으며 파일·로그·커밋에는 남기지 않습니다. 공시 원문 링크는 `dart.fss.or.kr` / `sec.gov`로 연결됩니다.
- 공시 인라인 데이터는 HTML 안 `<!-- DISCLOSURES_DATA_START -->` ~ `<!-- DISCLOSURES_DATA_END -->` 사이의 `<script id="disclosures-data">`에 들어가고, 국내주식(`kr-quant-data`)·미국주식(`US_QUANT_DATA_START/END`)·코인(`CRYPTO_QUANT_DATA_START/END`) 블록은 건드리지 않습니다.
- 한국어 모드에서 미국 공시 제목은 `8-K · 실적 발표 / 재무 상태`, `10-Q · 분기 보고서`, `10-K · 연간 보고서 (사업보고서)`, `8-K · 주주총회 투표 결과`, `8-K · 임원 변경`처럼 풀이해 보여 주고 원문 영문 제목을 작게 함께 표시합니다. EN 모드에서는 원문 영문 제목 그대로 표시합니다.

## 경제 뉴스(정책브리핑 · 미국 연준 · 미국 SEC) 데이터 새로 고치기

```bash
DATA_GO_KR_API_KEY="$DATA_GO_KR_API_KEY" python3 fetch_quant_news.py --out quant_news_data.json --inline-html index.html
```

- **국내 정책 (문화체육관광부_정책브리핑_정책뉴스_API · 공공데이터포털 15095335 · 공공누리 제1유형)** — `https://apis.data.go.kr/1371000/policyNewsService2/policyNewsList2` 를 호출합니다. 이 API는 한 번에 최대 3일 구간만 조회할 수 있어(`startDate`·`endDate` = `YYYYMMDD`) 오늘부터 최근 12일을 3일 구간 4회로 나눠 부르고 `NewsItemId` 로 중복을 제거합니다. 금리·물가·부동산·금융·증시·재정·세제·산업·통상·기술·디지털 키워드로 태그를 붙이고, 최신순으로 최대 28건(25~30건 범위)을 고릅니다. 키워드 매칭이 부족하면 최근 정책 항목을 `정책 일반` 태그로 보충합니다(`--policy-target`·`--lookback-days`·`--no-backfill`로 조절).
- **인증키** — `DATA_GO_KR_API_KEY` 환경변수에서만 읽으며 로그·오류 메시지·JSON·HTML·커밋에 남기지 않습니다. 인증키가 없거나 API 호출이 실패하면 직전 `quant_news_data.json`의 국내 항목을 그대로 유지하고 정상 종료(exit 0)합니다.
- **미국 연준(Federal Reserve Board)** — `https://www.federalreserve.gov/feeds/press_all.xml` (미국 정부 공공 데이터 · Public Domain).
- **미국 SEC** — `https://www.sec.gov/news/pressreleases.rss` (미국 정부 공공 데이터 · Public Domain). SEC Fair Access 규칙에 따라 User-Agent `KrQuantBot/1.0 (fulfill8888@gmail.com)`를 명시하고 요청 간격을 둡니다.
- **저작권 안전** — 전문(full text)을 저장하지 않고 **제목 + 160자 이내 짧은 요약(HTML·끝의 공공누리 안내·문의처 문구 제거) + 승인/발행일 + 원문 링크**만 저장합니다. 상업 언론사 기사·구글 뉴스 RSS·유료 뉴스 API는 쓰지 않습니다. 각 항목에 출처명(`정책브리핑 · 문화체육관광부`)과 배지(`공공누리 제1유형` / `US Gov Public Domain`)를 붙입니다.
- **한국어 / EN** — 연준·SEC 항목은 `titleEn`/`summaryEn`(영문 원문)과 `titleKo`/`summaryKo`(한국어 번역)를 함께 담습니다. 현재 피드 항목의 한국어 번역은 스크립트의 `KO_TRANSLATIONS` 표에 직접 정리해 두었고, 표에 없는 새 항목은 임의로 지어내지 않고 `[연준 · 통화정책] 영문 원문 제목`처럼 출처·태그를 붙인 한국어 접두어 + 영문 원문 제목으로 표시합니다. 새 항목을 한국어로 다듬으려면 `KO_TRANSLATIONS`에 `fed:…` / `sec:…` id로 (제목, 요약)을 추가하면 됩니다.
- **피드별 실패 시 이전 데이터 유지** — 한 피드가 실패해도 전체 빌드는 계속되고, 이전 `quant_news_data.json`에 있던 그 피드 항목을 유지합니다. 알려진 오류는 `meta.errors`에 남습니다.
- 인라인 데이터는 HTML 안 `<!-- QUANT_NEWS_DATA_START -->` ~ `<!-- QUANT_NEWS_DATA_END -->` 사이의 `<script id="quant-news-data">`에 들어가고, 기존 데이터 블록은 건드리지 않습니다.

## 🧪 백테스트 실험실 데이터 새로 고치기

```bash
DATA_GO_KR_API_KEY="$DATA_GO_KR_API_KEY" python3 fetch_backtest.py --out backtest_data.json --inline-html index.html
```

- **출처 (금융위원회_주식시세정보 · 공공데이터포털 15094808 · 공공누리 제1유형)** — `https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3` 에서 `likeSrtnCd`(종목코드) + `beginBasDt`/`endBasDt`(조회 기간)로 대표 15종목(KOSPI 12 · KOSDAQ 3)의 **실제 일별 종가(`clpr`)** 를 종목당 1~2회 호출로 받아옵니다. 가짜·임의 시뮬레이션 주가는 만들지 않습니다.
- **기간** — 기본 최근 570일(약 1년 6개월, 영업일 약 380일)을 받아 저장합니다. 60거래일 지표 준비 기간을 빼고도 1년 이상 백테스트할 수 있습니다.
- **인증키** — `DATA_GO_KR_API_KEY` 환경변수에서만 읽으며 로그·오류 메시지·JSON·HTML·커밋에 남기지 않습니다. 실패한 종목은 `meta.failed`에 남고 나머지 종목으로 계속 진행합니다.
- **인라인 데이터** — HTML 안 `<!-- BACKTEST_DATA_START -->` ~ `<!-- BACKTEST_DATA_END -->` 사이의 `<script id="backtest-data" type="application/json">`만 바꾸며, 기존 데이터 블록은 건드리지 않습니다.
- **계산 규칙** — 이동평균(5/20 · 20/60)·RSI(14) 신호는 종가로 계산해 같은 날 종가에 매수·매도한다고 가정합니다. 거래 비용을 켜면 매수 0.015% · 매도 0.20%를 반영합니다. 월초 적립식(DCA)은 기간 안 매달 첫 거래일에 초기 투자금을 똑같이 나눠 사고, 비교선(단순 보유)은 같은 돈을 첫날 한 번에 삽니다. 동일비중 포트폴리오는 15종목에 매일 같은 비중으로 투자한다고 가정한 지수(구성 종목 수익률의 평균)입니다. 배당은 반영하지 않습니다.
- **투자 권유 아님** — 과거 데이터로 계산한 모의 실험 결과이며 미래 수익을 보장하지 않습니다.

## 안드로이드 앱(WebView)으로 감쌀 때

- `assets/index.html` = 이 저장소의 `index.html`
- `assets/kr_quant_data.json` · `assets/us_quant_data.json` · `assets/crypto_quant_data.json` · `assets/disclosures_data.json` · `assets/macro_fx_data.json` · `assets/quant_news_data.json` · `assets/backtest_data.json` = 데이터 파일 (같은 폴더에 두면 앱이 자동으로 읽습니다)
- WebView 설정에서 `setJavaScriptEnabled(true)`, `setDomStorageEnabled(true)`만 켜면 됩니다.

## 퀀트 점수 계산법 (🇰🇷 국내주식)

지표를 **110종목 안에서 상대 비교(백분위)** 해서 0~100점으로 바꾸고, 가중 평균합니다.

| 항목 | 가중치 | 계산 |
|---|---|---|
| 가치 | 35% | PER 낮을수록 + PBR 낮을수록 |
| 퀄리티 | 30% | ROE 높을수록 + 영업이익률 높을수록 |
| 배당 | 20% | 배당수익률 높을수록 |
| 모멘텀 | 15% | 52주 최저~최고 범위에서 현재가가 높은 위치일수록 (현재 데이터 없음) |

- 자료가 없는 항목(예: 적자라 PER 없음)은 빼고, 남은 항목의 가중치를 다시 나눠 계산합니다.
- 현재 52주 가격 범위 지표는 제공 API가 없어 모멘텀을 빼고 가치·퀄리티·배당으로 계산합니다.
- 전략 프리셋: **종합 퀀트**(전체 점수순) · **저평가 가치**(PER≤10, PBR≤1.5) · **고배당**(배당수익률≥3%) · **퀄리티**(ROE≥15%, PBR≤3).

## 데이터 출처와 한계 (🇺🇸 미국주식 탭)

- 출처: **U.S. SEC EDGAR (data.sec.gov companyfacts XBRL · 10-K/10-Q)** — U.S. 정부 공개 데이터로 무료·상업적 이용이 가능합니다(SEC Fair Access 준수).
- 수집 대상: 미국 대표 대형주 45종목(AAPL·MSFT·NVDA·AMZN·GOOGL·META·TSLA·BRK-B·LLY·AVGO·JPM·V·WMT·XOM·MA·UNH·JNJ·PG·COST·HD·NFLX·ORCL·CRM·AMD·ADBE·CSCO·KO·PEP·MCD·ABBV·MRK·PFE·BAC·GS·MS·CAT·HON·INTC·QCOM·TXN·IBM·DIS·NKE·CVX·TMO).
- 매출액·영업이익·순이익·자기자본·부채총계·희석 EPS·주당 현금배당·최신 공시 양식(10-K/10-Q)·기준일·공시일·회계연도를 SEC XBRL 태그에서 추출합니다. 최신 10-Q가 최신 10-K보다 최근이면 `최근 회계연도 + 당기 누적(YTD) − 전년 동기 누적`으로 TTM을 구성합니다.
- **주가 시세(PER·PBR·배당수익률)는 포함하지 않습니다.**
- 영업이익 태그(`OperatingIncomeLoss`)가 없는 종목(금융업 등 13종목)은 영업이익률을 `–`로 표시하고 점수에서 제외합니다. 자기자본이 음수인 종목(MCD·ABBV)은 ROE·부채비율을 `–`로 표시합니다. 희석 EPS 태그가 없는 종목(V·BRK-B)은 EPS를 `–`로 표시합니다.
- 종합 점수(0~100)는 ROE 25% · 영업이익률 20% · 순이익률 20% · 매출성장률 20% · 부채안정성 15%의 백분위 가중평균이며, 값이 없는 항목은 빼고 남은 항목의 가중치를 다시 나눠 계산합니다. 금융업종은 부채비율이 사업모델상 크므로 부채안정성 항목을 점수에서 제외합니다.
- ExxonMobil 은 2026년 지주회사 재편으로 새 CIK(ExxonMobil Holdings Corporation)의 10-Q와 전신 CIK(Exxon Mobil Corporation)의 10-K/10-Q를 합쳐 계산했습니다(공시 각주에 표시).
- 종목을 누르면 상세 화면에서 최근 공시 기준일·양식, 매출·영업이익·순이익·자기자본·부채비율·EPS·주당배당금과 **SEC EDGAR 원문 공시 링크**를 볼 수 있습니다. 카드·상세의 원화 환산 참고가는 환율 탭의 USD/KRW 기준환율(Frankfurter API)로 계산한 참고값입니다.

## 데이터 출처와 한계 (🪙 코인 탭)

- 출처: **CoinMarketCap API (Basic · v1 `cryptocurrency/listings/latest`)** — 무료 Basic 플랜(월 15,000크레딧), 요청 1회(1크레딧)로 시가총액 상위 50종목을 수집합니다.
- 수집 항목: CMC 시가총액 순위, 티커·이름·슬러그, USD 가격, 시가총액, 24h 거래대금, 거래회전율(거래대금 ÷ 시가총액 %), 1h/24h/7d/30d/60d/90d 등락률, 유통량·총공급량·최대공급량, 유통비율(유통량 ÷ 최대공급량, 최대공급량이 없으면 총공급량), 마지막 갱신 시각, 스테이블코인 여부.
- 스테이블코인은 `tags` 에 `stablecoin`(또는 `usd-stablecoin`·`fiat-stablecoin`·`asset-backed-stablecoin`·`algorithmic-stablecoin`)이 있거나 달러 스테이블코인 티커인 경우 `isStablecoin: true` 로 표시합니다(이번 데이터 10종목: USDT·USDC·USDe·DAI·RLUSD·USDG·PYUSD·USD1·U·USDD).
- 종합 점수(0~100, 비-스테이블코인 40종목 기준 백분위 가중평균): 중기 모멘텀(30일 등락률) 25% · 단기 모멘텀(7일 등락률) 20% · 장기 추세(90일 등락률) 15% · 유동성(24h 거래회전율) 20% · 규모 안정성(log10 시가총액) 20%. 스테이블코인은 `score: null`, `grade: '스테이블'` 로 점수에서 제외합니다.
- 탭 필터: **전체(스테이블 제외)** · **메이저 Top 10** · **상승 모멘텀(7d+)** · **활발 거래(회전율 5%+)** · **스테이블 포함 전체**. 검색은 티커·코인명·슬러그, 정렬은 종합점수·시가총액·가격·24h/7d/30d 등락률·거래대금·거래회전율을 지원합니다.
- 달러(USD) 기준으로 표시하며, 카드·상세의 원화 환산 참고가는 환율 탭의 USD/KRW 기준환율(Frankfurter API)로 계산한 참고값입니다(실제 환전 환율과 다를 수 있음). 카드를 누르면 상세 화면에서 1h·24h·7d·30d·60d·90d 등락률, 유통량·최대공급량, 점수 산출 내역과 **CoinMarketCap 원문 링크**를 볼 수 있습니다.
- **본 데이터는 참고용 자료이며 특정 코인의 매수·매도를 권유하지 않습니다.**

## 데이터 출처와 한계 (🇰🇷 국내주식)

- 출처: **금융위원회 (공공데이터포털 OpenAPI · 주식시세정보 / KRX상장종목정보 / 기업 재무정보) · 금융감독원 (OpenDART 전자공시 · 배당 및 금융업 재무정보)**
  - 금융위원회_주식시세정보(15094808) · 금융위원회_KRX상장종목정보(15094775): 공공누리 제1유형(출처표시)
  - 금융위원회_기업 재무정보(15043459): 이용허락범위 제한 없음
  - 금융감독원 OpenDART 전자공시: 금융감독원 제공(상업적 이용 가능) — 배당에 관한 사항(`alotMatter`), 단일회사 전체 재무제표(`fnlttSinglAcntAll`)
  - 갱신 주기: 일 1회 · 영업일 기준 전일 데이터 (영업일 하루 뒤 13시 이후 반영)
- PER·PBR은 시세 기준일 시가총액을 최근 확정 사업연도(연결 우선, 없으면 별도)의 당기순이익·자본총계로 나눠 계산했습니다. ROE는 당기순이익 ÷ 자본총계, 영업이익률·순이익률은 매출액 대비, EPS·BPS는 상장주식수 기준, 부채비율은 재무제표 부채비율입니다.
- 배당은 OpenDART 사업보고서(2025 사업연도 우선, 없으면 2024)의 **주당 현금배당금(보통주)**을 쓰고, 배당수익률은 현재가 기준 `주당배당금 ÷ 현재가 × 100`으로 계산했습니다(110종목 중 85종목 배당 공시 확인).
- 은행·보험·증권 등 금융업 종목(11종목)의 재무제표는 OpenDART 전자공시(연결 우선, 없으면 별도)로 보완했으며, 회사마다 계정 이름이 달라 매출액은 매출액/영업수익/보험수익/이자수익 중 해당하는 값을 씁니다. 순이익·자본은 지배주주 귀속 값을 우선했습니다.
- 52주 최고/최저·외국인 보유율은 제공 API가 없어 `–`로 표시합니다.
- **본 앱은 공개된 재무·시세 지표를 정리해 제공하는 참고용 도구이며, 특정 종목의 매수·매도를 권유하지 않습니다.**

## 데이터 출처와 한계 (📰 공식 공시 탭)

- 출처: **금융감독원 OpenDART 전자공시**(상업적 이용 가능) · **U.S. SEC EDGAR**(공개 데이터, 무료·상업적 이용 가능).
- 구성: 최신 **115건** — 국내 OpenDART **60건**(2026-12-16 ~ 2026-12-22, 최근 30일) · 미국 SEC EDGAR **55건**(2026-11-17 ~ 2026-12-17, 최근 90일).
- 필터: 시장(전체 · 🇰🇷 국내 · 🇺🇸 미국)과 카테고리(실적 · 배당·자사주 · 계약·투자 · 지배구조 · 주요공시 · 지분 · 증자·채권 · 기타). 검색은 기업명·티커·공시 제목을 대상으로 합니다.
- 공시 카드에는 시장 배지(KR/US) · 공시일 · 카테고리 배지 · 티커·회사명 · 제목 · `원문 보기`(EN: `View Filing`) 링크가 표시되며, 링크는 새 창으로 `dart.fss.or.kr` / `sec.gov` 원문을 엽니다.
- 한국어 모드의 미국 공시 제목은 SEC 8-K/10-Q/10-K 항목명을 쉬운 한국어로 풀이한 것이고 원문 영문 제목을 함께 표시합니다. EN 모드에서는 원문 영문 제목 그대로 표시합니다.
- **본 화면은 공개 공시 원문 링크를 정리한 참고용 자료이며, 투자 권유가 아닙니다.**

## 환율·거시지표(Frankfurter · ECB · U.S. Treasury · 한국은행 ECOS) 데이터 새로 고치기

```bash
python3 fetch_macro_fx.py --out macro_fx_data.json --inline-html index.html
ECOS_API_KEY=<한국은행 ECOS 인증키> python3 fetch_macro_fx.py --out macro_fx_data.json --inline-html index.html
```

- **환율 (Frankfurter API v2)** — API 키 없이 무료·상업적 이용 가능(ECB 일별 기준환율 기반). `https://api.frankfurter.dev/v2/rates?base={base}&quotes=KRW&from=…&to=…`로 **USD/KRW · JPY(100)/KRW · EUR/KRW · CNY/KRW · GBP/KRW · HKD/KRW** 6개 통화의 최신 기준환율과 최근 30일 일별 추이를 받아 전일/7일/30일 변동률과 30일 최고·최저를 계산합니다.
- **ECB 정책금리 (ECB Data Portal)** — 예치금리(DFR)·기준금리(MRR_FR)를 공개 통계 API(`data-api.ecb.europa.eu`, 키 없음)에서 받아 최근 변경일과 변경 폭(bp)을 계산합니다. ECB 응답이 느려 최근 400개 영업일만 요청하고 타임아웃·재시도를 둡니다.
- **미국 국채 수익률 (U.S. Department of the Treasury)** — `home.treasury.gov`의 Daily Treasury Par Yield Curve Rates(미국 정부 공공 데이터, Public Domain)에서 2년·10년·30년물과 10Y−2Y 장단기 금리차를 가져옵니다.
- **한국은행 ECOS** — 환경변수 `ECOS_API_KEY`가 있을 때만 `ecos.bok.or.kr` Open API를 호출합니다. **한국은행이 직접 작성한 통계만** 수집하며, `StatisticTableList`의 작성기관(`ORG_NAME`)이 `한국은행`인 표만 허용합니다(기준금리는 표 목록의 `ORG_NAME`이 비어 있으나 표·항목명이 ‘한국은행 기준금리’인 한국은행 자체 통계로 확인되어 허용).
  - 한국은행 기준금리 (`722Y001` · 항목 `0101000` · 일별)
  - 시장금리(일별) (`817Y002` · 국고채 3년 `010200000` · 국고채 10년 `010210000` · CD 91일 `010502000`)
  - 소비자심리지수 CSI (`511Y002` · `FME` · 월별) · 기대인플레이션율 1년 (`511Y003` · `FMB` · 월별)
  - **타 기관 작성 표(서울외국환중개 원/달러 환율, 한국거래소 지표 등)는 상업적 이용에 별도 승인이 필요하므로 수집하지 않습니다.** 환율은 계속 Frankfurter API를 사용합니다.
  - **보안:** `ECOS_API_KEY`는 `os.environ`에서만 읽고 로그·에러 메시지·파일·JSON·HTML·커밋 어디에도 남기지 않습니다. 요청 URL에 키가 들어가므로 오류 메시지는 URL 없이 타입·상태코드만 기록하고, 키가 섞일 수 있는 문자열은 `[redacted]`로 가립니다.
- `--inline-html index.html`을 주면 HTML 안 `<!-- MACRO_FX_DATA_START -->` ~ `<!-- MACRO_FX_DATA_END -->` 사이의 `<script id="macro-fx-data" type="application/json">` 블록만 바꿉니다. 기존 `kr-quant-data` · `US_QUANT_DATA_START/END` · `CRYPTO_QUANT_DATA_START/END` · `DISCLOSURES_DATA_START/END` 블록은 그대로 유지됩니다.
- `ECOS_API_KEY`가 없거나 ECOS 요청이 실패하면 ECOS 항목만 건너뛰고 `meta.ecosErrors`에 기록합니다. 앱은 이때 “한국은행 ECOS 연동 시 추가 가능” 안내 박스를 보여 줍니다.
- 산출 JSON: `{ meta, fxOrder, fx: { usd_krw, … }, macro: [ECB·미국 국채], ecos: [한국은행 지표] }`.

## 데이터 출처와 한계 (💱 환율·거시 탭)

- **환율 카드**: 현재가(원화), 전일/7일/30일 변동률, 최근 30일 SVG 스파크라인, 30일 최고·최저. 30일 추이는 최근 30일(30일 전 ~ 기준일) 일별 값입니다.
- **환율 계산기**: 달러·엔·유로·위안·파운드·홍콩달러 ↔ 원화 양방향 계산(적용 환율·기준일 표시).
- **글로벌 금리·거시**: ECB 예치금리·기준금리, 미국 국채 2년·10년·30년물, 10Y−2Y 금리차.
- **한국은행 ECOS**: 한국은행 기준금리(변경일·변경폭), 국고채 3년/10년·CD 91일(전일 대비 bp), 소비자심리지수·기대인플레이션율(전월 대비).
- **원화 환산 참고가**: 코인 탭과 미국주식 탭의 카드·상세 창에 최신 USD/KRW 기준환율로 계산한 참고가를 표시합니다.
- 일별 고시 기준환율은 실제 은행·카드사 환전 고시와 차이가 있을 수 있으며, **본 탭은 공개 지표를 정리한 참고용 자료로 투자 권유가 아닙니다.**

## 데이터 출처와 한계 (📰 경제 뉴스 탭)

- 출처: **정책브리핑(문화체육관광부) 정책뉴스 API** — 공공데이터포털 `15095335` · 공공누리 제1유형(출처표시 · 상업적 이용 가능) · **U.S. Federal Reserve Press Releases** · **U.S. SEC Press Releases**.
- 구성: 전체 **73건** — 정책브리핑 **28건**(경제 키워드 28건 + `정책 일반` 0건) · 미국 연준 **20건** · 미국 SEC **25건** (2026-12-25 수집 기준, KST 승인/발행일 기준 · 정책브리핑 2026-12-18~12-24).
- 필터: 출처(전체 · 정책브리핑 · 미국 연준(Fed) · 미국 SEC). 검색은 제목(한/영)·요약(한/영)·태그·출처명을 대상으로 합니다.
- 카드에는 출처 배지(`🇰🇷 정책브리핑` / `🇺🇸 Fed` / `🇺🇸 SEC`) · 발행일 · 태그 · 라이선스 배지(`공공누리 제1유형` / `US Gov Public Domain`) · 제목 · 짧은 요약(160자 이내) · `출처: …` · `원문 보기 ↗` 링크가 표시되며, 링크는 새 창(`target="_blank" rel="noopener"`)으로 원문을 엽니다.
- 한국어 모드의 미국 연준·SEC 카드는 한국어 제목·요약을 보여 주고 원문 영문 제목을 작게 함께 표시합니다. EN 모드에서는 영문 원제·영문 요약을 보여 주며, 정책브리핑 항목은 한국어 원문만 제공되어 한국어 원문 제목을 `Korean original (Policy Briefing)` 표시와 함께 그대로 보여 줍니다.
- **출처 명시 · 원문 링크 제공 · 저작권 안전 공개 데이터** — 전문이나 상업 언론사 기사, 구글 뉴스 RSS, 유료 뉴스 API는 사용하지 않습니다.
- **본 탭은 공개 정책 자료와 공식 보도자료를 정리한 참고용 자료이며 투자 권유가 아닙니다.** 정책브리핑 저작물은 문화체육관광부가 공공누리 제1유형으로 개방한 자료이고, 연준·SEC 자료는 미국 정부 공공 데이터(Public Domain)입니다.

## 데이터 출처와 한계 (🧪 백테스트 탭)

- 출처: **금융위원회 주식시세정보(공공데이터포털 15094808 · 공공누리 제1유형 · 상업적 이용 가능)** 의 실제 일별 종가.
- 구성: 대표 **15종목**(KOSPI 12 — 삼성전자·SK하이닉스·LG에너지솔루션·삼성바이오로직스·현대차·기아·셀트리온·KB금융·NAVER·카카오·한화에어로스페이스·두산에너빌리티 / KOSDAQ 3 — 알테오젠·에코프로비엠·에코프로) · **382거래일(2025-06-04 ~ 2026-12-23)** · 추가로 **대표 15종목 동일비중 포트폴리오** 옵션.
- 컨트롤: 종목(포트폴리오 포함 16개) · 전략(단순 보유 · MA 5/20 · MA 20/60 · RSI 14(30↓ 매수/70↑ 매도) · 월초 적립식 DCA) · 기간(3개월 · 6개월 · 1년 · 전체) · 초기 투자금(100만·500만·1,000만·3,000만) · 거래 비용 토글(매수 0.015% · 매도 0.20%).
- 결과: 최종 평가금 · 총 수익률 · 단순 보유 대비 초과수익 · 최대 낙폭(MDD) · 매매 횟수 · 승률, 내 전략 vs 단순 보유 누적 자산 SVG 차트, 매매 기록 표(최근 20건).
- 한계: 이동평균·RSI 신호는 종가로 계산해 같은 날 종가 체결로 가정하고, 배당·분배금·슬리피지·호가 차이는 반영하지 않습니다. 전체 기간은 지표 준비 기간(60거래일) 이후부터 계산합니다. **과거 성과는 미래 수익을 보장하지 않으며 투자 권유가 아닙니다.**
