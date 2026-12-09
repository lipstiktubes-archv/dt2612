# SG/SA·전원 mock 계약 구현 및 실제 실행 보고

> 최신 사용자 정정: 전원은 literal **N6705C CH3**다(Item21 e780). 이 문서는 초기 mock 단계의 역사적 기록이며 아래 N6750C 표기/가상 값은 당시 증거다. 현재 restricted SCPI·표적 검증·개정 ZIP은 `N6705C_CORRECTION.ko.md`를 우선하며 실제 identity/한도/교정·물리 운전은 미검증이다.

## 완료 범위 / 실행 환경

대상은 `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 원문 `/home/openclaw/.orca/bots/bot-7/dpd-project-brief.md`의 11–14행, 기존 `ExperimentConfig`·`DigitalLimits`·BIN API, `IQRecord`, `metrics.aclr`, 신규 waveform I/O API, 실제 pyproject/lock 및 ILC 독립 회귀의 mutation/stop-latch 사례를 먼저 읽었다.

**구현한 것은 실행 가능한 상태형 mock이다. 실제 SMW-200A/FSW/전원 transport는 미구현·전부 disabled다.** 외부 세션, 실제 주소 연결, SCPI 추측, RF/전원 작동은 없다. 사용자 표기 **R&S SMW-200A / FSW / N6750C CH1·CH3**를 유지했고 N6705C 등으로 바꾸지 않았다.

변경 범위:

- 신규 `instruments.py`, `power_monitor.py`.
- 신규 `tests/test_instruments.py`, `tests/test_power_monitor.py`.
- 본 보고서, `artifacts/instruments/`의 시험·CLI·재읽기 증거.
- **이미 설치된 SciPy 1.18.1의 재현 pin만** pyproject 및 기존 flat requirements lock에 추가.

comparison.py/comparison.ipynb/README, 다른 model/ILC/production에는 손대지 않았다. 추가 설치·시스템 변경·전체 suite·기존 notebook·모델 학습·성능 sweep·네트워크/PDF·git·추가 worker는 실행하지 않았다.

## 실제 검증 결과

- 구현 전 failure-first 전용 tests: 모듈 미존재 collection RED 2건, `red.txt`.
- 최초 구현 전용 검사: **44 passed in 0.40s**, `green.txt/xml`.
- 추가 작은 실패 회귀: sensor 누락과 NaN clock이 이전 CLEAR를 유지하는 두 사례를 먼저 RED로 재현, `red-hardening.txt`; sensor 집합 검증 및 시간 오류 UNKNOWN 처리를 수정했다.
- **최종 신규 대상만 1회: 55 passed in 0.47s**, `final.txt/xml`.
- 새 mock CLI **1회 실제 실행**, exit 0. 성공 TX/SA dump와 각 E3632A 단독 trip, OFF 확인 실패, 중복 poll, 수동 reset, UNKNOWN sensor를 JSON과 로그로 저장했다.
- 저장된 정확한 JSON/BIN을 별도 stdlib 검사 스크립트로 읽었다. `struct.pack` 기준의 **64 bytes가 정확히 일치**하고 dump hash/형식/샘플/rate/drive 대응/known-answer power·ACLR 및 trip별 TX 0회를 확인했다.

최종 명령:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_instruments.py tests/test_power_monitor.py -q --basetemp=artifacts/instruments/final-tests --junitxml=artifacts/instruments/final.xml`

실제 CLI:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python instruments.py --output artifacts/instruments/cli-run`

독립 저장물 재읽기:

`.venv/bin/python artifacts/instruments/verify_saved.py`

CLI는 기존 디렉터리를 덮어쓰지 않는다. 재실행할 때는 다른 명시 output 경로가 필요하다. 이번 task에서 CLI를 반복 실행하지 않았다.

## 독립 API와 상태 전이

- `instruments.py:47` `SGRequest`: 설정·한도·기준면·교정/관례 근거·tolerance를 명시.
- `instruments.py:66` `power_budget`: 순수 계산/검증; 전원 조회·설정 부작용 없음.
- `instruments.py:171` `MockSG`: canonical 요청/drive snapshot, readback fault fixture, TX count, trace를 유지.
- `instruments.py:263` `setup_sg`: 독립 함수; 실제 transport/subclass callback 대신 concrete mock만 수용.
- `instruments.py:270,298,351` `SARequest`, `MockSA`, 독립 `setup_sa`.
- `power_monitor.py:44,162` `PowerPolicy`, `PowerMonitor`.
- `power_monitor.py:291` `query`: **조회만** 하고 정책 평가/전원 제어를 하지 않는다.
- `power_monitor.py:282` `poll`: 읽기 검증과 명시 정책 평가; 유효 과전류에 한하여 허용한 mock OFF 예외를 실행한다.
- `power_monitor.py:309,318` `stop`, `manual_reset`: 정지 latch와 별도 수동 reset 진입점.

SG 순서는 **request 검증 → power gate 확인 → configure → readback 검증 → ready → TX 직전 새 power poll → waveform/hash·readback·budget 재검증 → mock_tx**다. 요청 단계 실패 시 configure/TX는 모두 0회다. TX 시도 중 실패하면 SG ready가 무효화되어 명시 setup 전에는 다시 보낼 수 없다.

실제 성공 trace는 `request, configure, readback, ready, pretx, readback, mock_tx`다. setup_sa에는 SG/전원 monitor 인자가 없고 전원 poll이나 제어 부작용이 없다. setup_sg/TX는 의도적으로 shared PowerGate를 확인하며, 이때 `poll`은 유효 과전류의 허용 OFF 예외만 실행할 수 있다. side-effect-free 조회만 원하면 `query`를 호출한다.

## SG RMS/peak·PAPR·기준면 계산 계약

### 의미와 fail-closed 조건

`waveform_average_power_dbm`은 **이 exact waveform의 평균 전력을 SG RF 기준면의 dBm으로 지정한다는 mock 계약**이다. nonempty `convention_evidence`, `calibration_evidence`, PA reference-plane 이름을 필수로 받는다. 실제 SMW level 메뉴의 의미를 공식 검증했다는 주장은 **하지 않으며**, audit의 `actual_SMW_convention_verified=false`다. 이 mock용 문자열 근거를 실제 교정 증명으로 승격하지 않는다.

다음 중 하나라도 없거나 잘못되면 송신을 차단한다.

- digital complex-envelope peak/RMS 한도, 명시 `digital_envelope` units.
- SG RMS/peak 및 PA RMS/peak 최대 dBm 한도.
- waveform-average RMS 관례와 근거.
- PA 기준면, 순 path gain dB, 교정 근거.
- finite/nonnegative uncertainty dB 및 readback tolerance.
- 정확한 samples/rate, mock identity/session, 전원 정책/identity/신선도.

RF volts/watts를 `DigitalLimits`와 혼동하지 않는다. raw IQ를 RMS 맞추기, clipping, normalization, resampling 또는 gain fitting하지 않는다. zero waveform은 RMS-level/PAPR 대응이 정의되지 않아 차단한다. IQRecord는 mock drive·full valid interval·identity-v1·no normalization만 실행한다.

### 수식

`peak=max|x|`, `rms=sqrt(mean|x|²)`; 기존 stable `check_limits`를 재사용한다.

- `PAPR_dB = 20 log10(peak/rms) = 10 log10(peak²/mean|x|²)`.
- 양의 `path_gain_db`는 PA 입력의 전력을 높이는 순 이득이다. 감쇠는 음수다.
- `PA_RMS_worst_dBm = SG_RMS_dBm + path_gain_db + uncertainty_db`.
- `PA_peak_worst_dBm = PA_RMS_worst_dBm + PAPR_dB`.
- SG에도 보수적으로 같은 combined uncertainty bound를 적용하여 `SG_RMS+uncertainty`, `SG_RMS+PAPR+uncertainty`를 각 한도와 비교한다.

uncertainty는 SG level/path를 합친 **명시 additive worst-case power bound**다. RMS와 peak 계산에서 중복해서 더하지 않는다. 이는 확률적 신뢰구간 추정기가 아니다. peak는 **complex-envelope peak power**이며 RF carrier 순간 전압 peak나 실제 crest-factor headroom을 확인했다는 뜻이 아니다.

Readback level tolerance는 한도 초과 여유가 아니다. actual readback 값으로 budget을 다시 계산한다. `.01 dB` 이내의 readback 변화라도 PA RMS 한도를 넘으면 TX 0회인 회귀를 포함했다. rate는 명시 절대 tolerance, frequency/hash/session/model/address/sample count는 exact-match다.

### 실제 known-answer

CLI의 독립 합성 drive는 `[1, 0, j, 0]`, 4 samples @ 4000 Hz다. **가상의** 요청/교정값은 SG -20 dBm, 순 path gain +10 dB, uncertainty +1 dB다.

- digital peak **1.0**, RMS **0.7071067811865476**.
- PAPR **3.0102999566398116 dB**; 별도 `10log10(2)` 계산 **3.010299956639812 dB**와 일치.
- SG nominal envelope peak **-16.989700043360187 dBm**.
- SG worst RMS/peak **-19.0 / -15.989700043360187 dBm**.
- PA worst RMS/peak **-9.0 / -5.989700043360188 dBm**.
- waveform+metadata SHA256 **`976d091f3190c153071934a604e8e8b788fc6f42a1bc63b1304333c3f3281815`**.

위 숫자는 계산 검증용 mock fixture다. 실제 PA operating limit 또는 실제 송신 출력으로 사용하면 안 된다.

## 설정·공유 상태·mutation·중단 gate

Canonical drive는 입력 IQRecord의 own-copy이며 외부에 넘기는 acquisition drive도 다시 copy한다. 해시는 raw IQ dtype/bytes와 record metadata를 포함한다. 요청/정책은 deepcopy하고 readback/trace/power snapshot/query는 detached copy다. caller가 원본 배열의 writable flag를 다시 켜거나 반환 snapshot을 수정해도 canonical 설정·실제 송신 snapshot은 바뀌지 않는다.

제어 진입은 session 및 monitor의 non-reentrant lock을 거친다. SG의 PowerGate lock은 새 poll부터 trigger count commit까지 유지되며 그 사이 **외부 clock/stop/measurement callback을 호출하지 않는다**. 이번 API에는 arbitrary 외부 callback을 허용하지 않고 concrete stateful mocks를 사용한다. 동시/재진입을 조용히 허용하지 않고 명시 거부한다. 실제 검사는 reentry 거부, 반환 dictionary/record mutation, 원래 drive mutation, 변경된 waveform/session/settings, shared stop/trip 차단을 포함한다.

`stop(reason,now=...)`는 공유 monitor의 persistent in-process latch를 세우며 최초 사유를 보존한다. 이후 SG setup/TX는 차단되고 원래 허용 예외가 없는 새 전원 제어는 하지 않는다. reset은 자동이 아니라 별도 API다. SG 예외는 arming을 해제한다. 이 설계는 같은 프로세스의 API 계약이지 임의 Python monkeypatch/메모리 공격을 막는 보안 sandbox가 아니다. 실행 중인 외부 장비 I/O를 선점 중단하는 기능도 없다.

Latch는 **메모리 내 객체 수명** 동안만 유지된다. 새 프로세스/새 monitor는 기존 latch를 자동 복구하지 않는다. power gate가 clear가 되어도 전원이 ON으로 복구되는 경로는 없다. 정지·OFF 후 실제 RF 복구 절차는 구현하지 않았다.

## SA ACLR·실제 BIN dump/readback

SA는 SG의 **이미 성공한 mock TX snapshot**만 echo한다. 아직 TX하지 않았거나 SA settings readback이 다르거나 rate/길이가 다르면 획득/dump를 거부한다. zero-fill, rate 변환, PA 비선형 성능 생성은 없다.

`waveform_io.write_bin/read_bin`이 기존 BIN API를 재사용하여 실제 파일을 저장·재읽는다. 명시 dtype/endian/interleave의 예상 quantized IQ와 재읽기를 array-equal 검사한 뒤, **실제 dump를 나타내는** mock observed IQRecord를 만든다. 해당 drive ID, waveform/capture/OP IDs, samples/rate, BIN format, source path, drive hash, mock provenance가 대응된다. float32를 명시하면 그것은 포맷 quantization이며, metrics는 숨은 원본 대신 재읽은 dump IQ를 사용한다.

ACLR은 기존 `metrics.aclr`에 직접 연결된다. source는 **`fft_periodogram_not_FSW` / mock**이고, 정의는 측별 `10log10(Pmain/Padjacent)`, 명시 half-open band의 FFT-bin-center 전체 bin 적분이다. 절대 RF power 또는 FSW 실측값으로 표시하지 않는다. 미관측 band/zero power는 기존 metrics의 unevaluated 정책을 따른다.

이번 실제 dump:

- `/home/orca/projects/dpd-comparison/artifacts/instruments/cli-run/capture.bin`.
- 4 samples, 4000 Hz, **float64 / big endian / QI**, **64 bytes**.
- 대응 drive `demo-drive`, readback IQ는 정확히 `[1,0,j,0]`.
- SHA256 **`0ba9ed99ad1ef650a1db50f431645132d70275b0f08b13df2d5bb108c5443a82`**.
- 관측대역 `[-2000,2000)` Hz, main `[-500,500)`, left `[-1500,-500)`, right `[500,1500)`; center axis 0 Hz, nfft=4, rectangular window.
- main 및 각 adjacent 적분 digital power **0.12500000000000003**, 좌/우 ACLR 각각 **0.0 dB**.

이 4점 known-answer의 낮은 ACLR은 의도한 산술/대역 계약 검사다. DPD/PA/RF 품질 실험이 아니다. BIN과 JSON은 실제 저장 경로를 재읽어 독립 `struct.pack('>dd',Q,I)` bytes와 비교했다.

## 전원 monitoring과 유일한 제어 예외

### 필수 설정과 보존한 표기

PowerPolicy에는 서로 다른 5대의 config ID/model label/role/mock identity/address를 모두 명시해야 한다.

| Mock config ID | 보존 모델 표기 / 역할 |
|---|---|
| E3631A-Driver | E3631A / Driver Amp |
| E3631A-Peaking | E3631A / Peaking Amp |
| E3632A-25V | E3632A / 사용자 45V 전원 구성의 가상 식별자 |
| E3632A-20V | E3632A / 사용자 45V 전원 구성의 가상 식별자 |
| N6750C | 사용자 표기 그대로 / CH1 Carrier Amp, CH3 외부 drive Amp |

원문 25V+20V 구성은 역할 표기로만 기록한다. 실제 배선/직렬 연결과 각 장비의 출력 설정을 확인하거나 설정하지 않았다. fixture sensor voltage 5V 역시 mock 측정값일 뿐 전원 설정 명령이 아니다.

각 E3632A의 current threshold/단위/comparator, max sample age, poll interval, response budget, sensor-failure policy와 model-confirmation 설명이 필수다. 이 초기 단계의 transport는 mock이었다. **최신 지정 모델/채널은 N6705C CH3**이며 실제 주소/옵션/firmware·threshold·response time 검증과는 구분한다. 현 session 경로는 exact IDN/resource와 유한 timeout의 caller-owned VISA session에서 제한된 SCPI만 허용한다.

### 평가·허용목록·UNKNOWN

현재 실행 가능한 자동 action은 오직 **유효한 E3632A-25V 또는 E3632A-20V current가 그 장비의 명시 `>`/`>=` ampere threshold를 넘으면 N6750C CH3 OFF**다. transport의 OFF 진입도 bound monitor authorization과 actuator identity를 재검사한다. 별도 caller가 OFF helper를 직접 호출해 gate를 우회하는 것은 거부한다.

CH1/다른 채널 제어, voltage/current 설정, ON, 자동 복구 API는 없다. `query`는 read-only다. raw query 결과가 overcurrent여도 자체로 OFF하지 않는다.

센서 6개(E3631A 두 대, E3632A 두 대, N6750C CH1/CH3)의 정확한 존재, identity, A/V units, finite 값 및 timestamp를 검사한다. stale/future/NaN/통신 실패/단위 오류/센서 누락은 **UNKNOWN, SG 전송 차단, 새 자동 제어 없음**이다. valid한 E3632A 과전류가 동시에 확인된 경우만 기존 허용 OFF가 실행될 수 있고, 관련 없는 센서 오류가 그 이미 허용된 trip authority를 없애지는 않는다. 그때도 actuator identity 오류는 OFF를 막는다.

UNKNOWN은 fresh healthy poll로 해소할 수 있지만 **TRIPPED latch는 poll로 해소되지 않는다**. 최초 사유·trip time을 유지하고 후속 poll은 센서와 오류/poll count를 갱신할 뿐 OFF를 반복하지 않는다.

### OFF 확인·실패·수동 reset

첫 trip에서 OFF attempt count/time을 기록하고 CH3 OFF 상태를 다시 읽어 확인한다. write 실패/readback 실패/identity 불일치는 off_verified=false와 오류를 남긴 채 latch를 유지한다. 자동 retry는 없다. 따라서 OFF 실패를 성공처럼 숨기거나 중복 poll마다 전원 명령을 반복하지 않는다.

`manual_reset(operator,reason,now)`에는 명시 operator/reason, fresh healthy readings, 기존 latch가 필요하다. 과전류가 남거나 센서 오류/미확인 OFF가 있으면 거부한다. 성공 시 원래 reason/trip/OFF attempts/poll count와 operator/reason/reset time을 history에 보존한다. reset은 **ON하지 않는다**. operator 문자열은 소프트웨어 audit 필드이지 실제 사용자 인증/실장비 복구 승인이 아니다.

실제 CLI 증거:

- 각 E3632A 단독 3A > 가상 2A threshold: **각 SG TX 0회**, CH3 OFF 각 1회, readback 확인 true, trip/attempt/confirm logical time **0.1s**.
- OFF readback failure: **2 polls / 1 OFF attempt**, off_verified=false, reason과 latch 유지.
- 정상 OFF 후 중복 2 polls / 1 attempt, current를 mock healthy로 돌린 뒤 별도 `mock-human` reset 성공; 기존 reason/history 유지.
- E3631A current units `mA`: UNKNOWN, control trace 빈 배열.
- tests에서는 CH1 상태가 바뀌지 않음, OFF identity/write/readback 각 실패, sensor error 상태의 reset 거부, stop 최초 사유 보존도 검사했다.

가상 시간 policy는 max age **1s**, poll interval **0.1s**, response budget **0.2s**다. 이 값들은 **사용자 승인된 실제 임계/시간이 아니다**. 자동 polling daemon이나 실시간 response guarantee는 구현하지 않았다. 호출자가 명시 logical monotonic time으로 poll하며 OFF/확인 시간도 그 논리 시간이다. 실제 command latency/전원 차단 시간/하드웨어 보호를 측정하거나 보장하지 않는다.

## 실장비 적용 전 반드시 확인할 사항

| 대상 | 아직 미확정 / 실장비 실행 차단 이유 |
|---|---|
| SMW-200A | 정확 model spelling/options/firmware/address, waveform-average level 의미와 crest-factor/headroom, 실제 readback/trigger/abort 명령 공식 검증 |
| SG/PA 안전 | 실제 SG·PA peak/RMS 한도, 기준면, digital→RF 매핑, calibrated net path gain, uncertainty bound, tolerance, 실제 동작점 |
| FSW | 정확 model/options/firmware/address, ACLR side/band/filter/RBW·측정 정의, capture bandwidth/rate/format/trigger/drive 동기 대응 |
| E3631A 두 대 | 실제 identities/addresses, Driver/Peaking 연결, sensor ranges/units/timeouts |
| E3632A 두 대 | 실제 구성/배선, 각 current threshold(A), comparator, polling/response budget, failure policy 사용자 확정 |
| N6750C CH3 확정 지정 | 다른 모델 재확인/치환 없음; physical identity/firmware/address와 N6750C 전용 protocol·bounded backend 및 CH3 OFF readback 검증은 별도 운전 조건 |
| 전체 보호 | 실장비 제어 별도 승인, 하드웨어 interlock, process crash/재시작 latch 복구, 실제 차단 latency·보호 시험 |

`DisabledRealTransport`는 생성 즉시 NotImplementedError다. 다른 real 주소를 mock session에 넣어도 거부한다. 이 task의 예외 OFF도 **실장비 실행 권한은 없고 mock에서만 동작**한다.

## SciPy 재현 pin

실제 venv에서 SciPy **1.18.1**, NumPy **2.5.5**를 확인했다. SciPy의 installed metadata 요구 NumPy 범위는 `>=2.0.0,<2.8`로 현재 pin과 맞는다. `pyproject.toml` dependencies에 `scipy==1.18.1`, 기존 flat `requirements.lock.txt`에 같은 한 줄만 추가했다. 새 resolver/설치/lock 전체 갱신은 하지 않았다. 독립 saved-artifact 검증도 installed version과 두 pin을 확인했다.

## 실제 산출물과 후보 SHA256

기준 디렉터리: `/home/orca/projects/dpd-comparison/artifacts/instruments/`.

- `red.txt`, `green.txt/xml`, `red-hardening.txt`, **`final.txt/xml`**.
- **`cli.stdout.txt`**, **`cli-run/verification.json`**, **`cli-run/capture.bin`**.
- `verify_saved.py`, **`saved-readback.txt`**.
- `candidate.sha256`, `evidence.sha256`.

후보 source/config hashes:

| 파일 | SHA256 |
|---|---|
| instruments.py | `59ec17e03d2b427e9997b3d934499a130f7d31694f7ab14e281e1273ac63f5da` |
| power_monitor.py | `ec3ecf9e09007c935bf2c22705d110e20220788a9d9d14b3c657a96ef5a86cec` |
| tests/test_instruments.py | `49b03d94d9ad48b87de89f1bf4f55b1923689f0b81c718cfaf4bdb2b2483b794` |
| tests/test_power_monitor.py | `29526630b0297917fb7f922a9e828176edb78421926cd2591c7cfeda7507c72c` |
| pyproject.toml | `567370685120066d7a127f00c9165028d1ae3888edc7883fac8d467f33b4c0c2` |
| requirements.lock.txt | `b5926b57d79ff6d210192f3500faa14fd50268221d383d75432c163722c0ef76` |

이번 보존 JSON hash는 `e86a18326305b1319437c69d71ee6a1b716f1db60993188c7ad99c7da3983fc7`다. 경로 등이 포함된 이번 실제 산출물의 식별자이며 다른 출력 경로의 JSON byte identity를 약속하지 않는다.

**완료:** 상태형 mock setup/readback/pre-TX gate, 순수 power budget, 실제 BIN dump/readback와 기존 ACLR 연결, monitoring·CH3-only OFF·실패/UNKNOWN·latch/manual reset, 전용 회귀와 실제 CLI 증거 및 SciPy 재현 pin. **미완료로 남기는 것:** 실장비 transports/SCPI·실제 한도와 교정·확정 모델/주소·하드웨어 protection/response 보장. 이 구분을 넘는 실제 운전은 이번 구현의 기능이나 승인 범위가 아니다.
