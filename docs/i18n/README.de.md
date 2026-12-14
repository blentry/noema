<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>Kern</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.de.md">Komponenten</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.de.md">Terminalansicht</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <strong>Deutsch</strong> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**Entwickeln Sie aus einer technischen Fragestellung einen geprüften, wiederholbaren Plan.**

Noema läuft lokal als Server für das Model Context Protocol (MCP). Gemeinsam mit Ihrem KI-Assistenten formulieren Sie die Frage, planen das Vorgehen und legen fest, was als Nachweis gilt. Noema findet miteinander vereinbare Methoden, führt die Arbeiten aus und dokumentiert, welche Ergebnisse die einzelnen Aussagen stützen.

## Schnellstart

Installieren Sie Python 3.12, uv, Java 17 und die Codex CLI. Führen Sie die folgenden Befehle in einem Terminal aus.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

Um die veröffentlichte Bibliothek zu nutzen, klonen Sie ihr Repository neben das des Kerns und registrieren Sie den Server einmalig.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>Nur mit dem Kern beginnen</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

Die lokale Standardbibliothek darf leer sein. Entwerfen Sie mit `draft-component` eine Methode und registrieren Sie sie mit `publish` im Projekt.

</details>

Starten Sie im Verzeichnis Ihres technischen Projekts eine neue Codex-Sitzung. Wenn die Bibliothek eingebunden ist, können Sie die folgende Frage schon vor der Installation fachspezifischer Solver ausprobieren.

> Finde mit Noema ein Modell, das aus der Beschleunigung die Kraft am Rad bestimmt. Kann ich es für einen Wagen verwenden, der während der Fahrt kontinuierlich entladen wird?

Das Modell der Längsdynamik setzt eine **konstante Masse** voraus. Schon bei der Suche kann diese Einschränkung sichtbar werden, bevor Sie eine Berechnung starten. Jede Implementierung nennt ihre eigenen Anforderungen an die Laufzeitumgebung. [Offline-Einrichtung](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## Senkt ein Speicher die Stromrechnung?

> Vergleiche die Stromrechnung mit und ohne Speicher. Der Stromanbieter hat den Abrechnungspreis korrigiert. Welche Teile der Berechnung müssen wir wiederholen?

Beide Simulationen beziehen sich auf denselben Messpunkt. Ändert sich der Abrechnungspreis, kann Noema die beiden geprüften Leistungsverläufe wiederverwenden und die Rechnung neu berechnen. Ein anderer Preis für die Einsatzplanung kann den Fahrplan des Speichers verändern. Dann muss der Betrieb mit Speicher erneut simuliert werden. [Vergleich mit und ohne Speicher](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["Ziel"] --> P["Mögliche Lösungswege"]
    K["Methoden und frühere Ergebnisse"] --> P
    P --> R["Geprüfter Plan"] --> X["Ausführung"] --> E["Nachweise"]
    E -.-> K
```

Eine Komponente kann ein Ziel allein erreichen oder einen Schritt in einem größeren Plan bilden. Die Semantik beschreibt ihre Bedeutung. Die Verbindungen bestimmen ihre Rolle. Das Ziel gibt vor, wie die Komponenten kombiniert werden. Die Nachweise begrenzen die Reichweite der Schlussfolgerungen.

## Mit Noema arbeiten

| MCP-Werkzeuge | Funktion |
| --- | --- |
| `open-project` · `explore` | Öffnen Sie ein Projekt, suchen Sie nach geeigneten Methoden und ermitteln Sie fehlende Eingaben. |
| `advance` | Fragen Sie nach dem Endergebnis. Um auf einem Beleg aufzubauen, geben Sie ihn in `base` an und übermitteln Sie in `change` nur die Änderung. |
| `inspect` | Verfolgen Sie, welche Arbeiten ausgewählt wurden, welche Ergebnisse wiederverwendet werden und welche Fragen offen sind. Mit `current=true` prüfen Sie erneut, ob die Nachweise die Aussagen noch stützen. |
| `draft-goal` · `propose` · `check-plan` | Legen Sie die Anforderungen fest, vergleichen Sie Lösungswege und prüfen Sie die gewählte Abfolge. |
| `run` · `resume` · `assess` | Führen Sie einen geprüften Plan aus, setzen Sie einen Lauf an einem Kontrollpunkt fort oder bewerten Sie einen Prüffall mit fest vorgegebenen Nachweisen. |
| `draft-component` · `publish` · `admit` | Bereiten Sie Fachwissen zur Wiederverwendung auf, registrieren Sie es lokal und prüfen Sie, ob es in die Bibliothek aufgenommen werden soll. |

> [!NOTE]
> `completed` bedeutet, dass der Lauf beendet ist. Der Wert von `accepted` hängt von der Fragestellung ab. Eine günstigere, realisierbare Alternative beantwortet die Frage „Ist dieser Entwurf optimal?“. Wenn der Entwurf optimal sein muss, verfehlt er damit die Anforderung.

## Projekte und Übergaben

Das Verzeichnis `.noema/` enthält die Projektkennung und die Aufgabennotizen. Im Arbeitsbereich werden Graphen, Läufe und Nachweise nach Projekt-UUID getrennt gespeichert. Mit `deliver` erhalten Sie eine Implementierung samt Abhängigkeiten und Lizenz. Mit `export-bundle` und `import-bundle` übertragen Sie eine Studie mitsamt ihren Nachweisen.

Führen Sie im Repository des Kerns die Verhaltenstests aus und prüfen Sie die Quelldistribution, das Paket im Format wheel und den installierten MCP-Server.

```bash
uv run --locked python -m tests
```

[Architektur](../../docs/architecture/README.md) · [MCP-Referenz](../../docs/architecture/local-interfaces.md) · [Leitfaden für Komponentenautoren](../../docs/architecture/knowledge-and-reuse.md) · [Nachweise](../../docs/architecture/evidence-and-assessment.md) · [Glossar](../../CONTEXT.md) · [Tests](../../tests/README.md)
