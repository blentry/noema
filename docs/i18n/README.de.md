<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Explizite Engineering-Prozesse</samp></p>
<p align="center"><strong>Kern</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.de.md">Komponenten</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.de.md">Terminalansicht</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Deutsch</strong> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**Prozess definieren, Arbeit ausführen und jede Schlussfolgerung auf ihre Belege zurückführen.**

Noema ist ein lokaler Prozesskern für eine Person und ihre KI-Werkzeuge. Der Autor wählt Wurzelkomponente und Methoden ausdrücklich aus und deklariert Eingaben und Schritte. `discover` liefert Kandidaten zur Auswahl.

Eine Komponente ist eine JSON-Definition im Format `noema.component/1` mit typisierten Ein- und Ausgaben, einem expliziten Prozess und Aussagen mit definiertem Geltungsbereich. Der Compiler erzeugt ein `Program`. Verfügbar sind rekursive `call`, Python-/Befehls-/CWL-`run`, typisierte `ask`, `switch`, begrenzte `repeat` und benannte `parallel`-Zweige.

Der Kern funktioniert eigenständig mit lokalen Definitionen und Dateien. Die optionale Bibliothek wird über `open_project(libraries=[...])` angegeben. Die Treiber der ausgewählten Methode deklarieren die Laufzeitumgebung.

## Lokal verwenden

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

Die optionale Bibliothek kann mit denselben Befehlen eingebunden werden.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

Die fünf Zugänge sind `open_project`, `discover`, `advance`, `inspect` und `operate`. Bei `advance` ist `action` gleich `start`, `resume` oder `revise` und `mode` gleich `preview` oder `run`. Die Vorschau führt keine wissenschaftlichen Berechnungen aus.

`operate` bietet `inspect_lead` zum Lesen einer ausgewählten Quelle, `select_lead` für ihre ausdrückliche Verwendung als `reference`, `method` oder `evidence` und `recheck` zur Neubewertung aufgezeichneter Belege ohne wissenschaftliche Ausführung. Quellen und Bedingungen bleiben erhalten. Aussagen im empfangenden Projekt benötigen eine eigene anwendbare Bewertung.

Prozessstatus und Aussageurteil werden getrennt erfasst. Urteile sind `pass`, `fail`, `conditional`, `unknown` und `conflict`. Eine Auswahlantwort hält eine Entscheidung fest. Fakten, Annahmen und Belege behalten ihre Quellen und Bedingungen.

Ein lokales SQLite-Protokoll speichert Läufe, Ereignisse, Fragen und Urteile. SHA-256 identifiziert die Bytes. Reine Berechnungen können bei identischen Verträgen, Eingaben, Code und Umgebung wiederverwendet werden. Lesezugriffe und externe Aktionen werden neu ausgeführt. Physischer Zustand und Simulationsherkunft bleiben getrennt.

## Dokumentation

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
