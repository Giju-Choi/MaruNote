# Maru Note Web (태블릿 PWA) 클라우드 연결 설정 가이드

Maru Note Web은 별도 백엔드 서버 없이 **브라우저 ↔ 각 클라우드 API**가 직접 통신하는 OAuth 2.0 / PKCE 방식입니다.  
**모든 키 발급과 사용은 무료**이며, 비밀키(`Client Secret`)는 절대 입력하거나 저장하지 않습니다.

## 공통 Redirect URI
배포 주소(GitHub Pages) 기준:
```text
https://giju-choi.github.io/MaruNote/
```
로컬 테스트 시:
```text
http://127.0.0.1:4173/
http://localhost:5173/
```
앱 우측 상단 **`클라우드`** 버튼에서도 현재 실행 주소에 맞는 Redirect URI를 원클릭 복사할 수 있습니다.

---

## 1. Google Drive (OAuth 2.0 웹 클라이언트 ID)
1. [Google Cloud Console](https://console.cloud.google.com/) → 새 프로젝트 생성 (`MaruNote`)
2. **API 및 서비스 → 라이브러리**에서 **Google Drive API** 사용 설정
3. **OAuth 동의 화면** 구성 (`외부` 선택, 테스트 단계에서는 본인 Gmail을 테스트 사용자로 추가)
   - 범위(Scope): `https://www.googleapis.com/auth/drive`
4. **사용자 인증 정보 → 사용자 인증 정보 만들기 → OAuth 클라이언트 ID**
   - 애플리케이션 유형: **웹 애플리케이션**
   - 승인된 JavaScript 원본: `https://giju-choi.github.io`
   - 승인된 리디렉션 URI: `https://giju-choi.github.io/MaruNote/`
5. 발급된 **클라이언트 ID** (`xxxx.apps.googleusercontent.com`)를 복사합니다.

---

## 2. Microsoft OneDrive (Entra ID SPA 앱 등록)
1. [Azure Portal / Microsoft Entra ID](https://entra.microsoft.com/) → **앱 등록 → 새 등록**
2. 이름: `MaruNote Web`
3. 지원되는 계정 유형: **모든 조직 디렉터리 및 개인 Microsoft 계정의 계정**
4. 리디렉션 URI: 플랫폼 **`단일 페이지 애플리케이션(SPA)`** 선택 후 `https://giju-choi.github.io/MaruNote/` 입력
5. **API 사용 권한 → 권한 추가 → Microsoft Graph → 위임된 권한**:
   - `Files.ReadWrite`
   - `offline_access`
   - `User.Read`
6. 개요 화면의 **애플리케이션(클라이언트) ID**를 복사합니다. (인증서/비밀은 만들지 마세요.)

---

## 3. Dropbox (PKCE App Key)
1. [Dropbox App Console](https://www.dropbox.com/developers/apps) → **Create app**
2. API: **Scoped access** / Access type: **Full Dropbox** / App name: `MaruNote-Web`
3. **Settings** 탭:
   - OAuth 2 → **Redirect URIs**에 `https://giju-choi.github.io/MaruNote/` 추가
   - `Allow public clients (Implicit Grant & PKCE)` 확인
4. **Permissions** 탭:
   - `files.metadata.read`, `files.content.read`, `files.content.write`, `account_info.read` 체크 후 **Submit**
5. Settings 탭의 **App key**를 복사합니다. (`App secret`은 사용하지 않습니다.)

---

## 4. 앱에 키 적용하는 2가지 방법

### 방법 A. 앱 내 직접 입력 (가장 간단)
앱 우측 상단 **`클라우드`** 버튼 → 각 항목 입력란에 붙여 넣고 **`키 저장`** 후 **`연결`** 클릭 (해당 기기 브라우저 `localStorage`에만 저장).

### 방법 B. GitHub Pages 배포 시 기본값으로 포함
GitHub 저장소 **`Settings → Secrets and variables → Actions → Variables`**에 아래 이름으로 등록하면 배포된 웹앱에 자동 반영됩니다(공개 가능한 OAuth Client ID/App Key 전용).
- `VITE_GOOGLE_CLIENT_ID`
- `VITE_ONEDRIVE_CLIENT_ID`
- `VITE_DROPBOX_APP_KEY`
