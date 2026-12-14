<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>Noyau</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.fr.md">Composants</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.fr.md">Visionneuse en mode terminal</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <a href="../../docs/i18n/README.zh-CN.md">简体中文</a> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <strong>Français</strong> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**Transformez une question d’ingénierie en un plan vérifié et reproductible.**

Noema s’exécute localement sous la forme d’un serveur Model Context Protocol (MCP). Avec votre assistant IA, vous formulez la question, choisissez la démarche et définissez les éléments à retenir comme preuves. Noema trouve les méthodes compatibles, exécute les travaux et consigne les résultats qui étayent chaque affirmation.

## Démarrage rapide

Installez Python 3.12, uv, Java 17 et Codex CLI. Exécutez les commandes suivantes dans un terminal.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

Pour utiliser la bibliothèque publiée, clonez son dépôt à côté de celui du noyau et enregistrez le serveur une seule fois.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>Démarrer avec le noyau seul</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

La bibliothèque locale par défaut peut être vide. Créez une méthode avec `draft-component` et enregistrez-la dans le projet avec `publish`.

</details>

Ouvrez une nouvelle session Codex dans le répertoire de votre projet d’ingénierie. Une fois la bibliothèque reliée au serveur, essayez la question suivante avant d’installer des solveurs spécialisés.

> Utilise Noema pour trouver un modèle qui calcule la force à la roue à partir de l’accélération. Puis-je l’utiliser pour un chariot qui se décharge en continu pendant son déplacement ?

Le modèle de dynamique longitudinale suppose une **masse constante**. La recherche peut révéler cette limite avant même de lancer un calcul. Chaque implémentation précise ses propres prérequis d’exécution. [Installation hors ligne](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## Le stockage réduit-il la facture ?

> Compare les factures avec et sans stockage. Le fournisseur d’électricité a corrigé le prix de règlement. Quelles parties du calcul faut-il reprendre ?

Les deux simulations utilisent le même point de comptage. Si le prix de règlement change, Noema peut réutiliser les deux courbes de puissance vérifiées et recalculer la facture. Une variation du prix utilisé pour planifier la charge et la décharge peut modifier le programme de fonctionnement. Il faut alors relancer la simulation avec stockage. [Comparaison avec et sans stockage](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["Objectif"] --> P["Démarches possibles"]
    K["Méthodes et résultats antérieurs"] --> P
    P --> R["Plan vérifié"] --> X["Exécution"] --> E["Éléments probants"]
    E -.-> K
```

Un composant peut à lui seul atteindre un objectif ou constituer une étape d’un plan plus vaste. La sémantique en décrit le sens. Les connexions déterminent son rôle. L’objectif guide l’assemblage des composants et les éléments probants délimitent la portée des conclusions.

## Travailler avec Noema

| Outils MCP | Fonction |
| --- | --- |
| `open-project` · `explore` | Ouvrez un projet, trouvez les méthodes applicables et repérez les entrées manquantes. |
| `advance` | Demandez le résultat final. Pour poursuivre à partir d’un reçu, indiquez-le dans `base` et fournissez uniquement la modification dans `change`. |
| `inspect` | Retrouvez les travaux retenus, les résultats réutilisés et les questions en suspens. Utilisez `current=true` pour vérifier si les conclusions restent étayées. |
| `draft-goal` · `propose` · `check-plan` | Précisez les exigences, comparez les démarches possibles et vérifiez la séquence retenue. |
| `run` · `resume` · `assess` | Exécutez un plan vérifié, reprenez l’exécution à partir d’un point de contrôle ou évaluez un cas dont les éléments probants ont été fixés à l’avance. |
| `draft-component` · `publish` · `admit` | Préparez une ébauche de connaissances réutilisables, enregistrez-la localement et examinez-la en vue de son admission dans la bibliothèque. |

> [!NOTE]
> `completed` indique que l’exécution est terminée. La valeur de `accepted` dépend de la question. Trouver une solution réalisable moins coûteuse permet de répondre à la question « Cette solution est-elle optimale ? ». Si l’optimalité est exigée, la solution initiale ne satisfait pas à cette exigence.

## Projets et passages de relais

Le répertoire `.noema/` contient l’identité du projet et les notes de travail. L’espace de travail sépare les graphes, les exécutions et les éléments probants selon l’UUID du projet. Utilisez `deliver` pour obtenir une implémentation avec ses dépendances et sa licence. Utilisez `export-bundle` et `import-bundle` pour transférer une étude avec les éléments probants associés.

Depuis le dépôt du noyau, lancez les tests de comportement et vérifiez la distribution source, le paquet wheel et le serveur MCP installé.

```bash
uv run --locked python -m tests
```

[Architecture](../../docs/architecture/README.md) · [Référence MCP](../../docs/architecture/local-interfaces.md) · [Guide de création de composants](../../docs/architecture/knowledge-and-reuse.md) · [Éléments probants](../../docs/architecture/evidence-and-assessment.md) · [Glossaire](../../CONTEXT.md) · [Tests](../../tests/README.md)
