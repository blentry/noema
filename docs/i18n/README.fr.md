<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Processus d’ingénierie explicites</samp></p>
<p align="center"><strong>Noyau</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.fr.md">Composants</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.fr.md">Visionneuse en mode terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <strong>Français</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**Définir le processus, exécuter le travail et retracer les preuves de chaque conclusion.**

Noema est un noyau local de processus d’ingénierie pour une personne et ses outils d’IA. L’auteur choisit explicitement le composant racine et les méthodes, puis déclare les entrées et les étapes. `discover` renvoie des candidats à sélectionner.

Un composant est une définition JSON `noema.component/1` comprenant des entrées et sorties typées, un processus explicite et des affirmations de portée définie. La compilation produit un `Program`. Les opérations comprennent `call` récursif, `run` Python/commande/CWL, `ask` typé, `switch`, `repeat` borné et des branches `parallel` nommées.

Le noyau fonctionne seul avec des définitions et fichiers locaux. La bibliothèque facultative se configure avec `open_project(libraries=[...])`. Les pilotes de la méthode choisie déclarent leur environnement d’exécution.

## Utilisation locale

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

La bibliothèque facultative peut être ajoutée avec les mêmes commandes.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

Les cinq entrées sont `open_project`, `discover`, `advance`, `inspect` et `operate`. Pour `advance`, `action` vaut `start`, `resume` ou `revise`, et `mode` vaut `preview` ou `run`. L’aperçu n’exécute aucun calcul scientifique.

`operate` propose `inspect_lead` pour lire une source choisie, `select_lead` pour la sélectionner explicitement comme `reference`, `method` ou `evidence`, et `recheck` pour réévaluer les preuves enregistrées sans exécution scientifique. Sources et conditions sont conservées. Les affirmations du projet destinataire exigent leur propre évaluation applicable.

L’état du processus et le jugement de chaque affirmation sont distincts. Les verdicts sont `pass`, `fail`, `conditional`, `unknown` et `conflict`. Une réponse de sélection consigne un choix. Faits, hypothèses et preuves conservent leurs sources et conditions.

Un registre SQLite local conserve exécutions, événements, questions et jugements. SHA-256 identifie les octets. Les calculs purs se réutilisent avec des contrats, entrées, code et environnement identiques. Les lectures et actions externes sont exécutées à nouveau. État physique et provenance simulée restent distincts.

## Documentation

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
