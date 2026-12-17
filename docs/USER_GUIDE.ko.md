# DPD 사용자 가이드 — 시나리오 실행 후 비교하기

## 먼저 열 파일과 최소 사용 순서

**새 실험은 [`notebooks/scenario_i_gmp_dvr.ipynb`](../notebooks/scenario_i_gmp_dvr.ipynb) 또는 [`notebooks/scenario_ii_gmp_nn.ipynb`](../notebooks/scenario_ii_gmp_nn.ipynb)를 먼저 여세요.**
**여러 실험의 표·그래프를 보는 메인 비교 입구는 root의 [`comparison.ipynb`](../comparison.ipynb)입니다.** 비교 Notebook은 학습이나 장비 동작을 하지 않습니다.

**사용자 로컬 PA 입출력(u→y) 파일로 forward surrogate를 만들려면 [`notebooks/pa_surrogate.ipynb`](../notebooks/pa_surrogate.ipynb)와 [PA surrogate Windows 가이드](PA_SURROGATE_GUIDE.ko.md)를 사용하세요.** 기본은 합성 검증이며, 파일 업로드 없이 로컬 JSON 설정으로 등록·학습·추가 데이터 후보/회귀·승격 또는 이전 모델 유지를 실행합니다. DPD inverse/teacher 학습이나 실장비 승인은 아닙니다.

1. VS Code로 **프로젝트 root 폴더**를 열고 준비된 `.venv` 커널을 선택합니다. 환경이 이미 동작하면 재설치하지 않습니다.
2. i 또는 ii Notebook의 입력 셀에서 `DATASET`, `PLAN_PATH`, `TEST_INDEX`를 확인합니다. 기본은 저장된 mock 입력·관측 채택 teacher·고정 split·동결교정입니다.
3. config 셀의 GMP/NN 파라미터를 확인하고 **Run All** 합니다. 직접 `fit`/`apply` → mock SG/SA → 새 mock PA 취득 → 정렬 → 저장까지 실행됩니다.
4. 다른 시나리오 Notebook을 열고 **동일한 입력/공통조건**으로 Run All 합니다. 다른 Notebook 실행 결과나 전역변수는 필요하지 않습니다.
5. `comparison.ipynb`를 Run All 합니다. 시나리오별 최신 결과를 읽고 **동일한 원 TX index 교집합**에서 NMSE를 다시 계산하여 표·그래프·수렴 기록·비용을 표시합니다.
6. 파라미터를 바꿔 새 실험을 하려면 시나리오 config를 편집하고 다시 Run All 합니다. 새 UUID 폴더에 저장되므로 기존 결과를 덮어쓰지 않습니다. 비교 셀의 `RESULT_PATHS`에 원하는 실행을 직접 지정하면 변경 전후도 나란히 볼 수 있습니다.

기본 예제는 **8개 독립 파형 그룹, 그룹당 512표본, 1 MHz, NN 2 epochs/width 4**의 작은 동작 확인입니다. 실제 PA 성능이나 알고리즘 우열을 결론내리는 실험이 아닙니다. 별도의 standalone ILC는 **피드백 3회 + fresh 평가 1회**이며 budget 종료를 수렴 teacher로 사용하지 않습니다.

## Windows VS Code / PowerShell 환경

### 이미 설치된 경우

VS Code의 Notebook 상단 **Select Kernel → Python Environments → `.venv\Scripts\python.exe`**를 선택하세요. root 또는 `notebooks`를 working directory로 시작해도 첫 셀이 root를 찾아 import합니다. 드라이브 문자나 Linux 절대경로를 편집할 필요가 없습니다. 커널을 `docs`/`results`에서 시작하지 마세요.

프로젝트 root의 PowerShell에서 Python을 확인합니다.

```powershell
& .\.venv\Scripts\python.exe --version
```

### 새 컴퓨터에서 처음 준비하는 경우에만

Python **3.12 이상**과 `uv`가 준비되어 있어야 합니다. 프로젝트 root에서:

```powershell
python --version
uv venv .venv
uv pip install --python .venv -r requirements.lock.txt
```

기존 `.venv`가 정상인 경우 위 설치를 반복하지 않습니다. 커널 목록에 없으면 VS Code에서 **Select Another Kernel → Python Environments → Enter interpreter path**로 `.venv\Scripts\python.exe`를 선택하세요. 설치와 실행은 같은 환경을 사용해야 합니다.

### 회사 CA 환경

IT가 제공한 실제 PEM 파일을 확인한 다음 **현재 PowerShell 세션에만** 설정합니다. 아래 경로는 실제 회사 인증서 경로로 바꾸세요.

```powershell
$env:SSL_CERT_FILE = 'C:\certificates\company-ca.pem'
$env:REQUESTS_CA_BUNDLE = $env:SSL_CERT_FILE
uv pip install --python .venv -r requirements.lock.txt
```

도구별 CA 설정은 회사 정책을 따르세요. TLS 검증을 끄거나 `--trusted-host`로 우회하지 마세요. CA 오류 해결을 위해 동작하는 가상환경을 삭제할 필요가 없습니다. 인증서나 credential을 이 저장소에 넣지 않습니다.

### 선택: 화면 없이 Notebook 한 개 실행

VS Code Run All 대신 동일한 기존 환경으로 실행할 수 있습니다. 출력 Notebook은 새 UUID로 저장합니다.

```powershell
& .\.venv\Scripts\python.exe execute_scenario_notebook.py notebooks/scenario_ii_gmp_nn.ipynb
& .\.venv\Scripts\python.exe execute_scenario_notebook.py comparison.ipynb
```

이 명령은 하나의 Notebook만 실행합니다. 전체 연구 sweep/장시간 학습을 자동으로 시작하지 않습니다.

## 어떤 Notebook을 선택할까

아래 모든 모델 Notebook의 입력은 `fit_pairs`(target/accepted synthetic mock teacher 8쌍), `split`, config이며, 추론 입력은 **teacher 없는** `source_target: complex128(512,)`입니다. 출력은 `prediction.iq: complex(K,)`와 `prediction.sample_indices: int(K,)`입니다. K는 모델별 memory/FIR support에 따라 달라집니다.

| 시나리오 Notebook | 알고리즘 / 직접 호출 | 주로 바꾸는 파라미터 | 입력 → 출력 / 결과 위치 |
|---|---|---|---|
| [i](../notebooks/scenario_i_gmp_dvr.ipynb) | GMP + DVR: `dvr_models.fit`, `phase_models.fit`, `dvr_models.apply(kind='i')` | GMP memory/powers/ridge, `DVRConfig`, bank | 공통 쌍/target → 공동 front drive; `results/scenarios/i/<uuid>/` |
| [ii](../notebooks/scenario_ii_gmp_nn.ipynb) | GMP → NN: `phase_residual.fit`, `phase_residual.apply` | GMP config, NN taps/width/epochs/rate/seed, phase mode | 공통 쌍/target → GMP+복원 residual drive; `results/scenarios/ii/<uuid>/` |
| [iii](../notebooks/scenario_iii_dvr_nn.ipynb) | DVR → NN: `dvr_models.fit`, `phase_models.fit/apply(kind='iii')` | DVR front, NN, phase | 공통 쌍/target → DVR+residual; `results/scenarios/iii/<uuid>/` |
| [iv](../notebooks/scenario_iv_gmp_dvr_nn.ipynb) | GMP + DVR → NN: `dvr_models.fit`, `phase_models.fit/apply(kind='iv')` | 공동 front, NN, phase | 공통 쌍/target → i+residual; `results/scenarios/iv/<uuid>/` |
| [v](../notebooks/scenario_v_carrier_gmp_nn.ipynb) | per-carrier GMP → NN: `carrier_models.fit`, `phase_models.fit/apply(kind='v')` | filter bank, GMP, NN, phase | 공통 쌍/target → carrier front+wideband residual; `results/scenarios/v/<uuid>/` |
| [vi](../notebooks/scenario_vi_gmp_dvr_carrier.ipynb) | GMP + DVR + per-carrier GMP: `dvr_models.fit`, `phase_models.fit`, `dvr_models.apply(kind='vi')` | joint front/bank/ridge | 공통 쌍/target → 공동 LS drive; `results/scenarios/vi/<uuid>/` |
| [vii](../notebooks/scenario_vii_gmp_dvr_carrier_nn.ipynb) | vi → NN: `dvr_models.fit`, `phase_models.fit/apply(kind='vii')` | joint front, NN, phase | 공통 쌍/target → vi+residual; `results/scenarios/vii/<uuid>/` |
| [viii](../notebooks/scenario_viii_model_a_elm.ipynb) | Model A: `model_a.fit/apply` | GMP, hidden_nodes, feature/output taps, seed/ridge | 공통 쌍/target → 고정 envelope ELM+GMP joint LS drive; `results/scenarios/viii/<uuid>/` |
| [ix](../notebooks/scenario_ix_carrier_direct_nn.ipynb) | per-carrier direct NN: `carrier_models.fit`, `phase_models.fit/apply(kind='ix')` | bank, own-channel NN, phase | 공통 쌍/target → direct NN drive; `results/scenarios/ix/<uuid>/` |
| [x](../notebooks/scenario_x_dvr_region_nn.ipynb) | DVR-region direct NN experts: `dvr_models.fit`, `phase_models.fit/apply(kind='x')` | DVR knots/route, expert NN, phase | 공통 쌍/target → expert drive; `results/scenarios/x/<uuid>/`; 정식 PA metric 미평가 보존 |
| [standalone ILC](../notebooks/standalone_ilc.ipynb) | `ilc.run_ilc`, 직접 편집하는 `observe`/`update` | step, count/time/cost budget, MSE tolerance, stop/selection | target+초기 drive+새 feedback → 관측된 selected drive/history; `results/scenarios/standalone_ilc/<uuid>/` |

DVR는 현재 hinge 후보 정의입니다. 논문 원정의를 재현했다고 해석하지 마세요. viii은 고정 random envelope ELM과 GMP의 joint LS/Ridge이며 Adam pretraining이 아닙니다. i/vi/viii에는 phase switch가 적용되지 않습니다. 나머지 모델의 `PHASE_MODE='on'`은 새 fit이 필요합니다.

기존 public fit API 때문에 **DVR family 전체**, **carrier v/ix family 전체**가 함께 fit되는 경우가 있습니다. Notebook에 이 동작을 명시했으며 표시 시간은 family 공유 비용입니다. 하나의 모델 전용 fit 비용으로 해석하지 마세요. 각 Notebook의 apply는 해당 알고리즘 `kind`로 고정되어 있고 큰 `MODEL_ID` 분기를 바꿀 필요가 없습니다.

## 셀별 조립과 수정 위치

| 경계 | 호출 / 입력 → 출력 | 단위·부작용·수정 시 주의 |
|---|---|---|
| 입력 읽기·역할 검증 | `shared.read_dataset(DATASET)` → summary/settings/pairs | metadata/BIN hash, 실제 converged selected teacher의 accepted journal 대응, 4분할 검사. 읽기 전용 |
| 전처리·송신 프레임 | `preprocessed_iq` identity, `shared.make_frame(target, prediction.iq, indices)` → target/drive | 자동 정규화·clipping·resampling 없음. full 512 TX에서 prediction 밖은 원 target baseline 유지; 그 영역을 모델 예측으로 점수화하지 않음 |
| 교정 동결 | `shared.frozen_adapter(PLAN_PATH)` → adapter | 독립 PA-bypass calibration plan을 로드. test 출력으로 gain/delay 재추정 금지 |
| 모델 | 각 Notebook의 실제 config/fit/apply | 수학은 기존 numerical 모듈 재사용. test에는 teacher/PA 관측 전달 안 함 |
| 보호·장비 설정 | `shared.mock_transport`, `sg_request`/`sa_request` | 가상 RF dBm/경로값만 사용. production 한도나 교정값이 아님 |
| SG send | `shared.send_mock(sg, frame_drive, request, gate, 새 경로)` | BIN export/readback, gated mock setup/transmit. 원 digital-arbitrary IQ를 **명시적 새 digital_envelope / FICTIONAL-mock-playback 숫자복제 frame**으로 전송; RF 단위 환산 아님 |
| SA capture/dump | `shared.capture_echo` → echo record/dump | dump/readback. **SG echo는 PA 출력/teacher가 아님** |
| 새 PA 관측 | `plant.acquire(frame_drive, ..., extended=True)`, `shared.save_raw` | full 실제 drive마다 독립 analytic mock PA/RX를 새로 관측, raw BIN/metadata 저장. 재측정 없이 다른 drive에 재사용 금지 |
| 정렬 | `adapter.apply(target, drive, RawAcquisition)` → corrected triple / original interval / audit | 65-tap finite FIR, 공통 실표본 support만 사용. padding/roll/지원 band gate 완화 없음 |
| 지표·저장 | `shared.save_result`, native model save/load/apply, `shared.load_result` | 새 UUID/배열 hash/readback. 원 support metric과 공통 재계산 metric 구분 |
| 비교 | `shared.compare_results(RESULT_PATHS)` | 조건 불일치 거부, actual 원 index 교집합으로 재계산; 기존 결과 수정/취득/학습 안 함 |

입력/학습/PA frame은 기본 **digital-arbitrary / digital-reference**, clock은 **Hz**, index/origin/delay는 **TX 표본 단위**입니다. SG/SA mock playback의 digital_envelope/FICTIONAL plane은 별도 frame이며 이 두 기준면을 실측 교정처럼 혼합하지 않습니다. Notebook 주석·반환값을 함께 확인하세요.

상위 입력/config 셀을 바꿨다면 Run All로 새 실험을 만드세요. 임의 중간변수의 변경을 자동 추적하는 GUI가 아닙니다. 같은 저장/송신 셀을 같은 경로에서 반복하면 이전 결과 보존을 위해 `FileExistsError`가 납니다. 실패 run도 그대로 두고 새 Run All을 사용하세요.

## 공정하게 비교하는 방법

`comparison.ipynb`에서 `RESULT_PATHS=[]`이면 시나리오별 가장 최근 완료 `result.json`을 자동 선택합니다. 특정 실행을 선택하려면 실제 UUID를 결과 셀에서 복사하세요.

```python
RESULT_PATHS = [
    ROOT / 'results/scenarios/i/여기에-실제-run-id/result.json',
    ROOT / 'results/scenarios/ii/여기에-실제-run-id/result.json',
]
```

공통조건에는 source metadata/BIN 출처 hash, target/teacher IQ hash, 역할·단위·기준면·rate, 독립 train_front/train_residual/validation/test split, 선택 test ID, 동결교정 plan hash, 전처리/프레임 정책, mock PA/RX 파라미터, metric 정의와 mock/real 구분이 들어갑니다. 조건 hash와 scenario/run UUID는 별개입니다. 모델별 NN/GMP 파라미터는 결과 config에 저장하며, 모델 차이는 비교 가능한 실험 변수입니다.

- 조건이 다르면 `비교 조건 불일치 ...: sample_rate_hz, plan_sha256, ...`처럼 **구체 키**와 함께 거부합니다. 경고를 숨기거나 정규화/gainfit/축 변경으로 통과시키지 마세요. 같은 조건으로 새 실험하거나 별도 비교로 보세요.
- `original_mask_nmse_db`는 각 모델의 원래 support에서 계산한 값으로 **서로 다른 support의 성능 순위가 아닙니다**.
- `common_nmse_db`는 평가 가능한 선택 실행들의 실제 저장 원 index 교집합에서 target/PA 배열을 골라 다시 계산합니다. 정의는 `10 log10(sum|PA-target|² / sum|target|²)`이며 fitted gain/phase가 없습니다.
- 선택 실행이 바뀌면 교집합과 지표도 달라질 수 있습니다. 비교 snapshot의 `selection.json`, `comparison.json`에서 선택 경로/공통 index를 함께 확인하세요.
- `unsupported_band`에는 정식 PA NMSE가 없습니다. x의 기존 미평가를 유지하며 새 full-frame 실험에서 다른 모델도 실제 band 검사를 실패할 수 있습니다. 표에 실패 이유가 그대로 남습니다.
- ILC는 test 파형에서 feedback으로 적응하므로 무피드백 모델과 비용이 다릅니다. 관측 횟수/비용, history, selected drive, teacher 채택 상태를 확인하세요. 3회 budget 종료의 best_observed를 수렴 teacher라고 부르지 마세요.
- FFT toy 추정과 실측 ACLR/EVM은 다릅니다. 이 기본 비교에는 FSW 실측 ACLR나 복조 reference 기반 EVM이 없습니다.

## 결과는 어디에 저장되나

```text
results/scenarios/<scenario>/<uuid>/
  model.npz (+ native companion)   모델별 native state; ILC에는 모델 fit 없음
  sg/drive.bin                    실제 full mock playback IQ export
  sg/sa-echo.bin                  SG echo dump, PA 아님
  fresh-pa-raw/                   새 analytic mock PA raw BIN/metadata
  trajectory/                    standalone ILC의 accepted/rejected/iteration 이력
  evaluation.npz                 원 index, target, drive, 정렬된 PA 배열
  result.json                    조건/hash/config/상태/원 metric/비용/trace
results/scenario-comparisons/<uuid>/
  table.csv, comparison.json      공통 원 index와 재계산 지표
  selection.json                 비교에 선택한 실행 경로와 조건 hash
  convergence.png                실제 학습/ILC trace 그림
results/notebooks/scenarios/      headless 실행 출력 Notebook
```

원본 `signals/originals/<sha256>/`, `signals/processed/`, 저장 teacher/과거 결과/고정 ZIP은 새 실험으로 덮어쓰지 않습니다. 새 결과를 다른 PC로 옮길 때는 해당 run 폴더 전체와 공통 dataset/plan을 함께 보존하세요. 예전 고정 배포 ZIP과 manifest는 당시 snapshot이며 편집한 현재 소스 전체의 manifest가 아닙니다.

## 외부 입력·변환·새 원본 버전

기본 학습 예제는 **검증된 합성 mock dataset**입니다. 임의 `.wv`/`.bin`/`.mat` 파일을 `DATASET`에 넣어 같은 teacher/split과 혼합하면 안 됩니다. 특히 역할 미확정 원신호를 ILC teacher로 선언하지 마세요. 외부 데이터 학습에는 실제 target/drive/해당 drive의 새 관측, 단위/기준면/clock/유효구간, 독립 그룹 split과 동결교정이 먼저 필요합니다.

새 파일은 원본을 수정하지 않고 hash별 버전으로 등록합니다. 프로젝트 root PowerShell에서 실제 경로를 선택하세요.

```powershell
$InputFile = 'C:\data\new-waveform.wv'
& .\.venv\Scripts\python.exe signal_catalog.py register $InputFile
& .\.venv\Scripts\python.exe signal_catalog.py verify
```

파일만 읽거나 변환할 때의 독립 public API는 `waveform_io.read_bin/read_wv/read_mat`, `write_bin/write_wv/write_mat`입니다. `BinFormat`의 dtype/endian/IQ 배치, 예상 표본 수/rate, MAT 변수명/shape를 명시하세요. 지원하지 않는 형식은 실패하며 자동 정규화/클리핑/리샘플링을 하지 않습니다. 변환은 장비 송신이 아닙니다.

지원 WV → 새 BIN 변환 예시:

```powershell
$InputFile = 'C:\data\new-waveform.wv'
$OutputFile = 'C:\data\processed\new-waveform-f64.bin'
& .\.venv\Scripts\python.exe waveform_io.py convert $InputFile $OutputFile --dtype float64 --endian little --interleave IQ
```

기존 출력 경로는 덮어쓰지 않습니다. 반환된 원본 버전 hash와 파생 파일 연결은 `signal_catalog.py derived --help`를 확인하여 등록하세요. WV `LEVEL OFFS`를 RF 보정값으로 자동 적용하지 않습니다. 변환 후 새 데이터셋을 준비할 때도 원본 hash와 처리 조건을 보존하고, 기존 teacher/PA 출력은 새 drive의 성능 증거로 재사용하지 마세요.

## 안전·지원 범위

- 기본은 mock이며 장비 네트워크/RF/전원을 동작시키지 않습니다. `MODE`를 `real`/`session`으로 바꾸면 시작 셀에서 차단합니다.
- 실제 운전에는 별도 사용자 승인, exact identity와 caller-owned bounded `SessionBinding`, scope별 `OperationApproval`, SG/PA peak·RMS 한도, 실측 독립 동결교정, 사용자가 arm한 production `ProtectionGate`가 모두 필요합니다. mock 값으로 누락 조건을 채우지 마세요.
- 기존 실장비 경계는 `rf_sessions.SessionSG/SessionSA`, `hardware_sessions`, `power_monitor`, `protection`입니다. 본 예제는 실측 운전용 설정을 제공하지 않습니다.
- 자동 전원 제어의 예외는 **유효 E3632A 과전류 시 N6705C CH3 OFF와 OFF readback만**입니다. 다른 채널 write/ON/자동 rearm 금지. UNKNOWN/stale/stop/한도 누락/OFF 미확인은 다음 동작을 차단합니다.
- 승인 거절·만료를 재시도나 명령 변경으로 우회하지 마세요. mock 스모크 통과는 실제 장비/물리 보호 응답/실측 PA 성능의 검증이 아닙니다.

개발·검증 이력은 `docs/reports/`, 과거 단계 자료는 `docs/history/`에 있습니다. 일상 사용은 위 Notebook과 이 가이드만 따르면 됩니다.
