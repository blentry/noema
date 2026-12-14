<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>コア</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.ja.md">コンポーネント</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.ja.md">ターミナルビューア</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <strong>日本語</strong> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**工学上の問いを、検証済みで繰り返し実行できる計画にまとめます。**

Noema は Model Context Protocol (MCP) サーバーとしてローカルで動作します。ユーザーは AI アシスタントとともに問いを明確にし、解決方法を設計し、何を根拠とするかを決めます。Noema は組み合わせて使える手法を探し、作業を実行して、どの結果がどの主張を裏付けるかを記録します。

## クイックスタート

Python 3.12、uv、Java 17、Codex CLI をインストールし、ターミナルで次のコマンドを実行します。

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

公開ライブラリを使うには、コアと同じ親ディレクトリにライブラリをクローンし、サーバーを一度だけ登録します。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>コアだけで始める</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

既定のローカルライブラリは空でも構いません。`draft-component` で手法の草案を作成し、`publish` でプロジェクトに登録します。

</details>

作業用のディレクトリで新しい Codex セッションを開始します。ライブラリを接続したら、分野別のソルバーをインストールする前に、次のように質問してみてください。

> Noema を使って、加速度から車輪に働く前後方向の力を求めるモデルを探してください。走行中に荷物を連続的に降ろす台車にも使えますか？

この前後方向の運動モデルは **質量が一定** であることを前提としています。こうした制約は計算を始める前の検索で確認できます。必要な実行環境は実装ごとに明記されています。 [オフライン環境の構築](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## 蓄電で電気料金は下がるか？

> 蓄電を使う場合と使わない場合の電気料金を比較してください。小売電気事業者が精算単価を訂正しました。どの部分を計算し直す必要がありますか？

どちらの計算でも計量点は同じです。精算単価の変更だけなら、Noema は検証済みの二つの電力時系列を再利用して料金を計算し直せます。充放電計画に使う単価が変わると運転スケジュールも変わり得るため、蓄電ありのシミュレーションをやり直す必要があります。 [蓄電の有無による比較](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["目標"] --> P["候補経路"]
    K["手法と過去の結果"] --> P
    P --> R["検証済みの計画"] --> X["実行"] --> E["根拠"]
    E -.-> K
```

コンポーネントは単独で目標を達成することも、大きな計画の一工程を担うこともできます。コンポーネントの意味はセマンティクスで記述し、役割は他の要素との接続によって決まります。目標に沿って組み合わせを決め、得られた根拠の範囲内で結論を出します。

## Noema の使い方

| MCP ツール | 機能 |
| --- | --- |
| `open-project` · `explore` | プロジェクトを開き、適用できる手法を探して、不足している入力を特定します。 |
| `advance` | 欲しい最終結果を指定します。処理記録から続けるときは、`base` でその記録を指定し、変更点だけを `change` で渡します。 |
| `inspect` | 選択した作業、再利用した結果、未解決の問いをたどります。`current=true` で現在も裏付けがあるかを再確認します。 |
| `draft-goal` · `propose` · `check-plan` | 要件を指定し、候補経路を比較して、選んだ手順を検証します。 |
| `run` · `resume` · `assess` | 検証済みの計画を実行したり、チェックポイントから再開したり、根拠を固定したケースを評価したりします。 |
| `draft-component` · `publish` · `admit` | 再利用できる知識の草案を作成し、ローカルに登録して、ライブラリへの収録の可否を審査します。 |

> [!NOTE]
> `completed` は実行の完了を示します。`accepted` の判定は問いによって異なります。実行可能でより安価な代替案が見つかれば、「この設計は最適か？」という問いには「いいえ」と答えられます。一方、設計が最適であることを求める要件は満たされません。

## プロジェクトと引き継ぎ

`.noema/` ディレクトリにはプロジェクトの識別情報とタスクのメモが保存されます。ワークスペースでは、グラフ、実行記録、根拠をプロジェクトの UUID ごとに分けて管理します。`deliver` を使うと、実装を依存関係やライセンスとともに取得できます。検討内容を根拠とともに移すには、`export-bundle` と `import-bundle` を使います。

コアのリポジトリで動作テストを実行し、ソース配布物、wheel パッケージ、インストール済みの MCP サーバーを検証します。

```bash
uv run --locked python -m tests
```

[アーキテクチャ](../../docs/architecture/README.md) · [MCP リファレンス](../../docs/architecture/local-interfaces.md) · [作成ガイド](../../docs/architecture/knowledge-and-reuse.md) · [根拠](../../docs/architecture/evidence-and-assessment.md) · [用語集](../../CONTEXT.md) · [テスト](../../tests/README.md)
