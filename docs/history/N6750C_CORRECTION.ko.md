# N6750C CH3 지정 정정 — 한정 후속 결과

> **이전 정정 이력(현재 지정 아님):** 사용자가 이후 «미안하다 모델명이 약간 잘못되었다 N6705C 이다»라고 정정했다(Item21 e780). 현재 지정은 literal **N6705C CH3**이며 `N6705C_CORRECTION.ko.md`와 `dist/n6705c-correction-r1/` 납품본이 우선한다. 아래 N6750C 지정·semantic backend 미완료·새 ZIP 필요 문구 및 hash 표는 당시 상태를 보존한 역사적 기록이다. N6750C 매뉴얼/모델 확인은 더 이상 요청하지 않는다. 기존 `dist/n6750c-correction-r1/` ZIP은 보존된 중간본이지 최종 권장본이 아니다.

## 결론

사용자 e769가 지정한 장비·채널은 literal **N6750C CH3**다. 이를 미정 label로 보거나 N6705C를 요구하던 전제를 제거했다. 다른 모델 재확인을 요청하지 않았다.

현재 workspace의 사용자 설정·expected identity·adapter dispatch·납품 문서에 반영했다. **N6705C SCPI를 이름만 바꿔 N6750C 지원으로 처리하지 않았다.** N6750C 전용 공식 protocol/구체 backend가 이 작업에서 검증된 것은 아니며 native wire-protocol 지원 완료를 주장하지 않는다.

실장비 query·네트워크·RF·전원 명령, 설치, git, 전체 검사, ILC/fit/성능 실행은 하지 않았다. fake-session 표적 회귀만 실행했다.

## 발견한 오류와 정확한 변경 위치

| 위치 | 변경 |
|---|---|
| `power_monitor.py:56-74` | session 정책에서 N6750C config를 N6705C로 바꾸던 분기 삭제. mock/session 모두 literal N6750C를 유지하고 session identity의 정확 model field도 검사한다. |
| `power_monitor.py:92,367` | '모델 미확정' 메시지 대신 확정된 N6750C CH3와 별도의 physical identity/firmware/protocol 검증을 구분한다. |
| `hardware_sessions.py:184-210` | N6705C 재선택용 `model_resolution` 인자 제거. 지정 actuator의 allowlist는 N6750C이며 `N6750CContractPort`에만 dispatch한다. |
| `hardware_sessions.py:248-263` | N6750C를 기존 N6705C raw SCPI 질의로 읽지 않고 bounded backend의 명시 current-A/voltage-V 읽기만 사용한다. |
| `hardware_sessions.py:275-286` | CH3 readback과 monitor authorization을 유지하며 지정 OFF는 `port.off_ch3()` 하나다. |
| `n6750c_session.py:15-29` | exact model/identity/resource 및 I/O bound에 결합된 `N6750CProtocolEvidence`. primary source와 model-specific validation record를 별도 필수 입력으로 둔다. |
| `n6750c_session.py:32-63` | 구체 protocol을 추측하지 않는 abstract `N6750CBoundedSession`. 기본 backend/자동 연결/기본 SCPI가 없다. |
| `n6750c_session.py:66-131` | 제한된 semantic port. CH1/CH3 읽기와 고정 CH3 OFF만 노출하고 exact identity, readback bool, timeout 및 evidence 변경을 검사한다. |
| `tests/test_protection_sessions.py:129-188` | fake actuator를 N6705C SCPI emulator에서 literal N6750C **semantic contract fixture**로 분리. fixture evidence는 TEST ONLY이며 manufacturer 검증 자료가 아니다. |
| `tests/test_n6750c_designation.py:1-56` | literal 설정, 다른 모델/identity 거부, 구체 backend 없는 raw 세션의 I/O 전 거부를 추가했다. |

`RestrictedSession`의 기존 독립 N6705C command surface는 N6750C로 재명명하지 않았다. 지정 전원 경로는 그 surface를 사용하지 않는다. N6750C raw VISA를 거기에 통과시켜 실행하는 경로도 없다.

## 유지한 보호 조건

- 유효한 두 E3632A 각각의 과전류만 지정 N6750C CH3 OFF의 authority다.
- actuator OFF 순서는 semantic **read_identity → off_ch3 → read_identity → read_output_enabled(3)**다. 이것은 실제 SCPI 명령 목록이 아니다.
- CH1/기타 채널 write·전압/전류 설정·ON API가 없으며 CH3 readback 실패/통신실패/stuck-ON/model 불일치는 latch를 유지한다.
- monitor token 없이 transport OFF를 직접 요청하면 거부한다.
- reset은 fresh healthy 측정과 확인된 CH3 OFF가 필요하고 자동 ON·재arm·자동 재시도는 없다.
- 물리 identity가 다른 모델로 응답하면 읽기/차단 경로에서 거부한다. 사용자 지정을 다른 모델로 바꾸어 통과시키지 않는다.
- 기본 mock과 기존 SG 보호 gate/latch 흐름은 유지했다. 이번에 ILC나 RF 경로를 재실행하지 않았다.

## 남은 경계: 지정과 protocol 검증은 다르다

N6750C CH3 지정 자체는 확정이다. 남은 것은 해당 장비에 대한 **공식 primary protocol 근거와 그 근거대로 동작하는 구체 bounded session backend 검증**이다. 현재 소스에는 그러한 native backend나 명령값을 기본 제공하지 않는다. 제공되지 않은 raw 세션은 생성 시 거부되며 이때 어떤 I/O도 하지 않는다.

외부 backend 계약은 `read_identity`, `read_current_a(channel)`, `read_voltage_v(channel)`, `read_output_enabled(channel)`, `off_ch3()`다. exact binding 및 primary-source/validation-record/timeout 근거를 요구하지만 입력된 문자열 자체를 manufacturer 인증으로 간주하지 않는다. caller가 제공하는 구체 backend의 protocol·exclusive bounded I/O·실장비 검증은 실제 운전 전에 별도로 성립해야 한다. fake 구현으로 이 조건의 물리 충족을 주장하지 않는다.

이번 후속은 네트워크 금지이므로 새 문서 조회를 하지 않았고, 근거가 없는 N6750C SCPI를 추측하지 않았다. N6750C 전용 공식 protocol 문서 검증과 실장비 검증은 수행하지 않았다. 이는 장비 모델 재확인을 사용자에게 다시 요구하는 문제가 아니다.

## Red / Green — 실제 실행

**Red:** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_n6750c_designation.py --junitxml=artifacts/n6750c-designation-red.xml`

결과 **2 failed in 0.12s**. 기존 정책은 literal N6750C session을 거부했고, 오히려 N6705C actuator alias를 허용했다. 두 실패는 각각 그 잘못된 전제를 직접 재현했다.

**Green:** 새 지정 테스트와 기존 session/power의 관련 항목만 `-k`로 선택했다. 원 명령의 선택식은 `literal_n6750c or other_model_is_not or raw_n6750c or expected_identity_model or contract_has_no_default or production_trip or production_off_failure or production_unknown_prearm or missing_limits_and_unarmed or exact_identity_resource or production_fake_clock_stale or each_supply_trips or explicit_greater_equal_and_wrong_model`이다.

결과 **20 passed, 49 deselected in 0.74s**. JUnit은 tests=20, failures=0, errors=0, skipped=0이다. 새 trace는 `artifacts/n6750c-designation-trace.json`이다. 기존 `artifacts/protection_session_verification.json`/100 passing 증거와 최종 fractional 결과는 덮어쓰거나 재실행하지 않았다. 과거 N6705C fake SCPI 성공을 N6750C protocol 성공으로 재표시하지 않았다.

양쪽 E3632A trip, CH3-only OFF·readback, 타채널 write/ON 없음, reset 후 CH3 OFF 유지, OFF/identity/readback 실패 latch, UNKNOWN 및 missing limits 차단을 확인했다. raw N6750C test session에는 query/write 메서드조차 없으며 constructor가 protocol 미제공을 이유로 거부하므로 통신을 발생시키지 않는다.

## 문서·기존 ZIP·새 ZIP 필요 범위

다음 root 문서의 지정/조건을 한정 수정했다.

- `DELIVERY.ko.md:5-15`: 기존 ZIP에 이번 정정이 미포함임을 첫머리에 표시.
- `FRACTIONAL_ILC_REPORT.ko.md:60`: 잘못된 'N6750C label / 실제 N6705C 모델 충돌' 삭제.
- `README.md:69`: 확정 N6750C CH3 및 구현된 보호 프로그램과 미검증 native protocol을 구분.
- `INSTRUMENT_REPORT.ko.md:3,148`: 초기 mock 기록을 현재 지정 미확정으로 읽지 않도록 정정.
- `PROTECTION_SESSION_REPORT.ko.md:3,39,45,89,124`: N6705C 요구/재확인 전제 제거, 과거 trace/hash의 역사적 범위 명시.

**원 ZIP은 변경하지 않았다.** 경로는 `/home/orca/projects/dpd-comparison/dist/fractional-final/dpd-comparison-fractional-final.zip`, 실제 SHA256은 다음과 같고 기존 `.sha256` 값과 같다.

`1a51d8fc8e8d620fd03b33148e6b4c77163beeda17183537bd67fdaa53907284`

별도 새 ZIP에는 수정한 `power_monitor.py`, `hardware_sessions.py`, `tests/test_protection_sessions.py`, 새 `n6750c_session.py`, `tests/test_n6750c_designation.py`, 위 root 문서들과 본 보고서 및 새 red/green/trace를 포함해야 한다. 새 payload manifest·ZIP SHA·package report도 다시 생성해야 한다. 기존 ZIP 내부 source/docs와 workspace가 다른 상태임을 숨기지 않는다. 이번 한정 작업에서는 새 ZIP 생성이나 기존 fitting/ILC/Notebook/portable apply 검증을 수행하지 않았으며 그 필요 범위만 coordinator에 반환한다.

## 최종 소스·증거 SHA256

| 파일 | SHA256 |
|---|---|
| `power_monitor.py` | `188c520483d541ab0b59ffa41e2d7e687494e2d28cfad2858afac3f6cb1f272c` |
| `hardware_sessions.py` | `35efb7b04e2b2e9f90f9de4c1f5cc8de7962c8c66389378fb444e1159e2409eb` |
| `n6750c_session.py` | `2ade1330bffdcd36eef1464763b3dec3d90f865ba951f10c88bce62806863e21` |
| `tests/test_n6750c_designation.py` | `6d9116fe46ca1b9801af0f4ed119e52bd0b0349a8feff45cc0e92d28483418b4` |
| `tests/test_protection_sessions.py` | `88c31e15e5a35e857718285ee9a32515ec757a747fbc3fd4b3c5de4149125986` |
| `artifacts/n6750c-designation-red.xml` | `140681969535febbb3ad9c313eab71a2bd50f3c8c4a6925834a6b16d165f6436` |
| `artifacts/n6750c-designation-green.xml` | `3594e804516ee9e1f8b189c1fca75c605023066c73bc01e33393ec07356f96d7` |
| `artifacts/n6750c-designation-trace.json` | `409a7a91e594cbbb25f3fd4e0def5b0bf8eb7f3fdffa37116d1ee129d02df7c9` |
