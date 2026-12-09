# DPD 비교 실험 — 공통 기반, mock 전용

## 최종 fractional ILC·보호 통합 개정판

**현재 ZIP:** `dist/fractional-final/dpd-comparison-fractional-final.zip` (SHA는 같은 폴더의 `.sha256`). 현재 설명은 `FRACTIONAL_ILC_REPORT.ko.md`와 이 안내를 우선한다. 기존 `dist/native-portable/dpd-comparison-offline.zip` 및 아래 이전 안내는 **중간본/이력**이다.

`comparison.ipynb`의 기본 경로는 독립 calibration의 frozen fractional plan을 실제 ILC 매반복 raw acquisition에 적용한다. TX512/RX480·명시 origin·finite FIR common support·부분 업데이트/고정 수렴 scope를 기록한다. 실제 8파형×6회=48회 ILC로 생성한 teacher로 10종을 fit/apply했다. 정식 PA 평가는 **9종 평가, x는 unsupported_band/unevaluated**이며 10종 drive-reference 비교와 raw 실패자료를 보존한다. 대역 gate를 완화하거나 identity로 우회하지 않았다.

같은 진입점에서 public ProtectionGate를 실제 pre-transmit/post-measurement/pre-update에 연결한 11개 MockSG closed-loop 시나리오를 수행했다. 양 E3632A 각각의 CH3 OFF/readback, UNKNOWN/stale/stop/OFF미확인/한도 누락 및 다음 TX/measure 0을 확인했다. production session adapter는 포함되나 실제 장비/네트워크/RF 운전은 하지 않았다.

- 실행 증거: `artifacts/comparison/comparison.fractional.recovered.ipynb` (첫 IPC 실패 후 checkpoint 복구 IPC 1회, 원 ILC/fit 반복 없음).
- 완료 run: `artifacts/comparison/runs/b0582edc0ead464c83b2d957fe0f3f46`.
- 읽기전용 휴대 검증: 추출 root에서 `python package_fractional.py --verify-unpacked` (새 fit/ILC/TX/Notebook 없음).
- 승인된 새 mock 실행: `.venv/bin/python execute_comparison_notebook.py --output-notebook comparison.new-fractional.ipynb` (실제 새 ILC/fit 수행).
- typed 사용자 raw file/callback, 원점·rate·unit·plan 및 실제 운영 확인사항: `FRACTIONAL_ILC_REPORT.ko.md`.

## 이전 identity 중간본 통합 안내 — 아래 명령·지원 범위는 당시 이력

오프라인 최신 패키지는 `dist/native-portable/dpd-comparison-offline.zip`이며 사용법은 `DELIVERY.ko.md`다. 완료 run은 `comparison.load_run(run_dir, relocation_manifest='DELIVERY_MANIFEST.json')`로 native 이식 로드할 수 있고 패키지 조상의 manifest는 자동 인식한다. 원 JSON/audit는 보존하며 포함 모델·companion·전체 payload hash를 검증한다. manifest 없는 옮긴 run·외부 경로·traversal·symlink·미포함/hash 불일치 fallback은 거부한다. 이는 완료 state의 read/apply이며 실측/실장비나 불완전 checkpoint 이식 지원이 아니다.

`comparison.ipynb`는 실제 i–x 10종 + standalone mock ILC의 공통 비교, 선택 ii 후보의 BIN/MAT/WV export/readback, 상태형 mock SG/SA·전원 gate 및 별도 고정 fractional calibration을 연결한다. 설정과 new/reuse/resume 선택은 첫 cell에 표시한다. 아래 기존 공통 기반 설명은 초기 단계의 이력이며 최신 지원 범위는 `COMPARISON_REPORT.ko.md`를 따른다.

이미 준비된 `.venv`에서 새 실험을 하려면 `.venv/bin/python execute_comparison_notebook.py --output-notebook comparison.new.executed.ipynb`를 사용한다. **이 기본 모드는 실제 새 8-waveform ILC·모델 fit·평가를 수행한다.** 기존 출력명은 거부하므로 새 Notebook 출력명을 지정한다. 전체 suite/과거 Notebook 실행이나 재설치는 필요하지 않다.

기존 검증 결과를 보존하고 새로운 후단 self-check만 실행하려면:

```sh
.venv/bin/python execute_comparison_notebook.py --reuse-comparison artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d --output-notebook comparison.final.executed.ipynb
```

이 명시 reuse는 저장된 실제 10종/ILC 결과·설정·state를 확인하고 **새 성능 sweep으로 표시하지 않는다**. 불완전 metrics checkpoint 복구 전용 `--resume-from <checkpoint>`는 별개이며 실제 ILC/fit을 반복하지 않는다. reuse와 resume를 함께 지정하지 않는다. 최신 검증 실행본은 `artifacts/comparison/comparison.final.executed.ipynb`, 새 후단 결과 위치는 `artifacts/comparison/latest-final-workflow.json`이다.

mock 비교는 identity/full-valid ILC 계약이다. fractional section은 별도 analytic calibration에서 추정한 고정 manifest를 독립 capture에 적용하며 전체 10종 ILC에 적용했다고 주장하지 않는다. SG/PA level·path calibration·전원 threshold는 **가상 fixture**다. SA echo FFT ACLR은 toy PA NMSE/FSW 실측과 별개이며 실제 transport/RF/전원·장비 접속·실측 import adapter는 미구현/disabled다. 파일 역할이나 rate/정규화를 추측하지 않는다.

## 초기 공통 기반 이력

승인 문서: `/home/openclaw/.orca/bots/bot-7/dpd-project-brief.md` 전체를 읽고 신규 독립 경로 `/home/orca/projects/dpd-comparison`에 구현했다. 이 단계는 10종 DPD/ILC의 완성본이 아니다. 기존 프로젝트 코드 복사/변경 및 git init/commit/push/PR은 하지 않았다.

## 실행

프로젝트 루트에서:

```sh
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.lock.txt
.venv/bin/python -m pytest -q
.venv/bin/python execute_notebook.py
```

현재 `.venv`는 준비되어 있다. notebook이 주 실험 진입점이고 `execute_notebook.py`는 headless 실행 검증 도구이다. notebook 첫 셀에 TX/획득 길이·샘플레이트, seed, dtype/endian/interleave, 합성 생성 분포, 디지털 peak/RMS, 데이터 분리, 출력 경로가 모여 있다. 루트에서 순서대로 실행하거나 검증 도구를 쓴다. 검증 도구는 프로젝트 전용 커널/설정만 만들며 사용자 전역 kernelspec을 등록하지 않는다. notebook 단위 실행은 `.venv`의 ipykernel을 선택해야 한다.

## 구현

- `dpd_common.py`: 독립 함수/명시적 인자 기반 config와 IQ 유효성 검사, raw bin read/write, 디지털 한도 검사, in-memory mock transport, 재현 가능한 split, 모델 실행 차단 상태.
- bin은 **float32/float64 컴포넌트만** 지원한다. little/big endian과 IQ/QI/planar_IQ/planar_QI를 반드시 지정한다. 읽기는 예상 샘플 수도 반드시 지정한다. 형식 자동 추정, header/offset, integer ADC 정규화는 없다. 잘못된 크기/NaN/Inf/변환 overflow는 거부한다. float32 선택에 따른 반올림은 가능하지만 자동 scaling은 없다. 같은 byte 길이의 잘못된 endian/layout을 데이터만으로 판별할 수 없으므로 검증된 외부 메타데이터가 필요하다.
- peak=`max(abs(I+jQ))`, RMS=`sqrt(mean(abs(I+jQ)**2))`, PAPR은 이 비율이다. 단위는 **합성 디지털 진폭**이다. W/V/dBm/실제 PA 한도를 뜻하지 않는다. peak/RMS 둘 중 하나라도 미지정·비유효하면 setup/송신이 차단된다. setup 후 readback, 송신 직전 설정 비교/샘플 길이/한도 재검사를 한다. 입력 파형을 임의 변경하거나 scaling하지 않는다.
- mock 획득은 마지막 파형의 **echo**이며 PA/계측기 모델이 아니다. TX/획득 길이와 rate가 같아야 한다. ACLR은 `None`으로 명시한다. 실제 SG/SA setup, IQ 계측, RF, 전원 기능과 주소/SCPI/네트워크 장비 연결 코드는 없다.
- split 기본은 contiguous이며 경계별 guard 표본을 버린다. seed는 합성 생성/opt-in iid 모드에 쓰인다. contiguous는 seed와 무관하게 결정적이다. iid는 시계열 중첩 window에 부적합하다. guard는 향후 모델 메모리/정렬 지연 확정 후 정해야 하며 현재 예시는 누설 방지 보장이 아니다. 전처리/모델 fit은 향후 train에만 적용해야 한다.
- MAT/WV는 검증된 변수명·버전·구조 및 샘플이 없어 명시적으로 `NotImplementedError`를 낸다. 장비 명령을 구현한 것처럼 표시하지 않는다.

## 현재 구현과 남은 모델 범위

viii의 **Model A GMP+고정 ELM joint LS/Ridge 프로토타입**은 `model_a.basis/fit/apply`로 실행 가능하다. Adam/역전파 사전학습은 없다. 재현 가능한 5-seed 합성 비교와 같은 열 수 GMP 대조를 제공한다. `run_model`은 10종 통합 dispatcher가 아직 없어 viii에도 명시적으로 별도 API를 안내한다. 그 registry의 실행 불가 표시는 Model A 프로토타입 자체의 실행 불가를 뜻하지 않는다.

최신 사용자 확정: GMP+DVR은 통합 모델·공동 추정 방향이며 `->`는 잔차 보정이다. `+`를 출력 합산/특징 결합 중 하나로 다시 질문하지 않는다. viii은 item21 e573 기준 **A 우선 / C 후속 후보 / B 보류**다. C/B는 구현하지 않았다.

DVR 원정의·잔차 기준면/학습 목표/NN 입력·반송파 처리 및 실제 ILC target/기존 baseline 자료는 아직 없다. 10종 전체 비교와 standalone ILC는 미완료다. 실제 정렬·동작점 holdout·복잡도 비교와 실제 모델/PA 평가를 후속으로 구현한다. ILC를 물리적 최적해라고 가정하지 않는다.

사용자가 모델명을 정정하여 지정 전원은 literal **N6705C CH3**로 확정됐다(Item21 e780). exact IDN/resource와 유한 timeout의 caller-owned VISA session에서 기존 restricted SCPI 측정·CH3 OFF/readback을 사용한다. 두 E3632A 각각의 과전류만 CH3 OFF를 허용하며 타채널 write/ON/자동 재arm은 없다. **67개 표적 fake-session 검사 통과**는 실장비 검증이 아니다. 실제 identity·임계값·응답시간, SG/PA 기준면 한도·교정 및 운전승인은 별도 조건이며 소프트웨어만으로 하드웨어 보호를 보장하지 않는다. 현재 납품본은 `dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip`; `N6705C_CORRECTION.ko.md`를 따른다. 구 N6750C 문서·ZIP은 보존한 중간 이력이다.

## 후속 비교 데이터 계약 반영

`data_contract.py`에 표적/구동/관측 출력 역할, mock/measured/unevaluated 출처, 정렬·gain·기준면·유효 구간 메타데이터와 원본 파형/반복 캡처 연결 묶음 단위 분할을 추가했다. `split_indices`는 배열 처리 진단용이며 비교 평가에는 `grouped_split`을 사용한다. 단일 합성 파형인 notebook 예시는 독립 묶음이 부족하여 일반화 결과를 미평가로 남긴다. 고정된 기존 출력 IQ는 다른 구동 후보의 성능으로 재사용할 수 없다. 구체적인 계약과 미구현 ILC 인터페이스 제안은 `COMPARISON_CONTRACT.ko.md`에 있다.

## 공통 지표 / 시각화

`metrics.py`는 명시적 target/drive/output ID·공통 유효 구간을 요구하는 NMSE, 양측 FFT PSD, 주·좌·우 명시 대역을 적분하는 ACLR 추정, AM 진폭·위상 배열을 제공한다. `plots.py`는 독립 Power Spectrum / AM-AM / AM-PM 함수를 제공하며 `(ax, data)`를 반환한다. 자동 gain fitting/동기화/신호 재정규화는 없다. 관측 출력은 기존 대응 구동 ID·출처 검사를 통과해야 한다.

PSD는 입력 진폭 단위²/Hz이지 절대 RF 전력이 아니다. ACLR은 FFT 추정으로 FSW 실측과 구분하며 관측 대역 누락은 측별 미평가다. AM-PM은 [-π, π) wrap이고 양쪽 중 threshold 이하 진폭의 위상을 제외한다. 자세한 FFT/window 정규화·단위·경계 정책과 API는 `METRICS.ko.md`에 있다.

Notebook 첫 셀에 추가 설정을 모았고 `synthetic_metrics_demo.py`의 명시적 합성 fixture를 통해 수치 결과와 세 inline plot을 표시한다. 실제 PA/DPD 성능 또는 일반화 검증이 아니다. PNG는 `artifacts/synthetic_power_spectrum.png`, `artifacts/synthetic_am_am.png`, `artifacts/synthetic_am_pm.png`다. 추가 표적 테스트만 실행하려면:

```sh
MPLCONFIGDIR="$PWD/.runtime/matplotlib" .venv/bin/python -m pytest -q tests/test_metrics.py
```

## Model A 사용 / 합성 smoke

수학적 타당성·설계 가정·정규화와 ridge 의미·API·연구 노트 대조는 `MODEL_A.ko.md`에 있다. 기본 hidden 입력은 현재/과거 |x|², bias는 Uniform[-1,1]이며 복소 상수 출력 절편은 없다. 훈련 전용 RMS/모든 층 고정 random 가중치/기저 순서를 apply에서 재사용하고 원래 참조 구동 단위로 출력한다. ILC 전체 궤적도 grouped split에 포함한다. 구동 참조 재현 NMSE는 PA 출력 NMSE/ACLR과 구분한다.

`model_a_storage.save_state(state, path)` / `load_state(path)`는 pickle 없는 버전 NPZ에 실제 모든 W/b와 RMS·계수·config·기저 순서를 저장하고 배열 해시를 확인한다. Smoke는 모델별 archive의 재로딩 예측 동일성을 실제 검사한다. 5-seed 결과에는 중앙값/전체 범위, 정확한 공통 유효 구간, 기저·파라미터·부분 연산/저장 비용을 포함한다. 위상 등변성은 공통 **상수 위상**에 한정하고 시간변화 위상/CFO/실제 PA 전체에 대한 보장은 아니다.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python model_a_smoke.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python execute_notebook.py
```

예산은 합성 6파형×256표본, A seed0..4, hidden1층8nodes/output3taps와 두 GMP 대조군이다. 전체 1/2층×8/16/32/64nodes×3/5/9taps sweep은 하지 않았다. 설정은 모두 수용한다. `artifacts/model_a_smoke.json`에 고정 split, seed/config, 정규화·rank/condition, PAPR, fit/apply 시간과 파형별 결과를 저장한다. 이 결과는 진짜 ILC/실측 PA가 아니며 기존 nb_warp_hgmp 성능을 재현한 것이 아니다. Frequency-weighted LS는 계획만 있고 미구현이다.

실제 실행 증거와 결과는 `REPORT.ko.md`, 실행 notebook은 `artifacts/experiment.executed.ipynb`에 있다.
