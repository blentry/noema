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

五個入口為 `open_project`、`discover`、`advance`、`inspect`、`operate`。`advance` 的 `action` 為 `start`、`resume` 或 `revise`，`mode` 為 `preview` 或 `run`。

`discover` 使用 `offset` 與 `limit` 傳回確定性排序的精簡 `components`、`leads` 陣列，分頁資訊位於 `pages`。可選的 `metadata.aliases` 提供多語言搜尋詞。明確選擇後，以 `inspect(component=ref, libraries=[...])` 讀取完整定義、具型別的 IR 與素材；元件、執行、操作三種檢視互斥。 每頁最多 100 項。`match` 說明正規化查詢、參與比對的描述欄位、排序等級及精確概念或關係篩選。

`advance` 預設傳回精簡顯示與完整紀錄的指標，小型純量可附原值，不會靜默截斷值。`detail=true` 傳回完整規範結果，顯示選項不計入冪等摘要。預覽採用執行時的繫結與控制語意，不執行科學計算，也不更改答案、快取或材料狀態；缺少的輸入與選擇、延後計算結果、錯誤分別呈現。僅所選分支按需使用輸入，明確無效的值會報錯，`None` 是須通過結構描述驗證的已提供值。

具型別的方法對應採用 `{"inputs":{slot:offered},"outputs":{slot:offered}}`，同名補全後必須為完整雙射，不推斷單位或協定轉換。`extract` 預設以 `invocation="root"` 選取實際完成的框架，也可選擇已記錄的巢狀呼叫，遞迴固定動態選擇與來源。開放輸入會同時移除預設值及其來源。 `open_methods` 使用精確區域路徑，可含巢狀呼叫路徑，不接受數字序號。

評估範圍為生命週期核驗與同源一般程式碼成本稽核，不包含付費模型研究，也不據此宣稱人或 AI 的效率提升。

`operate` 的 `inspect_lead` 讀取已選來源，`select_lead` 按 `reference`、`method` 或 `evidence` 用途明確取用，`recheck` 不執行科學程式而複核已記錄證據。`impact` 在明確連接工程的運行記錄與交付回執中定位精確引用，不判斷科學結論。`withdraw` 與 `restore` 將撤回和恢復追加至 workspace 歷史。撤回期間目前複核會反映影響，原始判定維持不變。

程序狀態與主張結論分別記錄。結論可為 `pass`、`fail`、`conditional`、`unknown` 或 `conflict`。選擇答案記錄方法選擇，事實、假設與證據保留各自的來源及條件。

本機 SQLite 帳本保存執行、事件、問題與檢查結果，SHA-256 識別固定內容。純計算僅於契約、輸入、程式碼與環境完全符合時重用；讀取和外部動作重新執行。材料狀態與模擬來源分別記錄。

## 延伸閱讀

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
