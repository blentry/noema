<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>顯式工程程序</samp></p>
<p align="center"><strong>核心</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.zh-TW.md">元件庫</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.zh-TW.md">終端機檢視器</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>繁體中文</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**明確定義程序，執行工作，逐項追溯結論的證據。**

Noema 是供個人與 AI 工具在本機使用的工程程序核心。作者明確選擇根元件與方法，宣告輸入和步驟。`discover` 傳回候選元件，供作者選擇。

元件使用 `noema.component/1` JSON 定義，包含具型別的輸入輸出、顯式程序與限定範圍的主張。編譯產生 `Program`。程序可使用遞迴 `call`、Python/命令/CWL `run`、具型別的 `ask`、`switch`、有界 `repeat` 和具名 `parallel`。

核心可獨立使用本機檔案與定義。複製元件庫後，可用 `open_project(libraries=[...])` 指定選用的庫。所選方法需要的執行環境由驅動明確宣告。

## 本機使用

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

可用以下相同命令加入選用元件庫。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

五個入口為 `open_project`、`discover`、`advance`、`inspect`、`operate`。`advance` 的 `action` 為 `start`、`resume` 或 `revise`，`mode` 為 `preview` 或 `run`。預覽不執行科學計算。

`operate` 的 `inspect_lead` 讀取已選來源，`select_lead` 按 `reference`、`method` 或 `evidence` 用途明確取用，`recheck` 不執行科學程式而複核已記錄證據。來源與條件保持不變，接收工程的主張仍需自身適用性評估。

程序狀態與主張結論分別記錄。結論可為 `pass`、`fail`、`conditional`、`unknown` 或 `conflict`。選擇答案記錄方法選擇，事實、假設與證據保留各自的來源及條件。

本機 SQLite 帳本保存執行、事件、問題與檢查結果，SHA-256 識別固定內容。純計算僅於契約、輸入、程式碼與環境完全符合時重用；讀取和外部動作重新執行。材料狀態與模擬來源分別記錄。

## 延伸閱讀

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
