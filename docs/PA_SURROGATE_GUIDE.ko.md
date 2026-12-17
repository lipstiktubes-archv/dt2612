# PA FORWARD surrogate — Windows VS Code 사용설명서

## 무엇을 열고 무엇을 바꾸나요?

**[`notebooks/pa_surrogate.ipynb`](../notebooks/pa_surrogate.ipynb)를 여세요.** 이 Notebook은 사용자 로컬에 있는 **실제 PA 인가 입력 u → 그 입력에 대응한 관측 출력 y**로 forward 모델을 만드는 코드입니다. 목표 신호 → DPD teacher/inverse 모델이 아닙니다. 회사 파일을 외부로 보내거나 이 서버에 업로드할 필요가 없습니다.

1. VS Code에서 프로젝트 root 폴더를 열고 Notebook의 커널을 준비된 `.venv\Scripts\python.exe`로 선택합니다. 기존 환경이 동작하면 재설치하지 마세요. NumPy 기반이며 SciPy/matplotlib/torch/OpenDPD가 필요하지 않습니다.
2. 먼저 기본 `SYNTHETIC=True`로 **Run All** 하면 작은 합성 fixture가 등록·학습·평가·저장·추가학습·승격/거부까지 실행됩니다. 실측 PA 모델이나 실측 성능을 제공하는 demo가 아닙니다.
3. 사용자 파일은 아래 JSON template를 복사하여 경로/형식/조건/정렬을 편집한 뒤 `SYNTHETIC=False`, `MEASURED_DECLARATIONS=[...]`로 선택합니다. 각 pair 하나마다 JSON 하나를 작성합니다.
4. 기본 `REGISTRY=RUN/'registry'`는 run별 독립 비교입니다. 계속 사용하는 모델 registry는 **최초 실행 전에** `REGISTRY=ROOT/'results'/'my-pa-registry'`처럼 고정 경로로 지정하세요. 이후 세션에서는 아래의 기존 상태 재사용 절차를 따릅니다.
5. 출력 셀의 `run` 경로를 확인하세요. `results/pa-surrogate-<uuid>/`의 평가 JSON과 `summary.json`, 모델 native JSON, split, alignment/index NPZ를 VS Code에서 볼 수 있습니다.

PowerShell에서 기존 Python 환경 확인 및 headless 실행을 선택할 수도 있습니다.

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe execute_scenario_notebook.py notebooks/pa_surrogate.ipynb --cwd notebooks --output results/notebooks/my-pa-surrogate.executed.ipynb
```

출력 파일은 새 이름이어야 합니다. 전체 Notebook을 다시 실행하면 새 UUID run이 생기지만 **같은 run의 저장 셀만 반복**하면 기존 파일 보호 때문에 `FileExistsError`가 납니다. 과거 모델/원본/고정 결과를 지우거나 덮어쓰지 마세요. Notebook을 root 또는 `notebooks`에서 시작합니다.

### 새 Windows PC에서 처음 준비하는 경우에만

Python 3.12 이상과 VS Code Python/Jupyter 확장을 준비합니다. 기존 환경이 동작하면 아래 설치를 반복하지 않습니다. 이 정리 작업에서는 새 환경/설치를 수행하지 않았습니다.

```powershell
python --version
uv venv .venv
uv pip install --python .venv -r requirements-pa.txt
```

`requirements-pa.txt`는 PA runtime + Notebook/표적 검사 직접 의존성 pin이며 전체 transitive lock은 아닙니다. 회사 Windows에서의 native 실행/설치는 별도 미검증입니다. 커널 목록에 없으면 Select Another Kernel → Python Environments → Enter interpreter path에서 `.venv\Scripts\python.exe`를 선택하세요.

### 회사 CA 환경

IT가 제공한 실제 PEM 파일을 확인한 뒤 **현재 PowerShell 세션에만** 설정합니다. 아래 예제 경로는 실제 회사 인증서 경로로 바꾸세요.

```powershell
$env:SSL_CERT_FILE = 'C:\certificates\company-ca.pem'
$env:REQUESTS_CA_BUNDLE = $env:SSL_CERT_FILE
uv pip install --python .venv -r requirements-pa.txt
```

도구별 CA 설정은 회사 정책을 따르세요. **TLS 검증 비활성화나 `--trusted-host` 우회는 하지 마세요.** 동작하는 환경을 삭제할 필요가 없으며 인증서/credential을 저장소에 넣지 않습니다.

## 사용자 로컬 파일과 JSON 선언 만들기

PowerShell에서 예를 들어 다음 위치를 준비합니다. 원파일이 다른 드라이브에 있으면 옮기지 않고 JSON에서 그 **절대경로**를 가리켜도 됩니다.

```powershell
New-Item -ItemType Directory -Force signals/incoming
Copy-Item docs/examples/pa_surrogate_pair.template.json signals/incoming/iter0.pair.json
```

`docs/examples/pa_surrogate_pair.template.json`은 **실측 기록이 아니라 편집용 template**입니다. `float32/little/IQ/header_bytes=0`도 확인 전에는 사실이 아닙니다. `null`, `EDIT-...`, `unknown`을 사용자의 exporter/측정 기록에 맞게 수정하세요. `null`을 임의의 수치로 바꾸어 오류만 우회하지 마세요.

### 파일·해석 설정

| JSON 필드 | 넣을 값 / 의미 |
|---|---|
| `input_path` | 실제 해당 iteration에서 인가한 u 원파일 절대경로. Windows JSON은 `C:/data/...`처럼 `/` 사용 권장 |
| `output_path` | 그 u에 대응한 실제 관측 y 원파일 절대경로 |
| `input_schema`, `output_schema` | 각각의 형식. 두 파일 형식은 달라도 되지만 clock은 같아야 함 |
| BIN `dtype` | component `float32` 또는 `float64`; complex dtype 이름이 아님 |
| BIN `endian` | `little` 또는 `big` |
| BIN `interleave` | `IQ`, `QI`, `planar_IQ`, `planar_QI` 중 명시 선택 |
| BIN `header_bytes` | exporter가 알려준 payload 앞 byte 수, 지원 상한 8192; 자동 검색하지 않음 |
| BIN `expected_samples` | complex IQ pair 수. 정확한 파일길이와 검증됨 |
| BIN `sample_rate_hz` | 실제 positive finite Hz. unknown은 학습 read/등록에 사용할 수 없음 |
| WV schema | `{}`로 두면 지원 header의 CLOCK/SAMPLES 사용. 선택적으로 `sample_rate_hz`, `expected_samples`만 선언하여 일치 검증 |

WV는 `pa_waveform_io.read_wv`의 **TYPE=SMU-WV,0 / 단일 비압축 segment / signed little-endian int16 interleaved I,Q** subset만 지원합니다. CLOCK와 byte count를 검증하며 digital `(I+jQ)/32768`로 읽습니다. `LEVEL OFFS`는 원래 값/문자열을 보존할 뿐 RF gain/전력 교정에 적용하지 않습니다. checksum/encryption/다중 segment/unknown tag는 추측하지 않고 거부합니다. 이전 reader에서 BIN/WV 경계만 추출했으며 기존 근거는 [66eaa2b의 WAVEFORM_IO_REPORT](https://github.com/lipstiktubes-archv/dt2612/blob/66eaa2be190d6e048e6bc0fa6393e579d17c31af/docs/history/WAVEFORM_IO_REPORT.ko.md) 및 해당 commit의 xorg_report에 기록된 R&S 1GP62_2E/1EF85/7BM79입니다. 과거 문서는 현재 실행 선행조건이 아니며 모든 WV 변형의 적합 인증은 아닙니다.

형식이 불명확한 BIN은 `diagnose_bin(path, header_bytes=..., sample_rate_hz=None 또는 known_rate)`로 먼저 진단할 수 있습니다. 결과는 dtype32/64 × endian × IQ/planar 후보와 finite/peak/RMS/spectral peak 통계입니다. **통계가 그럴듯하다고 정답 형식/역할을 확정하지 않습니다.** exporter 설정을 확인하여 schema를 명시한 후 `read_source(path, schema)`를 사용합니다. 기본 한 파일 상한은 64 MiB/8,000,000 complex samples이며 초과는 구체적인 오류로 중단합니다. 자동 분할·다운샘플링은 없습니다.

### pair identity·역할·조건

- `input_role='actual_pa_input'`, `output_role='observed_pa_output'`를 사용합니다. `target`, `teacher`는 거부합니다. `drive_id`와 y의 `corresponding_drive_id`가 정확히 같아야 합니다. 코드는 파일 hash와 선언 일관성을 검증하지만, 사용자가 잘못 붙인 실제 인가/관측 관계를 파일 통계만으로 증명할 수는 없습니다.
- `provenance='measured'`는 사용자 자신의 실측 자료 선언입니다. 합성 파일은 반드시 `synthetic`입니다. 기존 toy DPD teacher나 역할 미지정 xorg 입력을 실측 pair로 재분류하지 마세요.
- `waveform_id`: **같은 source waveform**을 사용한 모든 iteration/유사 frame은 같은 ID입니다. frame이나 iteration마다 임의로 새 ID를 붙여 독립성을 만들면 안 됩니다.
- `trajectory_id`: 동일 ILC iter0~iter30은 같은 trajectory ID입니다. `capture_group_id`도 관련 capture마다 유지합니다. 실제로 독립적인 새 측정/파형일 때만 새 ID를 사용합니다.
- `pair_id`, `frame_id`, `iteration`, `time_origin`, `version`에 실제 식별자와 시간/공통 sample origin, 데이터판을 적습니다. 변경 파일·설정은 새 immutable 등록 version이 됩니다.
- `input_units/output_units`, `input_plane/output_plane`에 digital 좌표인지 교정된 물리 단위인지와 실제 기준면을 구분합니다. PA 단자 교정이 없으면 DAC/수신계 측정기준면이라고 명시하세요.
- `conditions`: 중심주파수 Hz, 대역폭 Hz, 실제 drive 설정, 관측 설정, 온도 °C, 계측/경로 chain을 보존합니다. 진짜 모르는 값은 `unknown`으로 두고 `conditions_confirmed=False`를 유지할 수 있습니다. 모델 실험은 가능해도 **승격은 차단**됩니다. 확인 없이 True로 바꾸지 마세요.

같은 모델에 모을 pair는 조건·clock·단위·기준면·provenance·동결정렬 설정이 같아야 합니다. 다른 조건을 동일 측정처럼 합치지 않습니다. 현재 MP baseline은 **조건별 별도 model/registry** 방식이며 조건을 입력하는 multi-domain 모델은 아닙니다.

## 정렬과 유효 구간

`alignment`는 자동 추정이 아니라 사용자가 **훈련자료 또는 독립 calibration 근거로 이미 동결한** 설정입니다.

| 필드 | 의미 |
|---|---|
| `delay_samples` | `y[n+delay] ↔ u[n]`. 양수는 관측 지연. finite integer/fractional sample |
| `phase_rad` | 독립 수신경로 또는 훈련 근거가 있는 고정 phasor. y에 `exp(-j*phase_rad)` 적용 |
| `common_scale` | 모든 pair에 같은 positive 숫자. **u와 y 모두 같은 값으로 나눔** |
| `basis` | `training` 또는 `independent_calibration` |
| `evidence` | 실제 calibration/훈련 구간·기록/설정 출처. holdout 오차로 최적화한 값은 금지 |
| `bandwidth` | integer delay이면 `null` 가능. fractional이면 실제 관측의 two-sided `|f|` 상한, cycles/sample, 최대 0.30 |

근거상 이미 동일 sample clock/phase인 파일은 명시적으로 `delay_samples=0`, `phase_rad=0`, `common_scale=1`과 그 근거를 기록할 수 있습니다. 모르는 delay를 0으로 추측하는 설정은 아닙니다. 이 API는 자동 delay estimator나 실제 물리 PA path 교정 도구가 아닙니다.

`align_pair`는 고정 설정만 적용합니다. PA의 선형 gain/AM-AM/AM-PM이 남도록 **출력만 RMS/peak로 정규화하거나 holdout별 complex gain을 맞추지 않습니다**. phase는 PA 자체 AM-PM을 지우는 용도로 추정하면 안 됩니다. 단위/기준면이 바뀌는 RF calibration을 했다고 표시하지 않습니다.

Fractional은 65-tap Kaiser-windowed sinc의 실제 context 32 samples와 `pa_interpolation.interpolation_response` 품질 계약을 사용합니다. 실제 Hann spectrum의 대역 밖 energy gate도 검사합니다. wideband/범위 밖/부족한 context는 실패합니다. 원 input index, output 중심 index와 fractional 좌표, 실제 FIR support, kernel을 저장하며 circular roll/zero padding은 점수에 들어가지 않습니다. 저장된 `valid-iq-indices.npz`에는 정렬 유효 구간, MP model의 추가 invalid prefix는 `MEMORY-1`입니다.

## Notebook 셀별 조작과 반환

| 셀 id | 바꿀 것 / 실제 호출 | 출력·부작용 |
|---|---|---|
| `setup` | `SYNTHETIC`, `REGISTRY` | 새 RUN. 합성 STORE는 RUN 아래, 사용자 파일 STORE는 ROOT |
| `declare` | `MEASURED_DECLARATIONS=[Path('C:/.../iter0.pair.json'), ...]` | 각 파일 경로·schema·metadata·정렬 선언을 읽음 |
| `diagnose-read` | 첫 파일/명시 schema, `diagnose_bin`, `read_source` | 진단 JSON, 표준 1-D complex IQ, 원본 hash |
| `register` | `register_pair`, `load_pair` | 원본 snapshot + immutable pair version. 원본·해석 설정·processed IQ 재검증 |
| `alignment` | JSON의 동결 설정, `align_pair` | 공통 정렬/유효 index NPZ와 audit JSON |
| `split` | 평가 전에 `ORDERS`, `MEMORY`, `RIDGE`, seed 결정 | 고정 split JSON/hash. train-only feature 통계 사용 |
| `fit` | `fit_forward` | 실제 causal MP LS/Ridge coefficients와 학습 domain audit |
| `evaluate` | `evaluate` | 고정 holdout의 raw-y-power NMSE, MSE, peak absolute error, complex gain error, 조건별 표 |
| `native-save-load` | `save_model`, `load_model`, `model.predict(u)` | native JSON. reload 예측 exact equality. predict는 y 없이 실행 |
| `bootstrap` | 사용자 기준 `POLICY` | 통과 시 초기 current pointer, 실패면 current 없음/유지 |
| `additional-register` | `ADDITIONAL_DECLARATIONS` | 새 immutable 등록→`extend_training`→실제 candidate fit/save/고정 holdout 평가 |
| `candidate-decision` | `promotion_decision`, `promote` | 후보·current 모두 과거 holdout에서 비교. 통과 시 새 pointer append |
| `reject-proof` | 합성 모드에만 적용 | 오류 candidate 거부/current 유지 확인. 사용자 실측 mode에서는 생략 |

현재 baseline의 basis는 `u[n-delay]*abs(u[n-delay])**(order-1)`입니다. odd order 1..15, memory 최대 128 taps를 지원합니다. 특징 scale은 **훈련행에서만** 계산하며 y scale/gain은 맞추지 않습니다. 실사용에서는 실제 memory/bandwidth와 충분한 훈련표본을 고려하여 값을 먼저 고정하세요. 기본 `(1,3), memory=2`는 작은 demo용이지 특정 PA의 검증된 구조가 아닙니다. `model.predict` 입력은 학습과 같은 정렬·단위·공통 scale 좌표여야 하며 처음 `MEMORY-1`개는 NaN으로 invalid 표시됩니다. 예측 함수 자체는 domain metadata를 받지 않으므로 새로운 조건/진폭 영역의 물리적 유효성을 보장하지 않습니다.

## 고정 평가와 한 trajectory의 의미

같은 waveform **또는** trajectory **또는** capture **또는** 동일 원본 hash로 연결된 pair는 같은 leakage group입니다. iteration별 random train/test는 하지 않습니다.

- 이 split 구현은 **3개 이상 연결 독립 그룹일 때** 기존 3-way `data_contract.grouped_split`을 재사용합니다. train을 제외한 validation+test를 한 고정 regression holdout으로 예약하며 별도 hyperparameter tuning set을 제공하는 것은 아닙니다. 이는 이 구현의 보수적인 split 선택이지, 파일 로딩/모든 평가에 보편적인 3그룹 요건이 아닙니다.
- 그룹이 부족하면 관련 pair의 길이/timeorigin/delay가 일치할 때 같은 시간 cut을 적용하고 **memory + alignment context embargo**를 둡니다. 단일 pair도 로딩·진단·훈련·내부 평가가 가능합니다. 서로 다른 iteration에서 같은 시간영역을 train/test로 뒤섞지 않습니다.
- 그 결과는 `internal_time_block_only`입니다. **새 waveform 일반화/독립 실측 검증이라고 부르면 안 됩니다.** 길이/timeorigin을 맞출 근거가 없거나 context가 부족하면 실패 이유를 반환합니다.
- 기본 `POLICY.require_independent=True`는 이 내부평가만으로 승격하지 않습니다. 내부 범위에서만 사용할 모델임을 사용자가 명시적으로 수락하면 `require_independent=False`를 선택할 수 있지만 평가 라벨과 한계는 그대로입니다.

고정 holdout을 보고 seed/orders/정렬/scale을 반복 선택하면 그 holdout은 독립 최종 검증이 아닙니다. 운영 중 반복 회귀검사도 새로운 독립 측정 성능을 대신하지 않습니다.

## 새 데이터 추가·기존 상태 이어 쓰기

같은 세션에서는 `ADDITIONAL_DECLARATIONS`만 새 local sidecar 경로로 채운 뒤 additional 셀부터 실행합니다. `extend_training`은 기존 holdout index를 그대로 유지합니다. 새 pair가 과거 holdout과 waveform/trajectory/source로 관련되면 **거부**합니다. 특히 이미 holdout에 포함된 ILC trajectory의 추가 iteration을 독립 train group인 것처럼 넣을 수 없습니다. 그 경우 현재 모델을 유지하고 별도 실험 split에서 내부평가를 하거나 실제 독립 자료를 별도 등록해야 합니다.

새 세션에서 이어 쓰려면 setup으로 새 출력 RUN을 만든 뒤 **bootstrap을 다시 하지 말고**, 기존 STORE, registry, 저장한 split 및 version 목록을 읽어 재구성합니다. 아래는 공개 API의 개별 조립 예입니다(경로를 자기 저장 경로로 변경).

```python
# setup/import 후 실행. old_run은 이전 summary.json이 있는 폴더.
old_run = ROOT / 'results' / 'pa-surrogate-YOUR_PREVIOUS_RUN'
index = json.loads((old_run / 'registered-versions.json').read_text())
STORE = Path(index['store'])
versions = index['versions']
# 이미 추가학습을 했다면 최신 extended-split.json의 fingerprints keys가 전체 version 목록입니다.
split = json.loads((old_run / 'fixed-split.json').read_text())
pairs = [align_pair(load_pair(STORE, v)) for v in versions]
validate_split(split, pairs)
REGISTRY = old_run / 'registry'  # 또는 미리 선택한 고정 registry 경로
current = load_current(REGISTRY)
assert current is not None
```

최신 candidate까지 포함한 상태는 그 단계의 `extended-split.json`을 사용하고 `versions=list(split['fingerprints'])`로 전체 pair를 복원합니다. 여러 번 추가할 때도 마지막 전체 pair/split을 기준으로 `extend_training(last_split, all_existing_pairs, new_pairs)`를 사용합니다. 기존 current의 holdout과 일치하지 않으면 평가가 차단됩니다. 기존 registry에 새 random split으로 bootstrap하지 마세요.

추가 pair의 **훈련-only 데이터 자체에는 독립 점수를 만들지 않습니다**. 과거 fixed holdout의 조건별 NMSE/회귀는 실제 계산하고 `new_condition_independent_evaluation`의 미가용 범위를 표시합니다. 새로운 조건을 추가하면 현재 baseline은 혼합 fit을 거부합니다. 해당 조건의 별도 model/registry와 그 조건의 적절한 고정 holdout을 준비하여 별도로 평가하세요.

### 승격 policy와 보존

- `normalization='raw_observed_output_power'`: NMSE는 각 holdout 관측 y의 평균 power 기준. gainfit NMSE가 아닙니다.
- `max_nmse_db`: 모든 고정 holdout pair가 만족해야 하는 절대 상한.
- `max_regression_db`: 모든 과거 pair에서 `candidate NMSE - current NMSE` 허용 상한(dB).
- `require_independent`: 내부시간 평가만으로 승격할지 여부. 자동 완화하지 않습니다.
- `allow_synthetic`: 합성 registry 동작검증용 명시 허용. 사용자 실측 mode에서는 False.

조건 미확정·평가 미가용·기준 실패는 거부하고 기존 current가 유지됩니다. `promote(..., expected_current=...)`는 decision/candidate/current binding과 exclusive writer lock을 확인합니다. 모델과 decision은 hash를 확인하고 **current-history/00000000.json, 00000001.json...**에 새 pointer를 추가하여 이전 model/pointer를 덮어쓰지 않습니다. `load_current`는 chain/decision/model을 다시 읽고 검증합니다. 동시 writer, stale current, hash 변조, 저장 중 불완전 파일은 오류입니다. crash 후 `writer.lock`이 남으면 다른 writer가 없고 실제 상태가 온전함을 사용자가 확인한 뒤에만 복구해야 하며 자동으로 lock을 제거하여 우회하지 않습니다.

이 hash는 로컬 무결성 확인이지 공격자가 전체 파일과 hash를 함께 바꾸는 것을 막는 전자서명은 아닙니다. JSON/NPZ는 native 데이터이며 pickle 모델은 사용하지 않습니다.

## 결과 위치와 오류 확인

| 위치 | 내용 |
|---|---|
| STORE의 `signals/originals/<sha256>/<원파일명>` | 원본 그대로의 불변 snapshot. 기존 `signals/CATALOG.json` 역할은 수정하지 않음 |
| STORE의 `signals/processed/pa-surrogate/<pair-version>/` | 원본 hash/reader 설정/조건/역할/정렬 metadata와 `iq.npz` |
| RUN의 `fixed-split.json`, `extended-split.json` | 원 pair fingerprint, source/condition/split hash, 고정 index, embargo |
| RUN의 `aligned/<version>/` | alignment audit, 실제 input/output 대응 index/좌표와 IQ |
| RUN의 `models`, `candidate-models`, `rejected-models` | 각 version native JSON coefficients/feature scales/domain audit |
| RUN의 `*-evaluation.json`, `*-decision.json`, `summary.json` | 점수·조건별 평가·회귀 gate·승격/거부 이유 |
| REGISTRY의 `models`, `decisions`, `current-history` | 보존 모델/검증 decision/append-only current pointer |

형식 모호→schema 확인, rate 불명→export clock 확인, role/drive mismatch→실제 pair 대응 확인, hash mismatch→원본/설정 변조 조사, conditions mismatch→조건별 model 분리, holdout 관련 추가data→독립성 재분류가 아니라 안전하게 거부, fractional bandwidth/context 오류→지원 범위/실제 획득자료 확인 순서로 처리합니다. 자동 format 추정/조건 누락/무음 normalization은 없습니다.

합성 demo의 기능 검증은 실제 PA 정확도·조건 밖 일반화·RF 안전을 보장하지 않습니다. 고정 scale·수신경로·실제 인가 대응의 물리적 타당성은 사용자의 측정 절차가 결정합니다. SG 전력/peak/RMS 한도와 RF/전원 승인·교정은 별도이며 surrogate score가 이를 대신하지 않습니다. OpenDPD 연동/NN adapter는 구현 범위가 아니며 설치 여부와 무관하게 이 독립 baseline을 사용할 수 있습니다.
