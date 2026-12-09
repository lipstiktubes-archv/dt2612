# xorg.wv 오프라인 표본 분석

## 결론

**약 −200~−100 MHz와 +100~+200 MHz의 두 에너지 블록이다. 외곽 주파수 span 약 400 MHz에는 부합하지만, 연속 점유 400 MHz 또는 200 MHz CC 두 개의 합계 점유대역 400 MHz라는 해석에는 부합하지 않는다.** 각 블록은 대략 100 MHz, 에너지 중심 간격은 299.9924 MHz이며 중앙에 약 200 MHz 공백이 있다. `2CC`와 양립할 수 있는 비연속 두 블록 구조지만 실제 CC 수·표준·변조는 스펙트럼만으로 확정할 수 없다. 일반적인 등꼬리 99% OBW는 중앙 공백까지 포함하는 단일 구간이므로 396.42 MHz라는 결과를 실제 연속 점유대역으로 읽으면 안 된다.

## 원본 및 길이 기반 검사

- 원본: `/home/openclaw/.config/orca/agent-session-attachments/d00621d9-8fc9-4ea7-b258-63fe5228c6b5/xorg.wv`
- 크기 7,864,414 bytes; SHA256 `0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44`. 분석 전후 동일 SHA256을 검사했다. 원본 쓰기 작업은 없다.
- ASCII 헤더: `TYPE:SMU-WV,0`, `SAMPLES:1966080`, `CLOCK:1966080000`, `LEVEL OFFS:8.13,0.0000`, `WAVEFORM-7864321:#`.
- 선언 WAVEFORM 길이 7,864,321 = 1,966,080 × 4 + 1 (`#` 포함). 바이너리 payload는 0-based `[93, 7864413)`의 7,864,320 bytes, 종료 `}`는 offset 7,864,413, trailing bytes는 0이다. 샘플 수·태그·길이·종료 brace가 일치한다.
- ASCII 태그만 순차 해석하고 payload는 선언 길이로 건너뛴다. 바이너리 내부 brace를 regex로 잘라내지 않는다. 중복/예상 밖 태그, 잘못된 길이·샘플 수, 종료 brace 누락, truncation, trailing bytes를 거부한다.

## 포맷 근거와 문서 확인 한계

지정 공식 문서 URL:
https://scdn.rohde-schwarz.com/ur/pws/dl_downloads/pdm/cl_manuals/user_manual/1176_8839_01/VSE_UserManual_en_19.pdf

**이 환경에서는 해당 URL이 HTTP 404를 반환하여 VSE manual의 supported IQ formats / WV 절을 직접 열람·인용하지 못했다.** 동일 URL 재시도와 일부 대체 R&S 경로도 404 또는 PDF가 아닌 HTML을 반환했다. 따라서 공식 문서 직접 확인 항목은 미완료이며 페이지·원문을 확인했다고 주장하지 않는다. 후속 검색 요청은 승인 응답 시간 초과로 실행되지 않았고 재시도하지 않았다.

작업 지시에서 전달된 기존 검색 결과인 **I/Q 교대 signed16 little-endian, WAVEFORM 길이는 `#` 포함, CLOCK 단위 Hz**를 명시적 해석 전제로 사용했다. 표본의 바이트 수와 헤더 정합성은 이 해석과 일치하지만 그것만으로 바이트 순서/단위의 공식 문서 근거를 독립 검증한 것은 아니다. 이 스크립트는 이 표본을 위한 작은 검사기이며 범용 WV 지원 완료를 뜻하지 않는다.

## 전체 IQ 디지털 통계

1,966,080 복소 샘플 전부를 사용했다. 샘플률 해석은 1,966,080,000 Hz, 지속시간은 **1.000 ms**다. 복소 진폭 full scale = 32768 counts 규약이며 RF 전력값이 아니다.

| 항목 | 값 |
|---|---:|
| 복소 peak | 32766.510769 counts / −0.000395 dBFS |
| 복소 RMS | 12848.712551 counts / −8.131806 dBFS |
| PAPR | **8.131412 dB** |
| DC I / Q | 0.003354899 / 0.000708008 counts |
| DC 크기 | 0.003428793 counts |
| DC 전력 / 전체 전력 | −131.474366 dB |
| I 최소 / 최대 | −31952 / 31983 |
| Q 최소 / 최대 | −31906 / 31991 |
| I −32768 / +32767 rail count | 0 / 0 |
| Q −32768 / +32767 rail count | 0 / 0 |

rail hit이 없다는 것은 이 디지털 표본에서 해당 코드가 없다는 뜻이며 이전 단계의 clipping 또는 RF 포화를 배제하지 않는다. `LEVEL OFFS:8.13,0.0000`은 헤더 정보로만 보존했고 임의 gain/RF scaling에 적용하지 않았다. PAPR 및 RMS backoff 수치가 헤더의 8.13과 가깝다는 사실만으로 물리적 RF calibration 의미를 확정하지 않는다.

## Welch PSD / OBW / 블록 경계

- NumPy로 계산한 양측 복소 Welch PSD; symmetric Hann 32,768 samples, 50% overlap (16,384), 119 segments, detrend 없음, bin 간격 60 kHz. 첫 샘플부터 마지막 샘플까지 포함한다. 단위 dBFS/Hz.
- 등꼬리 0.5%~99.5% 누적 PSD를 포함하는 bin 경계로 계산한 **99% OBW: −198.21~+198.21 MHz, 폭 396.42 MHz**. bin 양자화 및 Welch 창 영향이 있다.
- 음/양 주파수 반쪽을 각각 정규화한 99% 구간: 음측 **−198.69~−101.31 MHz (97.38 MHz)**, 양측 **+101.31~+198.63 MHz (97.32 MHz)**. 이는 전체 OBW와 다른, 각 반쪽의 에너지 요약이다.
- 음측/양측 에너지 중심: **−150.044235 / +149.948187 MHz**, 중심 간격 **299.992422 MHz**.
- 101 bins (6.06 MHz)의 고정 이동평균 PSD와 평활 peak 대비 threshold로 얻은 블록:

| threshold | 음측 경계 MHz | 양측 경계 MHz | 내부 공백 MHz |
|---|---|---|---:|
| −10 dB | −201.57~−98.43 | +98.43~+201.51 | 196.86 |
| −20 dB | −202.11~−97.89 | +97.89~+202.11 | 195.78 |
| −30 dB | −202.23~−97.83 | +97.77~+202.17 | 195.60 |

평활로 경계가 바깥으로 퍼지므로 이 threshold 경계는 CC 대역 가장자리나 규격 대역폭의 정밀 추정치가 아니다. threshold를 바꿔도 두 블록 구조는 유지되며 −20 dB 블록 에너지 비는 각각 약 0.50002756 / 0.49997221이다. ±200 MHz 안 전력 비율은 0.9999997741이다. 추가 튜닝/성능 sweep 없이 위 세 고정 threshold만 진단했다.

## 프로젝트 계약과 금지 범위

**원신호 x는 ILC가 맞출 목표 출력, u_ILC는 수렴한 보정 구동이며 Model A 학습 교사다. 둘은 다르며 같은 데이터라고 취급할 수 없다.** 이 파일이 x인지, 일반 predistorted drive인지, u_ILC인지 스펙트럼만으로 식별하지 못했다. 실제 CC 수·변조·파일 생성 경위와 함께 별도 메타데이터가 필요하다.

Model A 입력 테스트, 실제 ILC 생성, 학습, 성능 sweep, 기존 suite 실행, 추가 모델, 설치, git, 장비 연결, 네트워크 장비/RF/전원 작업은 수행하지 않았다. 네트워크 요청은 공식 문서 조회 및 검색에 한정했다.

## 산출물 및 표적 검증

- `/home/orca/projects/dpd-comparison/artifacts/xorg_analysis.py`: 표본 한정 파서·분석·표적 검사.
- `/home/orca/projects/dpd-comparison/artifacts/xorg_analysis.json`: 헤더/정합 검사/전체 통계/PSD 및 판정 JSON.
- `/home/orca/projects/dpd-comparison/artifacts/xorg_psd_MHz.png`: MHz 축 PSD PNG.
- `/home/orca/projects/dpd-comparison/artifacts/xorg_analysis.ko.md`: 본 보고서.

기존 `.venv`에서 `.venv/bin/python artifacts/xorg_analysis.py --self-test` 실행 결과 **5 tests, OK**. 바이너리 내부 brace 및 little-endian 복원, length 오류, 종료/trailing/truncation, SAMPLES 불일치, 중복/잘못된 태그를 다루며 기존 suite는 실행하지 않았다. `.venv/bin/python artifacts/xorg_analysis.py`로 실파일 분석과 JSON/PNG 생성을 실행했고 원본 해시 불변을 확인했다. 남은 항목은 접근 가능한 공식 manual 사본으로 WV 절의 포맷 근거를 직접 대조하는 일과 원파형 역할/CC 메타데이터 확보다.
