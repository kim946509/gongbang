# 공방 전체 아키텍처

[← 화면별 기술 안내](../README.md#화면별-기술-안내)

공방은 한 사람이 자기 Mac의 프로젝트를 브라우저에서 개발하고 운영하는 작업실이다. 개발 파일과 등록 정보는 Mac에 둔다. 서비스가 배포되는 호스트와 GitHub 저장소는 프로젝트의 구성 요소마다 연결할 수 있다. 예를 들어 서버와 iOS 앱을 공통 폴더에서 편집하면서 서버는 Linux에 배포하고 앱은 GitHub Actions의 TestFlight 워크플로를 사용할 수 있다.

| 구성 요소 | 맡은 일 | 구현에서 볼 곳 |
| --- | --- | --- |
| 브라우저 | 프로젝트 탭 전환, 원본 편집, API 요청과 결과 표시 | [화면 진입점](../live/studio.html) · [라우팅](../live/studio.js) |
| macOS 앱 | AppKit으로 사용자가 고른 폴더의 접근 권한을 유지하고 서명된 앱 프로세스에서 Python 게이트웨이를 실행 | [앱 진입점](../live/workspace_host.m) · [앱 빌드·서명](../live/workspace_bundle.py) |
| 게이트웨이 | 접속 모드에 맞게 요청자를 확인하고 기능별 Python 처리기로 전달. 터미널은 별도 브라우저 인증도 확인 | [요청 처리](../live/server.py) · [접속 모드](setup-access.md) |
| 프로젝트 작업 공간 | 프로젝트와 선택한 폴더를 대조하고, 다중 저장소는 해당 구성 요소에서 Git 작업 수행 | [등록과 그룹](../live/project_groups.py) · [그룹 파일 접근](../live/workspace_files.py) |
| 선택한 실행기와 배포 대상 | 방에 연결된 Codex·Hermes에서 대화를 이어가고, 관리형 배포는 등록한 브랜치·호스트·환경에 적용 | [대화 실행](conversations.md) · [배포 흐름](delivery.md) |

## 저장 버튼을 한 번 누르면

1. 브라우저 편집기는 파일을 열 때 받은 버전을 보관한다. 저장 시 프로젝트의 파일 경로, 수정한 텍스트, 그 버전을 함께 보낸다. [편집기](../frontend/src/live-editor.js)
2. 게이트웨이가 요청을 해당 프로젝트의 파일 처리기로 전달한다. 처리기는 허용된 경로와 현재 파일 버전을 확인한다. 편집 중 다른 프로그램이 같은 파일을 저장했다면 충돌을 반환하므로 먼저 바뀐 내용이 보존된다. [프로젝트 API](../live/projects.py) · [파일 처리](../live/files.py)
3. 저장 성공 후 브라우저는 열린 미리보기에 해당 프로젝트가 바뀌었다고 알린다. 다른 창에 열린 내장 미리보기도 변경된 소스로 다시 렌더링할 수 있다. 사용자가 등록한 외부 개발 서버 URL은 해당 서버의 실행·갱신 방식을 따른다. [미리보기](workbench.md)

예를 들어 브라우저에서 README를 연 뒤 IDE에서 한 줄을 고치면, 브라우저가 보낸 `revision`은 디스크에서 다시 계산한 SHA-256 값과 달라진다. CodeMirror는 탭별 편집 상태를 관리하고, 공방의 파일 처리 함수 `source_file`은 이 비교를 통과한 변경만 기록한다. 기존 파일을 갱신할 때는 같은 디렉터리의 임시 파일에 내용을 끝까지 쓴 후 `os.replace`로 교체한다. 버전 비교는 오래된 편집본을 감지하고, 파일 교체는 읽는 쪽에 쓰다 만 내용이 보이는 일을 막는다. [저장 구현](../live/files.py) · [외부 편집과 두 요청의 동시 저장 테스트](../tests/test_physical_workspace.py)

## 무엇을 어디에 보관하나

| 자료 | 보관 위치와 이유 |
| --- | --- |
| 프로젝트 소스와 Git 이력 | 등록한 원본 폴더 또는 생성한 작업 사본에 있다. 기존 CLI와 IDE로 같은 파일을 다룰 수 있다. |
| 프로젝트 그룹·운영 상태·대화 표시 기록 | `GONGBANG_DATA` 아래 SQLite 파일을 사용한다. 프로젝트 목록과 진행 중인 작업을 브라우저를 다시 열어도 복원할 수 있다. [그룹 등록](../live/project_groups.py) · [운영 기록](../live/project_ops.py) · [대표의 작업 기록](../live/manager_room.py) |
| Mac별 설정 | 소유자 전용 개인 설정 파일에 둔다. 공개 예시에는 키 이름과 공유 가능한 기본값이 있다. [설정과 우선순위](setup-access.md) |
| 인증 정보 | 서명 키는 macOS 키체인에서 사용하고 GitHub·Gmail·AI 공급자의 인증은 선택한 CLI의 계정 저장소에서 관리한다. [접근 제어](setup-access.md) |

## 소스 디렉터리와 개발 순서

프로젝트 화면의 HTTP 경로는 게이트웨이가 로그인과 POST 요청 출처를 확인한 다음 [화면 요청 분배](../live/project_view_routes.py)로 보낸다. 이 모듈은 탭 설정, 소스 기반 미리보기, 그래프, 개발 서비스 실행을 각각의 처리기로 연결한다. 예를 들어 미리보기 문서를 만드는 요청은 개발 프로세스를 시작하지 않는다. 소유자가 실행 버튼을 눌렀을 때만 별도의 서비스 실행 요청을 보낸다.

| 위치 | 이곳을 수정하는 경우 |
| --- | --- |
| `frontend/src/` | 실제 편집기 또는 Markdown 렌더러 변경. `npm run build:live --prefix frontend`로 서명 앱에 들어갈 번들을 만든다. |
| `live/` | 인증 게이트웨이·프로젝트 기능·macOS 앱, 브라우저가 직접 읽는 화면 모듈을 변경한다. `studio.html`에서 로드 순서를, `static_assets.py`에서 허용된 URL과 파일의 대응을 확인한다. |
| `frontend/prototype/`, `design/prototype/` | 시안 전용 React 편집기를 수정하고 `npm run build --prefix frontend`로 시안 번들을 만든다. 시안의 HTML과 나머지 화면 스크립트는 `design/prototype/`에 있다. |
| `config/`, `tests/`, `docs/` | Mac별 설정, 기능 검증, 기술 문서를 관리한다. |

Spring MVC에 익숙하다면 파일 수정 요청 하나를 따라가면 된다. `live/server.py`에서 인증된 HTTP 요청을 받고, `live/projects.py`에서 프로젝트와 작업을 선택하며, `live/files.py`에서 실제 파일의 버전을 확인해 저장한다. Spring의 Controller → Service → 저장소 접근에 대응하는 책임이다. 파일을 저장하는 경로에는 별도의 DB Repository가 필요하지 않다.

이번 정리는 시안과 운영 코드 분리 → 빌드·설치 경로 갱신 → HTTP 정적 파일 목록 분리 순으로 진행했다. 이후 프로젝트나 채팅 기능이 커지면 그 기능의 요청 처리와 저장을 먼저 하나의 패키지로 옮기고, 해당 API·브라우저 테스트를 통과시킨 뒤 다음 기능을 옮긴다. Mac 설치기가 런타임 리소스를 수집하므로 하위 패키지를 도입할 때에는 설치된 앱에서도 import를 검증해야 한다.

새로운 React 웹 클라이언트를 독립적으로 개발할 때는 Next.js App Router를 고려할 수 있다. 예를 들어 `src/app/projects/[id]/page.tsx`는 프로젝트 상세 화면, `src/app/projects/layout.tsx`는 프로젝트 화면들이 공유하는 레이아웃이 된다. 폴더 이름이 URL을 정하는 방식이다. 현재 공방의 인증·파일 접근·터미널 연결은 Python 게이트웨이가 담당하므로 프런트엔드를 교체할 때에도 이 경계를 유지하는 편이 적합하다. [Next.js 공식 프로젝트 구조](https://nextjs.org/docs/app/getting-started/project-structure)
