# Standalone ILC 공통 엔진 구현·합성/mock 검증 보고

> 아래 원구현의 **35 passed/CLI/notebook 결과는 변경 전 이력**이다. 독립 리뷰 원3건은 종결 승인되었으며, 현재 production 후보는 문서 끝의 **P3 후속 delta: 최초 clock-trip 시간진단** 절과 그 해시/표적 실행 증거를 기준으로 한다.

## 결과와 범위

승인된 동일 작업 경로 `/home/orca/projects/dpd-comparison`에서 독립 ILC 엔진, bin/metadata 저장, standalone 합성 CLI, 첫 셀 설정 notebook과 표적 테스트를 새 파일로 구현했다. 원명세 `/home/openclaw/.orca/bots/bot-7/dpd-project-brief.md`와 기존 `dpd_common.py`의 ExperimentConfig/DigitalLimits/check_limits/bin I/O, `data_contract.py`의 IQRecord/대응 구동/trajectory 분할, `metrics.py`의 비추정 NMSE, 기존 notebook/실행기 및 Model A 교사 계약을 확인했다. 기존 파일은 수정하지 않았다.

사용자 확인대로 기존 `nb_warp_hgmp` 코드와 저장된 실측 ILC 보정 구동은 제공되지 않았다. 따라서 기존 알고리즘 재현이나 실제 PA teacher 생성/성능 검증을 주장하지 않는다. `xorg.wv`는 이 작업에서 열거나 subset/re-scale/학습/교사로 사용하지 않았다. 다른 모델, C/B/DVR 대체, 전체 suite/grid, Model A 학습·성능 비교를 실행하지 않았다. 설치, 외부 조회/다운로드, git 명령, RF·장비·전원 동작도 실행하지 않았다.

## 새 파일

- `ilc.py`: `run_ilc`, `StopLatch`, `ILCResult`. 실장비 transport 구현 없음.
- `ilc_storage.py`: 기존 write_bin/read_bin 재사용, 명시 float64/little/IQ 포맷, JSON metadata/JSONL event, lazy accepted-record iterator.
- `ilc_demo.py`: `run_demo`, standalone `main`, 알려진 복소 선형 toy plant와 고정 step의 주입 예.
- `ilc.ipynb`: 첫 셀에 TX/acquisition 공통 길이·rate, 합성 진폭/seed, gain/step, 예산·종료/악화/한도/선택 설정. 다른 notebook의 Model A 셀을 실행하지 않는다.
- `execute_ilc_notebook.py`: 해당 notebook만 새 Unix IPC kernel에서 실행하고 결과 notebook 저장.
- `tests/test_ilc.py`: 이 작업에 해당하는 표적 테스트 35개.
- `ilc_verify_artifacts.py`: 실제 저장 산출물을 다시 읽어 대응 관계, 수렴 비율, bin roundtrip 및 선언된 횟수를 검증하는 계산 스크립트.

## x와 u_ILC의 엄격한 구분

- `target`의 `x`는 원하는 **출력**이며 role=`target`이다.
- 초기 구동과 매 반복 구동은 role=`drive`이고 고유한 drive ID를 가진다.
- `measure(drive)`는 매번 해당 구동에 대해 새로 계산/획득한 role=`observed_pa_output` IQRecord를 반환해야 한다. `corresponding_drive_id`, waveform/capture/운용점, provenance 및 현재 trajectory ID를 검증한다.
- `u_ILC`는 종료 시 선택한 **실제 관측 완료 구동**이다. `x`를 teacher로 이름만 바꾸지 않는다. 아직 관측하지 않은 update는 `unobserved_candidate`로 분리하고 선택하지 않는다.
- 기본 데모는 `best_observed`: 유효하고 시간 예산 안에 완료한 관측 중 절대 MSE 최소 구동, 동률이면 최초 구동. `last_observed`는 같은 자격 조건을 만족하는 가장 최근 구동이며 악화된 관측도 포함할 수 있다. 늦게 끝난 관측/거부된 관측은 forensic 저장만 하고 선택에서 제외한다.
- 기존 Model A `ReferencePair`에 canonical x와 선택 u_ILC를 `synthetic_teacher`로 넣는 계약만 테스트했다. `recorded_ilc_drive`로의 잘못된 격상은 거부됨을 확인했다. 학습/비교는 하지 않았다.

## 엔진 명시 인자와 정책

`run_ilc`는 target/initial_drive, 측정·업데이트 callback, config/limits, max_iterations/max_seconds/max_observations, observation_cost/max_observation_cost, tolerance_mse/worsening_factor, best/last selection, caller-owned latch, stop callback, output directory/update_rule_id 및 주입 가능한 monotonic clock을 받는다. 반환값은 선택/마지막/best 관측 구동, 미관측 후보, trajectory ID, 상태/사유·시도/완료/승인 횟수·비용/시간과 streaming history 경로이다. 전체 IQ 이력 list를 메모리에 쌓지 않는다.

- 실행 허용 범위는 synthetic mock, 동일 길이·rate·단위·기준면, full valid interval, identity-v1 정렬, delay/phase=0, applied/target gain=1, normalization history 없음이다. 자동 정렬·gain/phase 추정·resample·crop·scaling/clipping은 없다.
- **초기 구동 및 모든 업데이트 후보의 peak/RMS를 다음 측정 callback 호출 전에 검사한다.** 한도 미지정·비유한·초과는 fail-closed이며 callback을 추가 호출하지 않는다.
- iteration은 관측 iteration 수이다. 관측 횟수는 실패도 포함한 callback **시도** 수이다. 호출 직전 observation_cost를 예약/합산하고 남은 비용보다 크면 호출하지 않는다. 동일 비용 모델은 사용자 제공 추상 단위이며 실제 장비 청구/지연 추정은 아니다.
- 다음 관측의 count/cost budget이 이미 소진되었으면 불필요한 업데이트 callback도 만들지 않는다. 업데이트 후 시간 초과/안전 차단 시 관측 완료 구동과 미관측 후보를 구분해 남긴다.
- 시간 예산은 cooperative wall-time이다. 이미 실행 중인 callback을 강제 중단하지 못한다. callback 자체 timeout은 주입 측 책임이다. 초과 반환한 관측은 기록하되 선택에서 제외한다. 하드 real-time 보장은 없다.
- 수렴은 절대 MSE <= 명시 tolerance, 악화는 직전 MSE × worsening_factor 초과이다. factor는 유한하고 >=1이다. 실PA용 확정 규칙이 아니다.
- 안전/계약/비유한/통신/수치 오류, 사용자 stop/KeyboardInterrupt, 시간 초과, 악화는 latch를 trip한다. iteration/count/cost 정상 소진 및 수렴은 latch를 trip하지 않는다.
- StopLatch는 **호출자 소유의 프로세스 내 mock 상태**다. 같은 객체로 재실행하면 양 callback 모두 차단한다. `manual_reset(acknowledgement='mock-only manual reset')`만 복구한다. 프로세스 재시작 시 자동 복원되는 하드웨어 보호 latch는 구현하지 않았으며, archived summary를 이용한 호출자 측 수동 상태 복원이 필요하다. 중단한 작업의 자동 resume는 없다.
- 기존 trajectory 디렉터리는 덮어쓰지 않는다. notebook은 매번 새 UUID 경로를 생성한다.

## 합성 데모 가정 — 실제 PA 규칙 아님

데모만 `y = g*u`, `u_next = u + step*(x-y)`를 사용한다. g=`0.8+0.2j`, step=`0.5`는 파일/첫 셀에서 명시한 예시 값이다. 업데이트 callback은 완전히 교체 가능하며 엔진이 gain을 학습하거나 가정하지 않는다. 데모 진입은 `|1-step*g|<1` 조건을 요구한다. 이 식의 선형 toy에서만 MSE 비율 약 0.37을 기대한다. 무왜곡 toy g=1, step=1도 별도 표적 테스트했다. 실PA 안전성/수렴/물리 최적해, ILC의 절대 reference 우월성을 보장하지 않는다.

## 저장·누설 방지

- 입력 원본은 `input-*.bin/json`, canonical target·구동·반환 관측은 `record-*.bin/json`으로 저장한다. source_path/source_format/정렬·단위·rate/유효 구간/관측 대응 구동/trajectory ID/provenance를 유지한다.
- callback raw 업데이트는 `candidate-*.bin/json`에 명시 float64/little/IQ 형식 및 shape와 `unchecked_callback_return_not_sendable` 상태로 보관한다. NaN 후보도 forensic binary로 남지만 sendable IQ로 로드하지 않는다. 정상 IQ는 기존 validate_iq/write_bin/read_bin 경로만 사용한다.
- `events.jsonl`에는 UTC timestamp, 초기·prepared 입력, 관측 호출/반환/성공, 업데이트, 실패 및 종료가 있다. 관측/업데이트 소요시간, 실패 사유, 시도·완료·승인 횟수, 명시 budget/limits/config/update_rule_id와 mock/measured 상태를 저장한다. `summary.json`은 선택/마지막/best 구동 metadata 경로, 미관측 후보 ID, raw 후보 경로, 횟수·비용·시간 및 latch 상태를 남긴다.
- NaN observation 테스트는 IQRecord 생성 자체가 callback 안에서 거부된다. 이때 실제 유효 관측은 없으며 callback 오류·시도 비용·실패 사유를 기록한다. 생성되지 못한 IQRecord를 관측 성공으로 위조하지 않는다.
- `iter_records`는 JSONL을 순차 읽으며 canonical target와 **승인된** drive/output 쌍만 yield한다. 원본 입력 중복, 거부/외부 trajectory/늦은 관측, 미관측 후보는 학습 iterator에 섞지 않는다. IQ RAM은 반복 수와 무관하게 현재/best/last 등 고정 개수 파형 규모이며 ID 집합·경로·scalar 이력은 별도다.
- whole-trajectory ID를 기존 grouped_split의 연결 그룹 키로 재사용한다. waveform/capture ID를 일부러 서로 다르게 해도 같은 trajectory가 분할되지 않음을 테스트했다.

## 실제 실행 결과

### 표적 테스트

명령: `.venv/bin/python -m pytest tests/test_ilc.py -q --basetemp=artifacts/ilc/test-runs-final --junitxml=artifacts/ilc/pytest-final.xml`

실제 결과: **35 passed in 1.06s**. 대상은 무왜곡/알려진 복소 gain 반복오차 감소, callback 구동 대응, 초기 한도 미지정·peak/RMS 초과 0회 호출, 업데이트 초과 시 다음 호출 차단, iteration/시간/관측/비용 budget, 악화 및 best/last 선택, NaN·통신예외·KeyboardInterrupt, stop/latch 재실행·수동 reset, bin roundtrip, trajectory 분할/외부 관측 iterator 제외, Model A 교사 provenance 계약 및 기존 경로 덮어쓰기 방지다.

- stdout: `/home/orca/projects/dpd-comparison/artifacts/ilc/pytest-final.txt`
- JUnit: `/home/orca/projects/dpd-comparison/artifacts/ilc/pytest-final.xml`
- 실패·중단·예산 등 각 테스트의 전체 저장 fixture: `/home/orca/projects/dpd-comparison/artifacts/ilc/test-runs-final/`

### Standalone CLI

명령: `.venv/bin/python ilc_demo.py --output-dir artifacts/ilc/standalone-final`

- `converged`, 관측 시도/완료/승인 **29/29/29**, 관측 비용 **29.0**, 실행 시간 **0.07446298399736406 s**.
- trajectory: `ilc-a39ddc00b379409e9087cad759ba39a1`.
- 초기 MSE `0.010000000000000005` → 최종 `8.121724880236229e-15`.
- 실제 MSE 비율 범위 `0.3699999999982059` ~ `0.3700000000013431`.
- 선택 구동과 x/g의 최대 절대 오차 `1.092872959805239e-07`.
- lazy canonical contract record 수 **59**, 최종 미관측 후보 없음.
- 선택 구동: `/home/orca/projects/dpd-comparison/artifacts/ilc/standalone-final/record-000087.bin` 및 같은 stem의 `.json`.
- 이력: `/home/orca/projects/dpd-comparison/artifacts/ilc/standalone-final/events.jsonl`.
- 종료: `/home/orca/projects/dpd-comparison/artifacts/ilc/standalone-final/summary.json`.
- stdout: `/home/orca/projects/dpd-comparison/artifacts/ilc/standalone-final.stdout.txt`.

### Notebook fresh kernel

명령: `.venv/bin/python execute_ilc_notebook.py`

최종 검증은 새 **Unix IPC** kernel의 code cell 2개를 실행했다. `converged`, 관측 **29회**, 비용 **29.0**, 실행 시간 **0.10697860499931267 s**이며 위 CLI와 같은 MSE/구동오차를 산출했다. bin roundtrip assertion을 notebook 안에서 실행했다.

- 원본: `/home/orca/projects/dpd-comparison/ilc.ipynb`.
- 실행 완료 notebook: `/home/orca/projects/dpd-comparison/artifacts/ilc/ilc.executed.ipynb`.
- 최종 notebook trajectory: `ilc-928046206ef2441e8fb603c119fff928`.
- 저장 디렉터리: `/home/orca/projects/dpd-comparison/artifacts/ilc/notebook-runs/f8858a84ba83448aa87ebf79a3fbae1f/`.
- stdout: `/home/orca/projects/dpd-comparison/artifacts/ilc/notebook-ipc.stdout.txt`.

초기 notebook 검증기는 기존 실행기 관례대로 로컬 TCP kernel을 사용하여 암호화되지 않은 kernel 통신 경고를 냈다. 외부 네트워크/장비 연결은 하지 않았고, 최종 실행기는 로컬 TCP도 열지 않는 IPC 방식으로 변경해 다시 실제 검증했다. 초기 실행 산출물도 지우지 않았다.

### 산출물 readback 재검증

`ilc_verify_artifacts.py`로 CLI 및 최종 IPC notebook의 원본 bin/metadata/event/JUnit을 다시 읽어 실제 drive-output 대응, 선언 횟수, 선형 오차 비율, 선택 구동오차와 canonical iterator 수를 assertion으로 확인했다.

최종 증거 JSON: `/home/orca/projects/dpd-comparison/artifacts/ilc/verification-ipc.json`.

## 남은 경계

현재 요청의 standalone 합성/mock 구현과 표적 검증은 완료했다. 실제 PA 업데이트 법칙·정렬/단위 교정·SG/PA 한도·관측 비용/timeout·실측 교사 및 장비 transport는 여전히 제공/확정/구현되지 않았다. 실측 교사 생성, 실제 PA 안전성·수렴 및 Model A RF 성능 검증은 미완료 상태 그대로이며 이번 합성 결과로 대체하지 않는다. 영속 하드웨어 latch/강제 callback timeout도 구현하지 않았다. 만료/거절된 승인 프롬프트나 설치/접근 실패를 우회한 항목은 없다.

## 독립 리뷰 delta: 실제 결함 3건 수정

### 대상·변경 범위

- 작업 경로: `/home/orca/projects/dpd-comparison`, 확인 host: `ubuntu-4gb-hell1-6`.
- production 변경 파일은 **`ilc.py` 하나**다. `ilc_storage.py`, `data_contract.py`, `dpd_common.py`의 실제 정의와 호출 경로, 기존 `tests/test_ilc.py`, 본 보고서 및 mock callback/metric 구현을 읽고 수정했다. 공통 IQRecord 또는 저장 포맷을 전역 변경하지 않았다.
- 새 회귀: `tests/test_ilc_review_regressions.py`. 모든 새 재현은 **4표본, 최대 2관측** mock이며 기존 `.venv`만 사용했다.
- 기존 `tests/test_ilc.py`는 수정하지 않았다. 보고서와 실제 로그/fixture/hash만 추가 보존했다. helper worker는 사용하지 않았다.
- 작업 전 상위 작업 지침의 저장소 확인 과정에서 `git status --short`, `git branch --show-current`를 호출했으나 두 명령 모두 `fatal: not a git repository`로 실패했다. 사용자 요청의 git 금지 범위와 어긋난 이 조회를 명시하며, 추가 git 호출이나 git 변경은 하지 않았다.

### P1: callback mutable alias

원인: `IQRecord.__post_init__`의 소유 numpy 버퍼는 `setflags(write=True)`로 다시 쓸 수 있다. 기존 `measure(current)` 및 `update(target, current, observed, ...)`가 canonical 상태를 노출했고, `last = current`, `best = current`가 같은 객체를 가리켜 update가 이미 승인한 teacher까지 뒤바꿨다. 기존 `replace`의 IQ 복사 동작을 재사용해 소유권 경계를 분리했다.

- `ilc.py:119–123`: **첫 외부 clock 실행 전** target/initial 입력을 복사하여 호출자가 이후 원본을 변경해도 내부 원본·canonical 입력을 보호한다.
- `ilc.py:229–250`: measure에는 별도 drive snapshot만 전달하고 반환 observation도 즉시 복사한다. measure가 자신의 구동 IQ를 변경하면 보관된 구동과 실제 사용 값의 대응을 보장할 수 없으므로 해당 관측을 승인하지 않는다.
- `ilc.py:299–300`: update의 target/drive/observation 인자를 각각 복사하고 반환 배열도 소유 복사한다. callback이 인자나 과거 보관 인자를 변경해도 current/best/last/selected 또는 이미 저장된 관측을 변경하지 못한다. stop/clock은 내부 IQRecord를 받지 않으며 원본을 closure로 변경해도 입력 snapshot 경계가 적용된다.
- 실제 RED: best/last 양 선택에서 update가 drive를 9로 변경하자 `selected_drive` peak가 **9**가 되어 기대값 0 assertion이 실패했다. measure 구동 변경도 관측을 1건 승인했고 retained callback 인자 변경은 다음 구동을 오염시켰다.
- 실제 GREEN: 양 선택의 selected/best/last peak **0**, archive selected와 반환 IQ 일치, 초과 후보 다음 측정 차단, measure 변경 관측 승인 **0**, retained 인자 및 외부 원본 변경 격리를 assertion으로 확인했다.

### P1: 실행 중 live latch 및 stop 부작용

원인: latch 검사가 초기 진입에만 있었고 stop callback의 반환값만 검사했다. measure/update/stop 또는 주입 clock이 동일 latch를 trip해도 다음 callback이 실행되거나 기존 trip 사유가 덮어써졌다.

- `ilc.py:77–94`: 공통 latch gate와 stop gate. stop 호출 전과 반환 후에 latch를 검사하므로 stop이 False/True를 반환하면서 trip한 경우 모두 기존 사유를 보존한다.
- `ilc.py:126–138`: 주입 clock도 외부 callback으로 취급한다. trip 이후에는 clock을 다시 호출하지 않고 마지막으로 읽은 시간을 진단용으로 사용한다. **따라서 trip 상태의 elapsed는 마지막 clock 표본 기준**이며 강제 중단 시각을 측정한 값이 아니다.
- `ilc.py:230–248,274,298–305`: measure/update 호출 전·반환 경계에서 latch를 확인한다. 반환값의 forensic 저장은 가능하지만 trip 후 관측 승인이나 추가 callback은 실행하지 않는다. 정상 반환 관측에 대한 사용자 stop은 유효 관측을 승인·선택한 뒤 종료하며, 최종 count/cost/iteration 종료나 수렴으로 stop이 가려지지 않게 검사한다. update 후 stop도 다음 측정 전에 검사한다.
- `ilc.py:320–338`: 외부 trip은 `latched`와 원래 사유로 종료한다. callback이 trip 후 예외를 던져도 그 예외가 원래 trip 사유를 덮어쓰지 않는다. 사용자의 bool stop은 `stopped`로 구분한다.
- 실제 RED: measure가 trip한 후 호출 목록은 `stop, measure, stop, update, stop, measure`였으며 추가 callback이 실행됐다. stop이 trip하고 True를 반환하면 `stopped`로 바뀌어 원래 trip 사유 보존 assertion도 실패했다.
- 실제 GREEN: measure/update/첫 stop/관측 후 stop 각각에서 trip 이후 **measure/update/stop/clock 추가 호출 0**을 검증했다. measure 반환 trip은 승인 0, update 또는 관측 승인 후 stop의 trip은 기존 승인 1을 유지하고 summary·선택·iterator가 일치한다. 최종 관측 직후 stop, update 직후 stop, trip 후 callback 예외 및 clock 자체 trip도 검증했다.

실행 중 callback 강제 취소, 강제 timeout, 하드웨어 latch는 추가하지 않았다. callback이 반환하기 전에는 협력형 소프트웨어 gate가 callback을 중단할 수 없다는 한계는 그대로다.

### P2: record ID 생명주기 충돌

원인: 과거 observation ID만 검사하고 다음 생성 drive ID를 예약하지 않아 observation이 미래 drive ID를 먼저 점유할 수 있었다. 기존에는 중복 ID observation metadata도 ID 검사 전에 일반 record 파일로 저장했다.

- `ilc.py:97–99,193–194`: 현재 trajectory의 `<trajectory>-drive-<숫자>` namespace를 모든 생성 구동/미관측 후보용으로 예약하고 target/initial의 충돌도 실행 전에 거부한다. `drive-0-observation`과 같은 기존 정상 callback ID는 예약 숫자 ID가 아니므로 계속 허용한다. 예약은 숫자 suffix 판정으로 처리하며 max_iterations 규모의 배열/집합을 선할당하지 않는다.
- `ilc.py:206,237–244`: target/외부 initial/canonical drive/과거 observation ID의 seen 집합과 예약 namespace를 함께 검사한다. 충돌 observation은 일반 IQRecord metadata를 쓰기 전에 거부하며, IQ만 unchecked forensic candidate로 보관하고 `rejected_observation_id` event에 원 ID와 경로를 명시한다.
- `ilc.py:309–317`: 새 candidate ID도 생성·저장 전에 seen 집합으로 재검사·예약한다. 따라서 저장된 canonical candidate가 과거 observation과 ID를 공유하지 않는다.
- 실제 RED: target/current ID 중복 일반 metadata가 저장됐으며 다음/미래 drive ID observation이 처음에는 승인됐다. 이 회귀의 callback은 동일 충돌 ID를 다음 관측에도 반환하므로 RED에서 승인 1 이후 재사용 오류가 났다. 사용자 리뷰의 승인 2/iterator 5개 중 unique 4개 수치를 이 RED 실행의 출력이라고 주장하지 않는다.
- 실제 GREEN: target/initial/current/next/future observation 충돌은 측정 1회·승인 **0**, 생성 namespace를 점유한 target/initial은 측정 **0**으로 거부된다. 모든 새 회귀의 실제 accepted iterator ID 고유성, `grouped_split` 통과, summary 선택의 archive IQ 일치 및 `record-*.json` 중복 ID 부재를 확인했다. 일반 정상 2관측 경로도 유지된다.

### 실제 RED/GREEN 및 증거 경로

증거 디렉터리: **`/home/orca/projects/dpd-comparison/artifacts/ilc/review-fixes/`**.

1. production 수정 전 새 최초 회귀 19개 실행: **17 failed, 2 passed in 0.68s**. stdout/stderr `red.txt`, JUnit `red.xml`, 모든 run fixture `red-runs/`를 보존했다.
2. production 수정 후 최종 실행은 **한 번**: 새 회귀 24개 + 기존 `tests/test_ilc.py` affected selection 24개, **48 passed in 1.11s**. stdout/stderr `green.txt`, JUnit `green.xml`, 실제 bin/metadata/events/summary fixture `green-runs/`에 있다. 최초 RED 이후 clock callback 집계 assertion과 추가 경계 사례 5개를 보강했으며, 이 추가 사례의 변경 전 실패 결과를 만들어 주장하지 않는다.
3. 기존 selection은 수렴·roundtrip/구동 대응, update 한도, count/cost, 시간 전후 경계, 악화 best/last 선택, callback 오류/interrupt, stop/latch 재진입, 관측 ID 재사용, trajectory lazy iterator와 외부 관측 거부 및 관측 후 stop이다. 기존 35개 전체나 전체 suite를 재실행한 결과가 아니다.
4. 정확한 실행 명령: `commands.txt`. JUnit testcase를 실제 파싱한 수량 확인: `counts.json` (red 19/실패17, green 48/실패0/오류0, green 파일별 24+24).
5. 입력/반환/선택 보존과 ID 고유성은 각 새 회귀 안에서 실제 산출물을 `load_record`, `iter_records`, `grouped_split`으로 읽어 검증했다. 이 보고서 작성 후 별도 테스트 재실행은 하지 않았다.

### 최종 production 후보와 SHA-256

- 수정 전 `ilc.py`: `039fce2b1fb9025ec5de04f901d99c07e6dbcfdf90bc10cf396d2b67f91eae24`.
- 최종 **`/home/orca/projects/dpd-comparison/ilc.py`**: `a2d4c88a5fa80b87f3283d52c5067fc31daf40e8aebd7e30ee74c9dff9a644fa`.
- 변경하지 않은 `ilc_storage.py`: `19fecbeeac3de5acf19d91083bb2d5ac94d033f38c2b5d9d4cc57a3b6f53c66a`.
- 변경하지 않은 `data_contract.py`: `beed53ed9c51a08803ae5c68f902d0b45b67ac60151ae1ff3d52bffb92b5d3d8`.
- 변경하지 않은 `dpd_common.py`: `28346ebf1bcaa61d8dcc6f5dac8e5877de272762276cd101ca8b160542059c87`.
- 새 회귀 `tests/test_ilc_review_regressions.py`: `3743d3205daef32af8f357a34505d55137304e272ca9dfb16a65cf02778b800e`.
- 원본 도구 출력: `before.sha256`, `candidate.sha256`. 수정라인은 위 세 결함별 `ilc.py:line` 범위를 참조한다.

### 남은 사항

요청된 세 결함의 수정 및 지정 범위 실행은 완료했다. 동일 리뷰어의 delta 확인은 후속 단계로 남아 있다. manifest/다른 모델/보안 범위 확장, 전체 suite/grid, notebook/standalone demo 성능 재실행, 설치·네트워크·장비·RF·전원 조작은 하지 않았고 C/B/DVR·하드웨어 latch·강제 timeout도 구현하지 않았다. 기존 합성 결과나 이번 mock 회귀로 실제 PA teacher/안전성/실측 성능을 주장하지 않는다.

## P3 후속 delta: 최초 clock-trip 시간진단

원3건은 독립 delta에서 종결 승인되었고 이번 작업은 **최초 clock-trip의 elapsed_seconds 오기록 한 건**만 수정했다. 작업 경로 `/home/orca/projects/dpd-comparison`와 host `ubuntu-4gb-hell1-6`, 기존 production SHA를 확인하고 실제 clock wrapper·최초 started 대입·종료 시간계산 및 기존 clock/latch/시간예산 테스트 경로를 읽었다. 이번 작업에서는 git/설치/네트워크/새 worker 호출이나 전체 suite/grid/notebook/demo 재실행을 하지 않았다.

### 원인과 최소 수정

첫 clock이 `12345`를 반환하면서 latch를 trip하면 wrapper는 last_time을 기록한 뒤 gate 예외를 발생시킨다. 기존 `started = clock()` 대입은 완료되지 않아 started가 초기값 0에 머물렀고, 종료 진단이 캐시된 last_time에서 0을 빼 **elapsed_seconds=12345**를 기록했다. 안전상태 `latched`, 원래 trip 사유, clock 1회 및 measure 0회는 이미 정상이었다.

- 최종 `ilc.py:127,130,136–141`: started의 초기값을 `None`으로 구분하고 **첫 정상 반환 clock 표본을 latch 검사보다 먼저 기준시각으로 확정**한다. 기존 clock/latch 차단 순서와 callback 호출 수는 바꾸지 않았다.
- 최종 `ilc.py:338–342`: 반환 표본이 전혀 없으면 elapsed를 **0.0(미측정 sentinel)**으로 기록한다. 정상 반환 표본이 있으면 첫 표본과 마지막 표본 차이를 쓴다. 첫 표본만 확보한 trip은 따라서 0이며 절대 monotonic 시각 12345를 duration으로 사용하지 않는다.
- clock이 값을 반환하기 전에 예외를 던진 경우 그 실패 호출은 새 표본이 아니다. 첫 호출 예외면 미측정 0, 이후 예외면 이전에 정상 반환한 표본들만 사용한다. trip 이후 진단 목적으로 clock을 추가 호출하지 않는다.
- 결과 객체·`summary.json`·마지막 `final` event의 elapsed를 같은 계약으로 검증했다. 미측정 0은 실제 작업 소요가 반드시 0이라는 주장이 아니며, 기존 협력형 시간계약이나 강제취소 불가 한계는 그대로다.

### 실제 RED/GREEN

`tests/test_ilc_review_regressions.py:259–311`에 최초 clock-trip 표본 **0/12345**와 clock 예외 경계를 보강했다. clock 예외는 이전 정상 표본 수 **0/1/2**, 예외 직전 latch trip **유/무** 조합을 사용한다. 정상 표본은 12345와 12347이며, 표본 2개 뒤 예외의 elapsed는 2, 나머지 예외 경계의 elapsed는 0임을 확인한다.

- 수정 전 실제 RED: **1 failed, 7 passed in 0.49s**. 실패는 `[12345]`의 `assert result.elapsed_seconds == 0`에서 실제 **12345.0**이 나온 경우이며 clock 예외 6개는 변경 전부터 통과한 경계 보호 테스트다.
- 최소 수정 후 최종 실행 **한 번**: 위 표적 8개와 기존 clock/live-latch/사유보존/시간예산 affected selection 12개, **20 passed in 0.43s**. 최초 비영점 trip에서도 `latched`, `clock trip` 원사유, clock 1회, measure/update/stop 0회 및 elapsed 0을 유지했다. 새 테스트에서 저장 summary/final과 반환 elapsed 일치도 확인했다.
- 증거 디렉터리: **`/home/orca/projects/dpd-comparison/artifacts/ilc/clock-diagnostic-fix/`**.
- stdout/stderr: `red.txt`, `green.txt`; JUnit: `red.xml`, `green.xml`; 실제 run 저장물: `red-runs/`, `green-runs/`; 정확한 실행 명령: `commands.txt`.

### 최종 후보·SHA-256

- production 변경 파일은 **`/home/orca/projects/dpd-comparison/ilc.py` 하나**이며 상기 시간기준/진단 부분만 수정했다.
- 수정 전 SHA-256: `a2d4c88a5fa80b87f3283d52c5067fc31daf40e8aebd7e30ee74c9dff9a644fa`.
- 최종 production SHA-256: **`459ef0f228069189b4ec02332d9a7a9ec50fabd831c05e545a9a6d6e6afec2cb`**.
- 보강 회귀 파일 SHA-256: `244d6b893ca4ac69a5dde5f7914efe012c9edd8dbed05ec6c210391d36f92c4e`.
- 실제 해시 출력: 증거 디렉터리의 `before.sha256`, `candidate.sha256`. 원3건의 코드·ID 정책·저장 포맷이나 다른 모델은 변경하지 않았다.

요청한 P3 수정과 범위 내 실제 검증은 완료했다. 추가 broad reviewer나 전체 재검증은 수행하지 않았으며, 이 작업 범위에서 남은 구현 항목은 없다.
