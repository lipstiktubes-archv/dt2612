# DPD comparison 오프라인 납품 안내

## 현재 납품: N6705C CH3·fractional ILC 보호 연결 개정판

**현재 ZIP:** `dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip`. ZIP SHA는 같은 폴더의 `dpd-comparison-n6705c-correction-r1.zip.sha256`, 실제 크기/entry 수/압축 무결성/분리 native 결과는 `package-report.json`과 `portable-readback.json`이다. 전체 기술 안내는 `N6705C_CORRECTION.ko.md`와 `FRACTIONAL_ILC_REPORT.ko.md`를 우선한다.

**최신 사용자 확정 정정(Item21 e780):** «미안하다 모델명이 약간 잘못되었다 N6705C 이다». 지정 전원은 literal **N6705C CH3**다. 기존 `RestrictedSession`의 실제 SCPI CH3 OFF/readback을 exact IDN/resource/bounded VISA session에 연결했다. N6750C 강제설정과 추상 backend 우회는 현 production 경로에서 제거했다. 이전 N6750C 문서·fixture·ZIP은 역사적 중간본이며 최종본으로 권하지 않는다. 새 current fake-session 표적 검증은 **67 passed / 22 deselected**다.

기본 Notebook의 실제 fractional ILC 48회·공통 support 부분 업데이트·수렴 teacher·10종 fit/apply·11개 실제 보호 closed-loop가 연결됐다. 정식 fractional PA 평가는 **9종 평가 / x 1종 unsupported_band**로 보존하며 10/10 PA 평가 성공으로 주장하지 않는다. 모든 10종의 drive-reference 점수와 x의 새 raw IQ/제외 이유는 남긴다.

`artifacts/comparison/comparison.fractional.recovered.ipynb`가 현재 실행본이다. 최초 IPC 실패 자료와 새 fractional checkpoint를 보존하고 복구 IPC에서 **원 ILC/model fitting을 반복하지 않았다**. 기존 identity 88회/10종 표와 ZIP은 중간본이다. 첫 실패의 일부 in-memory timing/source hash는 저장되지 않아 만들어내지 않았다.

추출 root에서 `python package_fractional.py --verify-unpacked`로 모든 포함 파일 SHA·plan/state/BIN/JSON 및 native 10종×2파형 teacher-free apply를 읽기전용 검증한다. 새 fit/ILC/TX/Notebook을 하지 않는다. 새 mock 실험은 별도 승인 범위에서 `execute_comparison_notebook.py`를 사용한다. `--reuse-comparison`으로 예전 identity 결과를 새 fractional 결과로 재표시하는 사용은 금지한다.

production 장비 session adapter는 포함되지만 이번에는 실장비 네트워크·장비 조회·RF·전원 명령을 실행하지 않았다. 모델·채널은 N6705C CH3로 확정이다. 실제 IDN/주소/serial/firmware, 실제 한도, level convention/path calibration/binary format/timeout/exclusive session 및 별도 사용자 운전승인은 미검증 운전 조건이다. 기존 코드에서 확인한 SCPI를 fake-session으로 시험한 것이며 물리 보호/응답시간 보장이 아니다. 공식 문서 URL 한 번 조회는 HTTP 404였고 공식 매뉴얼 신규 검증 성공으로 기록하지 않는다.

## 아래 내용은 이전 identity 중간본 납품 이력

## 납품 범위와 원 프로젝트 완료 범위

이 패키지는 **기능 동결된 오프라인 source + 실제 저장 증거**다. 원 프로젝트의 i–x 10종 후보와 standalone mock ILC, Phase Normalize wrappers, 독립 fractional alignment, 명시 waveform I/O 및 상태형 mock SG/SA·전원 gate를 담는다. 이를 실측 PA 운전·실장비 보호·장비 접속까지 완성했다는 뜻으로 읽으면 안 된다. 원 10종 실제 실행·학습·ILC의 상세 완료 이력과 실패/복구는 `COMPARISON_REPORT.ko.md`에 있다.

최초 패키지의 native saved-run 절대경로 결함을 최소 수정한 납품 개정판이다. production 변경은 comparison의 completed-run archive resolver와 helper의 같은 resolver 사용뿐이다. 기존 결과 JSON/state/IQ/ILC/표는 byte 변경하지 않았으며 새 fit/ILC/TX/Notebook/전체 suite는 실행하지 않았다. 분리 추출 경로에서는 실제 native load_run과 10종 teacher-free apply를 저장 common 행에 대조한다. 외부 publish/upload는 하지 않는다.

## 전달 파일

- **현재 ZIP:** `dist/native-portable/dpd-comparison-offline.zip`
- `dist/native-portable/dpd-comparison-offline.zip.sha256` — ZIP 자체의 별도 SHA256
- `dist/native-portable/package-report.json` — 실제 ZIP entry 수, payload 수, 압축/비압축 bytes, SHA, testzip 및 native portable 결과
- `dist/native-portable/portable-readback.json` — 실제 분리 추출 native 검사 결과

이전 `dist/dpd-comparison-offline.zip`과 기존 보고서는 역사적 v1로 그대로 보존했다. 그 v1 SHA는 `d532d01b073c18faf2a239a65171955de384141c24a9f9b85fedfc64e57853e2`이며 native resume 미지원이었다. **현재 납품과 혼동하지 않는다.** 빌드 명령은 `.venv/bin/python package_offline.py`이며 새 출력 기본 디렉터리는 dist/native-portable이다. 기존 ZIP을 덮어쓰지 않는다.

ZIP 내부 `DELIVERY_MANIFEST.json`은 **실제 포함된 모든 payload 파일**의 상대경로·bytes·SHA256과 선택한 성공 run 경로·환경을 기록한다. manifest 자신은 자기 hash 순환을 피하기 위해 payload 목록에서 제외하며 ZIP 전체 SHA가 이를 감싼다. 정확한 기계 count/size/SHA는 포장 후 위 별도 보고서와 SHA 파일에서 읽는다. ZIP은 source-root 상대경로이며 절대 archive name, `..` traversal, symlink를 허용하지 않는다.

## 빠른 열람과 검증

1. 별도 디렉터리에 ZIP을 풀고 그 루트를 작업 디렉터리로 삼는다.
2. 실행 없이 결과를 보려면 `artifacts/comparison/comparison.final.executed.ipynb`를 Notebook viewer로 연다. 첫 cell 설정/명시 reuse 상태, 실제 10종 표/그림, 파일 변환, mock SG/SA·power gate, 독립 고정 fractional 진단 출력이 저장되어 있다.
3. 이미 준비된 아래 호환 환경의 Python으로 `python package_offline.py --verify-unpacked`를 실행하면 **새 학습/ILC/TX/Notebook 없이** 실제 native load_run과 10종 teacher-free candidate.apply를 test waveform 2개에 총 20회 호출해 저장 common 행 예측과 exact equality를 확인한다. 포함 manifest/raw IQ·네 family·원 ILC 88회/저장 평가 22개·BIN/MAT/WV/fixed manifest도 읽는다. 반환 JSON의 `additional_fit_ILC_TX_notebook_calls`는 0이고 `native_candidate_apply_calls`는 20이다.
4. SHA 파일은 ZIP과 같은 폴더에서 `sha256sum -c dpd-comparison-offline.zip.sha256`로 확인한다.

이 패키지에 Python interpreter, `.venv`, wheels/오프라인 설치 저장소는 없다. **독립 실행 binary나 dependency-free 배포가 아니다.** 다른 머신에서는 호환 interpreter와 dependencies를 사전에 제공해야 한다. 이번 납품 작업에서는 설치·네트워크를 수행하지 않았다.

## 정확한 검증 환경

실제 확인된 환경은 Linux x86_64, kernel 6.8.0-151-generic, glibc 2.39, Python **3.12.16** (Clang 23.1.3)이다.

| 패키지 | 실제 버전 |
|---|---|
| numpy | 2.5.5 |
| scipy | 1.18.1 |
| matplotlib | 3.11.2 |
| pytest | 9.2.0 |
| nbformat | 5.11.1 |
| nbclient | 0.11.0 |
| ipykernel | 7.4.0 |
| jupyter-client | 8.10.0 |

`pyproject.toml`과 전체 `requirements.lock.txt`를 포함했다. Python requirement는 >=3.12이며 위 환경이 실제 검증 환경이다. 다른 OS/다른 버전에서 같은 수치나 Unix IPC 동작을 검증했다고 주장하지 않는다. 포장 자체와 unpack 검사는 기존 project `.venv/bin/python`을 사용한다.

## 진입점과 new/reuse/resume의 차이

- 정식 실험: `comparison.ipynb`; headless runner: `execute_comparison_notebook.py`.
- `comparison.run(Settings())` 또는 runner에서 reuse/resume 없이 실행하는 **기본 새 run**은 실제 새 8-waveform ILC·모델 fit·fresh 평가를 수행한다. 포장 검증에서 이 경로를 재실행하지 않았다.
- `--reuse-comparison <완료된 run>`은 기존 정식 결과/state를 읽고 신규 후단 mock self-check를 실행한다. 기존 표를 새 성능 sweep으로 표시하지 않는다.
- `--resume-from <불완전 checkpoint>`는 metrics 실패 뒤 실제 ILC/fit checkpoint 복구 전용이다. reuse와 동시 지정은 거부한다.
- runner의 `--output-notebook <새 이름>`은 기존 출력 덮어쓰기를 거부한다. Notebook 첫 cell에 실행 모드와 경로·TX/RX/fs/한도/seed/budget/filter/phase·가상 장비 설정을 표시한다.
- runtime helper `artifacts/comparison/mock_workflow.py` 및 `check_artifacts.py`를 포함했다. 원 project의 역사적 `SHA256SUMS/WORKFLOW_SHA256SUMS/FINAL_SHA256SUMS`는 제외된 과거 run도 참조하므로 ZIP에서 그 checker를 그대로 실행해 과거 전체를 검증했다고 주장하지 않는다. **이 납품의 완결 manifest/검증 진입점은 DELIVERY_MANIFEST.json과 package_offline.py --verify-unpacked**다.

### Native completed-run 이식성 수정과 경계

`comparison.load_run(directory, relocation_manifest='DELIVERY_MANIFEST.json')`가 production resolver를 사용한다. 패키지 내부 run의 조상에서 같은 이름의 manifest를 찾으면 해당 포함 목록을 명시적 배포 허가로 사용하므로 기존 `load_run(directory)`와 helper 경로도 그대로 동작한다. 원 위치에 manifest가 없는 기존 형식은 기존 OFF 계약을 유지한다.

resolver는 manifest의 `original_project_root` → manifest.parent mapping과 선언된 comparison_directory만 허용한다. 모든 포함 파일의 bytes/SHA와 required dataset/모델 companion을 검증한 다음 native decoder를 호출한다. 외부 절대경로, `..`/`.` traversal·임의 정규화, symlink, 미포함 모델/companion, 파일 누락, hash 불일치는 거부한다. 옮긴 run에 manifest가 없으면 원 호스트 파일이 존재하더라도 fallback하지 않는다.

원 comparisonJSON·모델 bytes·IQ/metadata·ILC·성능표는 그대로다. 반환 summary와 audit/source_path의 원 절대경로는 provenance로 보존하며 operational model read만 허가된 새 경로를 사용한다. 검증기 전용 load_families 경로 치환이나 monkeypatch로 성공 처리하지 않는다. **실제 native load_run 및 10종 teacher-free 예측의 이식성**을 분리 추출 root에서 확인한다. source provenance 등을 읽는 비운영 검증에는 포함 manifest의 파일만 명시 매핑하며 실제 원 project 데이터 open은 audit hook으로 차단한다. 기존 `.venv` dependencies만 예외다.

이 기능은 **완료 saved-run read/apply**에 한정한다. 불완전 metrics checkpoint 복구의 임의 위치 이식, 모든 역사적 절대 source 경로의 rewrite, 실측 import, fresh full Notebook 재실행은 이번에 검증하지 않았다. 배포는 immutable snapshot으로 사용한다. 새 학습 실험은 manifest로 봉인된 payload를 수정하는 대신 source를 별도 깨끗한 작업 디렉터리에서 사용한다. 원 source의 새 run 동작을 새 성능 실험처럼 재실행하지 않았다.

## 실제 저장 결과와 후보 mapping

정식 비교 run은 `artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d/`다. `comparison.json`, `table.csv`, 두 plot, 실제 사용된 state/companions, raw dataset, 각 waveform ILC ledger 및 평가 IQ/원 indices가 모두 포함된다. 해당 comparison.json SHA는 `39e6abb61ba3b8d3572c9d81cbbca3aa0816764493d0af38a069f619f5e722b6`이다.

| ID | 실제 후보 | 훈련/phase 구분 |
|---|---|---|
| i | GMP + DVR hinge | train_front joint complex Ridge; phase 해당 없음 |
| ii | frozen GMP → residual NN | Adam/validation checkpoint; phase wrapper |
| iii | frozen DVR hinge → residual NN | Adam; phase wrapper |
| iv | frozen i → residual NN | Adam; phase wrapper |
| v | per-carrier GMP → 합성 후 wideband residual NN | Adam; phase wrapper |
| vi | G + D + FIR carrier basis joint LS | 하나의 joint complex Ridge; phase 해당 없음 |
| vii | frozen vi → residual NN | vi front 실제 재사용; phase wrapper |
| viii | Model A, fixed random envelope ELM + GMP joint LS | Adam 없음; 기존 envelope-times-IQ 등변 구조 |
| ix | 채널별 direct NN | 독립 own-channel context; phase wrapper |
| x | raw-envelope hard-routed DVR-region direct NN experts | 고정 knots/boundaries, sparse merge, phase wrapper |

DVR hinge는 원 논문 DVR와 동일하다고 주장하지 않는 연구 후보이다. 원 프로젝트 전체 요구의 실측 teacher/PA·장비/실시간 보호 등 미완료 범위와 이 오프라인 후보 구현 완료를 구분한다.

동일 독립 waveform 8개·고정 네 partition에서 정식 registry **10/10 성공 + ILC reference**다. 모든 test 후보와 ILC의 실제 공통 raw index는 각 waveform 254개이며 zero padding하지 않았다. toy plant `y=(0.8+0.1j)u`, update `u_next=u+(x-y)`의 기존 standalone ILC가 실제 각 11회 관측 후 수렴했다. ILC 원 총 88회, 각 partition 22회, 별도 fresh 평가 22회로 정식 ledger 110회다. test ILC의 적응 관측 22회는 NN의 feedback 0 inference와 동등한 조건이 아니다.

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
| ILC | -inf (교사 자신) | -130.1029995663917 |

이는 noiseless linear toy, 작은 고정 budget·1 seed의 통합 smoke다. ix/x의 낮은 결과를 튜닝으로 숨기지 않았다. 물리 PA 성능·RF 정밀도·모델 우위가 아니다. 모델별 학습행/FIR support/훈련 방법 차이와 공유 family 비용도 원 보고서/정식 표에 명시되어 있다. Model A 별도 원 5-seed 증거 `artifacts/model_a_smoke.json` 및 관련 7개 state는 작은 역사적 증거로 함께 포함하며 통합 1-seed와 합산하지 않는다.

## I/O·mock 장비·phase/fractional 지원 경계

최종 신규 후단 run은 `artifacts/comparison/workflow-runs/bb27af22696e44069e8d686c176a0c8c/`다. 선택 ii 모델의 실제 output에서 원 `[130,384)` 행 254개를 새 playback frame으로 export했다. 원 model/archive/phase/DVR 해당 여부/index/time-origin은 sidecar에 남기며 원 reference metadata를 위장하지 않는다. SG 입력은 **실제 재읽은 export BIN**이다.

- BIN: 명시 float32/64, endian, IQ/QI/planar 등 실제 API 지원 계약을 따른다. 이번 export/SA dump는 float64/big/QI, 4064 bytes, exact readback이다. rate 추측/자동 scaling이 없다.
- MAT: 명시 변수명·row/column·rate를 지정하는 Level-5 v5/v6/v7–7.2 numeric vector 범위다. v7.3/HDF5·임의 struct/cell/sparse는 지원하지 않는다. 이번 complex column/명시 rate export는 exact readback이다.
- WV: SMU-WV,0 단일 unencrypted/uncompressed 16-bit IQ 변형만 지원한다. unknown/checksum/encrypted/multisegment 변형은 거부한다. LEVEL OFFS RF gain을 추측하지 않는다. 이번 명시 quantization 최대 component error는 `1.522825351207846e-05`, bound는 `1.52587890625e-05`다. 실제 장비 playback 호환을 검증하지 않았다.
- 상태형 mock SG setup/readback/preTX gate/TX 1회와 SA 실제 echo BIN/readback을 실행한 증거를 포함한다. 두 E3632A 단독 trip은 각각 TX 0·CH3-only OFF 1회, missing PA limit은 configure/TX 0이다. 전원 threshold 2 A·RF/path/한도/교정 근거는 전부 가상 fixture다.
- SA echo FFT ACLR 52.82890200212841 / 60.139315949036 dB는 별도 self-check다. toy PA 출력 NMSE/FSW 실측에 섞지 않는다. 실측 ACLR/EVM은 None 및 이유다.
- Phase Normalize는 기본 OFF다. 7 NN(ii/iii/iv/v/vii/ix/x) wrappers에 연결되며 ON은 재학습/trained-mode binding이 필요하다. nonNN i/vi/A에는 같은 switch를 붙이지 않는다. anchor tie/noise·zero/state·dtype·FIR lookahead와 cross-context 가정은 해당 보고서를 따른다. 통합 ON 확인은 ii/v 두 adapter만 수행했고 전체 두 번째 performance sweep은 하지 않았다.
- fractional 진단은 별도 analytic calibration에서만 fit한 고정 manifest를 독립 seed capture에 apply한다. known +0.25 sample, 추정 `0.25000067792131087`, 독립 apply NMSE `-109.20042110215292` dB다. |f|≤0.30 cycles/sample, 65-tap finite sinc support, reference `[32,736)`/output `[0,704)`, no padding이다. 지연 부호는 `y(n+lag)=g*x(n)`이다.
- **ILC closed-loop는 identity/full-valid만 지원**한다. fractional 전체 10종 통합, 실측 import adapter·실측 PA teacher, RF/SG/SA/전원 transport/SCPI, 실제 교정·주소·한도·하드웨어 보호/response 보장은 미구현/disabled다.

## 포함/제외 정책과 검증 증거

포함: root source/docs/tests, pyproject/lock, first-cell comparison Notebook와 최신 executed Notebook, 정식 성공 comparison run 전체, 최종 성공 후단 run 전체, 필요한 runtime helpers/packager, source pointer와 실제 validation 로그, 작은 Model A 원 증거다.

제외: `.venv`, `.runtime`, `.pytest_cache`, connection/kernel runtime, credentials, `.env`, pycache/compiled code, 개인 xorg 원본/분석 산출물, 이전 실패 run과 superseded workflow 전체, 대규모 scratch 및 이전 독립 Notebook 출력이다. 역사적 보고서의 모든 과거 artifact 경로를 ZIP 안에 제공한다고 주장하지 않는다. 기존 전체 SHA manifest는 제외 파일도 참조하므로 배포의 완결 목록은 별도 DELIVERY_MANIFEST.json이다.

원 정식 comparison JSON과 선택 run의 저장 IQ/state/ledger는 byte 변경하지 않는다. 새 빌드에서 이전 v1 ZIP의 실제 bytes와 원 성공 comparison/workflow 파일을 전부 비교한다. ZipFile.testzip, 실제 항목·count/bytes/SHA, traversal/symlink 및 전체 manifest readback 후, 별도 `dist/native-portable/portable-readback/`에 추출하여 기존 venv Python으로 native loader/apply를 검증한다. 이 폴더는 bot home 밖의 납품 검증 산출물이다. 원 project 데이터 open 차단 하에서 실제 10종 예측이 저장 common 행과 일치하므로 원 경로에 우연히 접근해 통과한 것이 아니다.

원 단계 로그는 validation.txt/validation-workflow.txt/validation-final.txt로 구분했다. 이번 관련 회귀+기존 loader 접점 최종 1회는 `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_comparison.py -k 'relocation or all_models_actual_fit_apply_same_common_rows_and_counts'` → **15 passed, 19 deselected in 4.16s**다. 원위치 OFF, explicit/auto manifest, provenance 불변, 외부경로/traversal/symlink/미포함/companion/hash/manifest 누락 거부를 확인했고 나머지 suite는 실행하지 않았다. `validation-relocation.txt`에 명령을 보존한다. 새 ZIP 및 native 결과의 정확 count/size/SHA는 `dist/native-portable/package-report.json`과 `portable-readback.json`이 최종 근거다.
