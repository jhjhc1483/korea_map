# koreaciv: 공개 자료로 그린 한반도 문명 지도

> **작업 중(M0).** 지금 `web/data/`에 든 것은 아직 대만판 자료다. 마일스톤별 진행은 [docs/PORTING_KO.md](docs/PORTING_KO.md),
> 전체 계획은 [koreaciv_구현스펙.md](koreaciv_구현스펙.md)에 있다.

Andrej Karpathy의 [usaciv](https://karpathy.ai/usaciv/)(MIT)를 대만판 [taiwanciv](https://github.com/i-am-alvin/taiwanciv)(MIT)를
거쳐 한반도 전체로 옮기는 프로젝트다. 프런트엔드·데이터 계약·파이프라인 구조는 그대로 두고 자료원만 한국 것으로 바꾼다.
게임이 아니라 시각화 도구다. 헥스 지형은 고도와 토지피복에서, 도시 배너의 수확량은 시군구 통계에서 나오고, 모든 숫자는
사이트 안의 **자료 연감(Almanac)**에서 공개 출처·내려받은 주소·파일 해시까지 따라갈 수 있다.

- **남한**: 시도 17개, 시군구 약 229개. 주민등록 인구, GRDP, 전국사업체조사 등 공식 통계로 원본 수준의 화면을 만든다.
- **북한**: 도·시군 179개(geoBoundaries, 2019년 기준). 지형·토지피복·인구 분포는 남한과 같은 전지구 자료로 그리고,
  시군 단위 경제 수치는 공개 자료가 없어 null로 둔다. 국가 단위 추정치(한국은행)만 「북한 요약」 창에 보인다.
- **하지 않는 것**: 군사시설 레이어, 서버·실시간 데이터, 근거 없는 북한 시군 경제 수치 추정.

순수 정적 사이트다. ES 모듈 + Canvas 2D를 쓰고 프레임워크·npm·빌드 단계가 없다. 자료는 파이썬 표준 라이브러리만 쓰는
작은 파이프라인이 만든다. 인터넷이 안 되는 PC용으로는 `file://`에서 더블클릭으로 열리는 패키지를 따로 만든다(M7).

## 빠른 시작

파이썬 3.11 이상만 있으면 된다(추가 설치 없음).

```bash
python -m pipeline serve        # http://127.0.0.1:8765 (포트가 쓰이고 있으면 --port 8790)
```

[uv](https://docs.astral.sh/uv/)가 있으면 `uv run python -m pipeline serve`도 같다. 자료를 처음부터 다시 받아 만들려면:

```bash
python -m pipeline all          # 내려받기(캐시) → 처리 → web/data/*.json → 검사
```

Windows에서는 `python -m pipeline`이 스스로 UTF-8 모드(`-X utf8`)로 다시 실행된다. 한국어 Windows 기본 인코딩(cp949)으로는
UTF-8 소스와 자료를 읽다가 깨지기 때문이다.

## 구조

```
pipeline/
  core/       공통: 출처를 기록하는 캐시 다운로드(fetch.py), Source 기반 클래스, 투영(geo.py), 헥스 격자(hexgrid.py)
  sources/    자료원 하나에 모듈 하나: fetch()로 원본을 받고, process()로 data/interim/<id>.json을 만든다
  build/      자료를 헥스에 얹어 web/data/*.json을 만든다. build_us/는 미국판 빌더 보관용
  check.py    docs/DATA_CONTRACTS.md 기준으로 web/data를 검사하고 품질 보고서를 낸다
tests/        unittest(표준 라이브러리만)
web/          프런트엔드: js/(app, render, ui, ext 확장)와 data/(브라우저가 읽는 JSON)
docs/         DATA_CONTRACTS.md(자료 파일 형식), PORTING.md(대만판 규칙), PORTING_KO.md(한국판 규칙)
```

흐름은 언제나 **자료원 → interim → 빌더 → web/data**다. `check`가 관문이어서 FAIL이 하나라도 있으면 종료 코드 1이다.

```bash
python -m pipeline list                         # 자료원과 빌더(빌드 순서대로)
python -m pipeline fetch [source …]             # 원본 내려받기(캐시, --force로 다시 받기)
python -m pipeline process [source …]           # 원본 → data/interim/<source>.json
python -m pipeline build [builder …] [--force]  # interim → web/data
python -m pipeline check                        # 검사 + 품질 보고서(FAIL이면 종료 코드 1)
python -m pipeline package                      # koreaciv.zip: 올릴 사이트, 소스 포함
python -X utf8 -m unittest discover -s tests    # 테스트
```

## 라이선스와 감사

- 코드는 MIT 라이선스다([LICENSE](LICENSE)). Andrej Karpathy의 [usaciv](https://karpathy.ai/usaciv/)(MIT)와
  i-am-alvin의 [taiwanciv](https://github.com/i-am-alvin/taiwanciv)(MIT)에서 왔다.
- 라이선스는 코드에만 적용되고 자료에는 적용되지 않는다. 자료별 이용 조건은 사이트의 자료 연감에 적는다.
- 시각 스타일은 턴제 4X 전략 게임에서 영감을 받았지만, 아이콘과 질감은 모두 코드로 그린 창작물이다. 이 프로젝트는 어떤
  게임 회사와도 관계가 없다.
