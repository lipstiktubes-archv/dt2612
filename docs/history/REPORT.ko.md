# 공통 기반 구현·검증 이력

초기 기반 → 데이터 계약 → 공통 지표/시각화 → Model A → 수학 검토 보강 → complex64 저장 dtype 결함 수정 순서의 실행 이력이다. 최신 결과는 마지막 **complex64 저장 dtype 결함 1건 수정** 절을 따른다. GMP+DVR 통합 공동 추정 방향·→ 잔차 보정·viii A 우선은 사용자 확정이며 자료 대기로 A를 막지 않는다. 전체 10종 DPD/ILC 완료 보고가 아니다.

## 범위 / 환경

- 실제 경로: `/home/orca/projects/dpd-comparison`, 최초 확인 시 빈 독립 폴더였다.
- 실제 호스트: `ubuntu-4gb-hell1-6`.
- 기본 Python: 3.12.3, pip 24.0. 최초 numpy/scipy/pytest/jupyter/nbformat/nbclient/ipykernel은 모두 없었다.
- `python3 -m venv .venv`는 ensurepip 부재로 실패했다. 시스템 패키지 설치 대신 기존 `uv`로 프로젝트 `.venv`를 만들었다. 실제 실행 Python은 3.12.16이다.
- 의존성은 `.venv`에만 설치했다. `uv pip check --python .venv/bin/python`: **41 packages, All installed packages are compatible**. 확인한 버전은 `requirements.lock.txt`에 기록했다.
- 봇 홈에는 코드를 쓰지 않았고 기존 test_jay/dpdtest0/MasterBot_0 코드의 복사·수정이나 git 작업은 하지 않았다.

## 실제 테스트

명령: `.venv/bin/python -m pytest -q`

```text
.............................................................. [100%]
62 passed in 1.16s
```

검증 항목: float32/64 × little/big × IQ/QI/planar 16종 roundtrip 및 Python struct 기반 독립 byte 검증, 포맷 누락/불명확성 거부, 길이/NaN/Inf/float32 overflow, config 유효성, 미지정·음수·비유한 peak/RMS 차단, peak 초과/RMS 초과 각각 차단, setup/readback 불일치, 송신 직전 재검사, TX 길이 불일치, 입력 무변경/echo copy 독립성, 획득 조건 불일치, contiguous guard/iid 재현성·비중복·잘못된 split 차단, MAT/WV 차단, 10종 모델 실행 차단.

이는 **합성 IQ / mock 검사**이다. 실장비 테스트, RF 출력 안전성 또는 실제 PA operating point 검증을 의미하지 않는다.

## Notebook 실제 실행

명령: `.venv/bin/python execute_notebook.py`

- 별도 새 프로젝트 커널에서 **code cell 3개 실행, 오류 0개**.
- 결과: `/home/orca/projects/dpd-comparison/artifacts/experiment.executed.ipynb`.
- Jupyter가 로컬 TCP 커널 통신의 비암호화 경고를 출력했다. 장비 연결은 전혀 수행하지 않았다. 전역 kernelspec 등록 없이 프로젝트 `.runtime`에 커널 설정을 만들었다.
- 합성 샘플 1,024개, TX/획득 모두 1,000,000 Hz, seed=2026.
- 원본/echo bin: `artifacts/synthetic_tx.bin`, `artifacts/synthetic_mock_echo.bin`.
- 두 파일은 명시적 float64 / little / IQ 포맷이고 입력·roundtrip·mock echo가 정확히 일치했다.
- 디지털 peak: 0.13847931439147818, RMS: 0.08140801676587267, PAPR: 4.614354599001175 dB.
- 지정된 합성 디지털 한도 peak=0.5, RMS=0.3 이내였다. 실제 RF/PA 한도가 아니다.
- contiguous 분리 train=604 / validation=201 / test=203, 경계별 guard=8 제외.
- ACLR은 미측정이므로 `None`.
- 마지막 셀에서 peak/RMS 미지정 송신이 실제 `ValueError`로 차단됨을 확인했다.

## 변경 파일

모두 이 신규 프로젝트에 새로 생성했다.

- `dpd_common.py`: 공통 config/IQ·포맷·한도 검증, bin I/O, mock, split, 실행 불가 상태.
- `tests/test_common.py`: 위 62개 테스트.
- `experiment.ipynb`: 첫 셀 설정 집중형 mock notebook.
- `execute_notebook.py`: 프로젝트 전용 fresh kernel 실행 검증.
- `pyproject.toml`, `requirements.lock.txt`: 의존성/pytest 설정과 실제 환경 버전.
- `.gitignore`, `README.md`, `REPORT.ko.md`.
- 실행 산출물: `artifacts/experiment.executed.ipynb`, `artifacts/synthetic_tx.bin`, `artifacts/synthetic_mock_echo.bin`.
- 로컬 보조 환경: `.venv/`, `.runtime/`, Python/pytest 캐시. 자동 삭제하지 않았다.

## 미확정 / 후속 구현

**전체 모델 완료가 아니다.** 초기 기반 단계에는 모델 정의를 보류했다. 최신 사용자 결정으로 GMP+DVR 통합 공동 추정 방향과 → 잔차 보정이 확정되었고 viii은 A 우선/C 후속/B 보류다. 현재 A 프로토타입은 실행 가능하지만 DVR 원정의·잔차 세부 설계·반송파 처리 및 10종 통합 비교·standalone ILC는 남아 있다. MAT 변수/버전, WV 구조, 실제 장비 명령/교정/안전한계/전원 정책은 미검증/미구현이다. 공통 plot/지표와 A의 후속 실제 구현 결과는 아래 절을 따른다.

다음 순서는 ① 의미/수식·파일 샘플·ILC 갱신/종료조건 확정, ② 공통 정렬/누설 방지와 10종·standalone ILC 구현, ③ 합성/mock 비교 및 plot/지표 검증, ④ 별도 승인·교정·안전정책 확정 후 실제 장비 검증이다. 현재 프로그램에는 실제 장비 진입 경로가 없다.

## 후속 지시: 비교 프로토콜 / 데이터 계약 추가

연구봇 초안 `/home/openclaw/.orca/bots/dpd/dpd-intake-6642deb463a2.md` 27–50행을 읽고, 검증된 알고리즘 명세가 아닌 인터페이스 제안으로만 반영했다.

추가 파일은 `data_contract.py`, `tests/test_data_contract.py`, `COMPARISON_CONTRACT.ko.md`이며 `experiment.ipynb`, `README.md`, 본 보고서 및 실행 notebook을 갱신했다. 데이터 레코드에 target/drive/observed_pa_output 역할과 mock/measured/unevaluated 출처, 실제 대응 구동 ID, 기준면·gain·정렬 근거/보정량·유효 구간·정규화 이력·원본 정보를 명시한다. 원본 파형 또는 반복 캡처를 공유하는 레코드를 전이적으로 합쳐 묶음 단위로만 분할한다. 고정 출력 IQ의 다른 구동 후보 채점은 출처 gate에서 미평가로 차단한다.

표적 테스트 명령 `.venv/bin/python -m pytest -q tests/test_data_contract.py`의 실제 결과는 **18 passed in 0.23s**였다. 동일 파형의 다른 창/반복 취득/전이 연결의 분할 누수 방지, 입력 순서 독립성·seed 재현성, 독립 묶음 부족 시 미평가, 역할·출처·정렬/유효 구간 메타데이터, 고정 출력 재사용 및 동작점/출처 불일치 차단을 검증했다. 기존 전체 62개 테스트를 불필요하게 재실행하지 않았다.

변경 notebook은 `.venv/bin/python execute_notebook.py`로 다시 실행했고 **code cell 4개, 오류 0개**였다. 위 초기 실행의 3개 셀 결과 이후 계약 검증 셀이 추가된 최신 결과다. 합성 target/drive/mock output의 독립 묶음은 1개이므로 train/validation/test를 만들지 않고 **일반화 결과 미평가**와 이유를 출력했다. 기존 표본 단위 604/201/203은 배열 처리 진단 결과이지 일반화 평가 분할이 아니다. 실제 PA 성능과 ACLR은 계속 미평가다.

ILC 반복 번호·대응 구동/관측·관측 비용·종료 사유 인터페이스와 ACLR 대역 누락 시 측별 미평가 처리 규칙은 후속 문서에만 명시했다. ILC 갱신식/정렬 수식/지표 계산/OP holdout 및 장비 기능을 추가 구현한 것이 아니며 권한 확대·장비 연결·중복 질문은 없었다.

## 최신 후속 작업: 공통 지표/시각화 완료

### 범위 / 변경 파일

같은 `/home/orca/projects/dpd-comparison`, 호스트 `ubuntu-4gb-hell1-6`, 프로젝트 `.venv` Python 3.12.16에서 수행했다. 승인 명세·기존 계약·실제 코드와 테스트를 먼저 읽었다.

새 파일:
- `metrics.py`: 명시적 ComparisonSpec 기반 NMSE, 양측 FFT PSD, 주/좌/우 band 적분 ACLR 추정, AM 진폭/위상 배열.
- `plots.py`: 독립 Power Spectrum / AM-AM / AM-PM plot, `(ax, data)` 반환.
- `synthetic_metrics_demo.py`: 별도로 명시한 분석적 합성 fixture와 plot 생성; 검증된 PA 모델이 아니다.
- `tests/test_metrics.py`: 합성 known-answer 및 잘못된 입력 경계/출처/대응/plot 렌더링 테스트.
- `METRICS.ko.md`: 샘플률, FFT/window/PSD 정규화, 단위, phase/zero 정책, 제한과 API 문서.

수정 파일: `experiment.ipynb`, `execute_notebook.py`, `pyproject.toml`, `requirements.lock.txt`, `README.md`, `COMPARISON_CONTRACT.ko.md`, `REPORT.ko.md`. 기존 `dpd_common.py`와 `data_contract.py`의 모델/출처 계약은 변경하지 않았다.

산출물: 갱신된 `artifacts/experiment.executed.ipynb`와 `artifacts/synthetic_power_spectrum.png`, `artifacts/synthetic_am_am.png`, `artifacts/synthetic_am_pm.png`. 기존 합성 bin도 notebook 실행으로 동일 설정에서 재생성되었다.

### 계약 / 단위 / 안전한 해석

NMSE는 target/drive/output의 명시적 서로 다른 ID와 공통 유효 구간을 요구한다. 기존 실제 대응 구동 ID 및 출처 gate를 통과해야 하고 sample rate/공통 정렬 규칙, target/output 단위·기준면·표적 gain을 검사한다. 다른 후보에 고정 출력 IQ를 재사용하거나 출처 불일치를 우회하지 않는다. 지연/위상/이득 fitting·resampling·시험 오차 기반 gain 재조정은 없다. 이미 정렬된 배열을 사용하고 metadata의 gain을 다시 적용하지 않는다.

PSD는 `|FFT(x*w)|² / (fs*sum(w²))`, 양측 FFT, `df=fs/nfft`다. rectangular/periodic Hann을 명시하고 nfft가 유효 표본 수보다 작으면 거부한다. PSD 단위는 입력 진폭 단위²/Hz, 적분값은 입력 진폭 단위²다. 디지털 IQ에서 절대 RF W/dBm이라 주장하지 않으며 `absolute_rf_power=False`다. Hann은 window-energy 가중 평균임을 문서화했다.

AM-AM은 actual drive/observed의 raw 진폭이다. AM-PM은 output-drive 위상을 [-π, π)로 wrap하며 unwrap을 추측하지 않는다. 어느 쪽이든 명시적 zero threshold 이하이면 위상을 NaN으로 두고 plot에서 제외한다. 영진폭을 위상 0으로 꾸미지 않는다.

ACLR은 명시적 관측 대역과 주/좌/우 반개구간의 FFT bin-center 적분이다. 인접 측 관측 대역 미포함/대역 정보 None/선택 bin 없음이면 그 측만 `unevaluated`와 None/이유를 반환하고, 주 대역 누락이면 양측 미평가다. method=`fft_periodogram_not_FSW`와 원래 provenance를 유지한다. 실제 FSW ACLR 측정과 다른 값이며 spectral leakage/분해능/아날로그 획득 교정을 보장하지 않는다.

### 실제 표적 테스트 결과

최종 명령:

```sh
MPLCONFIGDIR="$PWD/.runtime/matplotlib" .venv/bin/python -m pytest -q tests/test_metrics.py
```

```text
............................................ [100%]
44 passed in 1.73s
```

처음 43개 테스트 통과 후 공통 drive/output 정렬 규칙 일치 검사와 수치 경계 테스트를 보강했고 위 최종 표적 테스트를 통과했다. 관련 없는 기존 전체 검증 체인은 재실행하지 않았다.

확인 사항:
- `y=1.1*x`에서 NMSE -20 dB, `y=2*x`에서 0 dB, 완전 일치 -inf, 0 표적 에너지 미평가.
- 선택한 유효 구간 밖 오차는 제외하되 선언된 valid 구간 밖 접근은 거부.
- 합성 3-tone의 주/좌/우 진폭 1/0.1/0.01에 대해 적분값 1/0.01/0.0001, ACLR 좌20/우40 dB.
- rectangular/periodic Hann과 zero padding의 Parseval 일치, 단일 진폭0.5 tone 적분값0.25, 주파수 축/df, DC 유지, Hann 가중 정규화.
- 알려진 amplitude/phase, ±π 및 3π/2 wrap, 영진폭/threshold 이하/all-zero phase 제외.
- 누락/미관측 band의 측별 미평가, 잘못된/겹치는 band, 없는 FFT bin, zero power, 잘못된 FFT 설정, overflow/zero-energy window 거부.
- 잘못된 target/drive/output ID, waveform/동작점/출처/단위/기준면/정렬 규칙/샘플률/표적 gain 거부.
- 세 plot을 headless 렌더링하고 PNG를 다시 이미지로 읽어 확인; 원본 IQ 무변경.

추가 의존성 matplotlib 3.11.2 및 관련 패키지는 **프로젝트 `.venv`에만** 설치하고 lock에 기록했다. `uv pip check --python .venv/bin/python`: **48 packages, All installed packages are compatible**. 시스템 환경/패키지는 변경하지 않았다.

### Notebook 최신 새 커널 실행

명령 `.venv/bin/python execute_notebook.py`의 최종 실제 출력:

```text
Verified 3 inline PNG plot outputs
Executed 5 code cells; no errors: /home/orca/projects/dpd-comparison/artifacts/experiment.executed.ipynb
```

첫 셀에 합성 tone/gain/phase, valid 구간, FFT/window, 관측·주·좌·우 대역, phase/zero 정책을 추가했다. notebook은 독립 모듈을 호출하고 세 inline plot과 결과를 표시한다. 검증 도구는 PNG MIME 출력 3개를 실제 확인한다. Jupyter의 로컬 TCP 비암호화 경고는 계속 출력되며 장비 연결을 의미하지 않는다. Matplotlib 캐시도 프로젝트 `.runtime/matplotlib`로 한정했다.

분석 fixture는 합성 1,024표본, fs=1,000,000 Hz, nfft=1,024, rectangular, `df=976.5625 Hz`, `y=1.1*exp(j0.25)*x`다. 기존 파형을 임의 재정규화한 것이 아니라 명시적으로 별도 생성했다.

| 항목 | 실제 결과 |
|---|---|
| NMSE | -11.057245311414627 dB, 분석적 기대값과 일치 |
| 주 대역 적분값 | 0.0121 digital amplitude² |
| 좌 인접 적분값 | 0.00012099999999999896 digital amplitude² |
| 우 인접 적분값 | 1.2100000000000121e-06 digital amplitude² |
| 좌 ACLR 추정 | 20.000000000000036 dB |
| 우 ACLR 추정 | 39.99999999999996 dB |
| 전체 PSD 적분값 | 0.012222209999999997 digital amplitude² |
| AM fixture | 진폭 이득1.1, 위상0.25 rad; 시험 오차 기반 fitting 없음 |
| phase 유효/제외 표본 | 1024 / 0 |
| 좌 관측 대역 누락 예시 | 좌 미평가(None/이유), 우39.99999999999996 dB 유지 |

이 값은 **합성 공통 함수 진단**이며 실제 PA/DPD/FSW 성능이 아니다. 독립 파형이 하나여서 일반화는 계속 미평가다. 앞의 mock echo 흐름의 ACLR `None`은 유지하고, 별도 분석 fixture의 FFT 추정과 구분했다.

### 남은 범위

이 절은 **공통 지표/시각화 완료 당시**의 이력이다. 최신 정의는 GMP+DVR 통합 공동 추정 방향·→ 잔차 보정이며 viii은 사용자 지정 A 우선/C 후속/B 보류다. 후속 A 프로토타입 구현은 아래 기록한다. DVR 원정의·잔차 세부 규약·반송파 처리·10종 전체/standalone ILC·실제 정렬/OP holdout·MAT/WV·장비 기능은 남아 있다. 기존 프로젝트 변경, 실장비/네트워크 장비 연결, git init/commit/push/PR 및 중복 질문은 하지 않았다.

## 최신: Model A GMP+고정 ELM 구현

### 사용자 결정 / 연구 노트 대조

`orca bot item show 21`의 e573 전문과 `/home/openclaw/.orca/bots/dpd/dpd-joint-0c249175ec09.md` 45행 전체를 읽었다. 최신 사용자 정의를 README/COMPARISON_CONTRACT/모듈 상태/notebook에 반영했다.

- **GMP+DVR은 통합 모델·공동 추정 방향**이다. +를 출력 합산/특징 결합 이분법으로 다시 묻거나 개발 중단 사유로 삼지 않는다.
- **→는 잔차 보정**이다. 잔차 기준면·학습 목표·NN 입력은 아직 미확정이다.
- viii은 사용자 지정 **A 우선 / C 후속 후보 / B 보류**다. 자료 대기로 A를 막지 않았다. C/B는 구현하지 않았다.
- 연구 노트의 훈련 열 RMS, zero/duplicate·rank/condition 기록, 안정 joint solver, ILC 전 궤적 묶음 분할과 구동 참조 재현/PA 출력 지표 분리를 반영했다. 노트 37행의 viii 대기 및 i 우선 순서보다 e573이 우선한다.

### 구현 파일 / 설계

새 파일:
- `model_a.py`: ModelConfig/ReferencePair, basis/fit/apply, 단일 augmented complex lstsq/Ridge, 구동 참조 재현 지표.
- `model_a_smoke.py`: 제한 예산 합성 교사·GMP 대조·5-seed A 비교, JSON 산출물.
- `tests/test_model_a.py`: 재현성·phase equivariance·memory·joint recovery·leakage·singular/duplicate·grid 설정 테스트.
- `MODEL_A.ko.md`: 수학적 타당성, 명시적 설계 가정, ridge 의미, 공통 계약 대조 및 후속 계획.

수정 파일: `data_contract.py`(선택적 ilc_trajectory_id 및 묶음 분할), `dpd_common.py`(최신 확정 정의/남은 항목), `experiment.ipynb`, `README.md`, `COMPARISON_CONTRACT.ko.md`, 본 보고서. 새 의존성은 없다.

GMP는 aligned 및 causal lagging cross의 명시적 부분집합이다. ELM은 envelope memory를 입력으로 한 고정 random weights/bias, 1/2 hidden layer의 tanh/ReLU/projected RBF를 지원한다. hidden 출력에 원 IQ 지연 tap을 곱해 복소 열을 만들고 GMP와 하나의 LS/Ridge에서 동시에 추정한다. envelope-only 특징은 위상 회전 등변성을 위한 설계 가정이며 기존 nb_warp_hgmp와 동일하다고 주장하지 않는다. Adam/역전파 사전학습은 없다.

feature/열 RMS는 **train 유효 행만**으로 계산하고 apply에서 가중치·bias·기저 순서와 함께 저장값을 재사용한다. 수치 정규화는 물리 RF scaling이 아니다. raw 계수를 복원하여 원래 참조 구동 단위로 출력한다. objective는 `||Phi/S*c-d||²/N + lambda||c||²`, raw 계수 벌점은 `lambda||S*w||²`이다. 중복 제거 후 모든 retained 열에 벌점을 적용한다. 역행렬을 명시적으로 계산하지 않는다.

0 열 제외 및 복소 비례 duplicate 첫 열 소유 규칙, raw/scaled/retained SVD rank·허용오차·design/Gram condition을 기록한다. 일반 rank 결손은 SVD minimum-norm/Ridge로 처리하고 원 full basis 계수 비식별을 표시한다. invalid history를 0 padding/circular roll로 덮지 않고 실제 유효 sample_indices만 반환한다.

### 실제 검증

1) Model A와 데이터 계약 표적 실행:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -m pytest -q tests/test_model_a.py tests/test_data_contract.py
```

**62 passed in 0.92s**.

2) Model A·기존 공통 기반·데이터 계약·지표 변경을 합친 최종 통합 회귀 1회:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MPLCONFIGDIR="$PWD/.runtime/matplotlib" .venv/bin/python -m pytest -q
```

**168 passed in 2.72s**.

검증한 사항: 저장된 hidden weights/feature/column scale·basis order 및 계수 재현성, 1/2층·3 activation의 위상 회전 등변성, validation/test 입력·교사를 크게 바꿔도 train 정규화/계수 불변, ILC 전 궤적 연결 분할·누수 manifest 거부, memory guard/선언 valid_start/짧은 신호 거부, 실제 두 블록으로 생성한 합성 교사의 공동 복원, complex 비례 duplicate·zero·일반 rank 결손, ridge gradient의 수치 0 확인, 선형3j gain의 원 단위 복원, PAPR/condition/시간 산출, nodes8/16/32/64·1/2층·output taps3/5/9 설정 수용. 전체 grid의 성능 fit sweep을 실행했다는 뜻은 아니다.

3) 별도 CLI smoke 후 최종 새 커널 notebook 실행:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python model_a_smoke.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python execute_notebook.py
```

최종 notebook: **code cell 6개 오류 없음, inline PNG 3개 확인**. 기존 로컬 Jupyter TCP 비암호화 경고 외 실행 오류는 없었다. 전체 실행 notebook은 `artifacts/experiment.executed.ipynb`, Model A 결과는 `artifacts/model_a_smoke.json`이다.

### 제한된 합성 비교 결과 — 진짜 ILC/실측 PA 아님

환경은 기존 프로젝트 Python3.12.16/NumPy2.5.5, BLAS/OMP 각1 thread다. 입력은 독립 합성 6파형×256표본, fs1 MHz, dataset seed71이며 train 파형5/4/2, validation1, test0/3으로 고정했다. test 목표를 train 특징으로 사용하지 않았고 validation/test로 구조·lambda·seed를 선택하지 않았다. A는 hidden1층8nodes/output3taps, seed0..4, ridge1e-6이며 전체 grid가 아닌 **7개 fit 예산**이다. 파형별 metric을 저장하고 아래 NMSE/PAPR은 두 test 파형 dB의 산술 평균이다.

| 모델 | 열 수 | 합성 참조 구동 NMSE dB | test PAPR dB | notebook fit seconds |
|---|---:|---:|---:|---:|
| GMP-only | 15 | -43.03988005263929 | 5.12002675994579 | 0.012745621999783907 |
| GMP 규모 대조 | 39 | -55.09959235998888 | 5.136204494531803 | 0.05514358400250785 |
| A seed0 | 39 | -64.32256792203366 | 5.137025545041564 | 0.047004476000438444 |
| A seed1 | 39 | -46.654003955176854 | 5.123264201358726 | 0.05154781899909722 |
| A seed2 | 39 | -51.81136646761442 | 5.130587015043286 | 0.05193184199742973 |
| A seed3 | 39 | -49.65001975538956 | 5.123944686133253 | 0.05552564800018445 |
| A seed4 | 39 | -59.44508028172227 | 5.130562456385658 | 0.05103931100165937 |

A seed 평균/표준편차는 **-54.37660767638736 / 6.529490697259175 dB**다. 일부 seed가 좋지만 평균은 같은39열 GMP보다 좋지 않다. 따라서 이 합성 결과만으로 신경 기저의 일관된 우월성이나 목표 실측 성능 달성을 주장하지 않는다. 규모 증가 효과와 seed 민감도를 분리해야 한다.

모든 smoke 사전의 retained rank는 열 수와 같았다. 예: GMP15의 scaled design/Gram condition은 32.280138851759986 / 1042.0073642889045, GMP39는 29194.006271930426 / 852290002.205513, A seed0은 1406.7388854819562 / 1978914.2919270163이다. 다른 seed와 raw/full scaled condition·singular values·column RMS·train IDs·fit/apply 시간·파형별 PAPR/NMSE도 JSON에 저장했다. 단일 실행 시간은 benchmark 확정치가 아니다.

여기 teacher는 별도 분석식으로 만든 **synthetic drive teacher**이지 진짜 ILC 결과가 아니다. 출력은 참조 구동 재현만 평가했고 **PA output NMSE / FSW ACLR / EVM은 모두 None**이다. 앞 절의 FFT ACLR fixture는 별도 공통 함수 진단이며 Model A의 PA 성능으로 재사용하지 않았다. 실제 ILC target/nb_warp_hgmp 코드가 없어서 사용자가 제공한 기존 dBc 수치를 재현했다고 주장하지 않는다.

### 미구현 / 다음 단계

A 프로토타입은 완료했지만 **10종 전체와 standalone ILC는 미완료**다. DVR 원정의·잔차 기준면/학습 목표/NN 입력·반송파 처리·실제 ILC target/기존 baseline 자료가 남았다. C는 후속 후보, B는 보류하며 구현하지 않았다. frequency-weighted LS는 MODEL_A.ko.md의 파형별 FFT operator/비음수 가중치 계획만 있고 미구현이다. 잔차 NN 학습 내부 파형 분리와 G/D joint·양방향 단회 순차 ablation 역시 후속 계획만 기록했다. 실제 정렬·OP holdout·FPGA/정확한 연산량 비교·MAT/WV·장비 기능은 미구현이다.

기존 프로젝트/코드를 무단 복사·수정하지 않았고 실장비/네트워크 장비 연결, RF/전원 제어, git init/commit/push/PR을 하지 않았다. 사용자에게 +/→/viii을 다시 질문하지 않았다.

## 최신: A 수학 검토 보강

연구 검토 `/home/openclaw/.orca/bots/dpd/dpd-viii-elm-joint.md` **54행 전체**를 읽고 실제 A 구현과 대조했다. 문서는 설계 검토일 뿐 실측/수치 성능 입증이 아니다. A 우선/C 후속/B 보류와 RF/전원 금지는 그대로다. 이전 보고서의 오래된 viii 자료 대기 및 +/→ 미확정 표시는 최신 사용자 정의로 정정했다.

### 변경 / 구현 대조

- `model_a.py`: 기본 불변 입력을 현재/과거 **|x|²**로 명시하고 bias는 Uniform[-1,1]로 고정했다. 이전 power1/normal bias는 명시적 설정으로만 남겼다. 모든 층은 같은 고정 RNG stream에서 한 번 생성하며 목표 변경으로 갱신하지 않는다. 모든 hidden 층의 중간 출력을 검사할 수 있도록 순수 계산을 분리했다. 무조건적 복소 상수 출력 절편은 없다.
- `model_a_storage.py` 신규: pickle 없는 NPZ/JSON manifest에 모든 W/b·RMS·계수·기저 순서/config·훈련 IDs·진단을 저장하고 dtype/shape/배열 SHA-256을 확인하여 재로딩한다. 손상 탐지는 인증 보장이 아니다.
- `tests/test_model_a_review.py` 신규: 각 hidden 층 불변/기저·출력 등변, zero/tone/복소 입력, 상수 위상 0/π/2/π/π/7/고정 임의 각, 상수 절편 음성 대조, 미래 샘플 변경/임펄스 탭 순서/레코드 reset/경계, teacher 변경 시 hidden/basis 불변, 저장·재로딩 예측 동일/손상 거부, 동일 ridge 벌점 양방향 좌표변환, raw I와 scaled I 차이, QR/SVD 예측 일치.
- `model_a_smoke.py`, `experiment.ipynb`: 각 모델의 공통 유효 sample_indices 일치를 실제 assert하고 5-seed 중앙값·범위와 파라미터/바이트/부분 연산 비용을 출력·저장한다. 모든 smoke 모델을 저장·재로딩하여 예측이 정확히 같음을 확인한다.
- `MODEL_A.ko.md`, `README.md`, 본 보고서: 기본 feature/bias 변경, 고정성/저장과 벌점 좌표/위상 보장의 범위·비용 한계를 기록했다.

위상 등변성은 **기록 전체에 공통인 상수 위상**에 한정한다. 시간변화 위상/CFO/반송파별 독립 회전/실제 PA 역함수까지의 보장이 아니다. scaled ridge P=I가 현재 구현이며, 연구 제안의 통과항 비벌점 P는 후속 후보로 구분했다. fixed rcond=1e-12도 dimension×epsilon 제안과 구분했다. `lambda||beta||²`는 원 좌표에서 `lambda||S*c||²`이고 원 좌표 `lambda||c||²`는 scaled에서 `lambda||S^-1*beta||²`임을 예측 일치 테스트로 확인했다. 증강 LS를 유지하고 정규방정식 역행렬은 사용하지 않았다. 기존 zero/duplicate/rank/condition 검증도 관련 표적 실행에 포함했다.

### 실제 실행

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -m pytest -q tests/test_model_a.py tests/test_model_a_review.py
```

**78 passed in 1.55s**. 관련 없는 공통 기반/지표 전체 회귀나 전체 grid는 반복하지 않았다. 이전 168개 통합 회귀는 기본 특징 변경 이전의 이력이고 이번 결과와 합산하지 않는다.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python execute_notebook.py
```

최신 새 커널 실행은 **code cell6개 오류 없음 / inline PNG3개 확인**이다. 추가 smoke fit 예산은 이전과 동일한 A5seeds+GMP2대조이며, 저장·재로딩과 공통 마스크 검증까지 실제 수행했다. `artifacts/model_a_smoke.json`, 모델별 `.npz`와 `artifacts/experiment.executed.ipynb`가 최신 산출물이다.

### 최신 power-envelope / uniform-bias 합성 결과

이 표는 이전 amplitude-envelope/normal-bias 표를 대체하는 **별도 구성의 실행**이다. 교사·분할·예산은 같고 더 좋은 test 점수를 위해 구성을 선택한 것이 아니라 설계 검토의 기본 불변 특징/분포를 명시한 것이다. 실제 ILC target/nb_warp_hgmp/PA 데이터는 여전히 없다.

| 모델 | 참조 구동 NMSE dB | test PAPR dB | fit seconds |
|---|---:|---:|---:|
| GMP-only15 | -43.03988005263929 | 5.12002675994579 | 0.013360408003791235 |
| GMP 규모 대조39 | -55.09959235998888 | 5.136204494531803 | 0.040834519000782166 |
| A seed0 | -45.12663028012035 | 5.128466639873043 | 0.037978569002007134 |
| A seed1 | -43.172473651848094 | 5.135481507468066 | 0.05201717800082406 |
| A seed2 | -44.02954588057395 | 5.132418295632759 | 0.041764797002542764 |
| A seed3 | -43.130721372490754 | 5.1347737359747505 | 0.04667048899864312 |
| A seed4 | -47.59672069727218 | 5.154073619739766 | 0.041643201002443675 |

- A seed 평균/표준편차: **-44.61121837646107 / 1.6600647090906142 dB**.
- A seed 중앙값: **-44.02954588057395 dB**.
- A seed 전체 범위: **[-47.59672069727218, -43.130721372490754] dB**. best seed만 보고하지 않는다.
- 모든 모델은 각 256표본 원본의 공통 유효 구간 **[3,256)**에서 비교했고 train 실제 유효 행은 **759**였다. 원본 파형/반복 캡처/ILC 묶음 split은 유지했다.
- 열 수/실수 계수 자유도: GMP15는15/30, GMP39와 A는39/78. A는 추가 고정 hidden 파라미터32개(256bytes), raw 출력 계수624bytes, train raw design473616bytes다. GMP15의 해당 계수/design은240/182160bytes이고 GMP39는624/473616bytes다.
- 부분 표본당 비용: A는 hidden real MAC24·activation8·neural complex×real 곱24·output complex MAC39, GMP15/39는 hidden 비용0·output complex MAC15/39다. GMP abs/power 생성과 solver 임시 메모리 등은 포함하지 않은 **부분 비용**이며 총 FLOP/peak memory나 FPGA 비용으로 주장하지 않는다. 실제 fit/apply 시간과 원/유지 열·condition·파형별 점수는 JSON에 남겼다.

최신 구성에서도 A는 같은 열 수 GMP보다 좋지 않다. **이는 합성 구동 재현도이지 PA NMSE/ACLR 개선이 아니다.** PA output NMSE / FSW ACLR / EVM은 계속 None이다. 전체 10종/standalone ILC·C/B·주파수 가중 LS·DVR/잔차 세부 설계·실장비 기능은 남았고 범위를 확대하지 않았다. 실제 장비/RF/전원/git 작업은 하지 않았다.

## 최신: complex64 저장 dtype 결함 1건 수정

### 범위 / 재현 / 원인

동일 호스트 `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`에서 독립 리뷰 결함 한 건만 수정했다. 실제 코드/기존 dtype 계약을 먼저 읽고 **failing regression을 추가·실행한 뒤** production 코드를 수정했다. 성능 비교나 모델 grid를 실행한 작업이 아니다.

리뷰 재현 조건인 합성 `synthetic_dataset(samples=24, sample_rate_hz=1e6, waveform_count=6, seed=8)`의 target/drive IQ를 complex64로 변환해 fit/apply한 후 실제 임시 NPZ 파일로 save/load했다. 기존 path API를 그대로 사용했으며 BytesIO 지원을 새로 추가하지 않았다.

- 변경 전 `model_a.py:281–283`의 envelope/RMS 연산은 complex64 IQ에서 float32 통계를 만들고, **287행**의 `np.where`/`frozen_array`가 그 dtype을 그대로 유지했다.
- `model_a_storage.py:38–50`은 state를 변환 없이 저장하면서 manifest dtype은 float64/complex128로 선언했다. **64–65행** loader는 실수 배열을 float64로만 허용하므로 fit/apply가 유한한 값으로 성공해도 자체 NPZ를 읽지 못했다.
- 신규 테스트 `tests/test_model_a_storage_dtype.py:18–28`은 작은 리뷰 fixture에서 먼저 finite apply를 확인한 뒤 load를 호출한다. 변경 전 6개 complex64 조합 모두 **28행 → loader65행 `ValueError: Unexpected stored dtype`**로 실패했고 complex128 6개는 통과했다.

### 수정 결정 / 수치 보존 계약

기존 canonical 저장 계약을 유지하기 위해 loader dtype 허용을 넓히지 않고 **fit에서 feature_rms를 float64로 확정**했다. production delta는 이전 `model_a.py:287` 한 줄을 **287–288행 주석+명시적 np.asarray(..., dtype=np.float64)**로 바꾼 것이다. storage 포맷/버전·loader·hidden RNG·solver·학습 분할은 변경하지 않았다.

계약:
- complex64/complex128 IQ 입력은 원 dtype 그대로다. feature RMS·column RMS·모든 층 W/b는 float64, 출력 계수와 apply 출력은 complex128이다.
- complex64에서 이미 native 정밀도로 계산된 RMS 수치를 **그대로 float64로 widening**한다. 입력/교사 재스케일이나 RMS 재추정·정밀도 복원을 하지 않는다. complex128 통계 값은 변하지 않는다.
- 같은 입력/같은 환경의 **현재 fitted state를 저장/재로딩**하면 모든 state 배열 값/dtype, config·기저 순서·훈련 IDs, sample_indices 및 예측을 `assert_array_equal`로 검사한다. 비영 허용오차를 두지 않은 정확 동일 계약이다.
- 서로 다른 입력 dtype, 수정 전후 complex64 fitted 모델, 서로 다른 플랫폼/BLAS 결과의 bitwise 동일성까지 약속하지 않는다. 수정 전 생성한 비정상 archive 자동 migration도 이번 범위가 아니다.
- 배열 해시가 config 등 manifest 전체의 무결성·인증을 보호하지 않는 기존 제한은 그대로다. 선택적 manifest 강화는 구현하지 않았다.

### 실제 red → green 표적 테스트

수정 **전**:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -m pytest -q tests/test_model_a_storage_dtype.py --tb=short
```

실제 결과: **6 failed, 6 passed in 0.67s**, exit1. 실패는 tanh/ReLU/rbf_projection × 1층(2nodes)/2층(2,2nodes)의 complex64 저장·재로딩 모두에서 같은 loader dtype 오류였다. fit/apply finite 검사 이후에 실패했다.

수정 **후**:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -m pytest -q tests/test_model_a_storage_dtype.py tests/test_model_a_review.py::test_target_changes_never_train_hidden_and_archive_reload --tb=short
```

실제 결과: **13 passed in 0.61s**. 작은 dtype×지원 activation×1/2층의 12개 계약 조합과 기존 1개 archive 고정성/재로딩/손상 거부 테스트만 실행했다. 기존 native RMS의 float64 widening 값 일치도 신규 테스트53행에서 확인했다. 전체 node/tap/grid, smoke 성능 비교, 전체 suite, notebook 성능 셀은 재실행하지 않았다.

### 정확한 파일 / 라인 / SHA-256

아래 SHA는 실제 `sha256sum` 출력이다. 경로 기준은 `/home/orca/projects/dpd-comparison`이다.

| 파일 | 변경 전 → 변경 후 위치 | 변경 전 SHA-256 | 변경 후 SHA-256 |
|---|---|---|---|
| `model_a.py` | 287 → 287–288 (문제 통계 생성 281–283은 그대로) | `ec64892cf97d05dcc7ea5136380c623cc69bd5bb8e5b00ddbd8f45cf65e6e86f` | `76ac63224eab852caf561c93fedb5bc958c8f86af1af81df5010427af3e70ef8` |
| `model_a_storage.py` | 38–50,64–65 **변경 없음** | `643dcce63189f887dbee51b5c173014f4ae9a60b4ec48d156d4653a4cab3b042` | `643dcce63189f887dbee51b5c173014f4ae9a60b4ec48d156d4653a4cab3b042` |
| `tests/test_model_a_storage_dtype.py` | 신규 1–53; 실패 지점28, dtype32–47, 통계 보존48–53 | 없음(신규) | `07566957f2db0946ed0936b94d9d474d8c9deadf75163cbbabcbf042710fee6b` |
| `tests/test_model_a_review.py` | 기존65–88 단일 테스트만 호출, **변경 없음** | `201467c312752dfb105f3545e79dabe924221994124279489119f2303a92ba1a` | `201467c312752dfb105f3545e79dabe924221994124279489119f2303a92ba1a` |
| `MODEL_A.ko.md` | 신규 dtype 계약83–91 | `8d45903a7dcf2c6bf55d46f37670b44819e5398e81b09e94fec78b3de4d8184a` | `33142652210bbb07fcdfd0157a6f89e0a870881c41364298d22e1e47ca5a0b04` |

본 `REPORT.ko.md`는 도입부3행과 이 마지막 절을 추가/갱신했다. 변경 전 SHA는 `12f9abf5f1256723dd42023e5364e830a1cb5e11d21454a127733739e489c4a0`이다. 자기 자신의 최종 SHA를 본문에 넣는 순환을 피하기 위해, 보고서의 **최종 SHA와 위 파일 SHA**는 별도 `artifacts/model_a_dtype_fix.sha256`에 기록한다. 이는 리뷰 delta 식별용 파일이며 모델 archive manifest 보장 범위를 확장한 것이 아니다.

### 남은 일

동일 리뷰어의 delta 검토가 남았다. 이번 완료는 **complex64 저장 dtype 결함 한 건 수정**이며 전체 모델/ILC/실계측 완료가 아니다. 설치, 실장비/네트워크 장비 연결, RF/전원, git, 기존 프로젝트 변경 및 helper worker 생성은 하지 않았다.




