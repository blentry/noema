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

다섯 진입점은 `open_project`, `discover`, `advance`, `inspect`, `operate`입니다. `advance`의 `action`은 `start`, `resume`, `revise`이며 `mode`는 `preview` 또는 `run`입니다. 미리보기에서는 과학 계산을 실행하지 않습니다.

`operate`의 `inspect_lead`는 선택한 출처를 읽고, `select_lead`는 `reference`, `method`, `evidence` 중 용도를 명시해 가져옵니다. `recheck`는 과학 계산을 실행하지 않고 기록된 증거를 재평가합니다. 출처와 조건은 유지됩니다. 수신 프로젝트의 주장에는 해당 주장에 적용할 수 있는 별도 평가가 필요합니다.

프로세스 상태와 주장 판정은 따로 기록합니다. 판정은 `pass`, `fail`, `conditional`, `unknown`, `conflict`입니다. 선택 응답은 방법 선택을 기록하며 사실, 가정, 증거에는 각각 출처와 조건이 남습니다.

로컬 SQLite 원장이 실행, 이벤트, 질문, 판정을 저장하며 SHA-256이 고정 바이트를 식별합니다. 순수 계산은 계약·입력·코드·환경이 정확히 일치할 때 재사용할 수 있습니다. 읽기와 외부 동작은 새로 실행합니다. 물리적 재료 상태와 시뮬레이션 출처는 따로 기록합니다.

## 관련 문서

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
