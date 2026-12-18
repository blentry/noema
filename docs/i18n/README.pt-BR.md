<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Processos explícitos de engenharia</samp></p>
<p align="center"><strong>Núcleo</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.pt-BR.md">Componentes</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.pt-BR.md">Visualizador para o terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <strong>Português</strong> · <a href="README.ru.md">Русский</a>
</p>

---

**Defina o processo, execute o trabalho e rastreie a evidência de cada conclusão.**

Noema é um núcleo local de processos de engenharia para uma pessoa e suas ferramentas de IA. O autor escolhe explicitamente o componente raiz e os métodos, declarando entradas e etapas. `discover` retorna candidatos para seleção.

Um componente é uma definição JSON `noema.component/1` com entradas e saídas tipadas, processo explícito e afirmações com escopo definido. A compilação produz um `Program`. Há `call` recursivo, `run` de Python/comando/CWL, `ask` tipado, `switch`, `repeat` limitado e ramos `parallel` nomeados.

O núcleo funciona sozinho com definições e arquivos locais. A biblioteca opcional pode ser clonada e indicada por `open_project(libraries=[...])`. Os drivers do método escolhido declaram seu ambiente de execução.

## Uso local

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

A biblioteca opcional pode ser adicionada com os mesmos comandos.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

As cinco entradas são `open_project`, `discover`, `advance`, `inspect` e `operate`. Em `advance`, `action` é `start`, `resume` ou `revise`, e `mode` é `preview` ou `run`.

`discover` usa `offset` e `limit` para retornar listas compactas `components` e `leads` em ordem determinística, com paginação em `pages`. O campo opcional `metadata.aliases` admite termos de busca multilíngues. Após a escolha explícita, `inspect(component=ref, libraries=[...])` retorna a definição completa, o IR tipado e os materiais. Inspeções de componente, execução e operação são mutuamente exclusivas. Cada página admite até 100 itens. `match` explica a consulta normalizada, os descritores que contribuem, a classificação e os filtros exatos de conceito ou relação.

`advance` retorna por padrão uma visão compacta com ponteiros para o registro completo. Escalares pequenos podem incluir seu valor exato, sem truncamento silencioso. `detail=true` retorna o resultado canônico completo sem alterar o resumo de idempotência. A prévia compartilha a semântica de vínculos e controle da execução, sem cálculo científico nem mudanças em respostas, caches ou estados de materiais. Separa entradas ou escolhas ausentes, resultados de cálculo adiados e erros. Apenas o ramo escolhido consome as entradas necessárias. Valores explícitos inválidos são erros, e `None` é um valor fornecido sujeito ao esquema.

Métodos tipados usam `{"inputs":{slot:offered},"outputs":{slot:offered}}`. Após completar nomes idênticos, os dois mapeamentos devem ser bijeções totais. Não se inferem conversões de unidades ou protocolos. `extract` escolhe um quadro realmente concluído com `invocation="root"` por padrão ou um caminho aninhado registrado, fixando recursivamente escolhas dinâmicas e fontes. Abrir uma entrada remove juntos seu valor padrão e sua fonte. `open_methods` usa caminhos locais exatos, incluindo chamadas aninhadas, e rejeita posições numéricas.

A avaliação cobre o ciclo de vida e uma auditoria de custos frente a código comum com as mesmas fontes. Não inclui estudo de modelos pagos nem demonstra ganhos de eficiência humana ou de IA.

`operate` oferece `inspect_lead` para ler uma fonte escolhida, `select_lead` para selecioná-la explicitamente como `reference`, `method` ou `evidence`, e `recheck` para reavaliar evidências registradas sem execução científica. `impact` localiza referências exatas em registros de execução e recibos de entrega de projetos conectados explicitamente, sem classificar conclusões. `withdraw` e `restore` acrescentam a retirada e sua restauração ao histórico do workspace. Uma retirada ativa afeta a avaliação atual e preserva os resultados originais.

O estado do processo e o julgamento de cada afirmação são registrados separadamente. Os veredictos são `pass`, `fail`, `conditional`, `unknown` e `conflict`. Uma resposta de seleção registra uma escolha. Fatos, hipóteses e evidências mantêm suas fontes e condições.

Um registro SQLite local guarda execuções, eventos, perguntas e julgamentos. SHA-256 identifica os bytes. Cálculos puros são reutilizáveis com contratos, entradas, código e ambiente idênticos. Leituras e ações externas são executadas novamente. Estado físico e origem simulada ficam separados.

## Documentação

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
