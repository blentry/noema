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

Die fünf Zugänge sind `open_project`, `discover`, `advance`, `inspect` und `operate`. Bei `advance` ist `action` gleich `start`, `resume` oder `revise` und `mode` gleich `preview` oder `run`.

`discover` liefert mit `offset` und `limit` kompakte Listen `components` und `leads` in deterministischer Reihenfolge. Seiteninformationen stehen unter `pages`. Das optionale `metadata.aliases` enthält mehrsprachige Suchbegriffe. Nach ausdrücklicher Auswahl liefert `inspect(component=ref, libraries=[...])` die vollständige Definition, typisierte IR und Materialien. Komponenten-, Lauf- und Operationsabfragen schließen sich gegenseitig aus. Eine Seite enthält höchstens 100 Einträge. `match` erläutert normalisierte Abfrage, beitragende Beschreibungsfelder, Rang sowie exakte Konzept- oder Relationsfilter.

`advance` liefert standardmäßig eine kompakte Ansicht mit Zeigern auf den vollständigen Datensatz. Kleine Skalare können ihren exakten Wert enthalten, Werte werden nicht still gekürzt. `detail=true` liefert das vollständige kanonische Ergebnis, ohne den Idempotenz-Digest zu ändern. Die Vorschau nutzt dieselbe Bindungs- und Kontrollsemantik wie die Ausführung, ohne wissenschaftlichen Code auszuführen oder Antworten, Caches oder Materialzustände zu ändern. Fehlende Eingaben oder Entscheidungen, aufgeschobene Rechenergebnisse und Fehler bleiben getrennt. Nur der gewählte Zweig verbraucht benötigte Eingaben. Explizite ungültige Werte sind Fehler, und `None` ist ein bereitgestellter Wert, der dem Schema entsprechen muss.

Typisierte Methoden verwenden `{"inputs":{slot:offered},"outputs":{slot:offered}}`. Nach Ergänzung gleichnamiger Ports müssen beide Zuordnungen vollständige Bijektionen bilden. Einheiten- oder Protokollumrechnungen werden nicht abgeleitet. `extract` wählt über `invocation="root"` als Standard oder einen aufgezeichneten verschachtelten Pfad einen tatsächlich abgeschlossenen Frame und fixiert dynamische Entscheidungen und Quellen rekursiv. Das Öffnen einer Eingabe entfernt Standardwert und Quelle zusammen. `open_methods` verwendet genaue lokale Pfade einschließlich verschachtelter Aufrufe und lehnt numerische Positionen ab.

Die Bewertung umfasst Lebenszyklusprüfungen und einen Kostenaudit gegenüber gewöhnlichem Code mit denselben Quellen. Sie enthält keine kostenpflichtige Modellstudie und belegt keine Effizienzsteigerung für Menschen oder KI.

`operate` bietet `inspect_lead` zum Lesen einer ausgewählten Quelle, `select_lead` für ihre ausdrückliche Verwendung als `reference`, `method` oder `evidence` und `recheck` zur Neubewertung aufgezeichneter Belege ohne wissenschaftliche Ausführung. `impact` findet exakte Fundstellen in Laufaufzeichnungen und Lieferbelegen ausdrücklich verbundener Projekte, ohne Befunde zu bewerten. `withdraw` und `restore` hängen Begründung und Wiederherstellung an den Workspace-Verlauf an. Aktive Rücknahmen wirken sich auf die aktuelle Prüfung aus, ändern aber keine ursprünglichen Befunde.

Prozessstatus und Aussageurteil werden getrennt erfasst. Urteile sind `pass`, `fail`, `conditional`, `unknown` und `conflict`. Eine Auswahlantwort hält eine Entscheidung fest. Fakten, Annahmen und Belege behalten ihre Quellen und Bedingungen.

Ein lokales SQLite-Protokoll speichert Läufe, Ereignisse, Fragen und Urteile. SHA-256 identifiziert die Bytes. Reine Berechnungen können bei identischen Verträgen, Eingaben, Code und Umgebung wiederverwendet werden. Lesezugriffe und externe Aktionen werden neu ausgeführt. Physischer Zustand und Simulationsherkunft bleiben getrennt.

## Dokumentation

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
