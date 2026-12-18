<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>명시적 엔지니어링 프로세스</samp></p>
<p align="center"><strong>코어</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.ko.md">컴포넌트</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.ko.md">터미널 뷰어</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <strong>한국어</strong><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**프로세스를 정의하고 실행하며 각 결론의 증거를 추적합니다.**

Noema는 개인과 AI 도구가 로컬에서 사용하는 엔지니어링 프로세스 커널입니다. 작성자가 루트 컴포넌트와 방법을 명시적으로 선택하고 입력과 단계를 선언합니다. `discover`는 선택할 후보를 반환합니다.

컴포넌트는 형식이 있는 입출력, 명시적 프로세스, 범위가 정해진 주장을 담은 `noema.component/1` JSON 정의입니다. 컴파일하면 `Program`이 됩니다. 재귀 `call`, Python·명령·CWL `run`, 형식이 있는 `ask`, `switch`, 유한한 `repeat`, 이름 있는 `parallel`을 조합합니다.

코어만으로 로컬 정의와 파일을 사용할 수 있습니다. 선택 사항인 라이브러리를 복제한 뒤 `open_project(libraries=[...])`로 지정할 수 있습니다. 필요한 실행 환경은 선택한 방법의 드라이버가 선언합니다.

## 로컬에서 사용

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

선택적 라이브러리는 다음 공통 명령으로 추가할 수 있습니다.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

다섯 진입점은 `open_project`, `discover`, `advance`, `inspect`, `operate`입니다. `advance`의 `action`은 `start`, `resume`, `revise`이며 `mode`는 `preview` 또는 `run`입니다.

`discover`는 `offset`과 `limit`으로 결정적 순서의 간결한 `components`, `leads` 배열을 반환하고 페이지 정보는 `pages`에 담습니다. 선택 항목인 `metadata.aliases`에 다국어 검색어를 넣을 수 있습니다. 명시적으로 선택한 항목은 `inspect(component=ref, libraries=[...])`로 전체 정의, 형식화된 IR, 자료를 확인합니다. 컴포넌트, 실행, 작업 검사는 서로 배타적입니다. 한 페이지는 최대 100개입니다. `match`는 정규화한 검색어, 기여한 설명 필드, 순위와 정확한 개념·관계 필터를 설명합니다.

`advance`는 기본적으로 간결한 표시와 전체 기록 포인터를 반환합니다. 작은 스칼라는 원래 값을 함께 표시할 수 있으며 값을 알리지 않고 잘라내지 않습니다. `detail=true`는 전체 정규 결과를 반환하고 표시 옵션은 멱등성 다이제스트에 포함하지 않습니다. 미리보기는 실행 시점과 같은 바인딩·제어 의미를 사용하며 과학 계산이나 답변, 캐시, 재료 상태 변경을 수행하지 않습니다. 누락된 입력과 선택, 계산이 보류된 결과, 오류를 구분합니다. 선택된 분기에서 필요한 입력만 사용하며 명시적으로 잘못된 값은 오류입니다. `None`은 스키마 검증을 받는 제공된 값입니다.

형식화된 메서드 매핑은 `{"inputs":{slot:offered},"outputs":{slot:offered}}`이며 같은 이름을 보완한 뒤 완전한 전단사여야 합니다. 단위나 프로토콜 변환은 추론하지 않습니다. `extract`는 기본 `invocation="root"` 또는 기록된 중첩 호출에서 실제 완료된 프레임을 선택하고 동적 선택과 출처를 재귀적으로 고정합니다. 입력을 개방하면 기본값과 그 출처를 함께 제거합니다. `open_methods`는 중첩 호출을 포함한 정확한 로컬 경로를 사용하며 숫자 위치는 받지 않습니다.

평가는 수명주기 검증과 같은 소스를 쓰는 일반 코드의 비용 감사를 다룹니다. 유료 모델 연구는 포함하지 않으며 사람이나 AI의 효율 향상을 입증하지 않습니다.

`operate`의 `inspect_lead`는 선택한 출처를 읽고, `select_lead`는 `reference`, `method`, `evidence` 중 용도를 명시해 가져옵니다. `impact`는 명시적으로 연결된 프로젝트의 실행 기록과 전달 영수증에서 정확히 일치하는 위치를 찾으며 판정을 내리지 않습니다. `withdraw`와 `restore`는 철회와 복원을 workspace 기록에 추가합니다. 활성 철회는 현재 재평가에 반영되지만 원래 판단을 변경하지 않습니다.

프로세스 상태와 주장 판정은 따로 기록합니다. 판정은 `pass`, `fail`, `conditional`, `unknown`, `conflict`입니다. 선택 응답은 방법 선택을 기록하며 사실, 가정, 증거에는 각각 출처와 조건이 남습니다.

로컬 SQLite 원장이 실행, 이벤트, 질문, 판정을 저장하며 SHA-256이 고정 바이트를 식별합니다. 순수 계산은 계약·입력·코드·환경이 정확히 일치할 때 재사용할 수 있습니다. 읽기와 외부 동작은 새로 실행합니다. 물리적 재료 상태와 시뮬레이션 출처는 따로 기록합니다.

## 관련 문서

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
