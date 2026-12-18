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

入口は `open_project`、`discover`、`advance`、`inspect`、`operate` の5つです。`advance` の `action` は `start`、`resume`、`revise`、`mode` は `preview` または `run` です。

`discover` は `offset` と `limit` で決定的な順序の簡潔な `components`、`leads` 配列を返し、ページ情報を `pages` に格納します。任意の `metadata.aliases` に多言語の検索語を指定できます。明示的に選択した定義は `inspect(component=ref, libraries=[...])` で全文、型付き IR、素材を確認できます。コンポーネント、実行、操作の検査は排他的です。 1ページは最大100件です。`match` は正規化した検索語、寄与した記述フィールド、順位、概念や関係の完全一致フィルターを示します。

`advance` は既定で簡潔な表示と完全な記録へのポインターを返します。小さなスカラー値はそのまま含められ、値を黙って切り詰めません。`detail=true` は完全な正規結果を返し、表示指定は冪等性のダイジェストに含みません。プレビューは実行時と同じ束縛・制御の意味論を使い、科学計算や回答、キャッシュ、材料状態の変更を行いません。不足する入力や選択、計算待ちの結果、エラーを区別します。選択された分岐が必要とする入力だけを消費し、明示的な不正値はエラーになります。`None` はスキーマ検証を受ける指定済みの値です。

型付きメソッドの対応は `{"inputs":{slot:offered},"outputs":{slot:offered}}` で指定し、同名補完後に完全な全単射である必要があります。単位やプロトコルの変換は推論しません。`extract` は既定の `invocation="root"` または記録された入れ子の呼び出しから実際に完了したフレームを選び、動的な選択と出所を再帰的に固定します。入力を開くと既定値とその出所を同時に除きます。 `open_methods` は入れ子の呼び出しを含む正確なローカルパスを使い、数値位置は受け付けません。

評価範囲はライフサイクル検証と同一ソースを使う通常コードのコスト監査です。有料モデルの研究は含まず、人や AI の効率向上を実証するものではありません。

`operate` の `inspect_lead` は選んだ出所を読み取り、`select_lead` は用途を `reference`、`method`、`evidence` から明示して取り込みます。`impact` は明示的に接続されたプロジェクトの実行記録と納品記録から完全一致箇所を特定し、判定は行いません。`withdraw` と `restore` は撤回と復元を workspace 履歴に追記します。有効な撤回は現在の再評価に反映されますが、元の判定は変更しません。

プロセスの状態と主張の判定は別々に記録します。判定は `pass`、`fail`、`conditional`、`unknown`、`conflict` です。選択への回答は手法の選択を記録し、事実・仮定・証拠にはそれぞれ出所と条件を残します。

ローカルの SQLite 台帳に実行、イベント、質問、判定を保存し、バイト列を SHA-256 で識別します。純粋計算は契約・入力・コード・環境が完全に一致する場合に再利用できます。読み取りと外部操作は新たに実行します。物理的な材料の状態とシミュレーションの出所は別々に扱います。

## 関連文書

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
