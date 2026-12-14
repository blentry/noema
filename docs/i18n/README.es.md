<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>Núcleo</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.es.md">Componentes</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.es.md">Visor para la terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <strong>Español</strong> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**Convierte una pregunta de ingeniería en un plan verificado y reproducible.**

Noema se ejecuta en tu equipo como servidor de Model Context Protocol (MCP). Junto con tu asistente de IA, defines la pregunta, diseñas el enfoque y decides qué cuenta como evidencia. Noema encuentra métodos compatibles, ejecuta las tareas y registra qué resultados respaldan cada afirmación.

## Inicio rápido

Instala Python 3.12, uv, Java 17 y Codex CLI. Ejecuta los siguientes comandos en una terminal.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

Para usar la biblioteca publicada, clona su repositorio junto al del núcleo y registra el servidor una sola vez.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>Empezar solo con el núcleo</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

La biblioteca local predeterminada puede estar vacía. Crea un método con `draft-component` y regístralo en el proyecto con `publish`.

</details>

Inicia una nueva sesión de Codex en el directorio de tu proyecto de ingeniería. Con la biblioteca conectada, prueba a hacer esta pregunta antes de instalar un solucionador especializado.

> Usa Noema para encontrar un modelo que calcule la fuerza en las ruedas a partir de la aceleración. ¿Puedo usarlo en un carro que descarga material de forma continua mientras avanza?

El modelo longitudinal presupone una **masa constante**. La búsqueda puede revelar esta limitación antes de realizar cualquier cálculo. Cada implementación declara sus propios requisitos de ejecución. [Configuración sin conexión](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## ¿El almacenamiento de energía reduce la factura eléctrica?

> Compara la factura con y sin almacenamiento de energía. La comercializadora ha corregido el precio de liquidación. ¿Qué partes del cálculo tenemos que repetir?

Ambas ejecuciones usan el mismo punto de medida. Si cambia el precio de liquidación, Noema puede reutilizar las dos series de potencia verificadas y recalcular la factura. Un cambio en el precio de despacho puede alterar el programa de operación, por lo que hay que volver a simular el caso con almacenamiento. [Comparación con y sin almacenamiento](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["Objetivo"] --> P["Rutas candidatas"]
    K["Métodos y resultados previos"] --> P
    P --> R["Plan verificado"] --> X["Ejecución"] --> E["Evidencia"]
    E -.-> K
```

Un componente puede cumplir un objetivo por sí solo o constituir un paso de un plan más amplio. La semántica describe qué representa. Las conexiones determinan su función. El objetivo guía la composición y la evidencia delimita las conclusiones que puedes extraer.

## Cómo trabajar con Noema

| Herramientas de MCP | Función |
| --- | --- |
| `open-project` · `explore` | Abre un proyecto, busca métodos aplicables e identifica las entradas que faltan. |
| `advance` | Solicita el resultado final. Para continuar a partir de un comprobante, indícalo en `base` y proporciona solo los cambios en `change`. |
| `inspect` | Revisa las tareas seleccionadas, los resultados reutilizados y las preguntas pendientes. Usa `current=true` para volver a comprobar qué evidencia respalda las conclusiones. |
| `draft-goal` · `propose` · `check-plan` | Especifica los requisitos, compara las rutas y verifica la secuencia elegida. |
| `run` · `resume` · `assess` | Ejecuta un plan verificado, reanuda la ejecución desde un punto de control o evalúa un caso con evidencia fijada de antemano. |
| `draft-component` · `publish` · `admit` | Crea un borrador con conocimientos reutilizables, regístralo localmente y revísalo para decidir si se incorpora a la biblioteca. |

> [!NOTE]
> `completed` indica que la ejecución ha terminado. El valor de `accepted` depende de la pregunta. Encontrar una alternativa viable de menor coste permite responder «no» a la pregunta «¿Es óptimo este diseño?». Si se exige que el diseño sea óptimo, ese requisito queda incumplido.

## Proyectos y traspaso de trabajo

El directorio `.noema/` guarda la identidad del proyecto y las notas de las tareas. El espacio de trabajo separa los grafos, las ejecuciones y la evidencia según el UUID de cada proyecto. Usa `deliver` para obtener una implementación con sus dependencias y su licencia. Usa `export-bundle` e `import-bundle` para transferir un estudio junto con su evidencia.

Desde el repositorio del núcleo, ejecuta las pruebas de comportamiento y verifica la distribución del código fuente, el paquete wheel y el servidor MCP instalado.

```bash
uv run --locked python -m tests
```

[Arquitectura](../../docs/architecture/README.md) · [Referencia de MCP](../../docs/architecture/local-interfaces.md) · [Guía de autoría](../../docs/architecture/knowledge-and-reuse.md) · [Evidencia](../../docs/architecture/evidence-and-assessment.md) · [Glosario](../../CONTEXT.md) · [Pruebas](../../tests/README.md)
