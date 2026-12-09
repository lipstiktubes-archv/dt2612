# Fractional ILC·보호 interlock 최종 통합 보고

> 최신 모델 정정: 사용자 확정은 **N6705C CH3**다(Item21 e780). 현 SCPI/gate 접점의 새 fake-session 표적 결과는 67 passed / 22 deselected이며 `N6705C_CORRECTION.ko.md`와 `dist/n6705c-correction-r1/` 납품본을 우선한다. 아래 48 ILC·10종 fit/apply·11개 보호 E2E·Notebook은 **정정 전 저장 증거를 재사용**한 것이며 이번 재실행 결과가 아니다. phase/I/O 증거도 새 실험으로 재표시하지 않는다.

## 실제 결과와 평가 한계

- 기본 `comparison.ipynb`는 **fractional이 켜진 기존 standalone ILC 엔진**을 호출한다. 독립 PA-bypass calibration의 동결 plan을 각 새 raw acquisition에 적용한 뒤 원 TX index의 실제 common support에서 오차와 업데이트를 계산한다.
- 8개 독립 파형이 각각 6회, 총 **48회** 실제 raw acquisition/정렬/오차 계산으로 수렴했다. 첫 IPC에서 생성한 이 teacher와 네 family의 실제 fit state를 복구 IPC에서 검증하여 재사용했다. **복구의 재ILC·재fit은 0**이다.
- 10종 모두 fit/apply되며 같은 분할 및 실제 common index에서 drive-reference 점수를 얻는다. 정식 fractional PA 평가는 **9종 평가 / x 1종 `unsupported_band`**다. x의 hard routing 출력이 기존 .30 cycles/sample 대역 gate를 위반한다. x의 PA NMSE는 `None`이고 raw IQ·원인·prediction을 남겼다. 대역 gate 완화, 자동 필터, clipping, target-error gain fitting, identity bypass를 하지 않았다.
- 최종 비교 raw capture는 22회(10종+ILC × test 2파형), 그중 x 2회는 정식 PA metric 제외다. 주 비교 ledger는 **48+22=70개**이며 최초 실패 단계의 평가 22회는 `recovery.prior_evaluation_attempts`로 별도 계상한다. 보호 E2E의 acquisition/TX는 별도 ledger다. 예전 identity ILC 88회를 새 결과로 사용하지 않았다.
- 보호 full closed-loop 11개 시나리오를 **동일 `comparison.run()` 진입점**에서 실제 실행했다. 아래 보호 결과는 후처리 계산이 아닌 해당 ILC 경계의 차단 결과다.

## 구현/API와 물리적 의미

- `ilc.py:107`: `run_ilc(..., observation_adapter=..., protection_gate=...)`. legacy identity/full-valid 기본 callback 형식도 유지한다. formal fractional 경로의 measurement callback은 `RawAcquisition`을 반환하고 update callback은 공통 support의 target/drive/aligned-output snapshot을 받아 **그 길이의 업데이트만** 반환한다. 엔진이 원 index에 scatter하고 외부 drive는 이전 값을 유지한다.
- `ilc_observation.py:21`: frozen `RawAcquisition(record, time_origin_samples)`. index 0의 원점을 **정수 TX samples**로 명시한다. `from_file(metadata_path, time_origin_samples=...)`는 기존 float64 little-endian IQ BIN+IQRecord JSON을 읽는다. 추측한 rate/단위/파일 형식이나 암묵적 resampling은 없다.
- `ilc_observation.py:50`: `FrozenObservationAdapter(plan, expected_sha256=...)`. plan은 `AlignmentManifest`이고 calibration/train basis만 허용한다. SHA256은 canonical sorted JSON manifest에 대해 계산한다. 각 raw acquisition의 rate/units/plane/target gain/원 drive ID/capture group/trajectory와 이중 보정 여부를 검증한다.
- TX=512, RX=480, RX index0의 원점=9 TX samples. positive delay=.25 samples이며 `y(n+lag)=g_path*PA(u(n))` 부호다. main calibration의 측정경로 gain=1.3+.2j, PA gain=.8+.1j, PA 비선형=.03|u|²u를 분리했다. PA gain/비선형은 path calibration에서 제거하지 않는다.
- 65-tap Kaiser sinc의 양쪽 32개 **실제 RX context**를 보존한다. 첫 capture의 원 reference interval이 고정 수렴/선택 scope가 되고, 후속 support가 줄어들면 오류·latch로 차단한다. support가 늘어도 선택 scope를 바꾸지 않는다. NaN, 0-padding, circular roll, record relabel로 없는 관측을 채우지 않는다.
- raw IQ, aligned IQ, target/drive correspondence, 원 acquisition ID, plan/hash/단위/기준면/delay/gain/원 index mask/제외 이유/업데이트 정책을 별도 BIN+JSON·events에 저장한다. unobserved candidate는 teacher가 될 수 없다. 실제 teacher adapter는 관측 완료 selected drive의 **공통 valid interval만** 학습 supervision으로 제공한다.
- mock measurement는 correction FIR와 독립적인 continuous finite-cardinal-sine 함수 `u(t)=Σ_actual_TX u[k] sinc(t-k)`를 실수 t에서 직접 평가한 뒤 PA와 analytic delay/gain을 적용한다. 주기 확장/FFT shift/동일 보정 FIR로 만든 가짜 정답이 아니다. 실제 사용자 callback은 이 toy 함수를 사용하지 않고 자신의 raw IQ/metadata/origin을 반환한다.
- fixed path plan은 독립 PA-bypass analytic pilot에서만 얻는다. 매반복/validation/test에 gain/phase/delay를 재추정하지 않는다. 실제 사용자는 독립 calibration/train 자료에서 얻은 frozen plan을 제공해야 한다. current mock pilot 원 IQ는 별도 파일로 보존하지 않았으며 manifest/source와 deterministic generator가 출처다; 실측 calibration을 했다는 의미가 아니다.

## 실제 보호 경계 및 결과

`ilc_closed_loop.py:29`는 public `ProtectionGate.check(stage, drive_id, acquisition_id)`에 immutable ID만 전달하고 반환 decision/state를 detached JSON으로 저장한다. 실제 poll→전류 판정→지정 CH3 OFF/readback은 protection worker의 public gate/monitor 구현이 담당한다. 엔진은 pre_transmit/post_measurement/pre_update에서 확인하고 stop/latch를 gate에 전달한다. SG도 **같은 gate**로 setup/readback/TX를 보호한다. 외부 callback에는 engine 내부 IQ/state를 주지 않는다.

| 시나리오 | 실제 SG TX/새 capture | 결과 |
|---|---:|---|
| healthy | 6 / 6 | fractional correction→오차→5회 update 후 수렴 |
| E3632A-25V trip | 1 / 1 | 원 전류 trip 이유 유지, CH3 OFF 1회/readback 성공, 다음 TX/measure 0 |
| E3632A-20V trip | 1 / 1 | 해당 공급기 원인 유지, CH3 OFF 1회/readback 성공, 다음 TX/measure 0 |
| UNKNOWN | 1 / 1 | 센서 원인으로 post-measurement 차단, 다음 TX/measure 0 |
| stale | 0 / 0 | pre-transmit 차단 |
| OFF readback 실패 | 1 / 1 | trip 및 별도 off_error 보존, 미확인 OFF로 재개하지 않음 |
| user stop | 1 / 1 | post-measurement 차단, teacher 없음, 다음 TX/measure 0 |
| digital limits 누락 | 0 / 0 | 실제 ILC digital gate에서 callback 이전 차단 |
| RF power limit 누락 | 0 / 0 | 실제 SGRequest의 None 한도 사전 검증 후 pre-transmit 차단 |
| pre-update trip | 1 / 1 | update 0, 실제 관측된 drive만 선택, 다음 TX/measure 0 |
| update 중 trip | 1 / 1 | update 1, 미관측 후보 제외, 다음 TX/measure 0 |

이 값들은 가상 센서/한계이며 hardware OCP/E-stop 대체나 hard real-time 보장이 아니다. 보호 production session adapter의 독립 검증 100개 결과와 실장비 확인 경계는 `PROTECTION_SESSION_REPORT.ko.md`를 참조한다.

## 실패와 복구를 구분한 증거

1. 최초 fresh IPC는 새 fractional ILC/fit/evaluation을 실제 실행했다. `b699198badef4841a3f83e94f899ca51`에 원 결과를 보존했다. safe healthy fixture가 SG의 `digital_envelope` 단위 계약을 위반해 TX 전에 실패했고, x의 unsupported-band도 발견했다. 당시 in-memory wrapper timing/첫 비교 source SHA는 저장되지 않아 만들어내지 않았다. 실패한 x raw capture도 최초 시도에서는 파일 저장 전에 gate가 실패했다; 최종 복구에서는 raw를 먼저 저장해 보존한다.
2. fixture를 처음부터 digital-envelope analytic waveform으로 정의하고 **그 단위의 별도 독립 calibration**을 얻었다. 원 사용자/ILC raw IQ의 units를 덮어써 SG gate를 우회하지 않았다.
3. 복구 fresh IPC 1회는 원 48회 ILC journal, native state/config/split/target SHA/actual raw PA를 검증했다. 원 teacher/fit 반복 없이 정식 평가 capture 22회와 보호 11개 E2E를 실행했다. 완료 경로는 `artifacts/comparison/runs/b0582edc0ead464c83b2d957fe0f3f46`이다.
4. 실행 Notebook: `artifacts/comparison/comparison.fractional.recovered.ipynb`, fresh Unix IPC kernel의 code cell 4개 완료. plan/state/metadata/264개 ILC BIN 및 정식 common mask·raw/align correspondence를 실제 다시 읽었다. 주 plan hash는 `193cf2011a2787099cb0172a66d77c16e3e0d4bf11cf21fbe2648dcddad9f7ab`이다.
5. 먼저 작성한 fractional 실패 회귀 13개는 수정 후 통과했고 승인 재개 시 재사용했다. 최종 identity/safety/latch/selection 및 변경 연결 검증 **71 passed** (`artifacts/ilc_final_boundaries.xml`), 복구 산출물의 추가 읽기전용 경계 **13 passed** (`artifacts/fractional_delivery_boundaries.xml`). 전체 suite나 이전 Notebook 반복, 성능 tuning/grid는 하지 않았다.
6. 새 ZIP에서는 원 source/audit/path를 보존하고 manifest가 포함 파일만 새 root로 승인한다. 별도 추출 경로에서 native 10종×2파형 teacher-free apply와 saved common prediction exact equality, 모든 payload SHA 및 BIN/JSON/plan/state를 검사한다. 실제 패키지 결과는 `dist/fractional-final/package-report.json`과 `portable-readback.json`에 있다.

## 실행 안내

- 결과만 보기: 위 실행 Notebook 또는 완료 run의 `comparison.json`/`table.csv`/`safe-closed-loop/safe-scenarios.json`.
- 읽기전용 휴대 검증: 추출 root에서 `python package_fractional.py --verify-unpacked`. 새 fit/ILC/SG/Notebook 없음.
- 승인된 **새** mock 실험: `.venv/bin/python execute_comparison_notebook.py --output-notebook comparison.new-fractional.ipynb`. 원 ILC/model fitting이 새로 수행되므로 단순 열람 명령이 아니다.
- 새 패키지 생성: `.venv/bin/python package_fractional.py`. 기존 ZIP/출력 디렉터리는 덮어쓰지 않는다. 기존 `dist/native-portable/dpd-comparison-offline.zip`은 **중간본**으로 보존했다.

## 실장비에서 남은 확인

production power/RF adapter와 typed raw file/callback 연결 코드는 포함하되 실장비 네트워크·장비 조회·RF·전원 명령은 실행하지 않았다. 최신 사용자 지정은 literal **N6705C CH3**이며 기존 restricted SCPI 경로를 사용한다. 실제 exact IDN/주소/serial/firmware, binary format, 사용자 소유 bounded exclusive sessions, 실제 current/SG/PA 한도, waveform-average level convention/path calibration, 외부 hardware OCP/E-stop 및 운전승인은 물리 운전 전 별도로 필요하다. 한도/계획/단위/센서 상태 오류는 fail-closed다. x의 현 plan 지원 대역 밖 PA metric은 실장비 확인과 별개의 명시적 미평가 결과이며 10/10 PA 평가로 주장하지 않는다. 기존 ZIP은 보존하고 현재 N6705C 개정본을 별도 제공한다; 정확한 경로·새 검증·역사적 증거 범위는 `N6705C_CORRECTION.ko.md`를 따른다.
