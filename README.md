# 공방 · Gongbang

공방은 개인 Mac에서 운영하는 개발 작업실이다. 브라우저에서 기존 프로젝트 폴더를 열어 코드를 수정하고, 다른 창에서 저장 결과를 미리 볼 수 있다. Git·테스트·배포·로그와 프로젝트별 에이전트의 대화도 같은 작업실에서 이어진다.

## 구현에서 살펴볼 세 가지 문제

| 개발 중 생기는 문제 | 공방의 처리 방식 | 구현과 검증 |
| --- | --- | --- |
| 브라우저에서 파일을 편집하는 동안 로컬 IDE가 같은 파일을 저장한다. | 파일을 열 때 받은 버전을 저장 요청에 담는다. 서버가 현재 내용과 대조해 오래된 편집본의 덮어쓰기를 막는다. | [저장 과정](docs/architecture.md#저장-버튼을-한-번-누르면) · [동시 저장 테스트](tests/test_physical_workspace.py) |
| 같은 로컬 로그인 링크가 두 번 열린다. | Mac에서 발급한 일회용 티켓을 브라우저 세션으로 교환한다. SQLite에서 티켓 소비와 세션 생성을 한 번에 처리해 한 요청만 성공한다. | [인증 설계](docs/setup-access.md#로그인-링크를-두-번-열면) · [동시 로그인 테스트](tests/test_local_ingress.py) |
| 새 버전 배포가 실패했는데 화면에는 새 커밋이 실행 중으로 표시된다. | 배포 시도의 성공 여부와 현재 서비스 중인 커밋을 따로 기록한다. 실패하면 이전 버전과 컨테이너 정보를 유지한다. | [배포 상태 기록](docs/delivery.md#배포-실패를-어떻게-기록하나) · [실패 경로 테스트](tests/test_delivery.py) |

## Codex로 바로 시작하기

Mac에서 저장소를 내려받고, 내려받은 폴더를 Codex에서 연다.

```sh
git clone https://github.com/kim946509/gongbang.git
```

Codex 채팅에 다음 한 줄을 입력한다.

> $gongbang-first-project 이 Mac에 공방을 로컬 전용으로 설치하고, 방금 내려받은 공방 폴더에서 README.md를 열 수 있게 도와줘.

기본 설치에는 Apple Command Line Tools와 코드 서명 인증서가 필요하다. **Tailscale은 다른 기기에서 접속할 때 선택한다.** 첫 프로젝트를 열 때는 Docker나 외부 AI 계정을 공방에 연결할 필요가 없다. 이미 설치했다면 같은 스킬로 작업실을 열 수 있다. 설치만 점검하려면 `$gongbang-setup 설치 상태만 확인해 줘`라고 요청한다.

![공방 워크스페이스의 서버 연결과 프로젝트 목록](docs/images/workspace.png)

*예시 프로젝트로 구성한 워크스페이스 디자인 시안.*

<details>
<summary>기능별 화면 보기</summary>

아래 화면은 예시 프로젝트를 사용한 디자인 시안이다. 이미지를 누르면 크게 볼 수 있다.

| 프로젝트 목록 | 소스 편집기 |
| --- | --- |
| [![프로젝트별 실행 상태와 작업 호스트](docs/images/projects.png)](docs/images/projects.png) | [![파일 트리와 소스 편집기](docs/images/source.png)](docs/images/source.png) |
| 개인 작업실 | 에이전트 |
| [![개인 작업실의 새 대화](docs/images/personal.png)](docs/images/personal.png) | [![역할별 에이전트 목록](docs/images/agents.png)](docs/images/agents.png) |

[![설치 위치와 종류별로 조회하는 AI 도구 목록](docs/images/tools.png)](docs/images/tools.png)

</details>

## 내 Mac에서 시작하기

macOS 로그인 세션에서 사용한다. 설치에는 **Apple Command Line Tools**의 Git·Clang·Python 3과 키체인에서 사용할 수 있는 **Apple Development 또는 Developer ID Application 코드 서명 인증서**가 필요하다. 프로젝트 폴더와 소스 편집기를 사용하려면 여기서 시작하면 된다.

1. 저장소 루트에서 개인 설정 파일을 만든다.

   ```sh
   python3 -B live/setup_config.py init
   ```

2. `config/.env.local`을 편집한다. 처음에는 `GONGBANG_ACCESS=local`을 사용한다. 인증서가 여러 개라면 `GONGBANG_SIGN_IDENTITY`로 사용할 서명 ID를 선택한다. 설정 키와 공개 예시는 [.env.example](.env.example)에서 확인할 수 있다.
3. 설정을 점검한 후 사용자 앱과 로그인 서비스를 설치한다.

   ```sh
   python3 -B live/setup_config.py check
   python3 -B live/install.py
   ```

4. Mac 터미널에서 다음 명령으로 인증된 로컬 브라우저를 열고 **프로젝트 → 가져오기 → 기존 폴더 그대로 열기**를 선택한다.

   ```sh
   ~/.local/bin/gongbang-open
   ```

설치 프로그램은 `~/Applications/Gongbang Workspace.app`과 사용자 LaunchAgent를 준비한다. 업데이트 시 같은 저장소에서 점검·설치 명령을 다시 실행한다. 서비스 재시작 시점은 사용 중인 브라우저 터미널과 백그라운드 작업을 고려해 정한다. 다른 기기에서 접속할 때는 소유자 tailnet 안에서 Tailscale Serve를 선택할 수 있다. 설정 위치, 인증, 복구 절차는 [설치와 접근 제어](docs/setup-access.md)에 있다.

## 무엇을 연결할까?

| 하고 싶은 일 | 추가 준비 |
| --- | --- |
| 로컬 프로젝트 소스 편집, 텍스트 변경 확인, 정적 HTML 미리보기 | 읽거나 수정할 프로젝트 폴더와 브라우저 |
| 개발 서버 실행과 실제 화면 미리보기 | 프로젝트별 실행 명령·포트와 Mac의 Docker. 이미 실행 중인 앱은 브라우저에서 접근 가능한 URL을 연결할 수 있다. [실행과 미리보기](docs/workbench.md) |
| Next.js 클라이언트 미리보기, 편집기 번들 재빌드 | Node.js와 npm. 설치 전에 `npm ci --prefix frontend`로 esbuild를 준비한다. |
| 브라우저 터미널 | Mac의 Herdr와 ttyd, 일회용 코드. 인증 메일은 보내기 권한이 설정된 소유자 계정과 gog CLI를 사용한다. |
| 개인·화면 에이전트와 공방 본부 | 사용할 Codex CLI 또는 Hermes 실행기·프로필과 공급자 로그인. 대표의 위임은 Codex를 사용한다. |
| 비공개 GitHub 저장소 생성·PR·Actions | GitHub CLI 로그인과 작업에 맞는 저장소 권한. 관리형 배포에는 워크플로와 배포 키 등록 권한이 필요하다. |
| 관리형 서비스 빌드·실행·배포, 원격 모니터링 | 대상 호스트의 Docker. Linux 배포 호스트를 추가하면 SSH·Python 3·Git·systemd를 준비한다. |
| 다른 기기에서 비공개 접속 | Mac과 접속 기기의 Tailscale, tailnet의 HTTPS 및 Serve 사용 권한 |

## 화면별 기술 안내

| 화면 | 여기서 확인할 수 있는 것 |
| --- | --- |
| [공방 전체 아키텍처](docs/architecture.md) | 브라우저의 저장 요청이 Mac의 소스 파일에 도달하는 과정, 서비스 경계와 데이터 위치 |
| [설치·인증·운영 보안](docs/setup-access.md) | 로컬 전용 로그인, 선택적 Tailscale Serve, 설정 우선순위, 데이터·자격 증명 위치 |
| [프로젝트·저장소·Git](docs/projects-git.md) | 원본·사본·GitHub 가져오기, 공통 폴더 아래 여러 저장소, 커밋·PR·TestFlight 작업 기록 |
| [소스 편집기·미리보기·터미널](docs/workbench.md) | CodeMirror 저장 충돌 검사, 독립 미리보기 URL, Herdr 쓰기 반영과 종료 |
| [소스 흐름·아키텍처·ERD](docs/graphs-erd.md) | 소스에서 확인한 연결, 설계안 편집, 실제 DB 스키마 조회와 각각의 한계 |
| [테스트·배포·데이터 자원](docs/delivery.md) | 프로젝트 개발 역할, PR 기반 배포, 스테이징·운영 규칙, PostgreSQL·Redis |
| [호스트·로그·모니터링](docs/operations.md) | 호스트 인벤토리, 실행 중인 컨테이너, 프로젝트별 지표·로그와 조회 범위 |
| [개인 작업실·화면 채팅](docs/conversations.md) | 역할과 엔진, 비동기 응답, 방별 이력, 공개 웹 조사, 대화 브라우저와 로그인 인계 |
| [공방 본부·에이전트·도구](docs/agents-tools.md) | 프로젝트팀과 시스템 담당자, 위임·승인, 권한 관리, 스킬·마켓플레이스·MCP |

## 구성과 데이터 흐름

```mermaid
flowchart LR
    Browser[소유자 브라우저] --> Gateway[Mac 인증 게이트웨이]
    Gateway --> Studio[작업실 API]
    Studio --> Files[등록한 프로젝트 폴더]
    Studio --> DB[(SQLite)]
    Studio --> Engines[선택한 AI 실행기]
    Studio --> Delivery[GitHub Actions와 배포 호스트]
    Gateway --> Terminal[프로젝트용 ttyd와 Herdr]
```

서비스는 Python 표준 라이브러리 기반 HTTP 서버와 SQLite를 사용한다. HTML·JavaScript는 Mac에서 제공하고, macOS 앱이 사용자 서비스와 폴더 접근을 담당한다. 편집기·그래프·대화 렌더러는 저장소에 번들로 들어 있다. `design/prototype/index.html`은 디자인 시안이며 실제 서비스의 진입점은 [서버](live/server.py)와 [작업실 화면](live/studio.html)이다.

## 검증과 개발

운영 화면의 편집기·Markdown 빌드 입력은 `frontend/src/`, 디자인 시안은 `design/prototype/`, Mac 서비스와 실제 제공되는 화면은 `live/`에 있다. 기능을 수정할 때의 진입점과 다음 분리 기준은 [소스 디렉터리와 개발 순서](docs/architecture.md#소스-디렉터리와-개발-순서)를 참고한다.

```sh
python3 -B -m unittest discover -s tests -v
```

테스트는 임시 프로젝트와 가짜 계정 자료를 사용한다. Chromium 및 Node.js가 있는 환경에서는 브라우저 회귀도 실행한다. 실제 Docker 통합은 해당 테스트의 선택 플래그를 켠 환경에서만 실행한다. 편집기 코드를 바꿨다면 `npm ci --prefix frontend` 후 `npm run build:live --prefix frontend`로 브라우저 번들을 생성한다. 운영 자료를 다룰 때의 기준은 [보안 운영 문서](SECURITY.md)에 있다. 에이전트에서 이 저장소의 설치 절차를 사용할 때는 [gongbang-setup 스킬](.agents/skills/gongbang-setup/SKILL.md)을 참고한다.

## 외부 구성 요소와 라이선스

CodeMirror·Lezer는 소스 편집과 구문 분석, Cytoscape.js는 그래프 표시, markdown-it은 Markdown 해석을 맡는다. 이 패키지들은 MIT 라이선스로 배포된다. README의 HTML을 화면에 넣기 전에는 DOMPurify가 허용된 요소와 속성을 선별한다. DOMPurify는 MPL-2.0 또는 Apache-2.0으로 제공된다. 아이콘은 Lucide의 ISC 고지, 캐릭터 아틀라스는 CC0 원본과 MIT 변형의 출처를 따른다. [편집기 번들](live/source_editor.js) · [그래프 번들](live/cytoscape.js) · [Markdown 번들](live/reply_markdown.js) · [DOMPurify 고지](https://github.com/cure53/DOMPurify/blob/main/LICENSE) · [아이콘 고지](live/studio-icons.svg) · [캐릭터 크레딧](live/manager-credits.txt)

Herdr, ttyd, Codex CLI, Hermes는 사용자가 선택하여 설치하는 외부 프로그램이다. 해당 버전의 배포 조건과 모델 공급자의 이용 조건을 각각 확인한다. 공방 자체 소스의 배포 라이선스는 소유자가 별도로 지정해야 한다. [Herdr upstream 패키지 고지](https://github.com/herdrdev/herdr/blob/master/Cargo.toml) · [ttyd MIT](https://github.com/tsl0922/ttyd/blob/main/LICENSE) · [Codex CLI Apache-2.0](https://github.com/openai/codex/blob/main/LICENSE) · [Hermes Agent MIT](https://github.com/NousResearch/hermes-agent/blob/main/LICENSE)
