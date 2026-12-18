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

Les cinq entrées sont `open_project`, `discover`, `advance`, `inspect` et `operate`. Pour `advance`, `action` vaut `start`, `resume` ou `revise`, et `mode` vaut `preview` ou `run`.

`discover` utilise `offset` et `limit` pour renvoyer des listes compactes `components` et `leads` dans un ordre déterministe, avec les informations de pagination dans `pages`. Le champ facultatif `metadata.aliases` accepte des termes de recherche multilingues. Après sélection explicite, `inspect(component=ref, libraries=[...])` renvoie la définition complète, l’IR typé et les fichiers associés. Les inspections de composant, d’exécution et d’opération sont mutuellement exclusives. Chaque page contient au plus 100 éléments. `match` décrit la requête normalisée, les descripteurs contributeurs, le rang et les filtres exacts de concept ou de relation.

`advance` renvoie par défaut une vue compacte avec des pointeurs vers le dossier complet. De petits scalaires peuvent garder leur valeur exacte, sans troncature silencieuse. `detail=true` renvoie le résultat canonique complet sans modifier l’empreinte d’idempotence. L’aperçu partage la sémantique des liaisons et du contrôle à l’exécution, sans calcul scientifique ni modification des réponses, caches ou états matériels. Il distingue entrées ou choix manquants, résultats de calcul différés et erreurs. Seule la branche choisie consomme les entrées nécessaires. Une valeur explicite invalide est une erreur, et `None` est une valeur fournie soumise au schéma.

Les méthodes typées utilisent `{"inputs":{slot:offered},"outputs":{slot:offered}}`. Après complétion par identité, les deux correspondances doivent être des bijections totales. Aucune conversion d’unité ou de protocole n’est déduite. `extract` choisit un cadre réellement terminé avec `invocation="root"` par défaut ou un chemin imbriqué enregistré, puis fixe récursivement les choix dynamiques et les sources. Ouvrir une entrée retire ensemble sa valeur par défaut et sa source. `open_methods` utilise des chemins locaux exacts, y compris les appels imbriqués, et refuse les positions numériques.

L’évaluation porte sur le cycle de vie et un audit des coûts face à du code ordinaire utilisant les mêmes sources. Elle ne comprend aucune étude de modèles payants et ne démontre aucun gain d’efficacité humaine ou d’IA.

`operate` propose `inspect_lead` pour lire une source choisie, `select_lead` pour la sélectionner explicitement comme `reference`, `method` ou `evidence`, et `recheck` pour réévaluer les preuves enregistrées sans exécution scientifique. `impact` localise les références exactes dans les exécutions et les reçus de livraison des projets explicitement connectés, sans qualifier les constats. `withdraw` et `restore` ajoutent le retrait et son rétablissement à l'historique de l'espace de travail. Un retrait actif affecte l'évaluation actuelle sans modifier les constats initiaux.

L’état du processus et le jugement de chaque affirmation sont distincts. Les verdicts sont `pass`, `fail`, `conditional`, `unknown` et `conflict`. Une réponse de sélection consigne un choix. Faits, hypothèses et preuves conservent leurs sources et conditions.

Un registre SQLite local conserve exécutions, événements, questions et jugements. SHA-256 identifie les octets. Les calculs purs se réutilisent avec des contrats, entrées, code et environnement identiques. Les lectures et actions externes sont exécutées à nouveau. État physique et provenance simulée restent distincts.

## Documentation

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
