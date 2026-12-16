<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Явные инженерные процессы</samp></p>
<p align="center"><strong>Ядро</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.ru.md">Компоненты</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.ru.md">Просмотр в терминале</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <strong>Русский</strong>
</p>

---

**Определите процесс, выполните работу и проследите доказательства каждого вывода.**

Noema — локальное ядро инженерных процессов для одного пользователя и его инструментов ИИ. Автор явно выбирает корневой компонент и методы, задаёт входы и шаги. `discover` возвращает кандидатов для выбора.

Компонент — JSON-определение `noema.component/1` с типизированными входами и выходами, явным процессом и утверждениями с заданной областью действия. Компиляция создаёт `Program`. Доступны рекурсивный `call`, `run` Python/команд/CWL, типизированный `ask`, `switch`, ограниченный `repeat` и именованные ветви `parallel`.

Ядро работает самостоятельно с локальными определениями и файлами. Необязательную библиотеку можно клонировать и указать через `open_project(libraries=[...])`. Драйверы выбранного метода задают среду исполнения.

## Локальное использование

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

Необязательную библиотеку можно добавить теми же командами.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

Пять точек входа — `open_project`, `discover`, `advance`, `inspect`, `operate`. Для `advance` поле `action` принимает `start`, `resume` или `revise`, а `mode` — `preview` или `run`. Предпросмотр не выполняет научные вычисления.

`operate` предоставляет `inspect_lead` для чтения выбранного источника, `select_lead` для его явного выбора как `reference`, `method` или `evidence` и `recheck` для переоценки записанных доказательств без научных вычислений. Источники и условия сохраняются. Утверждения принимающего проекта требуют собственной применимой оценки.

Состояние процесса и оценка утверждения записываются отдельно. Вердикты — `pass`, `fail`, `conditional`, `unknown`, `conflict`. Ответ о выборе фиксирует решение. Факты, допущения и доказательства сохраняют свои источники и условия.

Локальный журнал SQLite хранит запуски, события, вопросы и оценки. SHA-256 идентифицирует байты. Чистые вычисления повторно используются при точном совпадении контрактов, входов, кода и среды. Чтение и внешние действия выполняются заново. Физическое состояние и происхождение из симуляции учитываются отдельно.

## Документация

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
