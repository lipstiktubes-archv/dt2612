# xorg.wv 로컬 오프라인 검사

## 결론

실제 저장 IQ는 **약 −200~−100 MHz와 +100~+200 MHz의 넓은 에너지 블록 두 개**로 나타난다. 외곽 span은 약 400 MHz이지만 중앙 약 200 MHz가 비어 있어, **연속 점유대역 400 MHz 또는 각각 200 MHz인 2CC**의 증거는 아니다. 약 100 MHz 블록 두 개를 300 MHz 중심 간격으로 배치한 2CC 가설과는 양립한다. 단, 블록 수는 CC 수의 확증이 아니며, CC 수·표준·변조·원신호/ILC/DPD 출처는 PSD만으로 확정하지 않는다.

프로젝트 계약상 **x는 ILC 목표 출력인 원신호**, **u_ILC는 수렴 보정 구동이며 Model A teacher**로 서로 다르다. 파일명 xorg 또는 이번 PSD만으로 어느 역할인지 등록하지 않는다. 대응 기록 및 생성 설정이 없으므로 역할과 RF 성능은 미평가다.

## 원본 및 포맷 검증

원본은 읽기 전용으로만 열었다.

- 경로: `/home/openclaw/.config/orca/agent-session-attachments/d00621d9-8fc9-4ea7-b258-63fe5228c6b5/xorg.wv`
- 파일 길이: 7,864,414 bytes
- 분석 전후 동일 SHA256: `0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44`
- 태그: `TYPE:SMU-WV,0`, `SAMPLES:1966080`, `CLOCK:1966080000`, `LEVEL OFFS:8.13,0.0000`
- `WAVEFORM-7864321` = 1,966,080 IQ pairs × 4 bytes + 선행 `#` 1 byte
- 0-based 선행 hash offset 92, IQ offset 93, 종료 brace offset 7,864,413; EOF까지 추가 bytes 0
- 필수 태그와 중복, TYPE, 양의 sample count/clock, LEVEL OFFS 숫자 형식, block length, 선행 hash, 종료 및 후행 bytes를 검사했다. 선언 길이로 binary block을 소비하므로 IQ 안의 brace를 태그로 검색하지 않는다.

해석은 **이 특정 SMU-WV 파일의 signed16 little endian I,Q interleaved**로 한정한다. 포맷 근거는 coordinator가 제공한 R&S 저자 문서 1GP62_2E p16(SAMPLES=IQ pairs, N×4+1, 16-bit I/Q LSB first), 공식 1EF85_3E §6.1(기본 정규화 1/32768), 7BM79_2E(발생기 IQ 정수 범위 ±32767)이다. 이번 작업에서 문서 네트워크 조회나 PDF 다운로드/재시도는 하지 않았으며 원문을 독립 재열람한 것으로 주장하지 않는다.

제공된 근거 URL(이번 실행에서 접속하지 않음):
- https://www.microwavejournal.com/ext/resources/BGDownload/d/3/1GP62_2E.pdf?1509227219=
- https://cdn.rohde-schwarz.com.cn/pws/dl_downloads/dl_application/application_notes/1ef85/1EF85_3e_Converting_RS_IQ_files.pdf

길이 정합은 위 해석과 일치하지만 길이만으로 endian/IQ 순서를 증명하는 것은 아니다. 그 부분은 제공된 문서 근거를 사용한다. 범용 WV parser 또는 다른 WV 변형 지원을 구현·검증한 것은 아니다.

## 디지털 시간영역 지표

정의: `z=(I+jQ)/32768`, mean power=`mean(abs(z)^2)`, RMS=`sqrt(mean power)`, PAPR=`10 log10(max(abs(z)^2)/mean power)`. RF gain, 전력 교정 및 LEVEL OFFS 적용은 없다. 아래 값은 저장 IQ의 디지털 단위이지 V, W, dBm이 아니다.

| 항목 | 실측 결과 |
|---|---:|
| IQ pairs | 1,966,080 |
| CLOCK를 Fs로 해석 | 1,966,080,000 samples/s |
| 기록 길이 N/Fs | 0.001 s = 1 ms |
| 복소 크기 peak | 0.9999545522882566 |
| 복소 크기 RMS | 0.3921115890926256 |
| 평균 디지털 power | 0.15375149830074405 |
| peak 디지털 power | 0.9999091066420077 |
| PAPR | 8.131411670757743 dB |
| DC I | 1.0238339503606161e−7 |
| DC Q | 2.16066837310791e−8 |
| DC 크기 | 1.0463846501628894e−7 |
| DC power / 전체 mean power | 7.121366934290317e−14 |
| I 최소 / 최대 정수 | −31952 / 31983 |
| Q 최소 / 최대 정수 | −31906 / 31991 |

I/Q 각각 −32768, −32767, +32767 count는 모두 0이다. 이는 저장 정수 rail의 관측이며 발생기·DAC·PA의 clipping 또는 다른 단계의 제한 부재를 증명하지 않는다. 관측 PAPR는 LEVEL OFFS 첫 값 8.13과 수치상 가깝지만, 그 의미를 독립 교정하거나 임의 RF scaling에 적용하지 않았다.

## Welch PSD / 99% OBW

기존 `.venv`의 NumPy 2.5.5와 Matplotlib 3.11.2를 사용했다. SciPy는 해당 환경에서 import되지 않아 **설치 없이 NumPy FFT로 Welch를 직접 계산**했다. 파라미터는 periodic Hann, nperseg=nfft=32768, overlap=16384(50%), 119개 segment, detrend 없음, complex two-sided density이다. 해상도는 60,000 Hz/bin이며 PSD 단위는 digital-unit²/Hz, 그림은 그 값의 10log10이다. DC를 없애거나 frequency shift/필터/정규화 gain을 추가하지 않았다.

- Welch PSD 적분: 0.1537705616371624 (윈도/segment 가중 평균이므로 시간영역 mean power와 완전히 같을 필요 없음)
- 누적 PSD 0.5%~99.5% equal-tail 99% OBW, bin 외곽 기준: **−198.21~+198.21 MHz, 폭 396.42 MHz**
- ±200 MHz 내 PSD power fraction: **0.9999997740714903**

이 OBW는 양쪽 블록과 그 사이의 빈 대역을 함께 가로지르는 단일 구간이다. 396.42 MHz를 실제 에너지가 연속해서 차 있는 폭 또는 두 CC 각각의 대역폭으로 해석하지 않는다. bin 단위 추정, 윈도 leakage, 1 ms 단일 기록에 따른 한계가 있고 RF 계측기 OBW는 아니다.

## 넓은 에너지 블록의 경계 / 간격

절차: 선형 PSD를 약 2 MHz(33 bins) boxcar로 평활화 → 평활 PSD 최대 대비 threshold → 3 MHz 이하 내부 gap만 연결 → 폭 10 MHz 이상 블록만 보존. 이는 넓은 에너지 영역을 기술하기 위한 명시적 heuristic이며 표준 CC 검출기가 아니다. 경계는 half-bin 외곽값이며 smoothing과 threshold에 의존한다.

주 결과(−20 dB threshold):

| 블록 | 하한 MHz | 상한 MHz | 폭 MHz | 중심 MHz | Welch power fraction |
|---|---:|---:|---:|---:|---:|
| 왼쪽 | −200.13 | −99.87 | 100.26 | −150.00 | 0.500027447407762 |
| 오른쪽 | +99.87 | +200.13 | 100.26 | +150.00 | 0.49997231392930264 |

- 중심 간격: **300.00 MHz**
- 내부 edge gap: **199.74 MHz**
- 외곽 경계: −200.13~+200.13 MHz. smoothing 경계이므로 명목 ±200 MHz와 약간 다르다.

민감도 확인:

| threshold | 왼쪽 경계 MHz | 오른쪽 경계 MHz |
|---|---|---|
| −15 dB | −200.07~−99.93 | +99.93~+200.07 |
| −20 dB | −200.13~−99.87 | +99.87~+200.13 |
| −25 dB | −200.19~−99.87 | +99.81~+200.13 |
| −30 dB | −200.25~−99.81 | +99.75~+200.25 |

네 threshold에서 두 넓은 블록이라는 관측은 유지된다. 다만 정확한 채널 경계와 송신 표준을 확정하려면 생성 설정이 필요하다. 실제 RF 중심 주파수, calibration, PA 입출력 대응 데이터가 없으며 ACLR/학습/성능 비교를 수행하지 않았다.

## 표적 검사 / 산출물

실행: 프로젝트 루트에서 `.venv/bin/python artifacts/test_xorg_local_analysis.py` 및 `.venv/bin/python artifacts/xorg_local_analysis.py`.

6개 unittest 통과: 실제 파일 hash/길이/shape, binary brace 및 signed little endian decode, 선언 길이 오류/절단, hash·종료·추가 bytes, 필수/중복/TYPE, 합성 단일 tone Welch 적분 및 주파수 부호. 합성 tone은 계산법 검사용일 뿐 원본 데이터 대체가 아니다. 전체 suite/notebook은 실행하지 않았다.

- 분석 스크립트: `/home/orca/projects/dpd-comparison/artifacts/xorg_local_analysis.py`
- 최소 표적 검사: `/home/orca/projects/dpd-comparison/artifacts/test_xorg_local_analysis.py`
- 실측 JSON: `/home/orca/projects/dpd-comparison/artifacts/xorg_analysis.json`
- PSD PNG: `/home/orca/projects/dpd-comparison/artifacts/xorg_psd.png`
- 본 보고서: `/home/orca/projects/dpd-comparison/artifacts/xorg_report.ko.md`

원본 변경, 네트워크/다운로드/설치, 학습, 장비/RF/전원 제어, git 조작은 하지 않았다. 남은 미확정 사항은 생성 설정에 의한 CC/변조/파일 역할 확인과 실제 RF 교정이며 이번 로컬 검사 범위 밖이다.
