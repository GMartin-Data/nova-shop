# Niveau de service : définitions, indicateurs, cibles

Ce que la chaîne s'engage à tenir, comment c'est mesuré, et que faire quand une cible n'est pas tenue.

## Définitions

<!-- À rédiger par Greg, avec ses mots : SLA, SLO, SLI et ce qui les distingue (5 à 10 lignes). -->
*À rédiger.*

## Indicateurs et cibles

| Indicateur | Mesure | Cible | Pourquoi cette cible |
|---|---|---|---|
| Fraîcheur de l'entrepôt | temps écoulé depuis la fin de la dernière construction dbt sans erreur | ≤ 26 h | la chaîne passe une fois par jour ; 2 h de marge pour s'en apercevoir |
| Étapes réussies | étapes terminées sans erreur ÷ étapes exécutées, sur 7 jours | ≥ 95 % | un lot compte 6 étapes, soit 42 par semaine : 2 échecs passent, pas 3 |
| Durée d'un lot | la plus longue exécution réussie, sur 7 jours | ≤ 10 min | vingt fois la durée habituelle (moins de 30 s) : signale un blocage, pas une variation |
| Lignes rejetées | lignes rejetées ÷ lignes lues, au dernier chargement réussi de chaque fichier | ≤ 1 % | les lots fournis n'ont aucun rejet ; au-delà, c'est le fichier qui est en cause |
| Âge de la sauvegarde partielle | temps écoulé depuis la dernière sauvegarde de l'historique | ≤ 5 h | une toutes les 4 h, plus 1 h de marge |
| Âge de la sauvegarde complète | temps écoulé depuis la dernière sauvegarde de l'entrepôt | ≤ 25 h | une par jour, plus 1 h de marge |

Chaque indicateur a trois états : **tenu**, **pas tenu**, **pas de donnée**. Sans mesure, il n'est jamais affiché comme tenu.

## Tableau de bord

```bash
uv run streamlit run dashboard/app.py     # http://localhost:8501, ce poste seulement
```

```mermaid
flowchart LR
    A["Airflow<br/>étapes d'un lot"] --> L["data/etl_log.csv"]
    C["cron<br/>ops/backup.sh"] --> B["data/backups/<br/>noms des fichiers"]
    L --> S["dashboard/sli.py<br/>6 indicateurs"]
    B --> S
    S --> P["dashboard/app.py<br/>cible et état"]
```

La page se recalcule à chaque chargement. Sous les indicateurs, elle liste les dix dernières exécutions et les échecs des 7 derniers jours. `NOVASHOP_DATA_DIR` désigne un autre dossier de données.

Elle ne se connecte à aucune base et ne demande aucun mot de passe : tout ce qui est mesuré se trouve dans le journal et dans le nom des sauvegardes. Le texte des erreurs n'y figure pas, car il peut citer une donnée personnelle.

## Mode de calcul

- **Exécutions d'Airflow seulement** (`pipeline` = `novashop_lot`) : les lancements à la main servent au développement.
- **Une étape compte une fois**, même si elle écrit plusieurs lignes : dbt en écrit une par table. Une seule ligne `error` suffit à la mettre en échec.
- **Un `skip` seul ne compte pas** : sans `ventes.csv` dans le lot, l'étape n'avait rien à faire.
- **Une exécution** n'a pas de numéro dans le journal. Comme Airflow lance une seule tâche et une seule exécution à la fois, une nouvelle exécution commence quand une étape déjà vue revient. Elle est *réussie* si ses six étapes sont là, sans erreur ; *incomplète* si elle est en cours ou s'est arrêtée sans laisser de trace.
- **L'âge d'une sauvegarde** se lit dans le nom du fichier, donc à l'heure où elle a commencé : copier le fichier ne le rajeunit pas.
- **Heures** : Europe/Paris, comme dans le journal.

## Quand une cible n'est pas tenue

| Indicateur | Où regarder d'abord |
|---|---|
| Fraîcheur | Airflow est-il démarré, le DAG actif, le poste allumé à midi ? Puis la liste des échecs |
| Étapes réussies | la liste des échecs, puis `message` dans `data/etl_log.csv` |
| Durée d'un lot | les durées par étape (`duree_s`) dans `data/etl_log.csv` |
| Lignes rejetées | les motifs dans la table `oltp.rejets` |
| Sauvegardes | `data/backup.log` ([`sauvegardes.md`](sauvegardes.md)) |

## Limites

- **Le tableau de bord ne prévient pas** : il faut l'ouvrir. L'alerte Discord couvre les échecs d'étapes, pas une sauvegarde manquante ni une chaîne qui n'est jamais partie.
- **Une étape jamais lancée n'est pas comptée.** Après un échec, les étapes suivantes ne partent pas : le taux de réussite ne montre que la première. La fraîcheur, elle, continue de vieillir.
- **`choisir_lot` et `marquer_lot` n'écrivent au journal qu'en cas d'échec** : leurs succès manquent au taux de réussite, et leur durée à celle du lot.
- **Une petite série pèse lourd** : avec une quarantaine d'étapes par semaine, un échec vaut plus de 2 points.
- **Les essais comptent comme le reste.** Les quatre échecs du 29 décembre 2026 ont été provoqués pour éprouver l'alerte. Ils restent au journal et font passer le taux sous sa cible jusqu'à ce que d'autres étapes réussies les compensent, au plus tard le 5 janvier 2027 : un journal que l'on corrige ne prouve plus rien.
- **Le délai de réaction à une alerte n'est pas mesuré** : rien n'enregistre le moment où quelqu'un la prend en charge.
