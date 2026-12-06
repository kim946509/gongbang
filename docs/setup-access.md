# 설치와 접근 제어

[← 화면별 기술 안내](../README.md#화면별-기술-안내)

## 설정의 경계

배포용 [.env.example](../.env.example)에는 설정 키와 공개 예시를 둔다. `python3 -B live/setup_config.py init`이 준비하는 개인 파일은 `config/.env.local`이며 소유자만 읽고 쓸 수 있어야 한다(0600). 개인 설정을 바꾸거나 설치 환경에서 같은 이름의 변수를 지정할 수 있다. 명시한 프로세스 환경값이 파일의 값보다 우선한다. 인증서 개인 키는 macOS 키체인에, GitHub·AI·Gmail 인증은 해당 CLI나 앱의 인증 저장소에 둔다.

예를 들어 개발 폴더를 외장 디스크로 옮겼다면 개인 파일의 `GONGBANG_IMPORT_ROOTS`를 그 경로로 바꾸고, 설정 검사와 설치를 다시 실행한다. 여러 허용 경로는 macOS의 경로 구분자 `:`로 연결한다. 이 값은 새로 가져올 수 있는 위치를 정한다. 이미 등록한 프로젝트 원본을 옮겼다면 해당 프로젝트의 **원본 폴더 설정**에서 새 위치도 선택한다. 개인 파일 자체를 다른 위치에 관리하려면 설치 명령의 환경변수 `GONGBANG_CONFIG_FILE`로 지정한다.

| 설정 | 적용할 때 |
| --- | --- |
| `GONGBANG_ACCESS` | `local`은 로컬 소유자 브라우저, `tailscale`은 tailnet 소유자 인증을 사용한다. |
| `GONGBANG_PORT`, `GONGBANG_HTTPS_PORT` | 로컬 리스너 기본값은 18741, Serve의 HTTPS 포트 기본값은 9443이다. |
| `GONGBANG_PROJECT_ROOT`, `GONGBANG_IMPORT_ROOTS` | 새 작업 사본의 상위 디렉터리와 가져오기 허용 경로를 지정한다. |
| `GONGBANG_DATA` | 대화·카탈로그·프로젝트 설정 등 SQLite 데이터의 보관 위치를 지정한다. 설치 앱과 실행기 자료는 기본적으로 `~/Library/Application Support/Gongbang` 아래에 있다. |
| `GONGBANG_SIGN_IDENTITY` | 키체인에 있는 Apple Development 또는 Developer ID Application 서명 ID를 선택한다. |
| `GONGBANG_MINI_SSH`, `GONGBANG_TERMINAL_EMAIL` | 선택한 원격 SSH 호스트 별칭과 터미널 인증 메일 수신 계정을 지정한다. |
| `GONGBANG_PROJECT_ALIASES` | 대표가 프로젝트를 식별할 때 사용할 프로젝트별 별칭 목록을 JSON 객체로 지정한다. |
| `GONGBANG_TAILSCALE_BIN`, `GONGBANG_GOG_BIN`, `GONGBANG_HERDR_BIN`, `GONGBANG_TTYD_BIN`, `GONGBANG_PREVIEW_ESBUILD` | 해당 기능이 사용하는 실행 파일 위치를 선택한다. |

## 접속과 확인

기본 설치는 Mac 로그인 서비스로 실행한다. `~/.local/bin/gongbang-open`이 소유자 서비스의 응답을 검증한 뒤 기본 브라우저를 연다. 브라우저는 2분간 유효한 일회용 URL fragment를 로그인 쿠키로 교환하고 주소에서 지운다. 로컬 로그인은 최대 12시간, 웹 터미널의 별도 인증은 최대 4시간이다. 새 브라우저 프로필이나 만료된 로그인에서는 Mac에서 다시 연다. 실제 원본 폴더가 외장 볼륨에 있다면 **Mac에서 폴더 선택**에서 해당 디렉터리를 선택한다. macOS가 부여한 폴더 권한과 공방의 프로젝트 등록 범위가 함께 적용된다. [로컬 인증 구현](../live/local_ingress.py) · [인증 검증](../tests/test_local_ingress.py)

다른 기기에서 접속하려면 같은 tailnet에 로그인하고 개인 파일의 `GONGBANG_ACCESS`를 `tailscale`로 바꾼 후 점검·설치한다. Serve가 사설 HTTPS 요청을 Mac 게이트웨이에 전달한다. 게이트웨이는 설정된 호스트·소유자와 요청 출처를 검사한다. Unix 소켓을 지원하는 환경에서는 사용자 전용 소켓을 사용하고, macOS App Store 확장 경로에서는 로컬 연결의 프로세스를 확인한다. 공개 배포용 Funnel은 이 구성의 지원 범위 밖이다. [Tailscale Serve](https://tailscale.com/kb/1312/serve)

Tailscale에서 로컬 전용 모드로 돌아가면 이전 Serve 설정은 별도로 관리한다. 그 포트를 공방만 사용했다면 `tailscale serve --https=<이전 포트> off`로 해당 라우트만 내릴 수 있다. 한 Mac에서 다른 서비스의 Serve 설정도 사용할 수 있으므로 먼저 해당 포트의 현재 용도를 확인한다.

설치가 중단되면 `python3 -B live/setup_config.py check`로 개인 파일의 문법과 권한을 확인한다. 앱 빌드 단계의 오류는 Apple Command Line Tools 선택과 서명 인증서를, 선택 기능의 오류는 해당 실행 파일과 로그인 상태를 확인한다. 접속 후에는 등록한 프로젝트 파일 한 개를 열어 읽기 권한을 확인한다. 브라우저 터미널의 일회용 코드와 세션 만료는 [작업 화면](workbench.md)에서 설명한다.

구현은 [설정 검사](../live/setup_config.py), [설치기](../live/install.py), [Mac 앱](../live/workspace_host.m), [서버](../live/server.py)에 있다. [게이트웨이 테스트](../tests/test_gateway_mvp.py) · [폴더 권한 테스트](../tests/test_folder_consent.py) · [보안 운영 기준](../SECURITY.md)

## 로그인 링크를 두 번 열면

브라우저 탭 두 개가 같은 티켓을 거의 동시에 제출할 수 있다. 로컬 인증 처리기 `redeem`은 SQLite에서 `BEGIN IMMEDIATE`로 쓰기 트랜잭션을 시작한 뒤 유효한 티켓 한 건을 삭제한다. 삭제에 성공한 요청만 세션을 생성하고 두 변경을 함께 확정한다. 따라서 두 번째 탭은 이미 사용한 링크로 세션을 추가 발급받을 수 없다. 테스트는 같은 티켓을 동시에 전송해 HTTP 200과 403이 하나씩 돌아오는지 확인한다. [티켓 교환 구현](../live/local_ingress.py) · [로컬 로그인 테스트](../tests/test_local_ingress.py)
