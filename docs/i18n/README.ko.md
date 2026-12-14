<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>코어</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.ko.md">컴포넌트</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.ko.md">터미널 뷰어</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <strong>한국어</strong><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**공학적 질문을 바탕으로 반복 실행할 수 있는 계획을 세우고 검증합니다.**

Noema는 로컬에서 Model Context Protocol (MCP) 서버로 실행됩니다. 사용자와 AI 어시스턴트가 함께 질문을 구체화하고 접근 방법을 설계하며 무엇을 근거로 인정할지 결정합니다. Noema는 서로 호환되는 방법을 찾아 작업을 실행하고 어떤 결과가 각 주장을 뒷받침하는지 기록합니다.

## 빠른 시작

Python 3.12, uv, Java 17, Codex CLI를 설치하고 터미널에서 다음 명령을 실행하세요.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

공개된 라이브러리를 사용하려면 코어와 같은 상위 디렉터리에 라이브러리를 복제하고 서버를 한 번만 등록하세요.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>코어만으로 시작하기</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

기본 로컬 라이브러리는 비어 있어도 됩니다. `draft-component`로 방법의 초안을 만들고 `publish`로 프로젝트에 등록하세요.

</details>

프로젝트 작업 디렉터리에서 새 Codex 세션을 시작하세요. 라이브러리를 연결했다면 분야별 솔버를 설치하기 전에 다음 질문을 해 보세요.

> Noema를 사용해 가속도가 주어졌을 때 바퀴에 작용하는 종방향 힘을 구하는 모델을 찾아 주세요. 이동하면서 짐을 계속 내리는 수레에도 이 모델을 쓸 수 있나요?

이 종방향 운동 모델은 **질량이 일정하다**고 가정합니다. 계산을 시작하기 전에 검색만으로도 이런 제약을 확인할 수 있습니다. 필요한 실행 환경은 각 구현에 명시되어 있습니다. [오프라인 환경 설정](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## 전력을 저장하면 요금이 줄어들까?

> 전력 저장 장치를 사용할 때와 사용하지 않을 때의 전기 요금을 비교해 주세요. 전력 판매사가 정산 단가를 정정했습니다. 어느 부분을 다시 계산해야 하나요?

두 경우 모두 같은 계량 지점을 사용합니다. 정산 단가만 바뀌면 Noema는 검증된 두 전력 시계열을 재사용해 요금을 다시 계산할 수 있습니다. 급전 계획에 쓰는 단가가 바뀌면 운전 일정도 달라질 수 있으므로 저장 장치를 사용하는 경우는 다시 시뮬레이션해야 합니다. [전력 저장 여부에 따른 요금 비교](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["목표"] --> P["후보 경로"]
    K["방법과 이전 결과"] --> P
    P --> R["검증된 계획"] --> X["실행"] --> E["근거"]
    E -.-> K
```

컴포넌트는 단독으로 목표를 달성할 수도 있고 더 큰 계획의 한 단계가 될 수도 있습니다. 의미 명세는 컴포넌트가 무엇을 나타내는지 설명하고, 다른 요소와의 연결은 그 역할을 결정합니다. 목표에 따라 컴포넌트를 조합하며, 결론을 내릴 수 있는 범위는 확보한 근거에 따라 달라집니다.

## Noema 사용법

| MCP 도구 | 기능 |
| --- | --- |
| `open-project` · `explore` | 프로젝트를 열고 적용할 수 있는 방법을 찾은 뒤 부족한 입력을 파악합니다. |
| `advance` | 원하는 최종 결과를 요청합니다. 이전 처리 기록에서 이어가려면 `base`로 해당 기록을 지정하고 `change`에는 변경 사항만 전달합니다. |
| `inspect` | 선택한 작업, 재사용한 결과, 미해결 질문을 추적합니다. `current=true`로 근거가 지금도 유효한지 다시 확인합니다. |
| `draft-goal` · `propose` · `check-plan` | 요구 사항을 명시하고 후보 경로를 비교한 뒤 선택한 작업 순서를 검증합니다. |
| `run` · `resume` · `assess` | 검증된 계획을 실행하거나 체크포인트에서 재개하거나 근거가 고정된 사례를 평가합니다. |
| `draft-component` · `publish` · `admit` | 재사용할 지식의 초안을 작성하고 로컬에 등록한 뒤 라이브러리 수록 여부를 검토합니다. |

> [!NOTE]
> `completed`는 실행이 끝났다는 뜻입니다. `accepted` 판정은 질문에 따라 달라집니다. 비용이 더 낮으면서도 실행 가능한 대안을 찾으면 “이 설계가 최적인가?”라는 질문에는 “아니요”라고 답할 수 있습니다. 하지만 설계가 최적이어야 한다는 요구 사항은 충족하지 못합니다.

## 프로젝트와 인계

`.noema/` 디렉터리에는 프로젝트 식별 정보와 작업 메모가 저장됩니다. 작업 공간에서는 프로젝트 UUID별로 그래프, 실행 기록, 근거를 분리해 관리합니다. `deliver`로 구현과 그 의존 항목, 라이선스를 함께 받을 수 있습니다. 분석 내용과 근거를 함께 옮기려면 `export-bundle`과 `import-bundle`을 사용하세요.

코어 저장소에서 동작 테스트를 실행하고 소스 배포본, wheel 패키지, 설치된 MCP 서버를 검증하세요.

```bash
uv run --locked python -m tests
```

[아키텍처](../../docs/architecture/README.md) · [MCP 참조 문서](../../docs/architecture/local-interfaces.md) · [작성 가이드](../../docs/architecture/knowledge-and-reuse.md) · [근거](../../docs/architecture/evidence-and-assessment.md) · [용어집](../../CONTEXT.md) · [테스트](../../tests/README.md)
