# PA FORWARD surrogate

**[독립 Notebook](notebooks/pa_surrogate.ipynb) · [Windows VS Code 사용 가이드](docs/PA_SURROGATE_GUIDE.ko.md) · [입력 선언 예제](docs/examples/pa_surrogate_pair.template.json)**

회사 로컬 `.bin` / 지원 `.wv`의 실제 PA 인가 입력 **u → 대응 관측 출력 y**로 NumPy memory-polynomial LS/Ridge forward 모델을 만듭니다. 원본 등록, 명시 형식 진단, 동결 정렬, 누수 방지 고정 holdout, 학습·평가·native 저장/재로딩, 추가 데이터 후보학습·회귀검사·승격/거부를 제공합니다. 회사 파일 업로드는 필요 없습니다.

## 시작

기존 환경을 사용해 Notebook의 `SYNTHETIC=True`로 Run All 하세요. 작은 합성 입력은 실행 중 생성되며 다른 Notebook, 원신호, 과거 results는 필요 없습니다. 실측 사용은 가이드에 따라 JSON template를 편집하고 `SYNTHETIC=False`로 선택합니다. BIN schema가 모호하면 실행을 거부하며, WV는 SMU-WV,0 단일 signed16 little-endian IQ subset만 지원합니다.

Runtime 의존성은 **NumPy만**입니다. Notebook/검증 의존성은 별도이며 Windows 설치·회사 CA 설정은 가이드를 따릅니다. SciPy, matplotlib, torch, OpenDPD, 장비 드라이버는 필요 없습니다. Headless 실행기는 이전 사용 명령 호환을 위해 `execute_scenario_notebook.py`라는 이름을 유지하지만 PA Notebook만 실행합니다.

## 브랜치 범위와 보존

`feat/pa-surrogate`의 최신 tree는 PA 전용입니다. DPD 10종, ILC 실행기, RF/전원 제어, 대량 결과/원신호와 전역 배포 metadata는 추적에서 제외했습니다. `main`, 태그, Release와 과거 commit은 그대로이며 GitHub 과거 이력에는 이전 전체 프로젝트가 남습니다. 기존 로컬 원본/결과도 삭제하지 않았습니다.

`pa_common.py`, `pa_waveform_io.py`, `pa_interpolation.py`, `data_contract.py`는 실제 필요한 순수 IQ/BIN/WV/정렬 응답/그룹 분할만 제공합니다. DPD inverse/teacher, NN/OpenDPD 연동, 실장비 제어는 구현 범위가 아닙니다. 합성 검증은 실측 PA 정확도·물리 교정·RF 안전 보증이 아니며 Windows native end-to-end 실행은 미검증입니다.

현재 PA 전용 clean-tree 검증은 [PA_ONLY_VERIFICATION.ko.md](docs/reports/PA_ONLY_VERIFICATION.ko.md)를 보세요. `PA_SURROGATE_*` 보고서/manifest/해시는 이전 `66eaa2b` 게시의 역사적 기록이며 현재 tree 검증이 아닙니다.
