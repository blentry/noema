<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Procesos de ingeniería explícitos</samp></p>
<p align="center"><strong>Núcleo</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.es.md">Componentes</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.es.md">Visor para la terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**Define el proceso, ejecuta el trabajo y rastrea la evidencia de cada conclusión.**

Noema es un núcleo local de procesos de ingeniería para una persona y sus herramientas de IA. El autor elige explícitamente el componente raíz y los métodos, y declara entradas y pasos. `discover` devuelve candidatos para su selección.

Un componente es una definición JSON `noema.component/1` con entradas y salidas tipadas, un proceso explícito y afirmaciones con alcance definido. Se compila en un `Program`. Permite `call` recursivo, `run` de Python/comandos/CWL, `ask` tipado, `switch`, `repeat` acotado y ramas `parallel` con nombre.

El núcleo funciona con definiciones y archivos locales. La biblioteca es opcional y se configura con `open_project(libraries=[...])`. Los controladores del método elegido declaran su entorno de ejecución.

## Uso local

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

La biblioteca opcional se puede añadir con los mismos comandos.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

Las cinco entradas son `open_project`, `discover`, `advance`, `inspect` y `operate`. En `advance`, `action` es `start`, `resume` o `revise`, y `mode` es `preview` o `run`. La vista previa no ejecuta cálculos científicos.

`operate` ofrece `inspect_lead` para leer una fuente elegida, `select_lead` para tomarla explícitamente como `reference`, `method` o `evidence`, y `recheck` para reevaluar evidencias registradas sin ejecutar cálculos científicos. Se conservan fuentes y condiciones. Las afirmaciones del proyecto receptor requieren su propia evaluación aplicable.

El estado del proceso y el juicio de cada afirmación se registran por separado. Los veredictos son `pass`, `fail`, `conditional`, `unknown` y `conflict`. Una respuesta de selección registra una elección. Los hechos, supuestos y evidencias conservan sus fuentes y condiciones.

Un registro SQLite local conserva ejecuciones, eventos, preguntas y juicios. SHA-256 identifica los bytes. Los cálculos puros se reutilizan con contratos, entradas, código y entorno idénticos. Las lecturas y acciones externas se ejecutan de nuevo. El estado físico y la procedencia de simulación se mantienen separados.

## Documentación

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
