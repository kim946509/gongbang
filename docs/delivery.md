# 테스트·배포·데이터 자원

[← 화면별 기술 안내](../README.md#화면별-기술-안내)

## 관리형 프로젝트의 첫 배포

1. 새 프로젝트에서 Spring Boot, Node.js, Python, 정적 웹 중 프레임워크를 고른다. 개발 역할은 프런트엔드·백엔드·풀스택에서 지정하거나 자동 선택한다. 서버 스타터는 PostgreSQL과 Redis를 각각 선택할 수 있다.
2. 공방 운영 서비스가 작업 폴더, 비공개 저장소, 배포 키와 워크플로를 준비한다. 프로젝트 개발 에이전트는 배정된 역할·프로젝트 범위 안에서 소스와 테스트 변경안을 만든다. 운영 상태에는 완료한 단계와 실패한 작업이 남는다. 재시도 전에 실패 원인을 확인한다.
3. 작업 브랜치를 푸시하고 PR 검사 결과를 확인한 후 병합한다. GitHub Actions가 테스트와 이미지 빌드를 통과한 커밋을 기록한다. 대상 호스트의 수신기는 읽기 전용 키로 기록을 확인하고 같은 커밋을 빌드한다. 실제 CI 이미지와 호스트 빌드의 식별자를 구분해 남긴다.
4. 호스트는 후보 컨테이너가 상태 검사에 통과하면 서비스를 전환한다. 프로젝트 화면에서 배포 작업 링크·커밋·상태와 **배포 응답 확인** 결과를 본다. 확인 요청은 등록된 서비스에 대한 제한된 HTTP 조회다.

## 테스트와 환경별 규칙

Mac 개발 작업 사본에서 **테스트 실행**, 서비스 시작·중지, **Mac 실행 응답 확인**을 사용할 수 있다. 로컬 실행 결과와 배포된 호스트의 결과는 각각 확인한다. 기존 GitHub 프로젝트를 가져오면 그 저장소의 워크플로와 운영 자원을 계속 사용한다. 필요한 개발용 PostgreSQL은 별도 선택한다.

스테이징·운영 규칙은 환경별 호스트·브랜치·경로 조건·자원을 정해 별도 PR로 적용한다. 수동 배포는 요청 PR의 병합을 거친다. PostgreSQL을 선택한 관리 환경은 해당 호스트의 공방용 공유 PostgreSQL에 개별 DB·역할을 만들고 Redis는 환경 전용 컨테이너·볼륨을 사용한다. 자원 생성, 새 이미지 실행, 호스트 키 등록은 실제 상태를 변경하는 작업이다.

**기술 경로.** `/api/operations/{name}`은 관리 상태를, 하위 `local-test`, `local-run`, `local-stop`, `local-probe`, `push`, `pr`, `status`, `probe`는 각각 등록된 대상의 작업을 처리한다. `/api/runtime/{host}/{name}`과 `/api/automation/{host}/{name}`은 해당 경로를 사용하는 기존 프로젝트의 런타임·자동화 정책을 담당한다. Git·GitHub CLI·Docker·GitHub Actions가 각 작업을 실행하며 공방이 준비 단계, 권한, 입력, 결과와 재시도를 관리한다. [관리형 프로젝트](../live/project_ops.py) · [템플릿과 로컬 테스트](../live/project_templates.py) · [환경 규칙](../live/deployment_rules.py) · [호스트 배포 수신](../live/delivery_host.py)

[배포 경로 테스트](../tests/test_delivery.py) · [환경 규칙](../tests/test_deployment_rules.py) · [Redis 선택](../tests/test_project_cache.py) · [개발 역할과 변경 검사](../tests/test_project_development.py)
