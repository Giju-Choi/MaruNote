# Maru Note (마루 노트) v1.30

**가볍고 편안한 데스크톱 마크다운(`.md`) 뷰어 & 에디터**

제작사: **ARA Soft** · GitHub 저장소: https://github.com/Giju-Choi/MaruNote

Python(`PySide6`)으로 제작되어 무거운 웹 브라우저 엔진 없이 빠르게 실행되며, 일반 메모장이나 워드처럼 직관적인 편집 경험을 제공합니다.

## 주요 기능

- **파일 비교 및 원문 ↔ 수정본 비교 (`Ctrl+Shift+D` / `Ctrl+Alt+D`)**:
  - **좌우 파일 비교 (`Ctrl+Shift+D`)**: 하단 탭에 보라색 `비교` 아이콘·`[비교]` 제목으로 구분되는 전용 비교 탭에서 두 파일·열린 탭을 나란히 비교하고 선택 블록 좌/우 반영(`Ctrl+Z`) 및 원본 인코딩 보존 저장을 지원합니다.
  - **원문 ↔ 수정본 비교 (`Ctrl+Alt+D` · SSD 임시저장 · `<space>`/`<br>` 전용 반영)**: 청록색 `[원문·수정본]` 전용 탭에서 왼쪽 `원문(읽기 전용)`을 보호한 채 오른쪽 `수정본`을 `~/.maru_note/drafts/`(SSD)에 자동 임시저장합니다. 작업 중 **텍스트 변경은 제외하고 공백(`<space>`)과 줄바꿈(`<br>`/`\n`)만 선택적 또는 일괄로 원문에 반영**해 검토할 수 있으며, 사용자가 **`완료 · 원문 저장`**을 누를 때만 실제 디스크 원문 파일이 원자적으로 업데이트됩니다.
- **마크다운 태그 미리보기·검색 & 문서별 태그·해시 요약 (`Ctrl+Shift+G`)**: 상단 `+ 태그` 칩 바에서 YAML `tags:` 태그를 추가·삭제하고 본문 내 `#태그`를 자동 인식해 강조합니다. 왼쪽 사이드바 **`태그`** 탭에서 클릭 한 번으로는 재사용 가능한 단일 **`[미리보기]` 탭**에 내용을 바로 확인해 탭이 과도하게 쌓이지 않으며, **`열기`** 버튼(또는 `Enter`·더블클릭·상단 **`탭에 고정`**·편집·`Ctrl`/`Shift` 다중 선택) 시에만 탭에 고정됩니다. **`문서별 태그·해시 검색 및 출력`** 창에서도 부분 일치·다중 태그(`AND`/`OR`)·자동완성 검색, 체크박스 다중 열기, 요약 표 `Ctrl+클릭` 열기, 본문 제외 태그·`# 제목(해시)`·`SHA-256` 해시 리포트 출력을 지원합니다.
- **세련된 벡터 아이콘 툴바 & 위지윅(WYSIWYG) 편집**: 굵게, 기울임, <u>밑줄</u>(`Ctrl+U`), 취소선, ==형광펜 강조==(`Ctrl+Shift+H`), 인라인 코드, 원클릭 서식 지우기(`Ctrl+\`), 제목(H1~H4), 목록·체크리스트, 인용구, 코드 블록, 표, 구분선, 링크·이미지 삽입
- **문서 성격에 맞는 깔끔한 모드 전환**: 마크다운(`.md`) 문서는 4가지 모드(`편집` · `원문` · `분할` · `읽기`), 그 외 텍스트·코드(`.sql`·`.py`·`.bat`·`.cmd`·`.json`·`.txt` 등) 파일은 **`편집` · `읽기`** 2가지 모드만 제공해 원문을 안전하고 직관적으로 수정/열람할 수 있으며, 방해 없는 **집중 모드(`F11`)**를 지원합니다.
- **하단 멀티 탭 & 세션 자동 복원**: 확장자/사용자 색상별 탭 아이콘, 마지막 탭 옆 `+` 버튼, 탭 우클릭 메뉴(이름 바꾸기 · 다른 탭/오른쪽 탭/**모든 탭 닫기(`Ctrl+Shift+W`)** · 즐겨찾기 · 폴더 열기 · 비교), 종료 후 재실행 시 열려 있던 탭·임시 메모·비교 탭 자동 복원
- **사이드바 (`목차 | 폴더 | 태그` · ★ 즐겨찾기 · 내 컴퓨터)**: 제목/차이 구조 목차 이동, **태그 직접 검색 및 다중 선택 파일 열기**, **즐겨찾기**, **폴더/파일 사용자 색상 · 메모(Remark) 라벨**, **확장자별 구분 아이콘**, **폴더 더블 클릭/`Enter` 진입**, **파일 원클릭 `[미리보기]` · `열기`/더블클릭/`Enter`/`탭에 고정` 핀 고정(`Ctrl`/`Shift` 다중 열기 · PDF 포함)**, **저장 시 왼쪽 폴더를 기본 저장 위치로 자동 지정**, 드라이브 루트에서 **`내 컴퓨터`(로컬 드라이브 · 클라우드 드라이브)** 상위 탐색 지원
- **외부 파일 변경 감지 & 자동 저장**: 다른 프로그램이 파일을 수정하면 알림 배너로 안전하게 다시 불러오며, 설정에서 자동 저장(2.5초) 활성화 가능
- **단일 창 실행 & 작업 관리자 식별**: 파일 연결 실행 시 기존 창 새 탭으로 열리며, 네이티브 런처(`MaruNote.exe`)를 통해 Windows 작업 관리자에 `Maru Note` 이름·아이콘·메모리 사용량이 표시됨
- **코드 블록 및 `.sql` · `.py` · `.bat` / `.cmd` · `.json` 파일 구문 강조 + 인코딩 보존**: 외부 라이브러리 추가나 용량 증가 없이(0 KB) **UTF-16 LE/BE(SSMS 기본 인코딩) · UTF-8 BOM · CP949** 등 다양한 인코딩 및 **CRLF/LF 줄바꿈**을 자동 감지·보존하여 글자 벌어짐 없이 열고 저장하며, `.sql`(키워드·T-SQL 프로시저 키워드·함수·데이터 타입·`@변수`·`N'...'` 문자열·주석), `.py`(키워드·함수·클래스/데코레이터·문자열·`#` 주석), `.bat`/`.cmd`(Windows 배치 명령어·환경 변수 `%VAR%`/`!VAR!`/`%~dp0`·`::`/`REM` 주석·`/옵션`·`:라벨` 목차), `.json`(키·문자열·숫자·`true`/`false`/`null` 구분, 상위/하위 키 목차, Tab 2칸 들여쓰기, 전용 `{}` 아이콘) 구문 강조를 지원합니다.
- **GitHub Releases 자동 업데이트 확인**: 실행 시 백그라운드 자동 업데이트 확인 알림 배너 및 `도움말 → 업데이트 확인...`에서 최신 버전·릴리즈 노트를 확인하고 초경량 업데이트 파일을 바로 다운로드
- **PDF 직접 뷰어 · 고급 텍스트 편집 · 서명/도장 · 페이지 편집 및 다양한 형식 저장/변환**:
  - **PDF 직접 열기 (`Ctrl+S` 원자적 저장)**: `.pdf` 파일을 변환 없이 원본 레이아웃 그대로 고해상도 렌더링(`Ctrl+휠` 25%~400% 확대/축소, `Ctrl+F` 검색), 텍스트 선택·복사, **텍스트 상자·이미지 선택/드래그 이동/8방향 크기 조절/방향키 미세 이동(`Shift+방향키` 10pt)/`Delete` 삭제**, **문서 폰트 자동 감지·스포이드(PC 폰트 매칭 + 한글 폴백)**, **투명/흰색/메모/사용자 배경·테두리·정렬·굵게/기울임 스타일 저장**, **표 선·이미지를 유지하는 기존 PDF 글자 바로 수정(`글자수정`)**, **투명 PNG 서명/도장/이미지 삽입(`이미지`)**, 형광펜·밑줄·취소선·한글 스티커 메모·지우개(`Ctrl+Z`/`Ctrl+Y`), 페이지 회전(±90°)·이동·삭제·병합·추출 및 인쇄 지원. 상단 **`MD로 변환`** 버튼으로 필요 시 즉시 마크다운 탭 변환 가능
  - **다른 이름으로 저장(`Ctrl+Shift+S`)**: Markdown(`.md`) · 텍스트(`.txt`) · SQL(`.sql`) · Python(`.py`) · Batch(`.bat`) · JSON(`.json`) · PDF(`.pdf`) · Word(`.docx`)
  - **Office 문서 읽기 전용 PDF 뷰어 (`.doc` · `.docx` · `.ppt` · `.pptx`)**: PC에 MS Office 또는 LibreOffice가 설치되어 있으면 자동 변환·캐시해 원본 레이아웃 그대로 읽기 전용 뷰어로 표시합니다(`원본 앱으로 열기` · `PDF로 저장` 사본 저장 · `MD로 변환` 지원). 미설치 PC에서는 `.docx`/`.pptx`를 마크다운 변환 보기로 자동 폴백합니다.
  - **불러오기 자동 변환**: `.html`/`.htm`, `.csv`/`.tsv`(및 Office 미설치 시 `.docx`/`.pptx`) 파일을 열거나 드래그하면 편집 가능한 마크다운으로 변환 (`.pdf`는 직접 뷰어·편집 탭, `.sql`/`.py`/`.bat`/`.cmd`/`.json`/`.txt`는 원래 인코딩을 유지해 손실 없이 편집)
- **라이트 · 세피아 · 다크 테마 & 화면 배율(`50%`~`250%`)**: 눈이 편안한 따뜻한 종이(세피아) 테마 및 `Ctrl + 마우스 휠` 배율 조절

## 설치 및 실행 방법

### 1. Windows 설치 / 업데이트 파일 (v1.30 권장 · 제작사: ARA Soft)

- **최초 설치용 (전체 오프라인 인스톨러)**: **`MaruNote-Setup-1.30.exe`** — Python 사전 설치나 인터넷 연결 없이 오프라인 PC에서도 즉시 설치·실행됩니다. 시작 메뉴/바탕 화면 바로가기, `.md`/`.markdown`/`.mdown`/`.mdx` 파일 연결, 제거 프로그램(`Uninstall.exe`)이 함께 구성됩니다.
- **기존 사용자 업데이트용 (초경량 업데이트)**: **`MaruNote-Update-1.30.exe`** — 이미 설치된 `runtime/` 실행 환경과 사용자 설정은 그대로 유지한 채 앱 코드만 수백 KB 용량으로 빠르게 갱신합니다. 앱 내 **`도움말 → 업데이트 확인...`**에서는 이 경량 업데이트 파일을 우선 내려받습니다.
- 두 파일을 모두 같은 GitHub Release(`v1.30`)에 함께 올려 두면 신규/기존 사용자 모두 알맞은 파일을 받을 수 있습니다. (직전 공개 버전: `v1.20`)

### 2. Microsoft Store (MSIX) 배포 및 빌드

- **Store ID**: `9MZPF46RN1H6` · **패키지 이름**: `ARASoft.MaruNote` · **MSIX 버전**: `1.3.0.0`
- **Microsoft Store 정책 준수**: MSIX 패키지 환경(`GetCurrentPackageFullName` 감지)으로 실행될 때는 자체 `.exe` 업데이터와 시작 시 업데이트 확인을 비활성화하고 Microsoft Store 자동 업데이트(`ms-windows-store://pdp/?ProductId=9MZPF46RN1H6`)로 안내합니다.
- **GitHub Actions 원클릭 `.msix` 빌드**: [.github/workflows/build-msix.yml](.github/workflows/build-msix.yml) (`windows-latest`에서 테스트 + `makepri.exe` + `makeappx.exe` 실행 후 `.msix` 아티팩트 생성)
- **로컬 Windows SDK `.msix` 패키징**: `python installer/build_msix.py` (또는 `installer\build_msix_windows.bat`, 혹은 Linux에서 생성한 `MaruNote-MSIX-Stage-1.30.zip` 압축 해제 후 `pack_msix.bat` 실행)

### 3. 라이선스 및 개인정보 보호

- **오픈소스 라이선스 (`GNU AGPL-3.0`)**: Maru Note 전체 소스 코드는 [LICENSE](LICENSE) (`GNU AGPL-3.0`) 조건에 따라 공개됩니다. 서드파티 구성 요소(`PySide6-Essentials` / `shiboken6` LGPL-3.0 동적 링크 안내, `PyMuPDF` AGPL-3.0, `Markdown`, `beautifulsoup4`, `python-docx`, `lxml` 등) 상세 고지는 [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt) 및 앱 내 **`도움말 → 오픈소스 라이선스 정보...`**에서 확인할 수 있습니다.
- **개인정보 처리방침**: 오프라인 우선 설계로 개인정보·문서 내용·텔레메트리를 수집하지 않습니다. 자세한 내용은 [PRIVACY.md](PRIVACY.md)를 참고하세요.

### 4. 소스에서 빠른 실행

- **Windows**: `run.bat` 더블클릭 (`.venv` 자동 구성 및 실행)
- **macOS / Linux**:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```

### 3. 수동 실행

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## 주요 단축키

| 단축키 | 동작 |
| --- | --- |
| `Ctrl+N` / `Ctrl+T` | 새 문서 탭 열기 |
| `Ctrl+W` / `Ctrl+Shift+W` / `Ctrl+Tab` | 현재 탭 닫기 / 모든 탭 닫기 / 탭 전환 |
| `Ctrl+O` / `Ctrl+S` | 파일 열기 (MD·TXT·SQL·Python·BAT·JSON·PDF·Word·PPT·HTML·CSV/TSV) / 저장 |
| `Ctrl+Shift+S` | 다른 이름으로 저장 (MD·TXT·SQL·Python·BAT·PDF·Word) |
| `Ctrl+Shift+D` / `Ctrl+Alt+D` | 파일 비교 탭 열기 / 원문 ↔ 수정본 비교 (SSD 임시저장·공백/<br>) |
| `Alt+↑` · `Alt+↓` | 이전·다음 차이 블록 이동 |
| `Ctrl+Shift+G` | 문서별 태그 · #제목 · SHA-256 해시 요약 출력 |
| `Ctrl+Z` / `Ctrl+Y` | 실행 취소 / 다시 실행 |
| `Ctrl+F` / `Ctrl+H` | 찾기 / 바꾸기 |
| `Ctrl+Shift+V` | 서식 없이 텍스트만 붙여넣기 |
| `Ctrl+0` / `Ctrl+1`~`4` | 본문 / 제목 1~4 |
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | 굵게 / 기울임 / 밑줄 |
| `Ctrl+Shift+X` / `Ctrl+Shift+H` | 취소선 / 형광펜 강조 |
| `` Ctrl+` `` / `Ctrl+K` / `Ctrl+Shift+C` | 인라인 코드 / 링크 / 체크리스트 |
| `Ctrl+\` | 서식 지우기 (선택 또는 문단 서식 초기화) |
| `F11` / `Ctrl+Shift+O` | 집중 모드 / 사이드바(목차·폴더·태그) 토글 |
| `Ctrl+마우스 휠` / `Ctrl++` / `Ctrl+-` | 화면 배율 확대·축소 (`Ctrl+Alt+0`: 100% 초기화) |
| `Ctrl+Shift+T` / `Ctrl+,` / `Ctrl+P` | 테마 전환 / 설정 / 인쇄 |

## 태블릿 PWA 웹앱 (`web/` · 1단계 완료)

Android 태블릿 · iPad 등 모바일 환경에서도 브라우저 및 홈 화면 앱(PWA)으로 사용할 수 있는 경량 웹 버전입니다.

- **배포 예정 주소 (GitHub Pages)**: `https://giju-choi.github.io/MaruNote/` ([deploy-web.yml](.github/workflows/deploy-web.yml))
- **지원 저장소 5종**: 오프라인 보관함(`IndexedDB`), 기기 로컬·iCloud 파일, **Google Drive**, **Microsoft OneDrive**, **Dropbox** (무서버 OAuth 2.0 / PKCE 방식 · 설정 안내: [web/CLOUD_SETUP.md](web/CLOUD_SETUP.md))
- **주요 기능**: `편집`/`분할`/`읽기`, 라이트·세피아·다크 테마, 하단 멀티 탭, `목차 | 파일 | 태그` 사이드바(원클릭 `[미리보기]` · `열기`/더블클릭 핀 고정), 코드(`.sql`/`.py`/`.bat`/`.json`) 구문 강조, **`.docx` 읽기 전용 원본 서식 뷰어(`인쇄/PDF 저장` · `MD로 변환`)**, `.pptx`(기본 `읽기` 모드)·`.html`/`.htm`·`.csv`/`.tsv` 마크다운 변환 열기, PDF 열람 및 **MD로 변환**, `.md`/`.txt`/`.html`/PDF 인쇄 내보내기, 오프라인 캐시(`sw.js`)
- **로컬 실행 및 검증**:
  ```bash
  cd web
  npm install
  npm run dev     # 개발 서버
  npm test        # Vitest 단위 테스트
  npm run build   # 프로덕션 빌드 (dist/)
  ```
- **2단계 로드맵**: `web/` 빌드를 **Capacitor**로 패키징해 Android 태블릿용 `.apk`/`.aab` 앱으로 마무리할 수 있도록 상대 경로(`./`) 기반으로 구성되어 있습니다.
