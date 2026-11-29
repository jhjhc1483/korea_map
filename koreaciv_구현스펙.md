# koreaciv 구현 스펙: 한반도판 usaciv

작성일: 2026-11-28 · 용도: Claude Code에 그대로 넘기는 작업 지시서. 사람이 정할 것은 맨 끝 「시작 전에 정할 것」에 모았다.

## 1. 개요

koreaciv는 Karpathy의 [usaciv](https://karpathy.ai/usaciv/)(MIT)를 한반도 전체로 옮긴 정적 시각화 사이트다. 남한은 시군구 공식 통계로 원본 수준의 화면을 만든다. 북한은 위성·전지구 자료로 지형과 인구 분포를 남한과 같은 품질로 그린다. 결과물은 인터넷 PC에서 만들고, 국방망 PC로는 폴더째 옮겨 더블클릭으로 연다.

- **만드는 것**: 헥스 지형, 시도 경계, 도시 배너와 수확량, 렌즈, 자원·시설·불가사의, 도시 화면, 고문단, 자료 연감(Almanac).
- **범위**: 남한 전역(제주·울릉도·독도 포함)과 북한 전역. 중국·러시아·일본 땅은 배경으로만 그린다.
- **하지 않을 것**: 군사시설 레이어, 원본 포크의 게임 모드(Presidency 등), 서버·실시간 데이터, 근거 자료가 없는 북한 시군 단위 경제 수치 추정.

## 2. 출발점: 대만판을 포크한다

원본보다 대만판 [taiwanciv](https://github.com/i-am-alvin/taiwanciv)를 포크한다. 대만판은 미국 밖으로 옮기는 일을 이미 한 번 했다. 프런트엔드와 데이터 계약은 1:1로 두고 자료원만 바꿨으며, 그 규칙을 `docs/PORTING.md`에 적어 두었다. 미국용 빌더는 `pipeline/build_us/`에 보관돼 있어 하나씩 옮겨 쓰기 쉽다.

원본 구조(바꾸지 않는다):

- 정적 사이트: ES 모듈 + Canvas 2D, 프레임워크·npm·빌드 없음. 대만판 기준 웹 JS 약 2만6천 줄, 데이터 약 3.6 MB.
- 데이터 파이프라인: 파이썬 표준 라이브러리만 쓴다(`uv run python -m pipeline all`).
- `check`가 관문이다. 모든 줄이 PASS·NOTE·WARN·FAIL로 나오고, FAIL이 하나라도 있으면 종료 코드 1.
- 출처 관리: 내려받은 파일마다 URL·sha256·날짜가 매니페스트에 남고, Almanac에 그대로 나온다.

```
[인터넷 PC]
 공개 자료 ──fetch──> data/raw/<id>/ ──process──> data/interim/<id>.json
                                                      │
                                                   builders
                                                      ▼
                                               web/data/*.json ──check (FAIL이면 중단)
                                                      │
                     ┌────────────────────────────────┴───────────────┐
                     ▼                                                ▼
            web/ 그대로 (웹 공개용)                  pipeline package --intranet
                                                    → koreaciv-내부망/ (app.js + data/*.js)
                                                                      │ 자료 반입
[국방망 PC]                                                            ▼
                                                      index.html 더블클릭 (file://)
```

| 구분 | 그대로 쓴다 | 바꾼다 | 새로 만든다 |
| --- | --- | --- | --- |
| 프런트엔드 | 렌더러, 타일 아트, 확장 API, URL 상태(`#at=x,y,zoom`) | UI 문구 한국어화, 원화 표기 | 남북 구분 표시, 북한 요약창 |
| 파이프라인 core | fetch, hexgrid, store, Source 기반 클래스 | geo.py 투영 상수, HEX_KM | 수동 다운로드·API 키 처리 |
| 자료원 | srtm15, worldcover, natural_earth, OSM 모듈(범위만 변경) | 대만 통계 자료원 전부 | kr_*, kp_*, ghs_pop |
| 빌더 | 출력 계약(world, yields, lenses, cities 등) | REQUIRES를 한국 자료원으로 | 북한 null 처리 |
| 문서 | DATA_CONTRACTS.md | catalog_zh.py → catalog_ko.py | docs/PORTING_KO.md |

대만판에서 그대로 가져올 규칙은 세 가지다.

1. 코드에 데이터 숫자를 직접 적지 않는다. 무엇을 보여 줄지 고르는 목록만 허용하고, 고른 규칙을 출력 파일에 적는다.
2. 못 받은 값은 0이 아니라 null이다.
3. 표끼리는 이름이 아니라 코드로 잇는다.

## 3. 지도 공간: 범위·투영·헥스 크기

헥스 반지름(꼭짓점까지) 3 km를 기본값으로 한다. 한반도 육지가 약 9,400개 헥스가 되어, 원본(미국 본토 약 5,000개)보다 조금 촘촘하다. 원본의 「25 km 헥스」도 반지름 기준이다(헥스 하나 약 1,600 km²).

- **범위(지도 창)**: 경도 124.0–132.2°E, 위도 32.9–43.2°N. 마라도·독도·백령도와 북한 최북단이 들어간다. 창 안의 중국·러시아·일본 땅은 foreign(-2)으로 두고 Natural Earth로 그린다.
- **투영**: 원본과 같은 Albers 정적도법. `geo.py`의 `TW_ALBERS`를 `KOREA_ALBERS = {lat1: 34.5, lat2: 41.5, lat0: 38.0, lon0: 127.5}`로 바꾼다. 표준위선이 제주와 함북 사이를 감싼다.
- **헥스**: 프런트엔드가 반지름 25 지도 단위에 맞춰져 있어 `HEX_RADIUS = 25`는 그대로 두고, 실제 크기는 `HEX_KM`(환경 변수 `KOREACIV_HEX_KM`)로만 정한다. 대만판은 2.0 km에 육지 3,548개, 전체 약 2.2만 개였다.
- **고도 표본**: SRTM15+ 조회는 한 칸씩 건너(`:2:`, 약 30초 간격) 받는다. 헥스당 표본이 30개 안팎이라 대만판(30~70개)과 비슷하고, 파일은 4분의 1로 준다.
- **작은 섬**: 독도(약 0.19 km²)처럼 헥스보다 작은 섬은 육지 판정에서 빠진다. 대만판도 작은 섬 하나를 빼고 그렸다. 한국판은 `ISLANDS_ALWAYS`(보여 줄 섬 이름 목록: 독도, 마라도, 백령도, 연평도 등)를 두고, 위치는 경계 폴리곤에서 구해 그 헥스를 섬 타일로 만든다.

| 반지름 | 헥스 하나 | 한반도 육지 헥스 | 창 전체 헥스 | 판단 |
| --- | --- | --- | --- | --- |
| 25 km(원본) | 약 1,600 km² | 약 140 | 약 500 | 너무 거칠다 |
| 4 km | 약 42 km² | 약 5,300 | 약 2만 | 내부망 PC가 느릴 때의 대안 |
| 3 km(기본) | 약 23 km² | 약 9,400 | 약 3.5만 | 시군구 대부분이 보인다 |
| 2 km | 약 10 km² | 약 2.1만 | 약 7.9만 | 렌더링 부담이 대만판의 3.6배 |

육지 면적은 남북 합계 약 22만 km², 창은 약 82만 km²로 잡은 어림값이다(헥스 면적 = 2.598 × 반지름²). 헥스보다 작은 구(부산 중구 약 2.8 km², 서울 중구 약 10 km²)는 헥스를 못 가질 수 있다. 원본의 `county_samples`(헥스당 7점 표본)가 렌즈 값을 면적 비중으로 나눠 주고, `check`는 헥스가 없는 시군구 수를 NOTE로 보고한다. 그런 구도 검색과 Explorer에서는 찾을 수 있다.

## 4. 지도 단위 대응표

원본의 state·county·city 자리에 남한은 시도·시군구·시군을, 북한은 도급·시군급 단위를 넣는다. 필드 id는 원본 것을 그대로 쓰고(프런트엔드가 그 이름으로 연결한다), 뜻이 달라진 필드는 `docs/PORTING_KO.md`에 표로 적는다.

| 원본 | 남한 | 북한 | id 규칙 |
| --- | --- | --- | --- |
| state | 시도 17개 | 도·직할시·특별시(geoBoundaries ADM1) | 남: `KR-` + 시도코드 2자리, 북: `KP-` + OCHA P-code |
| county | 시군구 약 229개(기초자치단체 + 제주 행정시 2, 일반구는 소속 시로 합침) | 시·군·구역 179개(geoBoundaries ADM2, 2019년 기준) | 남: 시군구코드 5자리, 북: OCHA P-code |
| city(metro) | 시·군(특별·광역시는 자치구를 묶어 하나) | 2008 인구조사의 시(평양은 구역을 묶어 하나) | city id = 대표 county id, 광역시는 시도 id |
| nation | 대한민국(상단 막대) | 별도 「북한 요약」 창 | — |

- **코드가 두 체계다.** 행정안전부 행정표준코드(종로구 11110)와 국가데이터처(옛 통계청) 행정구역분류 코드가 다르다. KOSIS·SGIS 자료는 통계청 코드를 쓴다. 첫 자료원으로, 두 코드를 잇는 `kr_codes` 대응표를 통계분류포털의 연계표에서 만든다.
- **기준일을 하나로 고정한다.** 최근 개편이 코드를 바꿨다: 강원특별자치도(2023년 6월, 42→51), 군위군 경북→대구(2023년 7월), 전북특별자치도(2024년 1월, 45→52). 기준일보다 오래된 자료는 대응표로 옮기고, 옮긴 건수를 `check`가 NOTE로 보고한다.
- **일반구**: 시 단위로만 나오는 자료가 많아 소속 시로 합친다(예: 수원시 4개 구 → 수원시).
- **북한 한글 이름**: geoBoundaries 이름은 로마자다. 통일부 북한정보포털의 행정구역 자료와 맞춘 `kp_names` 대응표로 한글 이름을 붙인다. 2008년 인구조사 단위와 2019년 경계가 어긋나는 시군은 대응표에 표시하고, 연결 못 한 건수를 `check`가 보고한다.
- **남북 경계**: 육상 경계는 두 경계 자료가 맞닿는 선으로 그린다. 해상 경계선은 그리지 않는다.

## 5. 데이터 출처 1: 남북 공통(전지구 자료)

지형·토지피복·인구 분포는 남북을 같은 전지구 자료로 그린다. 그래야 군사분계선 양쪽이 같은 기준으로 보이고, 북한도 남한과 같은 품질이 된다. 앞의 네 가지는 대만판 모듈을 범위만 바꿔 쓴다.

| 자료 | 제공처 | 쓰는 곳 | 받는 방법·조건 |
| --- | --- | --- | --- |
| [SRTM15+ V2](https://topex.ucsd.edu/WWW_html/srtm15_plus.html) | Scripps, NOAA ERDDAP | 고도, 음영, 수심, 산지·구릉 판정 | ERDDAP CSV, 퍼블릭 도메인. `srtm15.py` 범위만 변경 |
| [ESA WorldCover 10 m 2021](https://esa-worldcover.org/en) | ESA, AWS Open Data | 토지피복, 산림·농지·시가지 비율 | COG의 1/16 레벨을 HTTP 범위 요청으로, CC BY 4.0. 창에 걸치는 3° 타일 전부 |
| [Natural Earth 1:10m](https://www.naturalearthdata.com/) | Natural Earth | 주변국 땅, 큰 강·호수 | 퍼블릭 도메인 |
| [OpenStreetMap](https://www.openstreetmap.org/) | OSM 기여자, Overpass | 고속도로·철도·항만·공항·발전소 위치, 하천, 국립공원 경계 | ODbL 1.0. 북한은 간선만 쓰고, 군사 태그는 전부 제외 |
| [GHS-POP R2023A](https://registry.opendata.aws/ghs-pop/) | EU JRC | 남북 같은 기준의 인구밀도 렌즈, 북한 헥스 인구 | AWS S3(계정 불필요), CC BY 4.0. 3초 WGS84 격자, 2025년 시점 |
| [geoBoundaries PRK](https://www.geoboundaries.org/api/current/gbOpen/PRK/ADM2/) | WFP·OCHA ROAP | 북한 도·시군 경계(ADM2 179개, 2019년 기준) | GeoJSON 직접 다운로드, CC BY 3.0 IGO |
| [UNESCO 세계유산 목록](https://whc.unesco.org/en/list/) | UNESCO | 남북 공통 불가사의 | 공개 목록. 이용 조건은 구현 전에 확인 |
| (선택) [Copernicus DEM GLO-30](https://registry.opendata.aws/copernicus-dem/) | ESA·Airbus | 헥스별 경사 통계. 착륙 가능지역 분석의 바탕 | 키 없음, 출처 표기 조건 |
| (선택) [VIIRS 야간 불빛](https://blackmarble.gsfc.nasa.gov/) | NASA Black Marble | 북한 경제활동 대리 렌즈 | Earthdata 무료 로그인 필요(키 정책 예외) |

GHS-POP은 인구조사를 건물 분포로 나눈 모델 추정치다. 남한 도시 배너·수확량에는 쓰지 않고(공식 통계가 있다), 남북을 나란히 보는 렌즈에만 쓴다.

## 6. 데이터 출처 2: 남한

남한 통계는 대부분 KOSIS에 있고, KOSIS API는 무료 인증키가 있어야 한다([개발 가이드](https://kosis.kr/openapi/devGuide/devGuide_0201List.do)). 그래서 원본의 「키 없이 받는다」 원칙에서 한 발 물러서고, 키는 환경 변수로만 받는다. 호출은 분당 200회, 1회 40,000셀까지다([서비스 소개](https://kosis.kr/openapi/introduce/introduce_01List.do)).

| 자료 | 기관 | 쓰는 곳 | 받는 방법 |
| --- | --- | --- | --- |
| 센서스경계 행정동경계 | 국토교통부 | 헥스의 소속 시도·시군구, 시도 경계 | [공공데이터포털 파일](https://www.data.go.kr/catalog/15125055/fileData.json). 행정동을 시군구로 합침 |
| 주민등록 인구(연령별) | 행정안전부 | 도시 배너 인구, 인구 증감, 고령 비율 | 주민등록 인구통계 다운로드 |
| 시군구 지역내총생산(GRDP) | 각 시도, KOSIS | Gold | KOSIS API. 시도마다 추계 방식이 달라 렌즈 설명에 적는다 |
| 전국사업체조사(산업별 종사자) | 국가데이터처 | Production·Science·Culture, 도시 지구(LQ) | KOSIS API, 시군구 × 산업 대·중분류 |
| 지역별고용조사 | 국가데이터처 | Food(농림어업 취업자), 고용률·실업률 | KOSIS API, 시·군 단위 |
| 인구주택총조사 | 국가데이터처 | 대졸 비율, 자가 점유율, 시민(연령·교육·직업) | KOSIS API. 표본 항목은 5년 주기 |
| 외국인주민 현황 | 행정안전부 | 외국인 주민 비율 렌즈 | 공공데이터포털 파일 |
| 아파트 매매 실거래가 | 국토교통부 | 주택가격 렌즈 | 공공데이터포털 API(서비스키) |
| 의료인력 현황 | 건강보험심사평가원 | 인구 1만 명당 의사 수 | 공공데이터포털 |
| 발전설비 현황 | 한국전력거래소 | 발전소 용량(위치는 OSM) | 공공데이터포털 파일 |
| 가행 광산 현황 | 한국광해광업공단 | 광산 자원 | 공공데이터포털 파일 |
| 항만별 물동량 | 해양수산부 | 항만 순위 | 해운항만물류정보 통계 파일 |
| 공항별 여객 | 국토교통부 항공정보포털 | 공항 등급 | 통계 파일 |
| 대학 연구비 | 한국연구재단, 대학알리미 | 연구비 상위 대학 불가사의 | 파일 |
| 국립공원 탐방객 | 국립공원공단 | 국립공원 불가사의 | 공공데이터포털 |
| 국보·사적 | 국가유산청 | 랜드마크 불가사의 | 국가유산 공간정보 |
| 재해연보(시군구 피해액) | 행정안전부 | 재해 렌즈 | 연보 파일 |
| 지역 간 화물 OD | 한국교통연구원 KTDB | 교역로 | 이용 신청. 못 받으면 교역로는 뺀다 |

- **통계표 ID는 여기 적지 않는다.** 각 자료원을 만들 때 KOSIS 검색으로 확정해 그 모듈의 `SourceInfo`에 적는다. 추측한 ID로 코드를 짜지 않는다.
- **키**: `KOSIS_API_KEY`, `DATA_GO_KR_KEY` 환경 변수로만 받는다. 매니페스트에 남는 URL에서는 키 파라미터를 지운다.
- **수동 자료**: 로그인이나 신청이 필요한 파일은 `fetch()`가 어디서 무엇을 받아 어느 폴더(`data/raw/<id>/`)에 둘지 안내하고 멈춘다. 파일이 있으면 sha256을 기록하고 진행한다.
- **인코딩**: 공공 파일은 CP949가 많다. 자료원에서 UTF-8로 바꾼 뒤 interim에 쓴다.
- **표준 라이브러리만**: xlsx는 zipfile + xml로, shp는 struct로 읽는다. 대만판의 `_pdf_text.py`는 PDF 연보에 그대로 쓴다.

## 7. 데이터 출처 3: 북한

북한은 지형·토지피복·인구 분포까지만 남한과 같은 품질이다. 시군 단위 경제·고용·소득 자료는 공개된 것이 없어서 null로 두고, 국가 단위 추정치만 「북한 요약」 창에 보인다.

| 자료 | 기관 | 쓰는 곳 | 주의 |
| --- | --- | --- | --- |
| 행정구역 경계 | geoBoundaries(WFP·OCHA ROAP) | 도·시군 179개 | 2019년 기준. 이후 개편은 반영 안 됨 |
| 2008년 인구일제조사 국가보고서 | 북한 중앙통계국(UNFPA 지원) | 시군별 인구, 도시 배너 크기 | 마지막 인구조사. 전국 24,052,231명. 군 막사 거주 702,372명은 도·시군 집계에 없다 |
| GHS-POP 2025 | EU JRC | 헥스 인구, 인구밀도 렌즈 | 모델 추정치 |
| 「2025년 북한 경제성장률 추정 결과」 | 한국은행 | 요약 창: 명목 GNI, 1인당 GNI, 대외교역 | 국가 단위만. 한국 가격·부가가치율을 적용한 추정이라 다른 나라와 직접 비교하기 어렵다는 단서를 같이 적는다 |
| 북한통계(KOSIS) | 국가데이터처 | 요약 창 보조 지표 | 14개 부문, 대부분 국가·도 단위 |
| OpenStreetMap | OSM 기여자 | 철도·도로·항만·발전소 위치 | 입력 밀도가 고르지 않다. 용량·물동량은 null |
| 북한정보포털 행정구역 | 통일부 | 한글 명칭(`kp_names`) | 이름 목록이라 「보여 줄 항목」 규칙 안 |

- **숫자는 코드에 적지 않는다.** 한국은행 추정치도 보고서 파일에서 읽어 interim에 넣는다(2025년 명목 GNI 48.5조 원, 1인당 187.3만 원이 읽혀야 정상).
- **연도를 붙인다.** 북한 도시 배너의 인구는 「2008년」으로 표기한다. 현재 인구밀도는 GHS-POP 2025로 따로 보인다.
- **OSM 누락**: `check`가 북한 간선 도로·철도의 총길이를 NOTE로 보고해, 데이터가 비었는지 바로 보이게 한다.

## 8. 화면 요소 매핑

수확량은 원본처럼 실제 수치에 붙인 이름이다. 업종 묶음은 대만판 `yields.py`와 같게 하고, 한국표준산업분류(KSIC) 대분류로 옮긴다.

| 수확량 | 원본 | 남한 | 북한 |
| --- | --- | --- | --- |
| Food | 농림어업 취업자 | 지역별고용조사 농림어업 취업자(사업체조사는 개인 농가를 세지 않는다) | null |
| Production | 제조·건설·광업 취업자 | 사업체조사 종사자, KSIC B+C+F | null |
| Gold | GDP | 시군구 GRDP(명목, 원) | null. 요약 창에 국가 GNI 추정치 |
| Science | 전문과학·정보통신 취업자 | 사업체조사 종사자, KSIC J+M | null |
| Culture | 예술·여가 취업자 | 사업체조사 종사자, KSIC R | null |

Food는 사는 곳 기준이고 나머지는 사업장 기준이다. 이 차이를 Almanac과 수확량 설명에 적는다.

| 요소 | 남한 | 북한 |
| --- | --- | --- |
| 도시 배너 인구 | 주민등록인구 | 2008 인구조사(연도 표기) |
| 도시 지구(LQ) | 사업체조사 중분류 특화도 | 없음 |
| 시민 | 인구주택총조사 연령·교육·직업 | 없음 |
| 공통 렌즈 | 고도, 산림·농지·시가지 비율, 인구밀도(GHS-POP), (선택) 경사·야간 불빛 | 같음 |
| 남한 전용 렌즈 | 1인당 GRDP, 인구 증감, 고령 비율, 대졸 비율, 외국인 주민 비율, 자가 점유율, 아파트 가격, 의사 밀도, 고용률, 재해 피해 | 회색 「자료 없음」 |
| 발전소 | 전력거래소 용량 + OSM 위치 | OSM 위치만 |
| 광산 | 광해광업공단 | 공개 자료가 있을 때만 |
| 도로·철도 | OSM 고속도로·국도·고속철도·일반철도 | OSM 간선 |
| 항만·공항 | 물동량·여객 순위 | OSM 위치만 |
| 불가사의 | UNESCO 세계유산 + 탐방객 상위 국립공원 + 연구비 상위 대학 + 국보·사적 일부 | UNESCO 세계유산 |
| 교역로 | KTDB 화물 OD(받으면) | 없음 |
| 고문단 | 군사 탭을 뺀 나머지 | 「북한 요약」 창 |

렌즈 id는 원본 것을 다시 쓰고, 뜻이 바뀐 렌즈마다 `lenses.json`의 `note`에 적는다(대만판과 같은 방식). 각 렌즈 설명에는 자료의 한계를 한 줄 넣는다.

## 9. 의도적으로 뺄 것과 표기 원칙

- **군사**: `military.json`은 대만판처럼 `OMITTED_DATA`로 빼고, 고문단의 군사 탭도 없앤다. OSM의 `military=*`, `landuse=military` 객체는 남북 모두 모든 레이어에서 걸러 낸다. `check`는 군사 태그 객체가 1건이라도 남으면 FAIL이다. 군사시설은 공개 자료가 아니고 표시 자체가 민감하다(대만판과 같은 판단). 국방망 반입 때 보안 검토에서 걸릴 부분을 처음부터 없앤다.
- **추정치**: 북한 숫자는 전부 ≈ 표시와 출처·기준연도를 단다. null은 회색 「자료 없음」으로 두고 0으로 칠하지 않는다.
- **명칭**: 남한은 현행 공식 명칭(강원특별자치도 등)을 쓴다. 북한은 현행 행정구역 이름을 한글로 쓰고, 패널에 「북한 행정구역」이라고 표기한다.
- **바다 이름**: 동해·서해(황해)·남해는 지도 라벨 레이어에 한국어로 넣는다.
- **남북 합산 금지**: 남북 GNI는 추정 기준이 달라 상단 막대에서 더하지 않는다.

## 10. 내부망 배포 패키지

원본은 file://에서 그대로 열리지 않는다. `<script type="module">`과 `fetch('data/<name>.json')`(main.js)이 둘 다 file://에서 막힌다. 그래서 인터넷 PC에서 `pipeline package --intranet`으로 내부망 전용 폴더를 따로 만든다.

대만판 `web/js`에서 확인한 최신 기능은 아래와 같다.

| 쓰는 기능 | 사용량 | 필요한 크롬 | 대응 |
| --- | --- | --- | --- |
| `?.` | 약 1,000곳 | 80 | esbuild target으로 낮춘다 |
| `??` | 약 240곳 | 80 | 같음 |
| ES 모듈, 동적 import | 전체 | file://에서 불가 | 한 파일로 묶는다 |
| JSON fetch | 데이터 전체 | file://에서 불가 | `data/*.js` 스크립트로 바꾼다 |
| `ctx.roundRect` | 16곳 | 99 | 작은 폴리필 |
| OffscreenCanvas | 8곳 | 69 | 공유 이미지 전용. 없으면 그 기능만 끈다 |
| ResizeObserver | 10곳 | 64 | 그대로 |
| CSS flex `gap` | 다수 | 84 | 84 미만이면 margin 대체 CSS |
| CSS `inset`, `backdrop-filter` | 몇 곳 | 87, 76 | 대체 CSS(모양만 조금 다르다) |

패키지 구성:

```
koreaciv-내부망/
  index.html   외부 주소·소셜 태그 없음, <script src="app.js">
  app.js       esbuild로 묶은 한 파일 (--format=iife --target=chrome<버전>), 압축하지 않음
  data/*.js    window.KCIV_DATA["cities"] = {...};
  css/
  README.txt   여는 법, 확인할 것
```

- **0단계**: 내부망 PC의 `chrome://version`(엣지는 `edge://version`) 버전 숫자를 확인해 target에 넣는다. 80 미만이면 멈추고 다시 정한다. ES5까지 낮추려면 Babel이 필요하고 일이 커진다.
- **로더**: `loadJSON(name)`이 `location.protocol === 'file:'`이면 `<script src="data/<name>.js">`를 붙이고, onload에서 `window.KCIV_DATA[name]`을 돌려준다. 원래의 지연 로딩 순서는 그대로 둔다.
- **압축 금지**: 반입 보안 검토와 메모장 수정을 위해 읽을 수 있는 코드로 둔다.
- **네트워크 0**: 묶은 결과에 http(s) 요청 코드가 없어야 한다. Almanac의 출처 링크는 글자로만 보이게 한다.
- **esbuild는 패키징 단계에서만**: 인터넷 PC에서 npx로 버전을 고정해 쓴다. 사이트 자체는 여전히 빌드 없이 돈다.
- **검사**: Playwright로 file:// 주소를 열어 콘솔 오류 0건을 확인하고, 헥스 렌더·렌즈 전환·도시 클릭 화면을 찍어 본다. 가능하면 내부망과 같은 버전의 Chromium으로 한 번 더 연다.
- **반입**: 폴더를 zip 하나로 옮긴다. 내부망 PC에서 풀고 `index.html`을 더블클릭한다. 설치는 없다.
- **내부 전용 레이어 자리(선택)**: `data/internal_*.js`가 있으면 읽는 확장 슬롯만 둔다. 공개 저장소에는 아무것도 넣지 않는다. 나중에 착륙 가능지역 분석을 얹을 자리다.

## 11. 작업 순서와 완료 기준

마일스톤마다 `check`에 FAIL이 없어야 다음으로 넘어가고, 끝날 때 커밋한다. 참고로 Karpathy는 원본을 Claude Code로 약 7시간에 만들었다고 밝혔다([기사](https://fourweekmba.com/ai-karpathy-had-claude-build-a-civilization-map-of-the-us/)).

1. **M0 준비**: taiwanciv 포크, 이름·README 교체, `docs/PORTING_KO.md` 작성, 내부망 크롬 버전 확인.
    - 완료: `uv run python -m pipeline serve`로 대만판이 그대로 뜬다.
2. **M1 지도 바탕**: `kr_boundaries`, `kp_boundaries`, `kr_codes`, srtm15·worldcover·natural_earth 범위 변경, `KOREA_ALBERS`, `HEX_KM=3`, `ISLANDS_ALWAYS`.
    - 완료: 한반도 지형과 시도 경계가 그려지고 독도·마라도가 보인다. `check`에 육지 헥스 수와 헥스 없는 시군구 수가 나온다.
3. **M2 인구와 도시**: 주민등록 인구, 2008 북한 인구조사, GHS-POP, `cities.json`.
    - 완료: 남북 도시 배너와 인구밀도 렌즈가 보인다.
4. **M3 남한 수확량과 렌즈**: GRDP, 사업체조사, 지역별고용조사, 인구총조사 등.
    - 완료: 상단 막대와 배너에 수확량이 나오고, 남한 렌즈 10개 안팎에 각각 한계 설명이 붙는다.
5. **M4 시설·자원·불가사의**: OSM 교통, 발전소, 광산, 항만, 공항, UNESCO·국립공원·대학·국가유산.
    - 완료: Map 메뉴 토글이 전부 동작하고, 군사 태그 객체는 0건이다.
6. **M5 도시 화면과 고문단**: 도시 지구(LQ), 시민, 고문단(군사 제외), 북한 요약 창.
7. **M6 한국어화와 Almanac**: UI 문구, `catalog_ko.py`, 렌즈 설명, 모든 숫자의 출처.
    - 완료: 화면에 중국어 문자열이 0건이다(`check`로 검사).
8. **M7 내부망 패키지**: `package --intranet`, file:// 검사, 반입 시험.
    - 완료: 내부망 PC에서 더블클릭으로 열리고 이동·확대·렌즈·검색이 된다.

## 12. 시작 전에 정할 것

- [ ] 내부망 PC 크롬·엣지 버전(`chrome://version`): 패키지 target이 된다
- [ ] 헥스 반지름: 3 km(기본) 또는 4 km
- [ ] 북한 표기: 북한 현행 행정구역(기본) 또는 이북5도 체계
- [ ] 도시 배너: 시·군 전부(기본, 군은 작은 마을로) 또는 시만
- [ ] API 키 사용 허용(KOSIS, 공공데이터포털): 원본의 「키 없이」 원칙에서 벗어난다
- [ ] 이름: koreaciv, 한반도 문명 지도 등
- [ ] 공개 여부: GitHub Pages 공개 또는 비공개 저장소(라이선스 표기 범위가 달라진다)

## 출처

- [usaciv](https://karpathy.ai/usaciv/) · 원본 소스 README 미러: [civusa](https://github.com/dennisatrinkle-cmd/civusa)
- [taiwanciv](https://github.com/i-am-alvin/taiwanciv) (README, docs/PORTING.md, web/js 코드 확인)
- [Karpathy Had Claude Build a 'Civilization' Map of the US](https://fourweekmba.com/ai-karpathy-had-claude-build-a-civilization-map-of-the-us/)
- [geoBoundaries PRK ADM2](https://www.geoboundaries.org/api/current/gbOpen/PRK/ADM2/) · [geoBoundaries KOR ADM2](https://www.geoboundaries.org/api/current/gbOpen/KOR/ADM2/)
- [GHS-POP on AWS Open Data](https://registry.opendata.aws/ghs-pop/)
- [KOSIS OpenAPI 개발 가이드](https://kosis.kr/openapi/devGuide/devGuide_0201List.do) · [서비스 소개](https://kosis.kr/openapi/introduce/introduce_01List.do)
- [국토교통부 센서스경계 행정동경계](https://www.data.go.kr/catalog/15125055/fileData.json) · [SGIS 격자 통계 및 경계](https://www.data.go.kr/data/15141768/fileData.do)
- [북한의 주요통계지표(통계청)](https://kosis.kr/upsHtml/upload/Magazine/NEW/IF/bukhanY17.pdf)
- [2008 DPRK Census National Report](https://dprk.un.org/en/download/1081/10163) · [citypopulation.de 북한 시군 인구](https://www.citypopulation.de/en/northkorea)
- [한국은행 2025년 북한 경제성장률 추정 결과(KDI 경제정보센터)](https://eiec.kdi.re.kr/policy/materialView.do?num=284958)
