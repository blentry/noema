<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>核心</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.zh-TW.md">元件庫</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.zh-TW.md">終端機檢視器</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <strong>繁體中文</strong> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**將工程問題轉化為通過查核、可重複執行的計畫。**

Noema 是在本機執行的 Model Context Protocol（MCP）伺服器。你和 AI 助理共同界定問題、規劃解法，並決定哪些資料可作為證據。Noema 會找出彼此相容的方法、執行計畫，並記錄哪些結果支持哪些主張。

## 快速入門

請先安裝 Python 3.12、uv、Java 17 和 Codex CLI，然後在終端機執行下列指令。

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

若要使用已發布的元件庫，請將它複製到核心目錄的上一層，讓兩個目錄並列。伺服器只需註冊一次。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>只使用核心</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

本機預設的元件庫可以是空的。使用 `draft-component` 建立方法，再用 `publish` 將它登錄到專案中。

</details>

請在工程專案目錄中啟動新的 Codex 工作階段。連接元件庫後，即使還沒安裝任何領域專用的求解器，也可以先試著問以下問題。

> 請用 Noema 找一個能根據加速度計算輪周力的模型。小車在行進間持續卸貨，也能套用這個模型嗎？

縱向受力模型假設**質量恆定**。查詢模型時就能看出這項限制，無須先執行計算。每種實作都會列出所需的執行環境。 [離線環境設定](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## 啟用儲能系統能省電費嗎？

> 請比較啟用和停用儲能系統時的電費。售電業者更正了結算電價，哪些部分需要重新計算？

兩次模擬採用相同的計量點。若只更正結算電價，Noema 可沿用兩組已通過查核的功率時間序列，重新計算電費。若調度電價改變，儲能系統的運轉排程也可能跟著變動，因此需要重新模擬啟用儲能的情境。 [儲能效益比較](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["目標"] --> P["候選路徑"]
    K["方法與既有成果"] --> P
    P --> R["已通過查核的計畫"] --> X["執行"] --> E["證據"]
    E -.-> K
```

單一元件就能達成一項目標，也可以是大型計畫中的一個步驟。語意說明元件代表什麼，連接方式決定它在計畫中的角色。元件如何組合取決於目標，能得出哪些結論則取決於證據的適用範圍。

## 使用 Noema

| MCP 工具 | 用途 |
| --- | --- |
| `open-project` · `explore` | 開啟專案，找出適用的方法，並確認還缺哪些輸入資料。 |
| `advance` | 直接要求最終結果。要接續先前的工作，請用 `base` 指定回執，只在 `change` 中提供變更的內容。 |
| `inspect` | 追溯選定的工作、沿用的成果與待解問題。使用 `current=true` 重新查核證據是否仍支持原結論。 |
| `draft-goal` · `propose` · `check-plan` | 指定需求、比較候選路徑，並檢查選定的呼叫順序。 |
| `run` · `resume` · `assess` | 執行已通過查核的計畫、從檢查點繼續執行，或評估固定的證據案例。 |
| `draft-component` · `publish` · `admit` | 草擬可重複使用的知識，登錄到本機專案，再審查是否收錄至元件庫。 |

> [!NOTE]
> `completed` 表示執行完畢。`accepted` 則取決於問題的要求。找到成本更低的可行方案，就能對「這是最佳方案嗎？」給出否定答案，但原設計未達「必須是最佳方案」的要求。

## 專案與交接

`.noema/` 目錄存放專案識別資訊與工作筆記。工作區依專案 UUID 分別保存各專案的圖、執行紀錄與證據。使用 `deliver` 可取得實作、相依項目與授權條款。使用 `export-bundle` 和 `import-bundle` 可將研究及其證據一併移交。

請在核心儲存庫中執行行為測試，並驗證原始碼發行套件、wheel 套件及已安裝的 MCP 伺服器。

```bash
uv run --locked python -m tests
```

[系統架構](../../docs/architecture/README.md) · [MCP 參考手冊](../../docs/architecture/local-interfaces.md) · [元件撰寫指南](../../docs/architecture/knowledge-and-reuse.md) · [證據](../../docs/architecture/evidence-and-assessment.md) · [詞彙表](../../CONTEXT.md) · [測試](../../tests/README.md)
