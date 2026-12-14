<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>Núcleo</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.pt-BR.md">Componentes</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.pt-BR.md">Visualizador para o terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <strong>Português</strong> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**Transforme uma questão de engenharia em um plano verificado e reproduzível.**

O Noema funciona localmente como um servidor do Model Context Protocol (MCP). Você e seu assistente de IA definem a pergunta, elaboram a abordagem e decidem o que vale como evidência. O Noema encontra métodos compatíveis, executa as tarefas e registra quais resultados sustentam cada afirmação.

## Início rápido

Instale o Python 3.12, o uv, o Java 17 e o Codex CLI. Execute os comandos a seguir em um terminal.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

Para usar a biblioteca publicada, clone o repositório da biblioteca ao lado do repositório do núcleo e registre o servidor uma única vez.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>Começar apenas com o núcleo</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

A biblioteca local padrão pode estar vazia. Crie um método com `draft-component` e registre-o no projeto com `publish`.

</details>

Inicie uma nova sessão do Codex no diretório do seu projeto de engenharia. Com a biblioteca configurada, faça esta pergunta antes de instalar qualquer solucionador especializado.

> Use o Noema para encontrar um modelo que calcule a força nas rodas a partir da aceleração. Posso usá-lo em um carrinho que descarrega material continuamente enquanto se desloca?

O modelo longitudinal pressupõe **massa constante**. A busca pode revelar essa limitação antes de qualquer cálculo. Cada implementação declara os próprios requisitos de execução. [Configuração offline](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## O armazenamento de energia reduz a conta de luz?

> Compare a conta de energia com e sem armazenamento. A comercializadora corrigiu o preço de liquidação. Que partes do cálculo precisamos refazer?

As duas execuções usam o mesmo ponto de medição. Se o preço de liquidação mudar, o Noema pode reutilizar as duas séries de potência já verificadas e recalcular a conta. Uma mudança no preço de despacho pode alterar a programação da operação e exige uma nova simulação do cenário com armazenamento. [Comparação com e sem armazenamento](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["Objetivo"] --> P["Rotas candidatas"]
    K["Métodos e resultados anteriores"] --> P
    P --> R["Plano verificado"] --> X["Execução"] --> E["Evidências"]
    E -.-> K
```

Um componente pode atender a um objetivo por conta própria ou ser uma etapa de um plano maior. A semântica descreve seu significado. As conexões determinam sua função. O objetivo orienta a composição e as evidências delimitam as conclusões que você pode tirar.

## Como trabalhar com o Noema

| Ferramentas do MCP | O que fazem |
| --- | --- |
| `open-project` · `explore` | Abra um projeto, encontre métodos aplicáveis e identifique as entradas que faltam. |
| `advance` | Solicite o resultado final. Para continuar a partir de um recibo, indique-o em `base` e informe apenas as alterações em `change`. |
| `inspect` | Examine as tarefas selecionadas, os resultados reutilizados e as questões em aberto. Use `current=true` para conferir novamente quais evidências sustentam as conclusões. |
| `draft-goal` · `propose` · `check-plan` | Especifique os requisitos, compare as rotas e verifique a sequência escolhida. |
| `run` · `resume` · `assess` | Execute um plano verificado, retome a execução a partir de um ponto de controle ou avalie um caso com evidências fixadas de antemão. |
| `draft-component` · `publish` · `admit` | Documente o conhecimento reutilizável em um rascunho, registre-o localmente e revise-o para decidir se deve ser incluído na biblioteca. |

> [!NOTE]
> `completed` indica que a execução terminou. O valor de `accepted` depende da pergunta. Se houver uma alternativa viável de menor custo, a resposta à pergunta “Esta é a solução ótima?” será negativa. Isso resolve a questão, mas o projeto deixa de atender a um eventual requisito de otimalidade.

## Projetos e transferência de trabalho

O diretório `.noema/` guarda a identidade do projeto e as anotações das tarefas. O espaço de trabalho separa os grafos, as execuções e as evidências pelo UUID de cada projeto. Use `deliver` para obter uma implementação com suas dependências e sua licença. Use `export-bundle` e `import-bundle` para transferir um estudo com suas evidências.

No repositório do núcleo, execute os testes de comportamento e verifique a distribuição do código-fonte, o pacote wheel e o servidor MCP instalado.

```bash
uv run --locked python -m tests
```

[Arquitetura](../../docs/architecture/README.md) · [Referência do MCP](../../docs/architecture/local-interfaces.md) · [Guia de autoria](../../docs/architecture/knowledge-and-reuse.md) · [Evidências](../../docs/architecture/evidence-and-assessment.md) · [Glossário](../../CONTEXT.md) · [Testes](../../tests/README.md)
