# Item33 — 단계별 수동 실험 Notebook 납품 기록

## 변경과 완료조건

Item33 Version4 원문(부모가 전달한 완료조건)을 기준으로 `comparison.ipynb`를 전체 runner 실행 wrapper에서 **16개 독립 코드 셀**의 편집형 workbench로 바꿨다. 새 GUI/자동화 프레임워크/모델 수학/계측 명령은 추가·변경하지 않았다. 작업 위치는 `/home/orca/projects/dpd-comparison`, branch `main`, origin `https://github.com/lipstiktubes-archv/dt2612.git`이며 commit/push/Release는 수행하지 않았다.

각 단계의 파라미터, 입력·출력 이름, dtype/shape/Hz/단위/기준면, 선행 셀, 파일 경로와 side effect는 **실제 셀 옆 한국어 Markdown 및 코드 주석**에 있다. 전체 셀/public API 대응표와 Windows VS Code 사용법은 `docs/USER_GUIDE.ko.md` 2·6절이다.

| 코드 셀 ID | 실제 공개 API / 직접 수정점 |
|---|---|
| `environment` | 모듈 imports; SAVED_RUN/MODEL_ID/DO_FIT/PHASE_MODE, 새 results 경로 |
| `step-guards` | 작은 require_steps/new_stage/validate_roles; 수치·장비 runner 아님 |
| `file-read` | comparison.load_run, waveform_io.read_bin/read_wv/read_mat; path/format/rate/dtype/hash |
| `roles-preprocess` | identity 전처리·역할별 새 record/원 index·plot; 원 target/teacher 불변 |
| `instrument-settings` | power_budget, ProtectionGate.arm(mock만), SGRequest/SARequest; 명시 한도·교정 |
| `sg-transfer` | write_bin/read_bin → setup_sg → sg.transmit; baseline drive 선택 |
| `sa-dump` | setup_sa → sa.acquire → read_bin; 실제 저장파일·대응 drive ID |
| `frozen-calibration` | 독립 pilot → alignment.fit_calibration/save_manifest/load_manifest; 교정 동결 |
| `fractional-align` | analytic_capture → Journal.record/RawAcquisition.from_file → FrozenObservationAdapter.apply; mask/error |
| `ilc-callbacks` | observe_mock_pa/update_error_step 직접 정의·독립 preview, step/stop/log |
| `ilc-execute` | ilc.run_ilc; budget/selection/tolerance/worsening/latch/gate/원 iteration 기록 |
| `model-fit` | ii: phase_residual.fit; v/ix: carrier_models.fit+phase_models.fit; i/iii/iv/vi/vii/x: dvr_models.fit+phase_models.fit; viii: model_a.fit |
| `model-apply` | phase_residual.basis/apply, model_a.basis/apply, dvr_models.apply, phase_models.apply; state/phase/기저·잔차 audit |
| `corrected-sg-sa` | 예측 frame export/readback → setup_sg/transmit/setup_sa/acquire → 새 analytic PA/동결 apply |
| `metrics-save` | metrics.nmse; native state save/load/apply 및 NPZ/JSON 저장/readback |
| `real-session-opt-in` | 기본 SKIP; 사용자 session/OperationApproval/identity/한도/교정/명시 arm gate 필요; SessionSG.setup/transmit, SessionSA.setup/acquire, SessionSG.close 노출 |

입출력/전처리·모델 basis/fit/apply·정렬/ILC·SG/SA·보호 public 함수 docstring도 보강했다. 모델/안전 알고리즘의 실행 문장은 변경하지 않았다. `execute_comparison_notebook.py`는 새 기본 Notebook을 실행하며 과거 runner 전용 resume/reuse 플래그를 명시 거부한다.

## 실제 실행 근거

실행 명령:

```text
.venv/bin/python execute_comparison_notebook.py --output-notebook comparison.workbench.executed.ipynb
.venv/bin/python -m pytest tests/test_notebook_workbench.py tests/test_instruments.py::test_invalid_budget_before_setup_trigger_zero tests/test_instruments.py::test_unknown_and_live_stop_block_trigger tests/test_instruments.py::test_changed_readback_blocks_before_trigger -q
git diff --check
```

- **fresh IPC kernel 1회**, 코드 셀 **16/16 성공**, 실장비 선택 셀은 SKIP.
- 입력은 저장 dataset의 실제 512표본 complex128/1 MHz BIN, SHA256 `56411bdd00b9a0e81e70438bc0f777c69db45abf657b40f61624b855649cc445`.
- 독립 PA-bypass calibration의 동결 delay `0.24999994261603845 TX samples`, plan hash `b370485b2483e8f6805b4a7d3e10a44c389d4b2d5b85c978fece61eb29e265b7`.
- 원 512 TX / raw 480 RX / origin 9 유지. finite FIR65 실제 common interval `[41,457)`의 **416표본**만 정렬/ILC에 사용.
- standalone ILC는 **한 trajectory, 3 accepted observations**, `iteration_budget` 종료. 수렴 teacher라고 표시하지 않았고 새 fit 입력으로 재활용하지 않음.
- 새 fit은 **ii만**, 기존 8그룹/split/accepted synthetic teacher 유지, NN **2 epochs**, phase off. 다른 9종 장시간 fit/sweep 없음.
- 실제 basis는 `(414,8)`, apply는 complex128 `(414,)`, 원 indices `[43,456]`. drive-reference NMSE `-47.5871950635548 dB`이며 PA 성능과 구분.
- baseline 및 보정 drive에 실제 mock SG export/readback/TX, SA acquisition/dump/readback 수행. mock SA는 SG echo이지 PA가 아님.
- 별도 analytic mock PA 지표: baseline `-13.026857041342943 dB`(416표본), 보정 새 finite-frame `-56.793736905304925 dB`(350표본). **서로 다른 support의 진단으로, 정식 공통-index 비교/실측 성능 개선 주장 아님**.
- state native 저장/load/apply의 예측 IQ 및 NPZ index/readback 정확 일치.
- 표적 테스트 **28 passed in 0.61s**, `git diff --check` 통과.
- 테스트는 새 셀 구조/public 호출 노출·선행 누락·역할 오용·실장비 승인/필수 session 누락·독립 SG/SA 셀 두 번 실행 시 이전 512표본 dump 불변·동일 목적지 overwrite 거부·한도/교정 누락·stale/stop/trip/communication failure·identity/readback 변경 차단을 확인했다. 추가 kernel/학습/ILC는 테스트에서 실행하지 않음.

## 산출물

- 편집할 원본: `/home/orca/projects/dpd-comparison/comparison.ipynb`
- 실행 출력 Notebook: `/home/orca/projects/dpd-comparison/results/notebooks/comparison.workbench.executed.ipynb`
- 실제 새 run: `/home/orca/projects/dpd-comparison/results/workbench-6336be5ccfaf468dbb7a7646fe514dc1/`
- 최종 설정·hash·역할·지표·callback·원 index 연결 JSON: `/home/orca/projects/dpd-comparison/results/workbench-6336be5ccfaf468dbb7a7646fe514dc1/saved-readback-6306948541d249c6ade79a8663cd57f0/workbench.json`
- 저장 state: 같은 디렉터리 `selected-model.npz`, `.nn.npz`, `.nn.front.npz` companion 포함.
- 작은 변경 전달 ZIP/최종 diff: `/home/orca/projects/dpd-comparison/dist/notebook-workbench-r1/` (기존 고정 ZIP과 별도, 전체 배포 재생성 아님).

현재 소스 변경으로 기존 배포 manifest의 소스 hash가 낡으면 saved loader가 fail-closed하므로 `package_project.py --refresh-manifest`로 **소스 snapshot 선언만** 갱신했다. 이 작업은 원 증거/원본/고정 ZIP을 수정하거나 재패키징하지 않는다. 새 workbench run은 기존 10종 비교 결과 형식으로 위장하지 않고 별도 JSON을 사용한다.

## 미검증 경계 / 사용 시 주의

- 실장비/장비 네트워크/RF/전원 동작은 계속 **미승인·미실행**. session 선택 셀은 사용자 소유 bounded session/정확 IDN 및 범위별 OperationApproval, 한도/교정, 이미 수동 arm한 production gate가 없으면 차단한다. 자동 연결/auto-arm/재arm 없음.
- Windows VS Code 안내는 추가했으나 이번 실제 실행 환경은 Linux의 준비된 `.venv`/IPC다. 회사 CA는 실제 IT 제공 경로로 설정하고 TLS 검증을 유지한다.
- WV/MAT 대체 입력의 public read 분기는 노출했지만 이번 fresh kernel은 실제 저장 BIN 경로만 실행했다. 외부 파일을 선택하면 역할/teacher/단위/기준면/split 확인 전 downstream을 차단한다. xorg를 자동 teacher/PA 관측으로 쓰지 않음.
- 전체 10종 새 fit, phase on 재학습, 48 ILC/이전 Notebook/전체 suite/sweep/배포감사·새 review는 실행하지 않았다. 기존 x의 정식 PA `unsupported_band`를 보존한다.
- 상위 환경 셀 재실행은 새 run이며 하위 소비 셀을 다시 실행한다. stage UUID/역할/public 계약 검사는 있지만 임의 Python 변수 수정까지 추적하는 반응형 GUI는 아니다.
