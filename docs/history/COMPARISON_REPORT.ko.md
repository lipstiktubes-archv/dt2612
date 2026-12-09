# 공통 비교 Notebook 구현·실행 보고서

**최종 납품 상태:** 최신 실행본은 `artifacts/comparison/comparison.final.executed.ipynb`이고, 마지막 「최종 오프라인 납품 고정」 절이 현재 실행·검증·SHA를 설명한다. 원 10종 실행본을 보존한 뒤 mock SG/SA·전원 gate·명시 BIN/WV/MAT export와 독립 고정 fractional calibration을 같은 Notebook에 연결해 실제 실행했다. 앞부분은 단계별 이력이며 최초의 파일 I/O/mock 연동 미완료 표기는 후속 통합으로 해소됐다. 실장비 미완료 및 ILC fractional 미지원 경계는 현재도 유지한다.

## 완료 범위와 산출물

`comparison.py`, `comparison.ipynb`, `execute_comparison_notebook.py`, `tests/test_comparison.py`를 추가하여 기존 실제 i–x 후보와 standalone ILC를 하나의 진입점에 연결했다. 기존 모델·phase·ILC·alignment·파일 I/O 코드는 수정하지 않았다. 별도 waveform_io worker의 파일도 건드리지 않았다.

- 실행된 Notebook: `artifacts/comparison/comparison.executed.ipynb`
- 성공 실행 디렉터리: `artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d/`
- 단일 정식 결과: 위 디렉터리의 `comparison.json`
- 공통 표: `table.csv`
- 그림: `comparison.png`, `toy-spectrum-am.png` — 실행 Notebook에도 표시됨
- 고정 설정·분할: `settings.json`, `split.json`
- 원 IQ·교사: `dataset/`의 bin/metadata 및 결과 JSON의 raw SHA256
- 실제 반복 기록: `ilc/<waveform>/events.jsonl`, `summary.json`, 관측·구동 bin/metadata
- 비pickle 모델 및 companion: `models/`
- 후보별 평가 IQ·원 index·관측 metadata: `evaluation/<waveform>/`
- 전체 산출물 체크섬: `artifacts/comparison/SHA256SUMS`

새 실행은 `.venv/bin/python execute_comparison_notebook.py`로 수행한다. 기본 `run(settings)`는 기존 결과를 읽어 대신 실행하지 않고 새 UUID 디렉터리에서 실제 ILC·fit·평가를 수행한다. 설정은 Notebook 첫 code cell에 모았다. 실제 검증에는 아래에 기록한 명시적 checkpoint 복구 옵션을 사용했다.

## 실제 호출한 registry

| ID | 실제 후보·훈련 방식 | Phase Normalize |
|---|---|---|
| i | GMP + delayed complex hinge DVR, train_front joint complex Ridge | 해당 없음: 복소 front 구조 |
| ii | frozen GMP → residual MLP Adam, validation checkpoint | 기존 phase_residual wrapper |
| iii | hinge DVR frozen front → residual MLP Adam | 기존 phase_models wrapper |
| iv | i frozen front → residual MLP Adam | 기존 phase_models wrapper |
| v | per-carrier GMP, 합성 후 wideband residual MLP Adam | 기존 phase_models wrapper |
| vi | G + D + FIR 합성 carrier basis를 하나의 joint complex Ridge로 fit | 해당 없음: 복소 front 구조 |
| vii | vi를 frozen front로 쓰는 residual MLP Adam | 기존 phase_models wrapper |
| viii | Model A: 고정 random envelope ELM + GMP의 joint complex Ridge, Adam 없음 | 기존 envelope-times-IQ 등변 구조; switch 없음 |
| ix | 채널별 독립 direct MLP Adam | 기존 wrapper; own-channel complex context 가정 |
| x | raw-envelope hard route, 고정 DVR boundaries, sparse-region merge 후 expert MLP Adam | 기존 wrapper; routing은 raw envelope 유지 |

DVR는 논문 원형과 동등하다고 주장하지 않는 delayed hinge 연구 후보다. vii는 새 front를 추측해서 만든 것이 아니라 기존 vi front를 실제 재사용한다. Model A 통합 smoke는 seed 37 한 개이며 기존 Model A의 5-seed 증거를 대체하지 않는다. family API가 여러 후보를 함께 학습하므로 family fit 비용·archive 크기를 후보별 비용처럼 합산하면 안 된다.

## 데이터·교사·상태 계약

- 기존 analytic narrow 2-carrier 생성기를 재사용했다. 독립 waveform 8개, 각 TX/RX 512 samples, 각 fs 1 MHz, carrier ±180 kHz, FIR 129 taps, passband 30 kHz, transition 50 kHz다.
- data seed 51, NN/ELM seed 37, split seed 19, train subsplit seed 23을 고정했다. train_front/train_residual/validation/test에 각각 독립 waveform 2개를 배정했다. 각 묶음의 record ID 4개는 target/teacher 쌍 2개이지 독립 waveform 4개가 아니다.
- waveform/capture/실제 ILC trajectory grouping을 보존한다. test를 knots·구조·epoch·mode·통계 선택에 쓰지 않는다. 각 `Candidate.apply(target)`에는 teacher 인자가 없다.
- 출처는 `synthetic_mock_ilc_linear_toy`다. 알려진 stateless scalar mock plant는 `y=(0.8+0.1j)*u`, update는 `u_next=u+1.0*(x-y)`다. 실제 PA, 실측 ILC, 기존 nbwarp teacher가 아니다.
- 각 waveform마다 기존 `run_ilc`를 실제 반복 실행했다. peak 3, RMS 2 digital-arbitrary, max observations/iterations 16, max seconds 30, observation cost 1, MSE tolerance 1e-14, worsening factor 1.01, `best_observed`, 별도 StopLatch를 사용한다. timeout/stop은 기존 callback 협력 규칙이며 실장비 강제 중단 보장은 아니다.
- 실제 accepted observation과 연결된 selected drive만 교사로 쓴다. analytic inverse `x/g`로 교사를 대체하지 않는다. adapter가 journal의 drive/observation 대응·IQ·관측완료·출처를 검증한 다음 기존 API가 지원하는 `synthetic_teacher`로 명시 연결한다. `recorded_ilc`나 measured kind로 승격하지 않는다. 원 생성 metadata와 실제 mock ILC origin을 sidecar/audit에 남긴다.
- all10 + ILC의 실제 원 raw `sample_indices` 교집합만 평가한다. 각 test waveform의 실제 공통 평가 길이는 254다. FIR/기억 경계 밖을 0 padding하거나 평가행을 늘리지 않는다. FFT nfft 1024는 스펙트럼 추정 설정이며 평가 IQ/행수를 늘리는 처리가 아니다.
- 각 후보의 해당 drive로 toy callback을 새 호출한다. ILC도 관측 완료된 selected drive를 공통 행으로 잘라 새 평가한다. 다른 후보의 output IQ를 재사용하지 않는다. 원 index는 NPZ와 JSON에 보존하며 평가용 cropped record와 대응한다.

## 실제 실행 결과

registry 전체 10개, 실제 평가 성공 10개, ILC reference 1개다. 아래는 두 test waveform의 error/reference energy를 합산한 NMSE이며 dB 평균이 아니다.

| ID | drive-reference NMSE dB | fresh toy-output NMSE dB |
|---|---:|---:|
| i | -107.8717272537473 | -107.84775724766314 |
| ii | -115.15920861737042 | -115.0870970479262 |
| iii | -111.20130785163524 | -111.15404650531607 |
| iv | -107.9216614121132 | -107.90298673818263 |
| v | -92.44111721109905 | -92.44619820396039 |
| vi | -98.32307370523006 | -98.3428994390811 |
| vii | -98.32880155483912 | -98.34621372222172 |
| viii | -103.90883641705253 | -103.91785529964463 |
| ix | -0.38595838262459425 | -0.3859583977826493 |
| x | -0.2441898493632373 | -0.24418985024399878 |
| ILC | -inf（교사 자신과 비교） | -130.1029995663917 |

ix/x의 작은 고정 budget 결과는 좋지 않다. 이를 숨기거나 score에 맞춰 epoch·seed·구조를 조정하지 않았다. 나머지 매우 낮은 오차도 잡음 없는 알려진 선형 scalar toy의 결과일 뿐 실제 PA 성능·RF 정밀도·모델 우위를 뜻하지 않는다.

정식 표/JSON에는 모든 후보의 digital peak/RMS/PAPR, family fit 시간, 실제 test apply 시간, fresh 관측 횟수, numeric predictor array bytes, shared archive bytes, raw/retained rank를 함께 저장했다. 예를 들어 i raw 8/10 → retained 8/8, vi raw 16/18 → retained 16/16, Model A raw/retained 12/12다. ix/x는 LS design rank가 없으므로 None과 이유다. predictor array 크기는 계수·NN·정규화 배열이며 FIR/metadata와 family archive 전체 비용을 대신하지 않는다. FLOP은 측정하지 않아 None/이유다.

ILC 행의 apply 시간 0은 learned forward model 호출이 없다는 표기다. ILC 적응이 0초/0피드백이라는 뜻이 아니며 실제 반복 시간·관측 비용은 별도 필드다. family fit 시간은 공유값으로 중복 합산하지 않는다.

### 관측 비용

- 각 waveform ILC는 11회 관측 후 수렴했다: 총 88회.
- train_front/train_residual/validation/test의 ILC 관측은 각각 22회다.
- test ILC의 22회 적응 관측은 NN의 test feedback 0과 분리했다.
- 공통 test 평가는 후보 10개 + ILC × test waveform 2개로 fresh callback 22회다.
- 정식 실행 ledger는 원 ILC 88회 + fresh 평가 22회 = 실제 callback 기록 110개다. 표적 테스트의 별도 통제 실패 사례는 이 정식 ledger에 합산하지 않는다.
- 관측마다 samples·drive/observation ID·hash·safety를 남겼다. ILC 관측은 full 512 samples, 공통 비교는 254 samples다.

### 실제 학습 표본 소비 차이

고정 waveform partition을 공유하지만 모델별 유효 기억·FIR·routing 및 훈련 방법이 달라 학습행 수는 같지 않다. 이것은 같은 물리 PA 교사로 동일 학습량을 소비한 공정한 성능 실험이 아니다.

| ID | 실제 train_front rows | 실제 train_residual NN rows |
|---|---|---|
| i | i 510 | 없음 |
| ii | GMP 1022 | ii 1020 |
| iii | d 510 | iii 508 |
| iv | i 510 | iv 508 |
| v | negative 766, positive 766 | v 508 |
| vi | vi 510 | 없음 |
| vii | vi 510 | vii 508 |
| viii | joint_A 1022 | 없음 |
| ix | 직접 NN front 없음 | negative 766, positive 766 |
| x | predictor front 없음; boundaries는 train_front에서 결정 | experts 148, 174, 186 |

DVR family의 G/D-only front도 기존 shared-design API의 실제 carrier/G/D 공통 지지를 사용한다. 이를 완화하거나 추가 행으로 채우지 않았다. x의 expert 행 수는 routing된 실제 행 수이며 bounding interval 길이가 아니다. Model A의 validation은 residual/validation 두 묶음을 묶는 기존 API 계약이고, test는 제외한다.

## Phase·정렬·실측 경계

- 기본 실행은 OFF 전체 10개 + ILC다. ON 전체 성능 sweep은 하지 않았다.
- 표적에서 ii/v 두 adapter만 ON 재학습·trained mode·teacher-free apply·통계 불변·비pickle 저장/복원 일치를 확인했다. 잘못된 OFF mode apply/load는 거부됐다. 기존 carrier bundle API는 내부적으로 ix NN도 함께 만들지만 이번 ON 검증 candidate와 평가 표는 ii/v만이다. ON 표적의 저장 파일은 pytest 임시 경로에서 검증했으며 정식 OFF 실행 모델과 혼동하지 않는다.
- 실제 production dispatch는 기존 7 NN wrapper(ii/iii/iv/v/vii/ix/x)에 연결되어 있다. i/vi/A는 별도의 phase NN toggle을 붙이지 않았다. 기존 wrapper의 anchor·lowenergy·zero/state·dtype·FIR lookahead·near-tie 한계는 그대로 유지한다.
- identity 정렬만 이 진입점에서 실제 지원한다. standalone ILC가 full-length identity 계약을 요구하므로 fractional manifest는 명시적으로 NotImplementedError로 차단한다. 별도 calibration 모듈이 없다고 주장하거나 test error에 맞춰 정렬을 refit하지 않는다.
- FFT 대역 추정은 digital periodogram이다. FSW ACLR 실측이 아니다. 실제 ACLR·EVM은 None과 부재 이유를 남긴다. symbol reference·RF 교정·실제 PA가 없다.
- 실 SG/SA, 실제 PA ILC, 전원 제어, 외부 hidden state, 임의 WV/MAT 해석/실장비 파일 I/O 연동은 이번 구현 완료 범위가 아니다. 별도 waveform_io worker의 진행/완료 상태를 이 보고서에서 대신 선언하지 않는다. 결과 JSON `unfinished` 내부의 false 값은 해당 기능을 구현/실행했다고 주장하지 않는 표식이다.

## 실패와 복구를 포함한 검증 이력

1. 최초 fresh IPC 실행에서 8개 waveform ILC 및 네 family 실제 fit/저장이 완료된 후, metrics 단계에서 `MockILCTeacher`를 pair로 잘못 넘겨 AttributeError가 났다. 실패 디렉터리 `artifacts/comparison/runs/2a613271c8c74382a946adb599197238/`는 보존했다. 이 첫 실행을 성공으로 세지 않는다.
2. 신규 소유 코드의 caller를 `common_indices(predictions, teacher.pair)`로 수정했다. 명시적 `recover_checkpoint`는 실제 저장된 native state/config/한도/고정 분할/seed별 원 hash/ILC 상태·journal/selected accepted drive/관측 대응을 읽고 검증한다. 원 ILC와 전체 fit을 다시 하지 않는다. 수렴하지 않았거나 latch가 tripped된 checkpoint를 복구 성공으로 우회하지 않는다.
3. `.venv/bin/python execute_comparison_notebook.py --resume-from artifacts/comparison/runs/2a613271c8c74382a946adb599197238`가 exit 0으로 새 fresh IPC kernel의 3개 code cell을 완료했다. 실제 공통 평가 callback 22개와 모든 저장/복원 확인을 완료했다. 따라서 fresh IPC 시도는 실패 1회 + 복구 성공 1회이며, 최초 시도부터 한 번에 통과했다고 주장하지 않는다. 전체 ILC/fit 성능 sweep은 반복하지 않았다.
4. `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_comparison.py` 최종 1회: **18 passed in 2.35s**. 기존 전체 suite/Notebook은 실행하지 않았다. 표적은 정식 실행 artifact를 실제 readback하여 재사용하고 ON은 위 두 adapter만 확인한다.
5. 정확한 registry 10, 실제 fit/apply 기록, 모든 후보의 동일 실제 교집합, teacher-free/no-test-fit, ILC feedback 비용, fresh drive↔observed 대응, 원 IQ 불변, bin/metadata·비pickle state readback, safety 차단, 실패 count/mask 비팽창을 확인했다. 통제 band/provenance 거부 사례는 registry 10 중 성공 9로 표시되고 subset임을 명시했다. 안전한 대체 IQ를 조작해 성공으로 처리하지 않는다.
6. 기존 phase_models/phase_residual의 SHA256SUMS도 모두 OK였다. 해당 기존 코드·Notebook·검증 산출물을 수정하거나 다시 실행하지 않았다.

복구 시 최초 in-process wrapper overhead timer는 유실됐으므로 만들어 넣지 않았다. family fit 시간은 native archive의 실제 fit_seconds를 사용했다. 원 ILC callback 시간은 실제 measurement_return journal duration이며 journal overhead를 포함한다. 결과 `wall_seconds=0.8900266260025091`은 복구·평가 실행 시간이지 최초 ILC/학습을 포함한 전체 경과 시간이 아니다. `recovery` 및 `fit_calls`에 이 출처를 명시했다.

## 원 10종 완료 시점의 SHA256 (후속 변경 전 이력)

- `comparison.py`: `da753dfcb0fefb35ac52d47d4d9ce52ca31adce80f5915c0297fc66b1f6163a1`
- `tests/test_comparison.py`: `36860d5672702b0959d44835cbe9365528289c3f2653a908f2c1ef973ba4e7ef`
- `comparison.ipynb`: `20db0e40fe32a42f62d4e1b720247f88f2babf5c534cc2ca04fa034a01a77206`
- `execute_comparison_notebook.py`: `6033c0bcb812c435ce1152fee8ac6c01f5a38fc93420ce425af19c27594fb806`
- 실행 Notebook: `fcec664f46f4f60db7bdeb5fd7a8e6c8aa5a60527400811517b417d807fe89c7`
- 정식 `comparison.json`: `39e6abb61ba3b8d3572c9d81cbbca3aa0816764493d0af38a069f619f5e722b6`
- `table.csv`: `cbd88a4ebeebe4176b39347038ddb8a5075cce738c934381f8b6c8e91e93e6cf`

체크섬 manifest는 이 보고서·소스·실행 Notebook·정식 run의 bin/metadata/반복기록/모델/표/plot을 포함한다. 외부 네트워크·설치·git·장비·RF·전원·추가 worker·전체 suite·성능 grid는 사용하지 않았다.

## 후속 mock workflow — 최종 고정 전 단계의 실행 이력

최초 worker_done 이후 coordinator의 추가 mail로 장비 worker의 실제 API를 읽고 공통 Notebook에 최소 연결했다. `comparison.py`와 기존 10종 결과 JSON/모델/ILC는 그대로 보존했다. 새 구현은 소유 범위인 `artifacts/comparison/mock_workflow.py`이며 기존 instruments/power_monitor/waveform_io/alignment 파일은 읽기만 했다. 임의 real transport/SCPI를 만들지 않았다.

### 실제 실행 및 검증

실제 명령은 `.venv/bin/python execute_comparison_notebook.py --reuse-comparison artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d`다. 명시 reuse는 원 10종 성능 실험을 새로 실행했다고 주장하지 않고 저장된 실제 결과·고정 설정·비pickle state를 읽는다. 신규 section에서는 기존 1개 후보의 teacher-free apply와 실제 SG/SA/power/I/O API를 새 호출한다. ILC·전체 fit·ON sweep은 반복하지 않았다.

- 최신 Notebook: `artifacts/comparison/comparison.workflow.executed.ipynb`, fresh IPC **4개 code cell 완료, exit 0**.
- 신규 성공 run: `artifacts/comparison/workflow-runs/a083918b8f6d442abd3dea0b63709c57/`.
- 신규 정식 증거: 위 디렉터리의 `workflow.json`, `candidate-export.bin/.mat/.wv`, `sa-echo.bin`, export 및 calibration record bin/metadata, fixed manifest, fractional apply NPZ.
- 신규 표적 최종 1회: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_comparison.py -k workflow` → **2 passed, 18 deselected in 0.72s**.
- 앞서 통과한 원 18개에 2개를 추가했지만 합친 20개를 다시 실행한 것으로 표시하지 않는다. 후속 표적은 실제 새 Notebook 산출물을 readback하며 장비 mock TX나 calibration을 중복 실행하지 않는다.
- 후속 최초 IPC 시도는 새 section의 `Journal.record` positional signature 오류로 실패했다. 실제 정의를 읽고 두 호출을 `journal.record(r)`로 수정한 뒤 새 UUID run에서 위 성공 실행을 완료했다. 따라서 후속 IPC도 실패 1회 + 성공 1회이며, 첫 시도의 mock export/dump는 삭제하지 않았다. 실패 시도에서도 실제 RF는 없었다.

### 새 export frame과 I/O

고정 ii 후보의 `synthetic-carrier-w3` 공통 raw index `[130,384)`에 해당하는 실제 drive 254개를 사용한다. 저장된 후보 IQ와 해당 모델을 다시 teacher-free apply한 IQ가 정확히 일치함을 확인했다. 원 reference/teacher를 identity record로 relabel하지 않는다.

새 record ID `export-frame-ii-synthetic-carrier-w3`와 별도 waveform/capture/OP를 부여한 **새 finite playback frame**을 생성한다. 원 sample index 전체 목록, 원 source NPZ/hash, 원 time origin, 새 origin 0, 실제 254 samples를 `frame_audit`에 남긴다. digital-arbitrary → digital_envelope는 새 가상 frame의 **숫자 항등 선언**이지 물리 단위/RF 교정이 아니다. scaling·padding·resampling·기존 metadata의 위장은 없다. 원 ILC trajectory를 새 전송 실험에 끼워 넣지 않는다.

`waveform_io.write_bin/read_bin`은 명시 float64/big/QI로 실제 export와 SA dump를 저장·재읽었고 IQ exact equality를 확인했다. MAT는 `drive_iq` column complex vector와 `sample_rate_hz`를 명시한 v5/compressed/little export로 실제 재읽어 exact equality를 확인했다. WV는 명시 SMU-WV,0 단일 변형, LEVEL OFFS (0,0), nearest_ties_even으로 export/readback하며 component quantization error가 0.5/32768 이하임을 확인했다. WV에는 명시 quantization만 있고 자동 amplitude normalization/RF LEVEL OFFS 적용은 없다. 기존 xorg 또는 불명 파일에서 teacher 역할을 추측하지 않았다. 이는 offline 파일 I/O 연결 완료이며 실제 instrument playback 호환 검증이 아니다.

### 실제 mock SG/SA·power 결과

모든 아래 값은 **FICTIONAL mock fixture**이며 실제 운전값/교정/안전 임계가 아니다. 첫 cell에 model/신규 workflow 설정을 함께 모았다.

- SG 1 GHz, -20 dBm waveform-average mock 관례, path gain +10 dB, uncertainty +1 dB, 가상 SG RMS/peak 한도 -10/-5 dBm, 가상 PA RMS/peak 한도 -5/0 dBm을 명시했다.
- PowerPolicy는 보존된 5개 장비 ID/역할/mock 주소와 두 E3632A의 가상 2 A `>` threshold, freshness 1 s/poll 0.1 s/response budget 0.2 s를 명시했다. 이 값들은 실제 hardware protection 보장이 아니다.
- 실제 trace는 `request → configure → readback → ready → pretx → readback → mock_tx`; SG mock TX **1회**다. setup 뒤 실제 readback과 TX 직전 새 power gate를 확인했다.
- SA setup/readback → SG의 성공 TX snapshot echo → 실제 BIN dump/readback을 호출했다. SA echo는 export drive와 exact equality이며 원 toy PA output과는 다르다.
- SA echo의 digital FFT ACLR 추정은 negative carrier 대역 left **52.82890200212841 dB**, right **60.139315949036 dB**다. method=`fft_periodogram_not_FSW`, absolute RF power=false. 이 값은 toy PA NMSE 표나 실제 FSW ACLR에 합치지 않는다.
- 별도 E3632A-25V 및 E3632A-20V mock reading을 각각 3 A로 주입한 두 사례는 **각 TX 0회**, CH3 OFF trace **각 1회**, OFF readback verified=true, latch 유지다. CH1은 ON 상태 그대로이며 새 CH1 action/ON/자동 reset은 없다. 각 사례는 독립 mock monitor fixture다.
- PA peak 한도가 누락된 사례는 configure/TX **모두 0회**, control trace 빈 배열이다. 한도를 기본값으로 대신해 전송하지 않는다.

새 SG/SA echo는 정식 PA 비교 ledger 110회에 합산하지 않는다. 원 comparison.json SHA는 그대로 `39e6abb61ba3b8d3572c9d81cbbca3aa0816764493d0af38a069f619f5e722b6`다. 실제 RF/SCPI/전원 transport는 계속 disabled다.

### 실제 fixed fractional 진단 section

이 section은 10종·ILC·SA echo와 별개인 독립 analytic calibration 실험이다. 알려진 delay +0.25 sample, gain `1.7*exp(0.4j)`, 768 samples의 연속시간 multitone을 직접 평가해 raw reference/observed/drive를 생성한다. 기존 interpolator의 역연산으로 truth를 만들지 않는다.

calibration seed 3의 선언된 calibration pilot `[96,672)`에서만 기존 `alignment.fit_calibration`을 호출하고 manifest를 실제 save/load했다. seed 32의 독립 analytic capture에는 그 고정 manifest를 `alignment.apply`로 적용한다. model test-error를 보고 delay/gain을 다시 맞추지 않는다.

- manifest version `fixed-fractional-complex-v2`, basis calibration.
- 실제 추정 delay **0.25000067792131087** samples.
- 기존 65-tap Kaiser sinc, bandwidth |f|≤0.30 cycles/sample, 유한 실제 양쪽 context, 공통 crop/no padding 계약을 유지했다.
- 독립 고정 apply NMSE **-109.20042110215292 dB**, gain_fit=false. 이는 known analytic calibration 검증이지 DPD/물리 PA 성능이 아니다.
- 실제 manifest·raw/aligned bin/metadata·원 reference indices NPZ를 저장/재읽었으며 raw hash가 불변이다.
- 공통 ILC 경로는 여전히 identity/full-valid만 지원한다. fractional ILC를 fake metadata나 zero-padding으로 우회하지 않는다. standalone fractional 기능 호출과 ILC 통합 미지원 경계를 구분한다.

### 최신 SHA256와 검증 방법

최초 `SHA256SUMS`는 최초 납품 당시의 역사적 manifest로 보존했다. 후속 Notebook/실행기/테스트/보고서 확장 뒤의 현재 파일을 그 과거 hash와 같다고 주장하지 않는다. **현재 납품 manifest는 `artifacts/comparison/WORKFLOW_SHA256SUMS`**이며 `.venv/bin/python artifacts/comparison/check_artifacts.py --manifest WORKFLOW_SHA256SUMS --include-workflow`로 현재 소스·원 실행·신규 workflow·실패 보존물을 함께 검증한다. kernel runtime/connection credential 파일은 제외한다.

- 신규 helper: `bba80f34aea2706608192625468676e1c9b059bd3217a3ccfcf3d565b9f0521d`
- 최신 tests: `18005da851e75d8fa130c5db085eca480cadc5fb67a40b1f67c25b0a5d5c5aed`
- 최신 Notebook source: `6b27707c4e6bf41450e2b1692a18ef92afb4e8c2552618a7b5c30e85e202aa64`
- 최신 실행기: `e0640cbf72d895f39fc2250a3b8a358ad5c94f0e79c89d331f4410f2890849c4`
- 최신 실행 Notebook: `352abaa7ca3bd432687e3a0079adb24e5fd7b3ab3d9e3f290ae5a05b1de07707`
- 신규 workflow.json: `b47b2ca75baa16887c84213a21ce208e95e823a6e54e7824b81abe96d2858956`
- 실제 SA echo BIN: `9190f1cda01938d964d30d7767d1f1d07e63a1a66466ae67d66eb8cbe278b7f5`

실제 장비 모델·주소·한도·path calibration·SCPI/transport·하드웨어 보호와 response 보장은 미완료다. 이번 후속에서도 설치/네트워크/실제 장비/RF/전원/추가 worker/성능 tuning/grid/전체 suite 또는 과거 Notebook 재실행은 하지 않았다.

## 최종 오프라인 납품 고정

coordinator의 최종 명세에 맞춰 남은 연결 경계만 보강한 뒤 **최종 Notebook 1회와 변경 경계 tests 1회**를 수행했다. 기존 model/instrument/waveform/alignment 모듈과 comparison.py는 수정하지 않았다. 원 수렴 ILC 88회·fit checkpoints·비교 JSON/표는 내용과 hash를 검증해 재사용했고 새 ILC/모델 학습/전체 PA 성능 sweep은 하지 않았다.

### 최종 실제 진입점과 산출물

실제 성공 명령:

`.venv/bin/python execute_comparison_notebook.py --reuse-comparison artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d --output-notebook comparison.final.executed.ipynb`

- fresh Unix IPC kernel **4개 code cell 완료, exit 0**; 최종 고정 시도는 오류 없이 1회 완료했다.
- 최종 실행본: `artifacts/comparison/comparison.final.executed.ipynb`.
- 최종 신규 self-check 디렉터리: `artifacts/comparison/workflow-runs/bb27af22696e44069e8d686c176a0c8c/`.
- pointer: `artifacts/comparison/latest-final-workflow.json`.
- self-check JSON: 새 디렉터리의 `workflow.json`.
- 실제 sidecar: `candidate-export-sidecar.json` — 원 index/time origin/model/phase/DVR 해당 여부/실제 모델 archive hash와 재읽은 BIN 출처 보존.
- README에 새 run 기본 동작과 완료 결과 reuse 및 불완전 checkpoint resume의 차이·사용법을 추가했다. CLI의 reuse/resume 동시 지정은 거부한다. Notebook 첫 cell에서도 실행 모드/경로와 identity 비교 대 별도 fractional calibration 경계를 출력한다.

실제 새 실험 기본 동작은 그대로 `run(settings)`다. CLI에서 reuse/resume를 생략하면 실제 새 ILC/fit/평가가 시작되며 기존 Notebook 출력명은 덮어쓰지 않는다. 이 최종 검증에서는 명시 reuse를 선택했으므로 원 10종 수치와 원 관측 ledger를 새 성능 실험처럼 표시하지 않았다. 기존 정식 PA ledger는 88 ILC + 22 fresh 평가 = 110회 그대로이며 **최종 reuse로 추가한 22회 PA 평가는 없다**. 새 후단은 별도 SG mock TX/SA echo self-check 1회다.

### 실제 BIN 입력과 provenance 보강

선택 ii 모델이 실제 반환한 IQ와 저장 candidate IQ의 exact equality를 검증하고 254-sample 새 playback frame을 만들었다. **SG가 받는 frame.iq는 실제 export BIN을 `waveform_io.read_bin`으로 재읽은 `back.iq`**이며 source_path/source_format도 그 실제 BIN/bin이다. 단순히 같은 수치의 원 메모리 배열을 넘겼다고 설명만 하지 않는다. export-frame record와 SA 대응 observed record의 bin/metadata를 저장하고 최종 tests에서 다시 읽었다.

sidecar는 phase OFF, registry native kind ii/GMP→NN, DVR 해당 없음과 이유, source model archive SHA, 원 `[130,384)` index 전체 및 time origin 0.00013 s와 새 frame origin 0을 기록한다. 원 reference를 바꾼 것이 아니다. 원 IQ/단위의 임의 정규화·padding·추측 없이 새 frame의 가상 digital_envelope 관례를 명시한다.

BIN export와 SA dump는 각각 **4064 bytes**, float64/big/QI이고 원 candidate와 exact equality다. MAT 지정 complex column/rate와 WV 지정 SMU-WV,0 변환도 실제 재읽었다. WV 실제 최대 component error **1.522825351207846e-05**, 선언 bound **1.52587890625e-05**이며 자동 scaling/clipping/RF gain 적용은 없다.

정상 SG trace는 request/configure/readback/ready/pretx/readback/mock_tx, mock TX **1회**다. 각 E3632A 단독 3 A trip은 각각 TX **0회**, CH3 OFF **1회** 및 실제 mock readback 확인이고 CH1 action은 없다. PA peak limit 누락은 configure/TX **0회**, control trace=[]다. 정책과 모든 RF level/path/limit/evidence는 가상 fixture이며 실제 transport는 disabled다. SA echo ACLR left/right **52.82890200212841 / 60.139315949036 dB**는 별도 digital self-check로만 표시한다. 실제 FSW ACLR·toy PA output metric에 합치지 않는다.

### fractional 출력과 고정 적용 경계

최종 Notebook은 지연 부호 `y(n+lag)=g*x(n)`, positive observed delay, |f|≤0.30 cycles/sample, 고정 calibration lag/gain, 실제 support/crop와 제외 구간을 출력했다. calibration의 고정 manifest를 별도 seed 32 capture에 apply했으며 model test-error 기반 refit은 없다.

- 추정 delay **0.25000067792131087** samples, known truth +0.25.
- 고정 forward gain real/imag **1.5658037186546505 / 0.6620105471713804**.
- raw reference common `[32,736)`, output `[0,704)`, 관측 실제 FIR support `[0,768)`.
- reference 제외 `[0,32)`, `[736,768)`; observation 제외 구간은 양끝 빈 구간이다. 실제 context를 사용하며 padding/periodic extension이 없다.
- 독립 고정 apply NMSE **-109.20042110215292 dB**, gain_fit=false.
- 이 별도 진단의 성공은 전체 10종 ILC fractional 통합이나 실측 import adapter 완료를 뜻하지 않는다. ILC는 여전히 identity/full-valid 계약이고 실제 실측 PA/교정·장비 접속·보호 보장은 미구현/disabled다.

### 최종 변경 경계 검사와 현재 SHA

실제 명령 `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_comparison.py -k 'workflow or small'` → **4 passed, 16 deselected in 0.74s**, exit 0이다. 실제 registry 정확 10, 공통 intersection/no padding, 새 BIN-origin candidate/sidecar/frame 대응, 실제 BIN/MAT/WV·SA readback, SG trace·한도 차단·CH3-only trip, fractional 고정 manifest/mask, 원본 불변 및 실측 미검증 표기를 확인했다. 다른 16개를 재실행하거나 전체 20개가 이번에 통과했다고 주장하지 않는다. 최초 단계의 18 passed와 후속 2 passed 이력은 위에 구별해 보존했다.

현재 manifest는 **`artifacts/comparison/FINAL_SHA256SUMS`**다. 검증 명령은 `.venv/bin/python artifacts/comparison/check_artifacts.py --manifest FINAL_SHA256SUMS --include-workflow --include-final`이며 원 comparison/checkpoint 파일은 이전 manifest의 원 hash와 별도로 대조한다. 이전 SHA256SUMS/WORKFLOW_SHA256SUMS는 과거 단계의 역사적 manifest로 보존하며 이후 변경된 소스의 현재 hash라고 주장하지 않는다. kernel runtime/credential은 모두 제외한다.

- comparison.py 불변: `da753dfcb0fefb35ac52d47d4d9ce52ca31adce80f5915c0297fc66b1f6163a1`
- 최종 Notebook source: `2d000d5d29e7f0cde15c86426e525563d457043c0c9b1d5bb9fcdbf2e40bbb15`
- 실행기: `cdc73e56ba57c21f14d787291f0c950ca7b8d99acc2535ad2cea2fdeed58f786`
- tests: `460913361f71275f231d80a9d6ea355a44e6bd6b03af9339bc79f53cb6e9c10e`
- README: `54939b61b14883752969651ce36dab50c498e1856f9945b4510e63a5b4548f76`
- helper: `d81df596d684eb35e42cf0b17b6c533366d9f269a7437a017182425e5ea72f9b`
- 최종 실행 Notebook: `50a8d6d266f36a8b8ce2ff8da29a497cf013095a912c7a468d8177d70b890953`
- 최종 workflow JSON: `9ca2a83b99146f33d17321327a2b80aa8a1a6283ab0bfcbf67f0da1a014d66ed`
- 원 정식 비교 JSON 불변: `39e6abb61ba3b8d3572c9d81cbbca3aa0816764493d0af38a069f619f5e722b6`

이 최종 고정 이후 추가 연구·성능 튜닝·grid·기존 안전 모듈 재개방·추가 worker·과거 suite/Notebook 실행은 하지 않았다. 이 보고서·실행본·실제 파일 readback 및 체크섬이 납품 범위다.
