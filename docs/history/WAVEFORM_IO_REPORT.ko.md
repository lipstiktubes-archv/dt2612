# 오프라인 BIN / WV / MAT 파일 I/O 구현·검증 보고

## 완료 범위와 실제 대상

확인 대상은 host `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 기존 `dpd_common.BinFormat/read_bin/write_bin`, xorg의 길이 기반 안전 파서·메타데이터·통계, 현재 venv와 프로젝트 manifest를 먼저 읽었다.

소유 범위 내 **신규 `waveform_io.py`, `tests/test_waveform_io.py`, 본 보고서 및 `artifacts/waveform-io/`만 작성**했다. 다른 worker가 다루는 model/phase/carrier/DVR 파일과 기존 `dpd_common.py`는 수정하지 않았다. 기존 `dpd_common.read_waveform` dispatcher도 그대로이며, 새 기능은 **`waveform_io`의 API/CLI를 명시 호출**해야 한다.

**파일 I/O 전용 최종 79 passed in 1.05s.** 작은 실제 WV→BIN→MAT→WV 왕복, 별도 WV→MAT `convert` CLI, 출력의 독립 SciPy 재읽기를 수행했다. 원본 xorg는 읽기 전용으로만 열어 기존 메타데이터/통계와 일치하고 전후 SHA256이 같음을 확인했다. 모델 학습/전체 suite/다른 notebook/성능 sweep/git/장비/RF/전원 작업 또는 추가 worker는 없었다.

이 작업은 오프라인 파일 변환이다. **WV 전체 변형 지원, 모든 MAT 변형, SG 실제 재생 또는 RF gain/전력 교정 완료를 주장하지 않는다.**

## 실제 지원 matrix

기계 판독용 표: `/home/orca/projects/dpd-comparison/artifacts/waveform-io/support-matrix.json`.

| 형식 / 변형 | 읽기 | 쓰기 | 필수 선택·한계 |
|---|---|---|---|
| header 없는 BIN float32/float64 | 지원 | 지원 | dtype, little/big endian, IQ/QI/planar_IQ/planar_QI를 명시; 읽을 때 samples/rate 필수 |
| 정확한 `TYPE:SMU-WV,0`, 단일 uncompressed IQ block | 지원 | 지원 | int16 LSB-first I,Q, `N*4+1`, SAMPLES/CLOCK/LEVEL OFFS; 아래 writer 범위·rounding 정책 |
| encrypted/다중 segment/추가·unknown WV tag | 거부 | 미지원 | 필수 variant/tag를 추측하거나 무시하지 않음 |
| WV nonzero TYPE suffix / CHECKSUM·CRC 변형 | 거부 | 미지원 | 공식 checksum 알고리즘을 추측하지 않음; 외부 expected SHA256은 별도 지원 |
| MAT Level-5 uncompressed / compressed | 지원 | 지원 | 명시한 complex vector 또는 별도 named I/Q vector; rate 변수명 또는 값 필수 |
| MAT complex64/complex128, row/column vector | 지원 | 지원 | dtype/shape/Fortran column order 및 선택 변수 metadata 유지 |
| MAT separate float32/float64 I,Q vectors | 지원 | 지원 | 이름·orientation 명시, 같은 shape/precision; I/Q 순서 추측 없음 |
| MAT Level-5 big endian | 지원 | **big endian 출력 미지원** | 읽을 때 source endian 보존; 출력 little 변환을 명시해야 함 |
| MAT v4 | 명시 거부 | 미지원 | SciPy 자체 지원 범위보다 이 wrapper의 범위를 좁힘 |
| MAT v7.3/HDF5 compound/reference | 명시 거부 | 미지원 | h5py를 설치하거나 가짜 대체 reader를 만들지 않음 |
| selected cell/struct/sparse/object, 일반 NxM, real Nx2/2xN IQ matrix | 거부 | 미지원 | 모호한 IQ layout/변수 추측 없음; named I,Q 두 vector 방식 사용 |
| MAT 전체 workspace 보존 편집 | 미지원 | 미지원 | 미선택 변수의 **inventory metadata만** 보존, 값은 load/copy하지 않음 |

SciPy 문서상 v6/v7~7.2는 Level-5 계열 reader 범위다. 실제 시험은 **Level-5 압축/비압축 fixture와 독립 big-endian fixture**를 다뤘으며, 모든 MATLAB release/exporter를 각각 검증했다고 부르지 않는다.

## 의존성과 공식 API 직접 확인

초기 project venv와 기본 python 모두 SciPy/h5py가 없었고 venv에는 pip도 없었다. 사용자가 이번 I/O 구현에 허용한 **일반 승인 경로**에서 다음을 실행했다.

`uv pip install --python .venv/bin/python --no-deps scipy`

실제 **SciPy 1.18.1 한 패키지만** 프로젝트 venv에 설치되었다. 기존 NumPy는 **2.5.5**로 유지되었고 system 설치, h5py 설치, human 거절/만료 우회는 없었다. 설치 출력은 `artifacts/waveform-io/scipy-install.txt`다.

설치된 패키지의 공식 docstring/signature를 한 번 직접 확인했다: `scipy.io.loadmat`, `savemat`, `whosmat`, `scipy.io.matlab.matfile_version`. 결과는 `scipy-api.txt`에 있다. `variable_names`, `squeeze_me=False`, `mat_dtype=False`, `verify_compressed_data_integrity=True`, `format='5'`, `do_compression`, `oned_as`, 그리고 **SciPy에 HDF5/7.3 interface가 없다는 설명**을 확인했다. MAT 버전 판정은 실제 라이브러리를 사용한다. PDF URL 변형/다운로드 반복은 하지 않았다.

공유 manifest/lock은 소유 범위 밖이므로 수정하지 않았다. 새 venv에서 이 모듈의 MAT 기능을 재현하려면 승인된 환경에 **`scipy==1.18.1`**을 별도로 준비해야 한다. 재현용 명령은 위 명령의 package를 `scipy==1.18.1`로 pin하면 된다. 설치되지 않은 환경에서는 MAT API가 자동 설치 없이 `UnsupportedFormat`으로 원인을 명시한다. 현재 venv의 실제 MAT 실행은 아래와 같이 완료했다.

## API와 raw 보존 계약

- `waveform_io.py:37` `Waveform`: finite 1-D complex64/complex128 IQ, 양의 sample rate, metadata, source path. IQ는 own-copy/read-only array다.
- `:103,119` `read_bin` / `write_bin`.
- `:156,199` `read_wv` / `write_wv`.
- `:235` `MatSelection`, `:273,337` `read_mat` / `write_mat`.
- `:373,381` 명시 extension dispatch `read_waveform` / `write_waveform`.
- `:442` CLI `self-check` 및 `convert`.

모든 writer는 raw source와 같은 resolved path를 거부하고 기존 출력 파일도 덮어쓰지 않는다. exclusive write를 쓰며, BIN은 변경하지 않은 legacy writer를 **private temporary staging**에만 호출한 뒤 실제 출력에는 exclusive publish한다. 이를 위해 `dpd_common`을 바꾸지 않았다. 현재 runtime의 TMPDIR를 사용한 staging은 자동 정리된다.

파일 역할을 IQRecord의 target/drive/PA-output으로 자동 등록하지 않는다. 특히 xorg라는 이름만으로 x 또는 보정 구동 teacher라고 정하지 않는다. rate resampling, gain normalization, RMS 맞추기, RF 송신 제어가 없다.

## BIN: 기존 API 그대로 사용

저장 format은 기존 `BinFormat(dtype,endian,interleave)`를 그대로 받는다. samples와 sample-rate가 외부에 명시되어야 하며 header에서 알아내지 않는다. 파일 byte 길이가 `samples*2*component_itemsize`와 정확히 같아야 한다. dtype/endian/IQ 순서, source SHA, 외부 rate 출처를 metadata에 남긴다.

기존 BIN reader가 float32도 **complex128로 정확히 widen**하는 계약은 유지한다. 원 component precision/endian은 metadata의 `bin_format`/`component_dtype`/`source_endian`에 보존한다. writer dtype은 caller의 명시 선택이며 float64→float32 선택은 일반 floating-point quantization을 뜻한다. 이를 무손실 변환이라고 주장하지 않는다. overflow/NaN은 거부하고 자동 amplitude scaling은 없다. 읽는 동안 source hash가 바뀌면 거부한다.

## WV: 지원 변형, 길이 기반 binary 파싱 및 checksum 경계

허용 ASCII metadata는 정확히 TYPE/SAMPLES/CLOCK/LEVEL OFFS다. TYPE는 literal **`SMU-WV,0`**만 허용한다. 그 뒤 한 번의 `{WAVEFORM-L:#...}`를 길이로 소비한다.

- SAMPLES=N>0, CLOCK는 finite/positive Hz, LEVEL OFFS는 정확히 두 finite 값이다.
- 선언 L은 **`N*4+1`**, 즉 `#` 한 byte를 포함한다.
- payload는 `N*4` bytes의 signed16 little endian I,Q alternating이며 길이가 확정된 뒤 `frombuffer`한다.
- payload 내 `{`, `}`, `:#` 같은 bytes를 text tag로 검색하지 않는다. **binary brace를 regex로 잘라내지 않는다.**
- 정해진 위치의 종료 `}`와 정확한 EOF를 검사한다. newline도 포함하여 trailing bytes/추가 block은 거부한다.
- 중복 tag, 누락/unknown tag, 과한 숫자 선언, malformed header, 홀수/불일치 payload, 절단, 잘못된 rate/level/type을 거부한다.

근거는 이번 task의 명시 변형과 기존 로컬 xorg parser/report에 전달된 R&S 저자 문서 기록이다. 이번에 공식 WV 원문을 다시 열어 독립 conformance 인증한 것으로 주장하지 않는다.

**checksum:** 공식 알고리즘을 확인하지 못한 checksum-bearing 변형을 구현하지 않는다. `CHECKSUM`/`CRC` tag나 nonzero TYPE suffix를 발견하면 구체적으로 거부한다. literal TYPE0을 허용하는 것과 CRC를 검증했다는 주장은 다르다. optional `expected_sha256`은 외부에서 주어진 exact lowercase 64-hex 해시를 검증한다. 이는 WV 내부 checksum 규칙의 대체 구현이 아니라 원본 식별 검증이다. 외부 expected hash 없이 구조만 맞는 payload 변조를 모두 잡는다고 주장하지 않는다.

### WV 디지털 좌표와 쓰기 quantization

읽기는 **`(I+jQ)/32768`**이다. LEVEL OFFS는 수치와 원래 tag 문자열을 metadata로 보존할 뿐 적용하지 않으며, 실제 RF gain을 추측하지 않는다.

- reader는 저장된 int16 전 범위 **[-32768,32767]**을 읽는다.
- writer는 기존 R&S generator 범위 기록에 맞춘 보수적 **[-32767,32767]**, 즉 각 I/Q component **±0.999969482421875**만 지원한다. 따라서 저장된 -32768을 읽을 수 있어도 digital -1.0을 이 writer로 다시 쓰려 하면 명시 거부한다.
- caller가 **`rounding='nearest_ties_even'`**을 명시해야 하며 `np.rint`를 사용한다. 반올림 전 component range를 검사하므로 한계 밖 값을 round/clip하여 안으로 넣지 않는다.
- LSB **3.0517578125e-05**, component 오차 bound **1.52587890625e-05**, complex-magnitude bound **2.1579186437577746e-05**다.
- 자동 RMS/amplitude scaling 및 clipping은 없고, range 오류는 파일 생성 전 거부한다.
- 같은 supported source의 CLOCK/LEVEL OFFS 숫자가 바뀌지 않으면 원래 tag spelling을 보존한다. 새 파일의 sample count/length는 실제 samples로 쓴다.

이 writer는 **명시 SMU-WV 변형 파일 생성**일 뿐 실제 SG 재생/장비 적합 확인이 아니다.

## MAT: 변수·형태·rate를 추측하지 않음

`MatSelection`은 다음을 모두 명시해야 한다.

1. `complex_variable='...'` **또는** `i_variable='...',q_variable='...'`.
2. `shape='row'` 또는 `'column'`.
3. `sample_rate_variable='...'` 또는 `sample_rate_hz=...`. 둘 다 주면 값이 정확히 일치해야 한다.

이름 충돌, SciPy가 조용히 무시할 수 있는 underscore/잘못된 MATLAB identifier, 미선택/누락 변수, real-only 값을 complex IQ로 해석하는 추측을 거부한다. 별도 I/Q는 두 실수 vector의 shape/float precision이 같아야 한다. 임의 2-column matrix를 I/Q라고 추측하지 않는다.

파일의 bounded immutable snapshot을 만들고 **같은 bytes**에 public SciPy version/directory/load pass를 적용한다. directory에서 변수명 중복, 선택 vector shape/samples/class 및 scalar rate를 preflight한다. 실제 selected variables만 `loadmat(variable_names=...)`로 읽고 compression integrity를 검사한다. complex64/complex128, 실수 component precision, 원 row/column shape, F column order, 원 container endian, 선택 변수 metadata, header/version/globals 및 미선택 변수 inventory를 보존한다. rate scalar의 dtype/shape도 기록하고 재쓰기에서 보존한다. float64에 정확히 담을 수 없는 integer sample-rate는 조용히 반올림하지 않고 거부한다.

쓰기에는 compression boolean과 endian 정책을 명시한다. public `savemat`에는 big-endian output option이 없으므로:

- little-endian source의 `endian='preserve'` 또는 명시 `'little'`은 지원한다.
- big-endian MAT/BIN source의 `'preserve'`는 거부한다.
- caller가 **`endian='little'` 변환을 명시**하면 수치·precision·orientation을 유지해 쓴다. source endian metadata도 남긴다.

같은 selection의 selected waveform/rate roundtrip을 검증했다. **새 MAT의 header/creation text, 압축 byte stream, 미선택 workspace 값 전체를 byte-for-byte 보존한다는 기능은 아니다.** 미선택 변수는 inventory만 보존하며 출력에 copy하지 않는다고 audit에 명시한다.

## 크기 상한과 입력 오류

실제 default limits:

- file bytes **67,108,864 (64 MiB)**.
- samples **8,000,000**.
- WV 전체 header **8,192 bytes**, 개별 declaration **512 bytes**.
- MAT variable count **64**.

빈/비정규 입력 파일, oversized file/sample declaration, 잘못된 dtype/shape, NaN/Inf, rate 충돌, source overwrite 등을 거부한다. MAT compressed integrity와 selected dimensions를 실제 라이브러리로 검사하되, **이 구현은 악의적인 decoder resource 사용을 격리하는 sandbox가 아니다**. file-size cap과 selected sample cap이 전체 peak RAM/CPU의 hard cap이라는 주장은 하지 않는다.

## TDD와 실제 최종 테스트

`tests/test_waveform_io.py`를 먼저 작성하여 구현 전 collection 실패 RED를 보존했다. 첫 구현 표적 실행은 **76 passed in 0.88s**였다. 이어 immutable MAT snapshot, endian-preserve 명시성, compressed corruption/과한 dimensions, integer rate precision, writer header limits 등 작은 회귀를 추가했다.

최종 I/O 표적만 **1회**:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_waveform_io.py -q --basetemp=artifacts/waveform-io/final-tests --junitxml=artifacts/waveform-io/final.xml`

실제 **79 passed in 1.05s**. 기존 model/phase/다른 suite나 notebook은 실행하지 않았다.

검증은 다음을 포함한다.

- BIN의 dtype/endian/interleave 조합을 independent `struct.pack` bytes와 직접 비교.
- WV binary payload 안의 brace, little-endian signed I/Q와 -32768 reader, 정확한 header/길이/EOF, malformed/과도한 선언/홀수/빈 payload/중복/unknown/암호화/다중segment/checksum 변형 거부.
- WV writer bytes의 독립 `struct.pack` 비교, half-LSB ties-to-even, 오차 bound, range fail-closed, 자동 scaling/clipping 부재.
- MAT v5 compressed/uncompressed, complex64/complex128 및 row/column, separate named I/Q, scalar rate argument/variable, 실제 SciPy independent readback.
- 직접 구성한 **big-endian MAT Level-5 bytes**를 읽고 source endian을 확인; preserve-big write는 거부하고 explicit little conversion만 허용.
- MAT version/class/이름/shape/rate/finite/크기/duplicates/compressed corruption/v4/v7.3 거부.
- 실제 xorg full-record metadata/stat/hash 일치 및 raw 읽기 전용 보존.

## 작은 실제 CLI 변환과 재읽기

다음 CLI를 실제 실행했다.

`OPENBLAS_NUM_THREADS=1 .venv/bin/python waveform_io.py self-check --output artifacts/waveform-io/cli-run --xorg /home/openclaw/.config/orca/agent-session-attachments/d00621d9-8fc9-4ea7-b258-63fe5228c6b5/xorg.wv --expected-sha256 0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44 --prior-json artifacts/xorg_analysis.json`

3 samples의 known IQ에서 **WV → float64 big-endian QI BIN → compressed complex128 MAT column → WV**를 수행했다. decoded IQ가 BIN/MAT에서 array-equal하고 WV의 처음/마지막 bytes가 같았다. writer와 inverse의 공통 오류로만 통과하지 않도록 WV int16/BIN float64 bytes 및 MAT container/compression marker를 독립 검사했다.

원본 complex64 known IQ 대비 최대 component quantization error는 **1.4618970453739166e-05**, component bound **1.52587890625e-05** 이내였다. 뒤의 decode/float64 BIN/MAT/재-WV 단계 추가 오차는 0이었다.

별도 공개 `convert` subcommand도 실행했다.

`OPENBLAS_NUM_THREADS=1 .venv/bin/python waveform_io.py convert artifacts/waveform-io/cli-run/known.wv artifacts/waveform-io/cli-run/converted.mat --output-complex-variable converted_iq --output-shape column --output-rate-variable fs_hz --mat-compression no --mat-endian little`

출력은 실제 **3×1 complex128**, fs_hz=1,000,000, uncompressed little-endian MAT였다. CLI가 출력 파일 SHA를 read back했고, 별도로 `scipy.io.loadmat`로 **정확한 변수명/shape/값/rate**를 읽어 원 known WV의 decoded IQ와 array-equal함을 확인했다. 증거는 `cli-convert.txt`, `cli-readback.txt`다.

실제 산출물 기준 경로:

`/home/orca/projects/dpd-comparison/artifacts/waveform-io/cli-run/`

`known.wv`, `known.bin`, `known.mat`, `back.wv`, `converted.mat`, `verification.json`이 있다. full xorg를 새로 쓰거나 모델 입력/teacher로 사용하지 않았다.

## 실제 xorg 원본 보존과 통계 일치

원본 경로:

`/home/openclaw/.config/orca/agent-session-attachments/d00621d9-8fc9-4ea7-b258-63fe5228c6b5/xorg.wv`

읽기 전/후 및 마지막 `sha256sum` 모두:

`0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44`

- 파일 bytes **7,864,414**, samples **1,966,080**, CLOCK **1,966,080,000 Hz**.
- tags: `TYPE:SMU-WV,0`, `SAMPLES:1966080`, `CLOCK:1966080000`, `LEVEL OFFS:8.13,0.0000`.
- 선언 WAVEFORM length **7,864,321**, payload `[93,7864413)`, bytes **7,864,320**, 종료 brace offset **7,864,413**, trailing 0.
- digital peak **0.9999545522882566**, RMS **0.3921115890926256**, mean power **0.15375149830074405**, PAPR **8.131411670757743 dB**.
- DC I/Q **1.0238339503606161e-07 / 2.16066837310791e-08**.
- 기존 `artifacts/xorg_analysis.json`의 header와 counts-domain peak/RMS가 명시 tolerance1e-8 counts 이내에서 일치했다.

이 통계는 저장된 digital IQ만 설명한다. LEVEL OFFS로 RF gain을 보정하지 않았고, 이 파일의 원신호 x/보정 구동 teacher 역할이나 RF 품질을 결정하지 않았다.

## 실제 증거와 SHA256

`/home/orca/projects/dpd-comparison/artifacts/waveform-io/`:

- `red.txt/xml`, `green.txt/xml`, `final.txt/xml`.
- `scipy-install.txt`, `scipy-api.txt`.
- `cli-self-check.txt`, `cli-convert.txt`, `cli-readback.txt`, `cli-run/verification.json`.
- `support-matrix.json`, `candidate.sha256`, `output-files.sha256`, `xorg-final.sha256`, `unchanged-contracts.sha256`.

실제 source hashes:

- `waveform_io.py`: `878df3ccad6808bf78f0f7bdc1eec037251270b074843509705e3d8e987bc0a2`.
- `tests/test_waveform_io.py`: `b4e655b23aeeafd223ac12a15a6ea276442a0f138f39139b0ed0dd00d15f3090`.

실제 작은 출력 hashes:

- known/back WV 모두 `370e7345425a379b81c9fc3f21fd9867e0a9f6ff6f2c614fcfba871eb5550caa`.
- BIN `95b76548ceb0736b492868ee6a03f2b4964301f9cd46062ea1b915747602e16a`.
- compressed MAT `19deb7202befcd86182eb150c389f80d7aab992bd8386a2589849d3691996a0b`.
- uncompressed converted MAT `07e5777f40d05a7038d39ab61c7f8451cbc6edb72406e73c34d2dc1f6c7f0ebe`.

MAT header의 creation 정보 때문에 다른 시점의 새 MAT가 같은 file SHA가 된다고 보장하지 않는다. 위 hash는 **실제로 보존한 이번 산출물**의 식별자다. 수치·dtype·shape roundtrip과 byte-identical file 재생성은 구분한다.

기존 `dpd_common.py`는 같은 `28346ebf1bcaa61d8dcc6f5dac8e5877de272762276cd101ca8b160542059c87`이며 manifest/lock도 수정하지 않았다. phase/model 관련 공용 source/report/artifacts는 이 worker의 변경 대상이 아니었다.

**남은 한계:** WV checksum/암호화/다중segment/unknown variant, MAT v7.3/HDF5 compound/reference, MAT big-endian 쓰기/전체 workspace 편집, SG 실제 재생 및 RF 교정은 지원·검증하지 않았다. 허용한 narrow WV와 selected-vector MAT Level-5/BIN의 실제 I/O 구현·표적 검증·변환 증거는 완료했다.
