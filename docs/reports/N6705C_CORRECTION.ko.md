# N6705C CH3 최신 정정·SCPI 복구·개정 납품

## 확정과 범위

사용자가 «미안하다 모델명이 약간 잘못되었다 N6705C 이다»라고 정정했다. Item21 최신 댓글 e780과 e781–e783을 직접 읽었다. 제어 대상은 literal **N6705C CH3**이며 이전 N6750C 지정·매뉴얼 요청은 대체됐다. 모델/동일 범위 승인을 재질문하지 않았다.

대상은 `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 기존 파일을 blind rollback하지 않고 현재 정책/사용처/SCPI/테스트/문서/packager를 읽은 뒤 필요한 연결만 수정했다. 추가 worker/reviewer·설치·git·실장비 query·장비 네트워크·RF/전원 동작은 하지 않았다. 문서 조회 1회 외 장비 관련 네트워크 사용은 없었다.

## 실제 변경

| 위치 | 변경 및 유지 조건 |
|---|---|
| `power_monitor.py:56-92` | config ID/model 모두 literal N6705C. mock/session에 N6750C를 강제하거나 alias로 받지 않는다. exact configured identity model 및 두 E3632A 각각의 명시 한도/단위/comparator가 필요하다. |
| `power_monitor.py:111,239,281,363` | default mock 센서·trip target·role도 N6705C로 일치시킨다. 과거 저장 JSON은 바꾸지 않는다. |
| `hardware_sessions.py:36-61` | 기존 exact manufacturer/model/serial/firmware, resource equality, 유한 사전 설정 VISA timeout 검사를 유지한다. |
| `hardware_sessions.py:79-95` | 기존 제한 명령면은 N6705C CH1/CH3 측정과 output 조회, 고정 CH3 OFF뿐이다. 다른 채널 write/ON/전압/전류/range/reset/chained 명령은 금지한다. |
| `hardware_sessions.py:204-217,247-263` | N6750C abstract contract dispatch를 제거하고 기존 `RestrictedSession`의 실제 N6705C SCPI 측정 경로를 연결한다. 24 serial I/O timeout을 덮는 response budget 조건은 유지한다. |
| `hardware_sessions.py:273-290` | OFF authority는 monitor-bound token이다. exact identity 확인 → `OUTP OFF,(@3)` → exact identity 재확인 → `OUTP? (@3)`의 `0` 확인. readback은 `0`/`1`만 허용하며 미지 응답을 OFF로 처리하지 않는다. |
| `artifacts/comparison/mock_workflow.py:45,180` | 현재 helper의 mock config/expected trace만 정정한다. 기존 저장 phase/I/O/추론 증거는 변경하지 않고 helper full workflow도 재실행하지 않는다. |
| `tests/test_protection_sessions.py:132-231` | production fixture는 semantic fake가 아닌 명령기록 VISA fixture다. 두 E3632A 각각의 실제 OFF 명령순서/1회 write/CH1 보존/수동 reset 후 unarmed·OFF 유지/실패 latch를 확인한다. |
| `tests/test_n6705c_correction.py:15-123` | 새 표적 검증: public ILC 3경계×2공급기, ambiguous OFF readback, serial/firmware/resource/timeout drift, OFF 후 identity 변경, 금지 command surface, 한도/예산 누락, stop 및 current helper 접점. |
| `tests/test_n6750c_designation.py:10-56` | 최신 N6705C 정책을 허용하고 구 N6750C designation/identity를 거부하도록 회귀 기대값을 정정한다. 구 standalone N6750C contract는 사용하지 않는 역사적 소스로 남긴다. |
| `package_fractional.py:22-34,102-150` | 고유 N6705C 출력·현 payload/manifest·증거 범위만 최소 변경한다. 기존 packager CLI와 relocation/native readback은 유지한다. |

`protection.py`, `ilc.py`, `ilc_closed_loop.py`, RF adapter 및 모델 코드는 변경하지 않았다. ILC public adapter와 공유 gate의 **경계 호출만** 새 production fake 세션으로 시험했고 `run_ilc` 학습·measure/update callback·fit·Notebook·grid·전체 suite는 실행하지 않았다.

## 명령 근거와 물리 검증 경계

이번에 읽기 전용으로 재확인한 실제 기존 코드:

- `/home/orca/projects/dpdtest0/site2.py:340-349`: N6705C `MEAS:CURR? (@n)` / `MEAS:VOLT? (@n)` 질의와 E3631A terminal measurement.
- 같은 파일 `:386-396`: `OUTP? (@n)` 및 `OUTP OFF,(@n)` 형태.
- `/home/orca/projects/dpdtest0/psu_panel.py:2624-2634,2679-2682`: output write/readback와 채널 목록 measurement.
- 현재 프로젝트 `RestrictedSession`에 이미 같은 N6705C 명령면이 있었다. 새 명령을 추측하지 않았다.

공식 online programming help 후보 `https://helpfiles.keysight.com/csg/N6705/Content/Programming/Subsystems/Output.htm`를 한 번 조회했으나 **HTTP 404**였다. 공식 매뉴얼 신규 조회/검증 성공이나 물리 동작 성공으로 기록하지 않는다. 이번 복구 근거는 읽은 기존 코드와 현재 fake-session 명령 trace다.

실제 장비의 IDN/주소/serial/firmware, 모듈·배선·출력 지연/CH3 동작, operating current/SG/PA 한도, calibration/convention/binary format 및 exclusive bounded session은 **실장비로 미검증**이다. 테스트의 TEST 주소/serial/firmware/2A/approval 문자열은 실제 운전값이나 운전승인이 아니다. 모델 정정은 장비 운전승인이 아니며 hardware OCP/E-stop·물리 응답시간 보장을 대체하지 않는다.

## 표적 실행 결과

실제 명령:

`DPD_PROTECTION_EVIDENCE=artifacts/n6705c-correction-trace.json .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_n6705c_correction.py tests/test_n6750c_designation.py tests/test_power_monitor.py tests/test_protection_sessions.py -k 'not real_sg and not real_missing and not live_binblock and not sa_missing and not guard_polls_during' --basetemp=/home/openclaw/.hermes/cache/scratch/dpd-n6705c-correction --junitxml=artifacts/n6705c-correction-targeted.xml`

결과 **67 passed, 22 deselected in 1.26s**. JUnit tests=67 / failures=0 / errors=0 / skipped=0. 이것은 전체 suite가 아니며 fake-session/power/gate 및 변경된 ILC public 접점만 확인한 결과다.

- 두 E3632A 각각이 N6705C **CH3만 OFF**하며 `*IDN? → OUTP OFF,(@3) → *IDN? → OUTP? (@3)`를 확인했다.
- OFF/readback 실패·stuck-ON·identity 변경·미지 readback은 latch 유지, 재OFF 0회, manual reset/arm 거부다.
- 타채널 write/ON/자동 rearm은 없다. 정상 수동 reset도 CH3 OFF를 유지하고 unarmed다.
- UNKNOWN/stale/단위·센서 오류 및 한도 누락은 차단한다. 유효 E3632A 과전류가 없는 UNKNOWN만으로 새 OFF를 발행하지 않는다.
- serial/firmware/resource/timeout 불일치 때 다른 장비/채널로 retarget하지 않는다.
- ILC `pre_transmit`/`post_measurement`/`pre_update`의 detached decision에서 최초 trip 이유·OFF 확인·stop/latch를 보존하고 후속 경계도 차단했다. 새 ILC 학습이나 RF 송신은 없다.

현 증거는 `artifacts/n6705c-correction-targeted.xml`과 `artifacts/n6705c-correction-trace.json`이다. 이전 `n6750c-designation-*`, `protection_session_*`, 완료 comparison 자료는 덮어쓰지 않았다.

## 재사용 증거와 납품

정정 전 완료 run `artifacts/comparison/runs/b0582edc0ead464c83b2d957fe0f3f46`의 **48 ILC/10종 fit/apply/11개 보호 E2E/phase·I/O·추론/Notebook**은 저장 증거로 재사용한다. 이를 이번 N6705C 실장비/E2E 신규 실행으로 재표시하지 않는다. 정식 fractional PA 평가는 기존과 같이 **9종 평가 / x 1종 unsupported_band**다.

현재 납품 경로:

- ZIP: `/home/orca/projects/dpd-comparison/dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip`
- ZIP SHA256: 같은 경로의 `.zip.sha256` 파일. ZIP 자신과 보고서에 자기 hash를 포함시키는 순환을 피하며 최종 SHA는 외부 `package-report.json`에도 기록한다.
- ZIP 안 `DELIVERY_MANIFEST.json`: 모든 실제 payload의 상대경로/bytes/SHA256, 최신 revision 및 정정 전후 증거 범위.
- 같은 폴더 `package-report.json`, `portable-readback.json`: ZIP 압축 무결성·payload hash·별도 root native saved-state read/apply의 실제 결과.
- 기존 CLI `.venv/bin/python package_fractional.py`로 고유 디렉터리를 생성한다. 이미 존재하면 덮어쓰지 않는다.
- 별도 추출 root의 `python package_fractional.py --verify-unpacked`는 원 project 데이터 open과 network를 막고 native 10종×2파형 apply를 saved common prediction과 exact 비교한다. 재fit/ILC/SG/Notebook 호출은 0이다.

기존 fractional-final/native-portable/N6750C ZIP은 원 bytes로 보존한다. **구 N6750C ZIP은 최종본이 아니다.** 현 코드와 새 테스트가 포함된 N6705C 개정본이 현재 납품이다. 실장비 운전 검증과 별도 운전승인은 이번 완료 범위 밖이다.
