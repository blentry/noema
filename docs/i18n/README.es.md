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

Las cinco entradas son `open_project`, `discover`, `advance`, `inspect` y `operate`. En `advance`, `action` es `start`, `resume` o `revise`, y `mode` es `preview` o `run`.

`discover` usa `offset` y `limit` para devolver listas compactas `components` y `leads` en orden determinista, con información de paginación en `pages`. El campo opcional `metadata.aliases` admite términos de búsqueda multilingües. Tras elegir explícitamente, `inspect(component=ref, libraries=[...])` devuelve la definición completa, el IR tipado y los materiales. Las consultas de componente, ejecución y operación son mutuamente excluyentes. Cada página admite hasta 100 elementos. `match` explica la consulta normalizada, los descriptores que contribuyen, el rango y los filtros exactos de concepto o relación.

`advance` devuelve por defecto una vista compacta con punteros al registro completo. Puede incluir escalares pequeños con su valor exacto y no trunca valores de forma silenciosa. `detail=true` devuelve el resultado canónico completo sin cambiar el resumen de idempotencia. La vista previa comparte la semántica de conexiones y control de la ejecución, sin cálculo científico ni cambios en respuestas, cachés o estado de materiales. Separa entradas o elecciones pendientes, resultados de cálculo diferidos y errores. Solo la rama elegida consume las entradas necesarias. Los valores explícitos no válidos son errores, y `None` es un valor proporcionado sujeto al esquema.

Los métodos tipados usan `{"inputs":{slot:offered},"outputs":{slot:offered}}`. Tras completar nombres idénticos, ambas correspondencias deben ser biyecciones totales. No se infieren conversiones de unidades ni protocolos. `extract` elige un marco realmente completado mediante `invocation="root"` por defecto o una ruta anidada registrada, y fija recursivamente elecciones dinámicas y fuentes. Abrir una entrada elimina a la vez su valor predeterminado y su fuente. `open_methods` usa rutas locales exactas, incluidas llamadas anidadas, y rechaza posiciones numéricas.

La evaluación cubre el ciclo de vida y una auditoría de costes frente a código ordinario con las mismas fuentes. No incluye estudios de modelos de pago ni demuestra mejoras de eficiencia humana o de IA.

`operate` ofrece `inspect_lead` para leer una fuente elegida, `select_lead` para tomarla explícitamente como `reference`, `method` o `evidence`, y `recheck` para reevaluar evidencias registradas sin ejecutar cálculos científicos. `impact` localiza referencias exactas en registros de ejecución y recibos de entrega de proyectos conectados explícitamente, sin clasificar hallazgos. `withdraw` y `restore` agregan al historial del espacio de trabajo la retirada y su restauración. La retirada activa afecta la evaluación actual sin modificar los hallazgos originales.

El estado del proceso y el juicio de cada afirmación se registran por separado. Los veredictos son `pass`, `fail`, `conditional`, `unknown` y `conflict`. Una respuesta de selección registra una elección. Los hechos, supuestos y evidencias conservan sus fuentes y condiciones.

Un registro SQLite local conserva ejecuciones, eventos, preguntas y juicios. SHA-256 identifica los bytes. Los cálculos puros se reutilizan con contratos, entradas, código y entorno idénticos. Las lecturas y acciones externas se ejecutan de nuevo. El estado físico y la procedencia de simulación se mantienen separados.

## Documentación

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
