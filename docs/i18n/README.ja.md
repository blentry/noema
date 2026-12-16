<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>明示的なエンジニアリングプロセス</samp></p>
<p align="center"><strong>コア</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.ja.md">コンポーネント</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.ja.md">ターミナルビューア</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <strong>日本語</strong> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**プロセスを定義し、作業を実行し、各結論の証拠をたどる。**

Noema は、個人と AI ツールがローカルで利用するエンジニアリングプロセスのカーネルです。作成者がルートコンポーネントと手法を明示的に選び、入力と手順を宣言します。`discover` は選択用の候補を返します。

コンポーネントは `noema.component/1` JSON 定義で、型付き入出力、明示的なプロセス、適用範囲を持つ主張を含みます。コンパイル結果は `Program` です。再帰的な `call`、Python・コマンド・CWL の `run`、型付き `ask`、`switch`、有界 `repeat`、名前付き `parallel` を利用できます。

コア単体でローカルの定義とファイルを使えます。任意のライブラリをクローンして `open_project(libraries=[...])` で指定できます。実行環境は選択した手法のドライバーが宣言します。

## ローカルで使う

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

任意のライブラリは次の共通コマンドで追加できます。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

入口は `open_project`、`discover`、`advance`、`inspect`、`operate` の5つです。`advance` の `action` は `start`、`resume`、`revise`、`mode` は `preview` または `run` です。プレビューでは科学計算を実行しません。

`operate` の `inspect_lead` は選んだ出所を読み取り、`select_lead` は用途を `reference`、`method`、`evidence` から明示して取り込みます。`recheck` は科学計算を実行せずに記録済み証拠を再評価します。出所と条件は保持されます。受信側プロジェクトの主張には、その主張に適用できる評価が別途必要です。

プロセスの状態と主張の判定は別々に記録します。判定は `pass`、`fail`、`conditional`、`unknown`、`conflict` です。選択への回答は手法の選択を記録し、事実・仮定・証拠にはそれぞれ出所と条件を残します。

ローカルの SQLite 台帳に実行、イベント、質問、判定を保存し、バイト列を SHA-256 で識別します。純粋計算は契約・入力・コード・環境が完全に一致する場合に再利用できます。読み取りと外部操作は新たに実行します。物理的な材料の状態とシミュレーションの出所は別々に扱います。

## 関連文書

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
