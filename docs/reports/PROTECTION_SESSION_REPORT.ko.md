# 실제 운용용 보호·session 경로 복구 보고서

> 최신 사용자 정정(Item21 e780): 지정은 literal **N6705C CH3**다. 현 restricted SCPI 경로·새 67 passing 표적 검사·납품본은 `N6705C_CORRECTION.ko.md`를 우선한다. 아래 100 passing/hash 및 ILC worker의 당시 승인대기 서술은 역사적 기록이며 이번 실행 결과가 아니다. 후속 완료된 48 ILC/10종 fit/11개 보호 E2E의 저장 증거는 `FRACTIONAL_ILC_REPORT.ko.md`에 구분한다. 중간 N6750C 정정은 최신 사용자 정정으로 대체됐다.

## 결과와 미완료 경계

대상은 `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 기본 mock을 유지하면서 **실제 supplied session에서 실행할 전원 측정/지정 CH3 OFF, SG 설정·송신 interlock, SA raw IQ 수집 코드를 구현**했다. 프로그램 import/생성에서 장비를 열지 않으며 이번 실행은 모두 명령기록 fake VISA/session이었다. 실제 장비/RF/전원에 접속하거나 명령을 보내지 않았다.

소유 경계 최종 검증을 한 번 실행하여 **100 passed in 1.46s**였다. 전체 suite, 학습/grid, notebook, 패키지 설치, 시스템 변경, git/push 및 추가 worker는 실행하지 않았다. 최종 테스트 이후 기존 두 모듈의 상단 설명문만 새 session 경로에 맞게 고쳤고 실행 로직은 바꾸지 않았다.

**전체 ILC 통합 완료는 아니다.** ILC worker가 `ilc.py`와 `ilc_closed_loop.py`에 실제 보호 호출을 연결한 코드는 읽기 전용으로 확인했으나, coordinator의 item21 사용자 명시 재개 승인 대기로 그 worker의 `run_safe_scenarios` 실행이 중단되어 있다. coordinator는 이 미검증 경계를 명시하고 자기 소유 결과를 정식 반환하도록 확인했다. 다른 worker가 대신 실행하는 승인 우회는 하지 않았다. 이 보고서의 passing 수치를 실제 `run_ilc` end-to-end 성공으로 사용하면 안 된다.

## 변경 파일과 public API

- `protection.py`: 독립 polling guard, lifecycle, arm/reset, 공유 latch, immutable `GateDecision`.
- `hardware_sessions.py`: `SessionBinding`, 목적 제한 `OperationApproval`, production `SessionPowerTransport`, 명령 제한/응답 trace, definite binblock 검증.
- `rf_sessions.py`: production `SessionSG`, `SessionSA`. 사용자 제공 세션만 사용한다.
- `power_monitor.py`: 기존 monitor를 명시 session 정책에도 연결하고 freshness·실제 response 시간 기록을 추가했다. mock transport가 session 정책을 가장하는 것은 거부한다.
- `instruments.py`: mock SG가 같은 `ProtectionGate`를 사용하고 commit 직전 stop을 다시 검사한다. 실제 요청용 `SessionExperimentConfig`와 기존 power-budget 계산을 연결했다.
- `tests/test_protection_sessions.py`: production adapter의 실제 query/write/binary parsing, 독립 thread, race, 실패·latch 검증.

`ProtectionGate(monitor, clock=time.monotonic)`은 생성 시 unarmed다. public 계약은 다음과 같다.

- `arm(operator=..., approval_reference=..., now=None)`: 새 측정이 CLEAR일 때만 arm한다.
- `check(stage=..., drive_id=..., acquisition_id=None)`: stage는 `pre_transmit`, `post_measurement`, `pre_update`만 받는다. frozen `GateDecision(allowed, reason, status, latched, off_verified, off_error)`를 반환한다. ILC에 IQ 배열이나 가변 내부 state를 넘기지 않는다.
- `require_clear(now=None)`: fresh poll/OFF 처리까지 수행하고 차단 시 예외를 발생시킨다. external ILC wrapper가 사용할 수 있는 public API다.
- `start()`, `stop_polling(reason, timeout=..., now=None)`, `stop(reason, now=None)`, `close(timeout=..., now=None)`: polling 시작/중단/join/종료. stop/close는 이후 송신을 막고 전원 ON/설정 변경을 하지 않는다.
- `manual_reset(operator=..., reason=..., now=None)`: polling thread가 중단되어 있고 기존 latch가 있으며 측정이 fresh/healthy일 때만 허용한다. OFF를 시도한 경우 기존 확인과 현재 OFF readback이 필요하다. OFF 실패 latch는 자동 재시도/자동 복구하지 않는다. reset은 재arm이나 CH3 ON이 아니다.
- `snapshot`, `audit`: detached copy. 원 trip reason, OFF 확인/오류, 측정값/단위/identity/timestamp, 응답시간/예산 초과를 기록한다.

내부 `_permit`은 SG transaction 용도다. external ILC에 private API만 요구하지 않는다. stop event는 lock을 기다리기 전에 표시되므로 진행 중 readback 후 commit 검사가 중단을 감지한다. 재진입은 거부하고 fail-closed event를 남긴다.

실제 SG의 느린 설정 질의와 SA acquisition은 polling lock을 계속 점유하지 않는다. SG는 마지막 fresh permit 안에서 RF enable을 commit하고, SA 수신 중에도 독립 전원 guard가 동작한다. 단, 이미 시작한 한 번의 외부 I/O를 Python이 취소하는 보장은 없으며 실제 timeout·OS scheduling·기기 반응은 하드 실시간 보장이 아니다.

## 전원 구성·정확 모델·실한도

현재 구성 ID는 `E3631A-Driver`, `E3631A-Peaking`, `E3632A-25V`, `E3632A-20V`, **`N6705C`**다. 앞의 두 E3632A는 사용자 45V 직렬 구성의 각 측정값을 개별 평가하며 전압·전류를 설정하거나 합계 전압을 강제로 맞추지 않는다. 과거 저장 JSON의 N6750C ID는 당시 provenance로 보존한다.

session power 정책은 정확한 `E3631A`, `E3632A`, literal **`N6705C` CH3**를 요구한다. 모델 alias나 `model_resolution` 인자가 없다. 기존 `RestrictedSession`의 N6705C SCPI 측정/OFF/readback을 직접 연결했고 추상 N6750C backend는 현 production dispatch에 사용하지 않는다. 최신 사용자 정정이므로 N6750C 매뉴얼/모델 재확인은 요청하지 않는다.

모든 장비는 주소, 제조사/모델/serial/firmware를 포함한 정확 identity, 서로 다른 resource/identity, 이미 설정된 유한 VISA timeout을 요구한다. 실제 query마다 resource와 timeout을 다시 확인한다. E3631A의 관측 terminal도 `P6V`/`P25V`/`N25V` 중 사용자 명시 입력이 필요하며 terminal을 선택하는 write는 하지 않는다.

두 E3632A 각각의 양의 A 단위 한도와 `>` 또는 `>=` comparator가 모두 필요하다. 실제 한도, 교정, 운전승인 근거를 제공하지 않는 real 경로에 가상 기본값을 넣지 않았다. 테스트에 등장하는 2A, 전압값, GPIB-TEST 주소, serial, calibration 및 approval은 **테스트 fixture일 뿐 실제 운전값/승인이 아니다.** 이 보고서나 테스트값으로 실제 bench를 arm하면 안 된다.

목적별 승인 scope는 `power-monitor-and-designated-CH3-OFF`, `SG-configure-and-transmit`, `SA-raw-IQ-acquisition`으로 분리했다. bool 하나로 임의 명령을 허용하지 않는다. 지정 전원 adapter의 유일한 write는 **`OUTP OFF,(@3)`**이며 monitor에 내부 결합된 authorization 없이 transport OFF를 호출할 수 없다. exact IDN 재확인 후 OFF하고 다시 identity와 `OUTP? (@3)`의 `0`을 확인한다. CH1/기타 채널 전압·전류 설정, ON, range 변경, 보호 해제, *RST/*CLS, 자동 복구는 없다.

## 확인한 SCPI 근거

기존 프로젝트는 읽기 전용으로만 한정 확인했고 복사/덮어쓰기하지 않았다.

| 경로 | 확인한 근거 |
|---|---|
| `dpd-site1/site2.py:119-121` | E3632A `MEAS:VOLT?`, `MEAS:CURR?` |
| `dpd-site1/site2.py:340-349` | N6705C 채널목록 질의, E3631A 명시 terminal measurement 질의 |
| `dpd-site1/site2.py:386-396` | 지정 N6705C 채널 `OUTP? (@n)`, `OUTP OFF,(@n)` 형태 |
| `dpd-site1/psu_panel.py:2624-2632,2670-2682` | 실제 output/write·readback 및 채널별 전류/전압 질의 |
| `dpd-site1/instruments.py:124-148` | SMW WV binary upload, frequency/power/선택/ARB, clock query |
| `dpd-site1/pa_bench_monitor.py:499-515` | SMW frequency/power/RF/path/ARB readback |
| `dpd-site1/instruments.py:1049-1133` | FSW sample length/rate, INIT/REAL32/IQP, raw block 획득 |

최신 N6705C 복구에서는 실제 존재하는 `/home/orca/projects/dpdtest0/site2.py:340-349,386-396`와 `psu_panel.py:2624-2634,2679-2682`를 읽기 전용으로 재확인했다. 이 기존 코드 근거를 공식 매뉴얼 검증이나 실장비 성공으로 표시하지 않는다. 이번 Keysight online help 조회 1회는 HTTP 404였다. 과거 추가 manufacturer driver 문서 `https://rssmw.readthedocs.io/en/latest/MassMemory_Data.html` 조회의 HTTP 403 역시 성공 근거가 아니다. 확인하지 못한 장비 파일 digest query를 추측하여 보내지 않는다.

## SG/SA 실제 session 경로

`SessionSG.setup(drive, request, gate=..., wv_path=..., expected_wv_sha256=...)`는 명시 non-synthetic `SessionExperimentConfig`, 실제 digital peak/RMS 및 SG/PA RMS/peak 한도, 주파수/rate, waveform-average convention 근거, PA 기준면, path gain, uncertainty, calibration 근거를 요구한다. 승인 calibration은 요청의 calibration과 같아야 한다.

로컬 WV의 expected SHA256/구조/크기/rate를 검사하고 decoded IQ와 drive가 **정확히 같은 경우만** 보낸다. 암묵적 재양자화·스케일링·clipping은 없다. 해시 기반 고정 경로로 IEEE definite block을 upload하고 실제 write byte 수, *OPC?, error query를 검사한다. RF가 이미 ON이면 setup을 거부한다. frequency/level/ARB clock/path/ARB ON과 정확 identity를 setup 후 및 preTX에 다시 확인하며 허용 tolerance 내에서도 실제 worst-case 한도를 재계산한다.

장비 파일 자체의 digest를 되읽었다는 주장은 하지 않는다. 결과의 `device_file_digest_readback=False`가 이 한계를 명시한다. 로컬 해시·전송 byte 수·장비 선택 경로/clock/readback 검증과 기기 내부 파일 전바이트 독립 재검증은 다르다. 실제 waveform/RF level convention은 supplied calibration evidence를 요구하며 실장비로 이번에 확인하지 않았다.

`SessionSG.transmit`는 continuous `OUTP1 ON`이지 sample 동기 single-shot trigger가 아니다. enable 성공을 기록한 후 readback이 실패해도 실제 enable count를 없애지 않는다. SG fault/abort는 공유 gate를 중단시키며 다음 enable을 막는다. `close`는 SG RF OFF와 readback만 수행하며 전원 채널을 건드리지 않는다.

`SessionSA`는 정확 allowlist `FSW-43`만 지원한다. 다른 FSW 모델을 prefix로 받아들이지 않는다. explicit `BinFormat('float32','little','IQ')`와 해당 firmware/byte-order/format 근거 및 그 근거에 결합된 승인 없이는 생성되지 않는다. 실제 endian이 확정되지 않은 사용자는 이 조건을 충족한 것이 아니다. 기존 IQ Analyzer 상태 및 명시 설정 readback이 필요하다. 설정 오류는 fail-closed다.

raw block은 #0/불명확 length/절단/추가 bytes/기대 byte 수 불일치를 거부한다. raw receiver-native IQ를 파일로 저장하고 되읽어 검사한다. raw acquisition은 alignment·rate 보간·gain 정규화를 하지 않는다. `record`, `drive`, `dump`, actual drive ID/hash, raw payload hash, receiver identity, acquisition 시작/종료 monotonic time, raw units/rate/format 근거를 반환하므로 fractional adapter가 별도로 받아 처리할 수 있다. capture 중 SG epoch가 바뀌거나 동시 구성/송신이 진행되면 correspondence를 모르는 것으로 거부한다.

실제 session 수신물은 `measured`, 기존 mock echo는 `mock`이다. fake session으로 production 코드를 시험한 결과는 **실제 PA 측정이 아니다.** 테스트 input drive의 `unevaluated` provenance도 임의로 measured로 바꾸지 않았다.

## 실제 실행 검증과 수치

최종 실행 명령은 다음 세 파일만 대상으로 했다.

`.venv/bin/python -m pytest -q tests/test_protection_sessions.py tests/test_instruments.py tests/test_power_monitor.py --basetemp=/home/openclaw/.hermes/cache/scratch/dpd-protection-pytest --junitxml=artifacts/protection_session_pytest.xml`

환경 변수 `DPD_PROTECTION_EVIDENCE`를 아래 evidence JSON으로 지정해 fake session의 실제 command trace와 state를 저장했다. pytest 임시 파일은 지정 scratch 아래에 생성했다.

- **100 passed in 1.46s**, JUnit: tests=100 / failures=0 / errors=0 / skipped=0.
- 각 E3632A를 독립 trip시켜 두 경우 모두 최초 trip 원사유 보존, OFF 1회, readback 확인, 반복 poll에서 재OFF 0회, CH1 설정·ON 0회를 확인했다.
- 당시 N6705C fixture의 OFF 순서: `*IDN?` → `OUTP OFF,(@3)` → `*IDN?` → `OUTP? (@3)`. 최신 literal N6705C 경로도 같은 제한 명령을 사용하되 새 표적 실행은 `N6705C_CORRECTION.ko.md`에 별도로 기록한다. 과거 100 passing과 이번 67 passing을 합산하지 않는다.
- OFF write 실패, readback 통신실패, target identity 불일치, stuck-ON readback 모두 latch 유지 및 reset 거부를 확인했다.
- prearm identity/NaN/통신실패와 한도·교정 누락에서 송신 0. arm 후 단위/stale/future/NaN/통신/identity 오류는 latch되어 정상값으로 돌아와도 다음 송신을 허용하지 않았다.
- fake clock 1.01s 경과와 max_age 1s의 stale을 차단했다. production 센서 질의 중 fake clock 2s 경과도 max_age 1s를 넘겨 UNKNOWN/arm 거부, 제어 0회였다.
- 실제 짧은 thread 시작·trip·join 총 **0.002854284000932239s**였다. event wait 1s, join 1s, assertion 상한 1.5s, 정책 poll interval 0.1s였다. 이는 fixture 처리시간이며 실제 장비 차단시간이 아니다.
- 실제 SA I/O를 event로 막아 둔 동안 독립 guard의 OFF까지 **0.0013774380058748648s**, wait 상한 1s였다. analyzer release 전에 CH3 OFF가 확인되었고 미완료 capture dump는 생성되지 않았다. 이전 enable 1회 이후 추가 enable은 0회였다.
- 0.025s 의도적 센서 지연과 0.01s response budget에서 monitor 측정 **0.025583560011000372s**, budget_exceeded=true 및 latch/차단을 확인했다.
- stop/readback race 및 callback 재진입에서 mock TX=0이었다. receiver lock을 장시간 쥐고 power polling을 막는 구조가 아님을 별도로 확인했다.
- production SMW fake transport가 실제 binary block을 파싱하고 샘플 수·clock·payload SHA256을 검사했다. setup/query/preTX/RF enable/확인과 FSW raw binblock/dump/readback 경로를 실제 실행했다. 다음 E3632A trip 뒤 enable count는 기존 1에서 증가하지 않았다.

## ILC worker와 합의한 연결 및 승인 경계

ILC worker terminal `term_0fdbd29e-3b34-40e5-bc8a-7c468823f5a8`에 public check/require_clear 계약, arm 조건, 원사유/OFF 상태 필드, mock fixture 사용법을 직접 답신했다. 해당 worker는 `ilc.py:163-168`에서 protection check를 호출하고 `:257`, `:297`, `:356`의 pre-transmit/post-measurement/pre-update 경계에 연결했다. `ilc_closed_loop.py:28-42`는 public `require_clear()`로 wrap하고 `:61` 이후 실제 run_ilc/MockSG/raw capture 시나리오를 구성한다.

그 worker의 13 passing fractional 테스트는 보호 연결 전 결과이며 보호 end-to-end 증거가 아니라는 회신을 보존한다. healthy / iteration 중 trip → next TX 0, notebook/최종 package는 **item21 명시 재개 승인 후 소유 worker/coordinator가 수행할 남은 검증**이다. 이 보고서에서는 대신 실행하지 않았고 해당 파일을 수정하지 않았다.

## 파일 SHA256

검증 산출물과 최종 소스 hash다. 기존 두 모듈은 테스트 후 상단 docstring 정정만 반영한 최종 hash이며 실행 로직은 테스트한 것과 같다.

| 파일 | SHA256 |
|---|---|
| `instruments.py` | `5cee73c49d37b6e859bb9579ff2e4a14e22a715819d98a4d9bc857a9dca153c1` |
| `power_monitor.py` | `e624856fe915042804a99572d7caedd0746fe45f2b8081069a28cf89169f31f7` |
| `protection.py` | `5a70f6d05250f76e87e07e8aa3258ad64970829488a6135dbc07306a5eec8f1a` |
| `hardware_sessions.py` | `4dedae12ed2eadeed456bc14c082cb21ca24e40270461a7edf06d9277508afc4` |
| `rf_sessions.py` | `a34d966e79774d05d65c3943584a8de66ce87b2aed7ede38f61da8956053f0ad` |
| `tests/test_protection_sessions.py` | `a3a3f790de5fd4ba6c3b96566d97e3a710fc0af5db1b8e29cdf414dab6d6c96c` |
| `artifacts/protection_session_verification.json` | `e96f7b9df96b5da1aea200bf9baa9b6ef47c4c5c63b3d71a7a83e5f175581db2` |
| `artifacts/protection_session_pytest.xml` | `1accd71ee9ac9cbc3188398167453bbd07823bf50a3cceca09ceb9bd88083844` |

## 운용 한계

이것은 실제 운용에 사용할 **소프트웨어 감시/차단/송신 interlock 프로그램**이며 hardware OCP/E-stop/독립 RF interlock의 대체품이나 하드웨어 보호 보장이 아니다. 실제 응답 예산은 지정된 VISA timeout, 순차 질의 지연, Python/OS scheduling, 이미 시작한 I/O 및 장비 반응에 의존한다. 전원 정책은 최악 24회 serial I/O timeout을 response budget 안에 요구하지만 실제 하드 실시간을 보장하지 않는다. 사용자 제공 세션의 독점 소유가 필요하며 다른 프로그램이 같은 장비를 병행 변경하는 상황을 안전하다고 가정하지 않는다.

프로세스 재시작을 통한 자동 복구는 제공하지 않는다. 새로운 객체도 unarmed이며 SG setup은 초기 RF OFF를 요구한다. 최신 지정은 N6705C CH3다. 실제 주소/serial/firmware, 실제 한도, path/convention/교정, binary format, exclusive bounded session 및 별도 사용자 운전승인을 확인하기 전에는 실장비 운전을 하면 안 된다. 이번 보고서에는 그러한 실제 확인이나 실장비 시험 성공을 포함하지 않는다.
