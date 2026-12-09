# N6705C CH3 개정 납품 — 실제 최종 결과

## 제공 파일

- ZIP: `/home/orca/projects/dpd-comparison/dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip`
- SHA256: `7e63af56d2b19994bf45f2361bf14eb33eac623cf2038f5917accc907a2fc46a`
- SHA 파일: `/home/orca/projects/dpd-comparison/dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip.sha256`
- 기계 보고서: 같은 폴더의 `package-report.json`, `portable-readback.json`.
- 상세 변경·근거·실행 명령: `/home/orca/projects/dpd-comparison/N6705C_CORRECTION.ko.md`.

구 N6750C ZIP은 보존된 중간본이며 최종본으로 권하지 않는다. 현재 ZIP은 literal N6705C CH3 정정 소스·문서·새 표적 증거를 포함한다.

## 변경 위치

- `power_monitor.py:56-92,239,281,363`: mock/session config ID/model 및 센서/차단 대상을 literal N6705C로 일치시켰다. 정확 identity 및 두 E3632A 각각의 명시 한도/단위/comparator/예산 조건은 유지했다.
- `hardware_sessions.py:204-217,247-263`: 기존 N6705C `RestrictedSession`의 실제 SCPI 측정 경로를 연결했다. N6750C 추상 backend는 production dispatch에 사용하지 않는다.
- `hardware_sessions.py:273-290`: monitor token과 exact IDN/resource/timeout을 확인하고 `OUTP OFF,(@3)` 후 identity 및 `OUTP? (@3)`의 `0`으로 OFF를 확인한다. 타채널 write/ON/자동 rearm은 없다.
- `tests/test_n6705c_correction.py:15-123`: 두 공급기×ILC public 3경계, OFF readback/identity/resource/timeout 실패, 금지명령, missing limits/budget, stop/helper 접점 검증.
- `package_fractional.py:22-34,102-150,164-193`: 고유 출력/manifest에 최신 증거 범위를 기록하고 기존 압축·hash·native relocation 검증을 실제 실행했다.

`protection.py`, `ilc.py`, `ilc_closed_loop.py`, RF adapter 및 모델 코드는 변경하지 않았다.

## 실제 실행 결과

1. 표적 fake-session/power/gate/ILC public 경계: **67 passed, 22 deselected in 1.26s**. JUnit failures/errors/skipped 모두 0이며 `artifacts/n6705c-correction-targeted.xml`, `artifacts/n6705c-correction-trace.json`을 새로 생성했다.
2. `.venv/bin/python package_fractional.py`: 성공. ZIP **2889 entries = 2888 payload + manifest**, 12,259,770 compressed bytes. `ZipFile.testzip` OK, 전체 payload bytes/SHA256 검증 성공.
3. 별도 `dist/n6705c-correction-r1/portable-readback/` root의 native readback 성공. 원 project 데이터 접근과 network 차단 하에서 saved **10종 모델×2파형 = 20회 apply**, 저장 common prediction과 exact equality; 추가 fit/ILC/SG/Notebook 호출 **0**.
4. SHA 파일 `sha256sum -c dpd-comparison-n6705c-correction-r1.zip.sha256`: **OK**.
5. 구 N6750C ZIP·새 ZIP·현재 workspace의 기존 artifact payload **2780개**를 직접 byte 비교하여 모두 동일함을 확인했다(current helper source `artifacts/comparison/mock_workflow.py`만 의도된 정정이므로 제외). 구 N6750C ZIP SHA256도 원 `899235c6de36c691a6d583360d28adcc48453983f71b07583cbe214fb1405b0c`로 유지된다. 이전 fractional-final/native-portable/original ZIP 역시 packager에서 전후 SHA 동일을 확인했다.

이 최종 결과 파일은 ZIP 생성 후의 외부 납품 receipt이며 ZIP payload에는 포함하지 않았다. manifest는 ZIP 안 `DELIVERY_MANIFEST.json`이다.

## 증거 범위와 남은 경계

48 ILC/10종 fit/apply/11개 보호 E2E·phase/I/O/추론·실행 Notebook은 **정정 전 저장 증거를 재사용**했으며 이번에 학습/실험을 다시 하지 않았다. 정식 fractional PA 평가는 기존 **9종 평가 / x 1종 unsupported_band**를 유지한다. 새 67 passing과 과거 100 passing/semantic fixture20을 합산하거나 물리 장비 검증으로 재표시하지 않는다.

기존 실제 코드 `/home/orca/projects/dpdtest0/site2.py:340-349,386-396`, `psu_panel.py:2624-2634,2679-2682`를 읽기 전용 확인하여 이미 존재하는 SCPI를 연결했다. 공식 online help 후보의 1회 조회는 HTTP 404였고 공식 매뉴얼 신규 검증 성공으로 기록하지 않는다.

**실장비 query·장비 네트워크·RF/전원 동작은 전혀 수행하지 않았다.** 실제 identity/주소/serial/firmware, 모듈·배선·출력 지연/CH3 동작, current/SG/PA 한도, calibration/convention/binary format/exclusive bounded session 및 별도 사용자 운전승인은 물리 운전 전 확인해야 한다. 모델 정정은 장비 운전승인이 아니며 fake-session 성공은 hardware OCP/E-stop·물리 응답시간 보장이 아니다. 전체 suite·재fit·ILC 학습·Notebook·grid·설치·git·추가 worker/reviewer는 실행하지 않았다.
