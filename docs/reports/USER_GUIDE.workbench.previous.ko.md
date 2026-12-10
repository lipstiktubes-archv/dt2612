# 이전 workbench 사용/검증 기록 (현재 사용자 매뉴얼 아님)

## 1. 무엇이 있고 무엇이 없는가

이 파일이 현재 사용법의 단일 입구다. 기존 README·DELIVERY에도 실행 안내는 있었지만 초기/중간 이력과 현재 기능이 섞여 있었다. `docs/reports/`는 최근 기능·납품 근거, `docs/history/`는 이전 단계 문서다. 과거 문서의 “미구현”, 구 N6750C 표기, `artifacts/...` 경로와 실행 명령을 최신 기능/위치로 해석하지 않는다. 원문은 증거 보존을 위해 수정하지 않았다.

기본 `comparison.ipynb`는 **셀별 편집형 실험 workbench**다. `comparison.run()`을 호출하지 않는다. 기본은 저장된 8그룹/512표본 데이터와 state를 실제 읽고, 선택한 ii만 2 epochs fit/apply하며, 별도 fractional mock ILC 한 trajectory를 3회 관측한다. 파일 입력/역할/SG export·TX/SA dump·readback/동결교정/ILC callback/모델 API/보정 재검증/지표·저장이 분리되어 있다. 실측 PA 검증이 아니며 `xorg.wv`를 자동 teacher로 사용하지 않는다. 저장 결과만 보려면 3절 또는 Notebook `DO_FIT=False`를 사용한다(Notebook의 나머지 mock I/O/3회 ILC는 여전히 실행되므로 읽기만 할 때는 3절).

## 2. 폴더와 환경

```text
프로젝트 root/                 ← Python import와 Notebook working directory
├── README.md                  ← 이 가이드의 짧은 입구
├── comparison.ipynb            ← 셀별 편집형 mock 실험 workbench
├── *.py, pyproject.toml, requirements.lock.txt
├── docs/
│   ├── USER_GUIDE.ko.md        ← 현재 사용법
│   ├── reports/               ← 최신 정정·납품·보호 문서
│   └── history/               ← 초기/중간 보고서와 원 README
├── signals/
│   ├── CATALOG.json           ← SHA256별 원본 버전·역할·파생 입력 연결
│   ├── originals/<sha256>/    ← 외부 원본의 변경 불가능한 복제본
│   └── processed/<version>/   ← 변환/가공한 입력, 원본과 구분
├── results/
│   ├── <run-id>/              ← 완료/실패 run 각각, 덮어쓰지 않음
│   │   ├── dataset/, ilc/, models/, evaluation/
│   │   ├── settings.json, split.json, comparison.json, table.csv
│   │   ├── comparison.png, toy-spectrum-am.png, frozen-path-plan.json
│   │   └── SOURCE_PROVENANCE.json  ← 실제 입력 snapshot hash와 역할
│   ├── notebooks/             ← 앞으로 실행할 comparison Notebook 출력
│   └── history/               ← 과거 단독 실험·검사·실행 Notebook·분석
├── artifacts/                 ← 기존 import 가능한 helper Python만 유지
├── PROJECT_LAYOUT.json        ← 실제 이동 전후 이름/크기/SHA256
├── DELIVERY_MANIFEST.json     ← 배포 snapshot과 승인된 native relocation
├── tests/
└── dist/                      ← Git 제외: 고정 ZIP과 새 구조 개정 ZIP
```

환경 요구는 `pyproject.toml`의 **Python >=3.12**다. `requirements.lock.txt`는 라이브러리/검증 도구 버전을 고정한다. 이 프로젝트의 `.venv`는 이미 준비되어 있으므로 다시 설치할 필요가 없다. 다른 컴퓨터에서 처음 준비하는 경우에만, 프로젝트 root에서 다음을 사용한다(이번 구조 정리에서는 설치하지 않음).

```powershell
python --version
uv venv .venv
uv pip install --python .venv -r requirements.lock.txt
```

Windows VS Code에서 프로젝트 root 폴더를 열고 `comparison.ipynb` 상단 **Select Kernel → Python Environments → `.venv\\Scripts\\python.exe`**를 선택한다. 터미널도 root에서 시작한다. WSL/Linux만 `.venv/bin/python`을 쓴다. 아래 CLI 예시의 `.venv/bin/python`은 Linux 이력/서버용이며 Windows PowerShell에서는 `& .\\.venv\\Scripts\\python.exe`로 바꾼다. working directory는 `docs/`나 `results/`가 아닌 root다. 설정 입구는 Notebook `environment`의 `SAVED_RUN/MODEL_ID/DO_FIT/PHASE_MODE`, 단계별 파라미터는 6절 표에 있다. 서버용 headless wrapper는 프로젝트 전용 Unix IPC kernel을 만들고 캐시는 `.runtime/`에 둔다(Windows에서는 VS Code kernel로 셀 실행).

회사 CA 환경에서는 IT가 실제 제공한 PEM 인증서 파일 경로를 확인한 후 해당 shell에 `SSL_CERT_FILE`, 필요하면 `REQUESTS_CA_BUNDLE`/도구가 지원하는 CA 설정을 지정한다. 회사 경로/인증서 내용은 이 프로젝트가 추측하거나 저장하지 않는다. TLS 검증 비활성화, `--trusted-host`, 기존 venv 삭제·재설치로 우회하지 않는다. 이미 동작하는 `.venv`는 그대로 사용한다.

## 3. 저장 결과 열람 — 재학습 없음

현재 완료 run은 `b0582edc0ead464c83b2d957fe0f3f46`, 이전 identity 중간본은 `a23bfc439e50434fb23cfd17890f2f0d`다. `b699198badef4841a3f83e94f899ca51`은 실패한 fractional checkpoint 이력이지 새 완료 결과가 아니다.

프로젝트 root에서:

```sh
.venv/bin/python signal_catalog.py verify
.venv/bin/python view_results.py --run results/b0582edc0ead464c83b2d957fe0f3f46 --model all
.venv/bin/python view_results.py --run results/b0582edc0ead464c83b2d957fe0f3f46 --model ii
.venv/bin/python verify_fractional_delivery.py results/b0582edc0ead464c83b2d957fe0f3f46
```

`view_results.py`는 manifest/hash 검증 뒤 저장 설정·표와 파일 위치를 출력한다. fit/ILC/TX/Notebook은 호출하지 않는다. PNG는 IDE에서 직접 열고, `table.csv`는 CSV viewer, JSON은 텍스트 viewer로 연다. 이전 실행 Notebook은 `results/history/comparison/comparison.fractional.recovered.ipynb`를 **실행하지 않고** 열어 출력만 확인한다. 저장된 Notebook 내부 과거 경로는 당시 출처이며 원문 그대로다.

`comparison.load_run(run_dir)`는 저장 모델 10종과 target/teacher record를 native loader로 반환한다. `candidates['ii'].apply(target)`는 **이미 학습된 state의 추론**이지 재학습이 아니다. 실제 fresh PA 관측 없이 새 drive의 PA 성능을 평가했다고 표시하면 안 된다. `models/`의 NPZ와 companion을 함께 유지한다. 완료 run을 옮길 때 원 JSON의 절대경로를 편집하지 말고 해당 manifest와 전체 선언 payload를 함께 옮긴다. manifest 누락/미포함 파일/변조/외부경로/traversal/symlink는 거부하며 원래 호스트를 임의 fallback으로 읽지 않는다.

새 구조 ZIP을 풀어 전체 payload/native saved prediction을 확인하는 명령:

```sh
# 추출 root에서 준비된 Python 환경을 사용
python package_project.py --verify-unpacked
```

이는 저장 264개 ILC record BIN과 state/plan을 읽고, 저장된 10종×2파형 예측과 20회 apply를 비교한다. 학습/새 ILC/새 장비 운전은 없다. 기존 `package_fractional.py --verify-unpacked`, `package_offline.py --verify-unpacked`도 새 구조에서는 같은 검증으로 연결된다.

## 4. 원신호 교체·버전·역할

확인된 사용자 파일은 `signals/originals/0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44/xorg.wv`다. 7,864,414 bytes이며 SHA256은 폴더 이름과 같다. 최초 첨부 파일은 삭제/변경하지 않았고 복제 전후 hash를 확인했다. **원신호 후보이며 target x/보정 drive/ILC teacher 역할은 확정하지 않았다.** 기존 xorg 분석은 이 hash에 대한 오프라인 디지털 분석일 뿐 실제 PA/ILC 증거가 아니다.

새 외부 파일을 선택할 때는 기존 파일을 덮어쓰지 말고 다음처럼 등록한다. 아래 `INPUT`만 실제 파일 경로로 지정한다.

```sh
INPUT=/absolute/path/to/new-waveform.wv
.venv/bin/python signal_catalog.py register "$INPUT"
.venv/bin/python signal_catalog.py verify
```

`register`는 SHA256별 새 디렉터리에 복제하고 `CATALOG.json`에 추가한다. 동일 바이트는 같은 버전으로 인식한다. 기존 버전을 수정하면 verify가 실패한다. 사용 시에는 반환된 **정확한 path와 SHA256**을 선택하고 변환 후 source hash 연결을 기록한다. 새 원본이 과거 결과를 새 원본의 결과로 바꾸지는 않는다. 재분석은 새 output/version, 새 학습·ILC는 새 run-id를 사용한다.

현재 통합 `Settings.source`는 명시된 합성 mock 두 종류만 허용한다. `xorg.wv`를 `Settings.source`에 넣거나 파일 이름만 바꿔 전체 비교에 넣는 기능은 없다. 외부 데이터 학습에는 `IQRecord`의 role/provenance/rate/unit/reference plane/정렬·원점/유효구간과 실제 대응 관측, 독립 split을 먼저 준비해야 한다. `run_ilc`의 사용자 callback은 `RawAcquisition`/`RawAcquisition.from_file`로 **매 반복 해당 drive에 대응하는 새 raw acquisition**을 반환해야 하며, 고정 파일 하나를 매 반복 PA 관측처럼 재사용하면 안 된다. 관련 계약은 `docs/history/COMPARISON_CONTRACT.ko.md`와 `docs/reports/FRACTIONAL_ILC_REPORT.ko.md`를 참조한다.

`SOURCE_PROVENANCE.json`은 완료 run의 실제 target/teacher metadata와 BIN file SHA256을 연결한다. 과거 결과도 기존 dataset byte에서 별도 sidecar만 추가했으며 원 JSON·bin·수치·plan은 수정하지 않았다. mock 결과의 source는 합성 snapshot이고 xorg hash와 억지로 연결하지 않는다. 새로운 `comparison.run`도 같은 sidecar를 기록한다.

배포 root의 파일(원본 catalog, 소스, guide 등)을 의도적으로 바꾼 뒤에는 고정 manifest가 오래되어 hash 검증이 실패할 수 있다. 변경을 검토한 뒤에만 다음 명령으로 현재 snapshot을 다시 선언한다. 변조를 숨기기 위해 결과를 변경하거나 hash를 수동 수정하지 않는다. 과거 이동 payload가 바뀌면 refresh도 거부한다.

```sh
.venv/bin/python package_project.py --refresh-manifest
```

## 5. BIN/WV/MAT 변환 — 장비 송신 아님

실제 CLI는 `waveform_io.py convert`다. `.bin`은 float32/64, endian, IQ/QI/planar layout, 읽을 때 예상 sample count/rate를 명시해야 한다. WV는 지원하는 signed16 little-endian subset만 읽고 `LEVEL OFFS`를 RF scaling으로 자동 적용하지 않는다. MAT는 명시 변수명·row/column 및 rate 변수/상수가 필요하다. 지원하지 않는 형식은 거부한다. **정규화/clipping/resampling을 자동으로 하지 않는다.** 기존 출력 파일은 덮어쓰지 않는다.

확인된 xorg 버전을 선택해 처리할 예시(출력 경로가 아직 없을 때만):

```sh
VERSION=0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44
mkdir -p "signals/processed/$VERSION"
.venv/bin/python waveform_io.py convert "signals/originals/$VERSION/xorg.wv" "signals/processed/$VERSION/xorg-f64.bin" --dtype float64 --endian little --interleave IQ
.venv/bin/python signal_catalog.py derived "signals/processed/$VERSION/xorg-f64.bin" --source-version "$VERSION"
```

위 실제 입력 전체 변환은 이번 구조 정리에서 실행하지 않았다. CLI 동작은 기존 **3표본/1 MHz** fixture를 원본 버전 `370e7345425a379b81c9fc3f21fd9867e0a9f6ff6f2c614fcfba871eb5550caa`로 복제해 WV→BIN→MAT→WV 왕복 실행했고 원 WV와 최종 WV 바이트가 같았다. 검증된 출력은 `signals/processed/370e7345425a379b81c9fc3f21fd9867e0a9f6ff6f2c614fcfba871eb5550caa/`에 있으며 catalog에 원본 버전 연결을 기록했다. 아래는 그 CLI와 같은 형식이다. `INPUT.bin`/`INPUT.mat`과 `OUTPUT`는 실제 파일과 **새** 목적지로 바꾼다. 다른 데이터는 표본 수/rate/layout/변수명을 해당 metadata로 바꾸고 숫자를 추측하지 않는다.

```sh
.venv/bin/python waveform_io.py convert INPUT.bin OUTPUT.mat --dtype float64 --endian big --interleave QI --expected-samples 3 --sample-rate-hz 1000000 --output-complex-variable iq --output-shape column --output-rate-variable fs --mat-compression no --mat-endian little
.venv/bin/python waveform_io.py convert INPUT.mat OUTPUT.wv --complex-variable iq --shape column --rate-variable fs --level-offs 8.13 0 --wv-rounding nearest_ties_even
```

WV 쓰기는 각 I/Q component 범위와 양자화 오차를 검사한다. 예시의 `8.13 0`은 작은 fixture header 보존값이지 실제 RF 운전값이 아니다. 실제 RF 레벨 convention을 별도 확인해야 한다. 변환은 입력 해시·출력 해시와 readback을 출력한다. 새 파생 입력에는 위 `derived` 명령으로 실제 원본 버전 연결을 추가한다. 자세한 subset 제약은 `docs/history/WAVEFORM_IO_REPORT.ko.md`다.

## 6. 새 mock 실험과 10종 선택

`comparison.ipynb`를 위에서 아래로 한 번 실행한 다음 원하는 셀/콜백을 직접 수정·독립 실행한다. **처음부터 전체 runner를 호출하지 않는다.** 기본 `MODEL_ID='ii'`, `DO_FIT=True`, 2 epochs이며 10종 sweep이 아니다. `DO_FIT=False`면 실제 저장 state 추론을 사용한다. `MODEL_ID`는 아래 i–x 전부 선택 가능하고 코드 분기마다 실제 모델 모듈의 fit/apply가 보인다. DVR/carrier는 기존 public API가 family 전체를 함께 fit하므로 선택 시 공유 비용이 발생한다. phase on 변경은 새 fit이 필요하다.

### 실제 셀 순서·입출력·사용자 수정점

| 단계 / code cell ID | public 호출 → 주요 반환 | 수정점 / 선행 |
|---|---|---|
| 1 `environment`, `step-guards` | imports, 새 `results/workbench-<uuid>`; `require_steps`, `new_stage`, `validate_roles` | root/kernel, SAVED_RUN/MODEL_ID/DO_FIT/PHASE_MODE; 선행 없음 |
| 2 `file-read` | `comparison.load_run`, `waveform_io.read_bin/read_wv/read_mat`, `signal_catalog.digest/load_catalog` → input_wave, input_provenance, saved_pairs/split | 파일 path/format/component dtype/endian/interleave/count/rate/MAT 변수; 1 |
| 3 `roles-preprocess` | identity IQ copy, 독립 target/drive ID, 원 index, plot → experiment_target/baseline_drive | 단위·기준면·전처리; 2. 외부 역할 미확정 입력은 명시 차단 |
| 4 `instrument-settings` | `power_budget`, `ProtectionGate.arm`(mock만), MockSG/SA → request/gate/session | 가상 digital/RF 한도·dBm/dB·SA bands/count/rate; 3 |
| 5 `sg-transfer` | `write_bin/read_bin`, `setup_sg`, `sg.transmit` → export_readback/tx_receipt | baseline drive 명시 선택; 4 |
| 6 `sa-dump` | `setup_sa`, `sa.acquire`, `read_bin` → echo_observation/새 dump | SA acquisition·dump path/format; 5. echo는 PA 아님 |
| 7a `frozen-calibration` | `alignment.fit_calibration/save_manifest/load_manifest` → frozen_plan/adapter | 독립 PA-bypass pilot·delay TX samples·gain·bandwidth; 3 |
| 7b `fractional-align` | `analytic_capture`, `Journal.record`, `RawAcquisition.from_file`, `adapter.apply` → raw/aligned/mask/error | RX480/origin9/PA gain/비선형; 5+7a |
| 8a `ilc-callbacks` | 직접 정의 `observe_mock_pa`, `update_error_step` → callback_log/update_preview | 관측·학습 함수 내용/step/stop; 4+7a+7b |
| 8b `ilc-execute` | `ilc.run_ilc` → ILCResult/history | count/time/cost/MSE/worsening/selection/latch; 8a. 기본 3 관측은 수렴 teacher 아님 |
| 9a `model-fit` | `phase_residual.fit`, `carrier_models.fit`, `dvr_models.fit`, `phase_models.fit`, `model_a.fit` → model_state | 모델별 memory/basis/seed/NN/phase config와 saved_pairs/split; 2 |
| 9b `model-apply` | `phase_residual.basis/apply`, `model_a.basis/apply`, `dvr_models.apply`, `phase_models.apply` → prediction.iq/sample_indices | state/phase/기저 검사 위치; 9a+3, teacher 없는 추론 |
| 10 `corrected-sg-sa` | 예측 frame export/readback → setup_sg/transmit/setup_sa/acquire → 새 analytic PA/adapter.apply | 보정 drive는 **9 이후** 선택; 9b+4+7a. 원 index mapping 보존 |
| 11 `metrics-save` | `metrics.nmse`, 모델 native save/load/apply, NPZ/JSON readback → workbench_report | 실제 ID/valid interval·저장경로; 7b+10 |
| 선택 `real-session-opt-in` | `SessionSG.setup/transmit`, `SessionSA.setup/acquire`, `SessionSG.close` | 기본 SKIP; 별도 사용자 운전승인/정확 session/OperationApproval/한도/교정/수동 arm 없으면 fail-closed |

각 셀 옆 한국어 Markdown와 코드 주석에 dtype/shape/Hz/단위/기준면·반환값·side effect가 있다. 원 target는 `digital-arbitrary/digital-reference`, mock playback은 **새 프레임**의 가상 `digital_envelope/FICTIONAL-mock-playback`이다. 숫자 복제는 RF 교정이 아니다. SA echo(`mock_echo_not_RF`)와 fractional analytic PA raw는 서로 다른 파일/역할이며 echo를 ILC teacher/PA 지표로 쓰지 않는다. FIR65 유효 mask와 원 TX index는 정렬 audit/NPZ/JSON에 기록한다.

재실행은 `new_stage`가 새 UUID 경로를 생성해 이전 dump/학습/trajectory를 보존한다. 상위 환경 셀을 다시 실행하면 새 run이므로 하위 셀을 순서대로 다시 실행한다. 입력/모델/장비 설정을 변경한 경우 해당 소비 셀을 재실행하고 오래된 중간변수를 섞지 않는다. `require_steps`는 누락 선행을, `validate_roles`와 public 계약은 target/drive 재사용·외국 drive 관측·단위/mode 불일치를 차단한다. 모든 임의 변수 변경을 추적하는 반응형 GUI는 아니다.

| ID | 구현 구조 |
|---|---|
| i | GMP + DVR 공동 front |
| ii | GMP → NN 잔차 |
| iii | DVR → NN 잔차 |
| iv | GMP + DVR → NN 잔차 |
| v | per-carrier GMP → NN |
| vi | GMP + DVR + per-carrier GMP 공동 front |
| vii | vi → NN 잔차 |
| viii | Model A: GMP + 고정 envelope ELM 공동 LS/Ridge |
| ix | per-carrier direct NN |
| x | DVR-region direct NN experts |

DVR는 현재 hinge 후보 구현이며 논문 원정의를 재현했다고 주장하지 않는다. viii은 고정 random ELM joint LS로 Adam 사전학습이 아니다. 위 표의 성능은 모두 mock이며 실측 PA 성능표가 아니다.

새 실험 명령(새 Notebook 출력명을 선택):

```sh
.venv/bin/python execute_comparison_notebook.py --output-notebook comparison.new-mock.ipynb
```

새 workbench 결과는 `results/workbench-<uuid>/<단계>-<uuid>/`, 실행 Notebook은 `results/notebooks/comparison.new-mock.ipynb`, kernel/cache는 `.runtime/comparison-notebook/`로 간다. 이 workbench의 최종 `saved-readback-*/workbench.json`은 입력 hash/역할/단위/원 index/frozen plan/ILC ledger/모델 경로를 연결한다. 전체 10종 비교 runner의 comparison.json/RUN_MANIFEST 형식으로 위장하지 않는다. 기존 경로/Notebook 이름은 덮어쓰지 않는다. 예전 단독 실험 Notebook/도구는 개발 이력이지 기본 진입점이 아니다.

설정 위치는 위 표의 셀별 변수와 모델 config다. 학습 입력은 기존 8개 독립 그룹·512표본·1MHz·±180kHz·고정 split을 유지한다. 새 ILC는 단일 512 TX/480 RX mock이고 학습 teacher와 분리한다. ILC는 feedback 비용이 드는 별도 기준선이지 무학습 예측 모델이 아니다.

- phase: `Settings(phase_mode='off'|'on', phase_tau=..., zero_response_assumed=...)`; 적용 모델 ii/iii/iv/v/vii/ix/x, i/vi/viii은 해당 switch 비적용. mode 변경 후 기존 state를 새로 학습한 것처럼 표시하지 않는다.
- fractional: 기본 `alignment='fixed-fractional-complex-v2'`; `fractional_manifest`, measurement delay/gain/origin, TX512/RX480, finite FIR valid support 설정을 확인한다. calibration/train에서 동결한 plan을 매 raw acquisition에 적용하고 test error로 재교정하지 않는다.
- 현재 저장 run: 48 ILC attempts, callback ledger 70, scored PA capture 20와 실패 x raw 2를 보존. 정식 PA 평가는 **9종 / x unsupported_band**, drive-reference는 10종이다. band gate 완화·identity bypass·새 fit 없이 미평가를 성공으로 바꾸지 않는다.
- `--reuse-comparison`과 `--resume-from`은 workbench wrapper가 모두 거부한다. 저장 입력은 Notebook `SAVED_RUN`, 재fit 여부는 `DO_FIT`로 명시한다. 과거 runner 복구/identity 재사용 명령을 새 workbench 실행법으로 해석하지 않는다.

## 7. 실장비 연동과 안전 경계

기본은 mock다. `hardware_sessions.SessionBinding`에 exact IDN/resource/model, caller-owned bounded VISA timeout/session을 명시하고, `OperationApproval`에는 실제 scope·교정·설정 근거가 필요하다. `PowerPolicy`는 5개 장비별 distinct identity/address와 두 E3632A 각각의 A 단위 current threshold/comparator, freshness/poll/response budget을 요구한다. `rf_sessions`/`SessionExperimentConfig`의 SG/SA format/count/rate/reference-plane/path calibration/SG·PA peak/RMS 한도는 실측 장비 조건으로 별도 확인해야 한다. 주소·serial·한계값을 가이드에서 만들어 넣지 않는다. 라이브러리 import/구조 생성 자체가 장비 접속을 하지 않는다.

**literal N6705C CH3**만 지정된 자동 OFF 대상이다. 유효 E3632A 과전류에 한하여 restricted session의 `OUTP OFF,(@3)` 후 exact identity와 `OUTP? (@3)`의 OFF readback을 확인한다. 타채널 write/ON/자동 rearm은 없다. UNKNOWN/stale/stop/OFF 미확인·digital/RF/power 한도 누락은 다음 송신/측정/업데이트를 차단하며 UNKNOWN 자체가 새 제어권한을 주지 않는다. 한도 미설정을 임의 큰 숫자나 mock 값으로 채워 우회하지 않는다.

실장비·장비 네트워크·RF·전원 운전은 승인/검증하지 않았다. 과거 67 fake-session passing은 물리적 OCP/E-stop·배선·응답시간 보장이 아니다. 실제 장비 신원/모듈/배선/CH3/한도/교정/exclusive bounded session 및 별도 사용자 운전승인 전에는 운전하지 않는다.

## 8. 재패키징과 검증 범위

새 구조 패키지는 다음 명령이며 기존 ZIP을 덮어쓰지 않는다. 이미 `dist/organized-r1`이 있으면 새 고유 출력 디렉터리를 선택한다.

```sh
.venv/bin/python package_project.py --output-dir dist/organized-r1
cd dist/organized-r1
sha256sum -c dpd-comparison-organized-r1.zip.sha256
```

ZIP은 원신호 hash 버전, 선택된 기존 결과/native state/plan/264 BIN, helper/소스/테스트/문서/manifest를 포함한다. 가상환경·credential/.env/cache/pytest symlink/구 ZIP/반복 추출본은 제외한다. 이동 전체 목록은 `PROJECT_LAYOUT.json`, ZIP에 선택된 payload 목록·SHA256은 `DELIVERY_MANIFEST.json`이다. 모든 로컬 과거 test fixture를 납품 payload에 넣지는 않는다. 기존 고정 N6705C ZIP과 새 구조 ZIP은 snapshot이 다르므로 SHA256도 다르다. 구조 정리·provenance·가이드가 바뀌었을 뿐 기존 모델 수치/학습/장비제어 알고리즘은 바꾸지 않았다.

GitHub 소스와 고정 ZIP의 다운로드 위치는 프로젝트 root의 README를 따른다. 고정 ZIP은 재생성하지 않으며 Git 소스에는 README·이 가이드의 게시 안내와 이를 반영한 manifest hash만 달라질 수 있다. 기존 ZIP 안의 게시 전 상태 문구는 당시 snapshot의 이력이지 현재 원격 상태를 뜻하지 않는다.
