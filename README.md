# DPD 비교 프로젝트

**처음에는 [한국어 사용 가이드](docs/USER_GUIDE.ko.md)를 읽으세요.** 저장 결과 열람과 새 실험 실행은 서로 다른 절차입니다.

- 소스 저장소: https://github.com/lipstiktubes-archv/dt2612 (`origin`, `main`).
- 구조 개정판 다운로드: [Release·검증 보고서](https://github.com/lipstiktubes-archv/dt2612/releases/tag/organized-r1-source-1) · [ZIP 직접 다운로드](https://github.com/lipstiktubes-archv/dt2612/releases/download/organized-r1-source-1/dpd-comparison-organized-r1.zip) · [SHA256 파일](https://github.com/lipstiktubes-archv/dt2612/releases/download/organized-r1-source-1/dpd-comparison-organized-r1.zip.sha256).
- 구조 개정 ZIP SHA256: `c10cc4d3a4270cf868d8782ce16427e4c0181594926a87cb5f6d07d8e6616f28`. ZIP과 SHA 파일을 같은 폴더에 받은 뒤 `sha256sum -c dpd-comparison-organized-r1.zip.sha256`으로 확인하세요. 소스 ZIP은 GitHub의 Code → Download ZIP으로 받을 수 있습니다.
- 구조: `docs/` 문서, `signals/originals/<sha256>/` 원신호 버전, `signals/processed/` 파생 입력, `results/<run-id>/` 실험 결과.
- 기본 진입 Notebook: `comparison.ipynb` (새 mock ILC/fit을 실행하므로 저장 결과만 보려면 가이드의 읽기 전용 명령을 사용).
- 최신 저장 fractional run: `results/b0582edc0ead464c83b2d957fe0f3f46/`. 10종 drive-reference, 정식 mock PA 평가는 9종이며 x는 `unsupported_band` 미평가입니다.
- [현재 기능·N6705C CH3 정정](docs/reports/N6705C_CORRECTION.ko.md), [기존 납품 안내](docs/reports/DELIVERY.ko.md), [초기/중간 이력](docs/history/README.pre-layout.md).
- 기존 고정 ZIP: `dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip` (SHA256 `7e63af56d2b19994bf45f2361bf14eb33eac623cf2038f5917accc907a2fc46a`), **변경하지 않음**. 새 구조 개정 ZIP은 별도 `dist/organized-r1/`에 생성합니다.

과거 문서/결과의 절대경로는 실행 출처입니다. 실제 이동은 `PROJECT_LAYOUT.json`, 승인된 저장 상태 readback은 `DELIVERY_MANIFEST.json`으로 연결합니다. 원본 메타데이터·수치·고정 ZIP을 새 경로로 덮어쓰거나 재해석하지 않습니다. 장비 연결·RF·전원 운전은 검증/승인되지 않았습니다.

Release ZIP은 검증된 고정 바이트를 그대로 유지합니다. Git 소스에는 게시 연결을 위한 README·가이드 안내와 이를 반영한 `DELIVERY_MANIFEST.json`의 hash만 갱신했으므로 ZIP 안의 게시 전 안내 문구와 차이가 있습니다. 모델·장비제어 코드와 저장 결과는 이 게시 단계에서 변경하지 않았습니다.
