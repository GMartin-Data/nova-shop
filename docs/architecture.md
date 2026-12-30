# Architecture de la chaîne de données NovaShop

Ce document décrit les composants de la chaîne, leurs interactions et les décisions d'architecture qui les relient. Il est mis à jour à chaque phase du projet. La colonne « Statut » des tableaux prend trois valeurs : *prévu* (rien n'existe encore), *partiel* (le composant existe et est vérifié, mais une partie de son rôle reste à livrer : la cellule dit laquelle et à quelle phase), *en place* (le rôle décrit est entièrement livré et vérifié).

## 1. Vue d'ensemble

Des fichiers CSV arrivent par lots ; chaque lot contient l'**état complet** de chaque fichier. La chaîne les charge dans une base de production (OLTP), les recopie dans un entrepôt (OLAP) où dbt historise les clients et les produits puis construit un schéma en flocon. Airflow orchestre le tout, chaque étape écrit une ligne dans un journal, et un échec déclenche une alerte.

```mermaid
flowchart LR
    CSV["CSV d'un lot<br/>clients, categories,<br/>produits, ventes"]
    subgraph OLTP["Base novashop_oltp"]
        T["schéma oltp<br/>4 tables + rejets"]
    end
    subgraph OLAP["Base novashop_olap"]
        SRC["oltp_src<br/>copie brute"]
        SNAP["snapshots<br/>historique SCD 2"]
        STG["staging<br/>vues stg_*"]
        MARTS["marts<br/>flocon dim_* / fct_ventes"]
    end
    DASH["Tableau de bord<br/>SLI / SLO"]
    LOG["etl_log.csv"]

    CSV -- "ETL 1 Python<br/>règles, rejets, upsert" --> T
    T -- "EL Python<br/>copie intégrale" --> SRC
    SRC -- "dbt snapshot" --> SNAP
    SRC -- "dbt" --> STG
    SNAP -- "dbt" --> MARTS
    STG -- "dbt" --> MARTS
    T -. "une ligne par fichier et par étape" .-> LOG
    LOG --> DASH
    OLAP -- "pg_dump par cron" --> BK["sauvegardes"]
    BK -- "âge" --> DASH
```

## 2. Décisions d'architecture

| Décision | Choix | Raison | Alternative écartée |
|---|---|---|---|
| Topologie PostgreSQL | un serveur, deux bases (`novashop_oltp`, `novashop_olap`) | le brief impose deux **bases**, pas deux serveurs ; à cette échelle, l'isolation physique n'apporte rien sur une seule machine ; les rôles sont définis une fois et le refus de connexion de l'analyst à l'OLTP se démontre réellement | deux serveurs : plus réaliste en production (isolation de charge, réglages opposés, rayon d'impact d'une panne), mais rôles dupliqués et refus de connexion trivial |
| Passage OLTP → OLAP | copie Python intégrale dans le schéma `oltp_src`, puis dbt | dbt ne lit qu'une base ; l'entrepôt n'interroge jamais la production en direct ; la copie est une étape journalisée comme les autres ; aucun mot de passe stocké en base | `postgres_fdw` (tables étrangères) : zéro copie, mais couplage direct à la production et identifiants dans un *user mapping* |
| Séparable physiquement | les deux bases ne se lisent jamais l'une l'autre | passer à deux serveurs ne demanderait que de changer une chaîne de connexion | — |
| Historisation | `dbt snapshot`, stratégie `check` sur les colonnes métier | imposé par le brief ; une version n'est créée que si une valeur change | stratégie `timestamp` sur `updated_at` |
| Colonnes comparées par le snapshot | valeurs métier seulement, listées une à une ; ni `date_traitement`, ni `updated_at` | une date technique qui bouge n'est pas un changement du client ou du produit | `check_cols: all` : une version par réécriture de la ligne |
| Clé de substitution | `dbt_scd_id` du snapshot, renommé `client_sk` / `produit_sk` | unique par version, stable d'une exécution à l'autre, sans paquet dbt à installer | numéro séquentiel : changerait à chaque reconstruction de la dimension |
| Version courante | `valide_au` à `NULL` et `est_courant` | défaut de dbt ; l'indicateur évite aux analystes de connaître la convention | date lointaine (`9999-12-31`) |
| Horloge | `Europe/Paris` sur les deux bases (`sql/02_timezone.sql`), comme le poste qui lance l'ETL | PostgreSQL est en UTC par défaut : `valide_du` précéderait d'une ou deux heures la `date_traitement` du chargement qui l'a causé | UTC partout : plus robuste, mais toutes les colonnes `timestamp` seraient à revoir |
| Chargement des faits | incrémental, ajout seul des `vente_id` absents | une vente n'est jamais modifiée et garde la version courante au moment de son chargement | reconstruction complète : rattacherait les anciennes ventes aux versions du jour |
| Transformations Python | pandas | 5 000 lignes : un moteur distribué serait un surcoût sans bénéfice | PySpark |
| Lecture des CSV | tout en texte (`dtype=str`, `keep_default_na=False`), puis typage explicite par les règles | `06000` garde son zéro ; un texte comme `NULL` ou `NA` reste une valeur, pas une donnée manquante | lecture typée par pandas : zéros perdus, une vingtaine de mots changés en vides sans avertissement |
| Plusieurs défauts sur une ligne | un seul motif, le premier dans un ordre fixe et documenté (ventes : types → client et produit existants → date non future → montant) | certaines règles dépendent d'autres : un montant ne se contrôle pas sans prix connu ni quantité entière | tous les motifs : rejets en cascade, motifs absurdes |
| Rejets | table `oltp.rejets` : lot, fichier, numéro de ligne, ligne brute en `jsonb`, motif ; clé unique `(lot, fichier, numero_ligne)` ; contenu synchronisé sur la dernière exécution du fichier (rejets devenus faux effacés, upsert avec garde) | la ligne d'origine se retrouve et s'interroge en SQL ; une relance ne change rien ; aucun rejet périmé ne fausse le taux de rejet | fichier CSV de rejets : ni requête, ni idempotence ; `on conflict do nothing` seul : un rejet devenu faux resterait ; effacer puis réinsérer : chaque relance recréerait les rejets |
| Chargement | upsert `insert … on conflict … do update … where (…) is distinct from (…) and excluded.updated_at >= existing.updated_at` ; ventes : insertion seule (`on conflict do nothing`) | une relance ne touche aucune ligne inchangée (idempotence prouvée : 0 écriture au rejeu) ; un lot plus ancien rejoué n'écrase pas des valeurs plus récentes ; une vente n'est jamais modifiée | upsert sans garde : chaque relance réécrit tout et `date_traitement` perd son sens ; garde sans `updated_at` : un ancien lot rejoué ferait reculer les valeurs |
| `date_traitement` | date du **dernier changement** de la ligne : posée à l'insertion, remise à jour seulement si une valeur change | dit dans quel lot les valeurs actuelles sont entrées ; même valeur dans le journal, qui se relie ainsi aux tables | date d'entrée figée (dirait « lot 1 » pour une adresse du lot 2) ; date de dernière exécution (ne dit rien) |
| Contrôle des montants | `montant = quantite × prix` à 0,01 près, avec le prix **courant** de `oltp.produits` | seul prix disponible : l'OLTP ne garde pas d'historique | prix en vigueur à la date de la vente : introuvable ici (limite décrite dans le README) |
| Vérification des types | pyright + `pandas-stubs`, dans pre-commit et la CI | moteur de Pylance (l'éditeur et la CI disent la même chose) ; refuse une requête SQL construite à partir de données (`LiteralString`) | mypy : accepte une requête construite par f-string |
| Périmètre de l'analyst | `select` sur `marts` seulement | `oltp_src` et `snapshots` contiennent téléphones et dates de naissance, inutiles à l'analyse | tout l'OLAP, à la lettre du brief : expose ces données sans besoin |
| Droits sur les tables recréées par dbt | `alter default privileges for role engineer`, par schéma | un `grant` disparaît avec sa table ; tout est créé par `engineer`, une règle par schéma suffit et tous les droits se lisent dans un seul fichier SQL | `grants` de dbt : droits partagés entre SQL et dbt, et `usage` sur le schéma à donner à part |
| Orchestration | Airflow 3, LocalExecutor | les tâches tournent sur la même machine ; ni file de messages ni workers à opérer | CeleryExecutor (Redis + workers) |
| Lot d'une exécution planifiée | le premier lot absent de `oltp_src.lots_charges`, sinon le dernier | un lot chargé avant que le précédent soit dans les snapshots ferait perdre une version ; la liste disparaît avec l'entrepôt qu'elle décrit | lire le journal : après un rejeu depuis zéro, un ancien journal ferait sauter le lot 1 |
| Accès concurrents à `etl_log.csv` | une exécution et une tâche à la fois (`max_active_runs`, `max_active_tasks`) | un réglage, au prix de quelques secondes | verrou de fichier à écrire et à tester |
| Nouvelles tentatives | aucune (`retries=0`) | un échec vient des données ou de la configuration ; chaque essai laisserait sa ligne `error` | `retries` : utile face à un réseau instable, absent ici |
| Contenu de l'alerte | pipeline, étape, exécution ; jamais le texte de l'erreur | une erreur de base peut citer une ligne, donc une donnée personnelle, et Discord est un service externe | texte complet : plus pratique, mais fait sortir des données |
| Alerte | webhook Discord | même mécanisme qu'un webhook Slack (une URL secrète, un `POST` JSON) sans application à créer | e-mail SMTP : identifiants d'un compte de messagerie à stocker |
| Fréquence des sauvegardes | historique toutes les 4 h, entrepôt complet une fois par jour | l'historique est irremplaçable ; le reste se reconstruit depuis les CSV | une seule fréquence : trop rare pour l'un, inutile pour l'autre |
| Rotation des sauvegardes | par âge, après une sauvegarde réussie seulement | une série d'échecs ne détruit jamais la dernière bonne copie | nettoyage séparé, planifié : supprimerait même quand plus rien n'est produit |
| Compte des sauvegardes | `etl_service` | compte de service déjà présent, qui voit tout l'entrepôt | compte dédié en lecture seule : moins de droits, un compte et un mot de passe de plus |
| Tableau de bord | Streamlit | une page Python versionnée, qui lit directement le journal CSV | Grafana (journal à charger en base, tableaux en JSON), Metabase (définitions non versionnées) |
| Source des indicateurs | le journal et le nom des sauvegardes, sans connexion aux bases | tout ce qui est mesuré s'y trouve ; aucun mot de passe pour la page | bases interrogées aussi : un compte de plus, sans indicateur de plus |
| Dépendances du tableau de bord | groupe uv `dashboard`, absent de l'image Airflow | l'image garde ce dont la chaîne a besoin | dépendance commune : plus de 200 Mo de plus dans l'image |

## 3. Composants

### 3.1 Données et stockage

| Composant | Rôle | Technologie | Statut |
|---|---|---|---|
| Lots CSV (`data/lot1/`, `data/lot2/`) | sources, état complet de chaque fichier ; `ventes.csv` à partir du lot 2 | CSV UTF-8 | fournis |
| Serveur `pg-novashop` | héberge les deux bases métier ; rôles communs | PostgreSQL 18, conteneur, port hôte 5434 | en place |
| Base `novashop_oltp`, schéma `oltp` | production : `clients`, `categories`, `produits`, `ventes` (clés primaires et étrangères), `rejets` (ligne refusée et motif) | PostgreSQL | en place : tables créées (`sql/20_oltp_tables.sql`), chargées par l'ETL 1 (lots 1 et 2) |
| Base `novashop_olap`, schéma `oltp_src` | copie brute des 4 tables OLTP (sans `rejets`), point d'entrée de dbt ; et `lots_charges`, les lots dont toute la chaîne a réussi | PostgreSQL | en place : tables créées par `sql/21_oltp_src_tables.sql` et `sql/22_lots_charges.sql`, remplies par `etl/warehouse.py` et `etl/lots.py` |
| Schéma `snapshots` | historique des clients et produits (`snap_clients`, `snap_produits`) ; n'existe nulle part ailleurs, d'où sa sauvegarde partielle dédiée | dbt snapshot | en place : rempli par Airflow (cible `prod`) |
| Schéma `staging` | vues `stg_categories` et `stg_ventes` (colonnes métier, clé de date) ; clients et produits passent par les snapshots, qui lisent la copie brute | dbt | en place |
| Schéma `marts` | flocon interrogé par les analystes (§ 4) | dbt | en place : valeurs de contrôle atteintes après chaque lot |
| Schémas `dev_*` | bac à sable de développement dbt, isolé des schémas réels (`dbt/macros/generate_schema_name.sql` : seule la cible `prod` écrit dans les vrais noms) | dbt, cible `dev` | en place |
| Serveur `pg-airflow` | base interne d'Airflow (état des DAG et des tâches), séparée des données métier ; aucun port publié | PostgreSQL 18, conteneur | en place |

### 3.2 Traitements

| Composant | Rôle | Technologie | Statut |
|---|---|---|---|
| ETL 1 (`etl/`) | lit un lot, applique les règles du brief (dédoublonnage, `NULL`, casse, formats, clés étrangères, cohérence des montants), écrit les rejets avec leur motif, charge l'OLTP par upsert idempotent (ventes : insertion seule) ; une transaction par fichier ; `python -m etl --lot lot1` | Python, pandas, psycopg | en place |
| EL OLTP → OLAP (`etl/`) | recopie intégralement les tables OLTP dans `oltp_src` (`truncate` puis `copy`, une transaction par table) ; `python -m etl.warehouse` | Python, psycopg | en place |
| Projet dbt (`dbt_project.yml`, `dbt/`) | snapshots, modèles `stg_*`, `dim_*`, `fct_ventes`, tests de données | dbt-core 1.12, dbt-postgres | en place : cible `dev` depuis le poste, cible `prod` par Airflow seulement |
| Journal (`etl/journal.py`) | écrit `etl_log.csv` : une ligne par fichier et par étape, puis une par table de l'entrepôt alimentée (12 colonnes, statut `ok`, `skip` ou `error`) ; `lignes_traitees` = lignes lues, bilan détaillé dans `message` | Python (`csv`) | en place : ETL 1, copie, tables dbt |
| Journal de dbt (`etl/dbt_journal.py`) | après un `dbt build`, traduit `target/run_results.json` en lignes du journal ; un test en échec met en `error` la ligne de sa table, et une source ou une vue en échec a sa propre ligne `error` ; un dbt arrêté avant de construire laisse une ligne `error` | Python | en place |
| Alerte (`etl/alert.py`) | sur échec d'une tâche, envoie un message qui nomme le pipeline (`dag_id`) et l'étape (`task_id`), sans le texte de l'erreur | Python (`urllib`), webhook Discord | en place |
| Choix du lot (`etl/lots.py`) | sans lot demandé : le premier dont la chaîne n'a pas abouti, sinon le dernier ; note un lot une fois toute la chaîne réussie | Python, psycopg | en place |

Chaîne d'un fichier dans l'ETL 1, en une transaction : le fichier est chargé en entier, rejets compris, ou pas du tout.

```mermaid
flowchart LR
    F["fichier CSV<br/>lu en texte"] --> N["nettoyage<br/>sans rejet"]
    N --> TY["typage"]
    TY --> D["doublons"]
    D --> V["validations"]
    V -- "lignes valides" --> U["upsert avec garde<br/>ventes : insertion seule"]
    TY -- "motif" --> R["oltp.rejets<br/>ligne brute"]
    D -- "ventes contradictoires" --> R
    V -- "motif" --> R
    U --> J["etl_log.csv<br/>une ligne"]
```

### 3.3 Orchestration

| Composant | Rôle | Technologie | Statut |
|---|---|---|---|
| `airflow-apiserver` | interface web et API ; les tâches lui rendent compte de leur état ; publiée sur `127.0.0.1` seulement, sans page de connexion | Airflow 3.4, port hôte 8080 | en place |
| `airflow-scheduler` | déclenche les exécutions et lance les tâches (LocalExecutor : sous-processus locaux) ; seul conteneur à voir `data/` et le mot de passe d'`etl_service` | Airflow 3.4 | en place |
| `airflow-dag-processor` | analyse les fichiers de DAG et les enregistre en base ; obligatoire depuis Airflow 3 | Airflow 3.4 | en place |
| Image (`airflow/Dockerfile`) | Airflow dans son environnement, ETL et dbt dans un second (`/opt/nova/.venv`, versions d'`uv.lock`) | Docker | en place |
| DAG `novashop_lot` (`airflow/dags/`) | enchaîne les étapes d'un lot, chaque jour à 12 h ou à la demande (§ 5) | Python | en place |

### 3.4 Exploitation

| Composant | Rôle | Technologie | Statut |
|---|---|---|---|
| Rôles `engineer`, `analyst` | `engineer` : tous droits sur OLTP et OLAP, sans superutilisateur ; `analyst` : lecture seule sur `marts`, connexion à l'OLTP refusée ; deux utilisateurs nominatifs dans chacun ([`acces.md`](acces.md)) | PostgreSQL | en place : prouvé par `ops/check_access.sh` |
| Comptes de service | `etl_service` (Airflow, membre d'`engineer`), `dbt_ro` (lecture de `oltp_src` et `dev_*` pour le développement) ; distincts des comptes humains | PostgreSQL | en place |
| Sauvegarde complète (`ops/backup.sh full`) | `pg_dump` de toute la base OLAP, fichier horodaté, chaque jour à 12 h 35, gardé 14 jours ([`sauvegardes.md`](sauvegardes.md)) | `pg_dump`, `cron` | en place |
| Sauvegarde partielle (`ops/backup.sh snapshots`) | `pg_dump` du seul schéma `snapshots`, toutes les 4 h, gardé 7 jours | `pg_dump`, `cron` | en place |
| `.pgpass` | fournit les mots de passe à `psql` et `pg_dump` ; aucun mot de passe dans un script | fichier `chmod 600` | en place |
| Test de restauration (`ops/check_restore.sh`) | restaure les dernières sauvegardes dans une base jetable et compare chaque table : droits, comptes, contenu | `pg_restore`, `psql` | en place |
| Tableau de bord SLA | affiche les indicateurs (SLI) et leurs cibles (SLO) calculés depuis le journal et les fichiers de sauvegarde ([`sla.md`](sla.md)) ; `dashboard/sli.py` calcule, `dashboard/app.py` affiche | Streamlit | en place |

### 3.5 Qualité du code

| Composant | Rôle | Technologie | Statut |
|---|---|---|---|
| pre-commit | à chaque commit : format des messages, ruff, pyright, sqlfluff, shellcheck, gitleaks | pre-commit | en place |
| Typage | vérification des types sur `etl/`, `dashboard/` et `tests/`, mode `standard` (le DAG est contrôlé à l'import, dans l'image, par `ops/check_airflow.sh`) ; refuse une requête SQL construite à partir de données (`LiteralString`) | pyright, pandas-stubs | en place |
| CI | sur chaque PR et chaque push vers `main` : rejoue pre-commit, vérifie le message de chaque commit, cherche des secrets dans tout l'historique, lance les tests unitaires | GitHub Actions | en place |
| Protection de `main` | aucun push direct : tout passe par une PR, mergée seulement si la CI (`quality`) est verte ; merge commit seul, suppression et push forcé interdits | ruleset GitHub | en place |
| Tests | unitaires (règles ETL, indicateurs, page du tableau de bord ; sans base), tests dbt, acceptation (valeurs de contrôle après chaque lot) | pytest, dbt | en place : pytest dans la CI ; tests dbt à chaque `dbt build` ; acceptation (`tests/acceptance/`) lancée sur l'entrepôt chargé, hors CI |

## 4. Modèle de données

### 4.1 OLTP (normalisé)

```mermaid
erDiagram
    CATEGORIES ||--o{ PRODUITS : "classe"
    CLIENTS ||--o{ VENTES : "achète"
    PRODUITS ||--o{ VENTES : "est vendu"
    CATEGORIES {
        int categorie_id PK
        text libelle
        timestamp updated_at
        timestamp date_traitement
    }
    PRODUITS {
        int produit_id PK
        text libelle
        int categorie_id FK
        numeric prix
        timestamp updated_at
        timestamp date_traitement
    }
    CLIENTS {
        int client_id PK
        text nom
        text prenom
        text email
        text telephone
        text adresse
        text ville
        text code_postal
        date date_naissance
        timestamp updated_at
        timestamp date_traitement
    }
    VENTES {
        int vente_id PK
        date date_vente
        int client_id FK
        int produit_id FK
        int quantite
        numeric montant
        timestamp date_traitement
    }
    REJETS {
        bigint rejet_id PK
        text lot
        text fichier
        int numero_ligne
        jsonb donnees
        text motif
        timestamp date_traitement
    }
```

`rejets` n'a pas de clé étrangère : une ligne rejetée n'a, par définition, pas sa place dans les autres tables. Les contraintes `check` des tables (prix et montant positifs, code postal à 5 chiffres, libellés non vides) doublent les règles de l'ETL : elles arrêteraient une ligne invalide qu'une règle aurait laissée passer.

### 4.2 OLAP (flocon)

Une ligne de `fct_ventes` = une vente. `dim_client` et `dim_produit` gardent une ligne par **version** (SCD type 2), identifiée par une clé de substitution ; `dim_categorie` est écrasée à chaque changement (type 1) ; `dim_date` couvre chaque jour entre la première et la dernière vente.

```mermaid
erDiagram
    DIM_CATEGORIE ||--o{ DIM_PRODUIT : "classe"
    DIM_PRODUIT ||--o{ FCT_VENTES : "version vendue"
    DIM_CLIENT ||--o{ FCT_VENTES : "version acheteuse"
    DIM_DATE ||--o{ FCT_VENTES : "jour de vente"
    DIM_CLIENT {
        text client_sk PK
        int client_id
        text nom
        text prenom
        text email
        text adresse
        text ville
        text code_postal
        timestamp valide_du
        timestamp valide_au
        boolean est_courant
    }
    DIM_PRODUIT {
        text produit_sk PK
        int produit_id
        text libelle
        numeric prix
        int categorie_id FK
        timestamp valide_du
        timestamp valide_au
        boolean est_courant
    }
    DIM_CATEGORIE {
        int categorie_id PK
        text libelle
    }
    DIM_DATE {
        int date_id PK
        date date_complete
        int annee
        int trimestre
        int mois
        int jour_semaine
    }
    FCT_VENTES {
        int vente_id PK
        text client_sk FK
        text produit_sk FK
        int date_id FK
        int quantite
        numeric montant
    }
```

Points de modélisation :

- `valide_du` et `valide_au` sont des dates **techniques** : l'heure du snapshot qui a vu le changement, pas la date métier du changement.
- Chaque vente est rattachée à la version **courante** du client et du produit au moment de son chargement (exigence du brief). La table étant incrémentale, une vente déjà chargée garde la version qu'elle avait ; une reconstruction complète la rattacherait à la version courante du jour.
- `adresse` est ajoutée au schéma du brief : sans elle, un client qui déménage dans la même ville aurait deux versions identiques à l'œil, et l'ancienne adresse que le brief veut garder ne serait pas visible.
- `telephone` et `date_naissance` restent dans `snapshots` : `marts` n'expose que ce qui sert à l'analyse. Un changement de téléphone crée donc une version que `dim_client` ne permet pas de distinguer.
- `jour_semaine` suit la norme ISO : 1 = lundi, 7 = dimanche.
- **Limite** : une ligne supprimée dans la source reste « courante » dans l'entrepôt (comportement par défaut de dbt). Le brief n'en dit rien, et l'ETL 1 ne supprime jamais.

## 5. Orchestration d'un lot

Un DAG unique, `novashop_lot`, chaque jour à 12 h ou à la demande avec un lot. Chaque tâche est idempotente : relancer un lot ne change pas le résultat.

```mermaid
flowchart LR
    CH["choisir_lot"] --> CAT["categories"] --> PRO["produits"]
    CH --> CLI["clients"]
    PRO --> VEN["ventes<br/>journal skip au lot 1"]
    CLI --> VEN
    VEN --> EL["el_oltp_to_olap"]
    EL --> BUILD["dbt_build<br/>snapshots, modèles, tests"]
    BUILD -- "même en échec" --> JOU["journal_dbt"]
    BUILD --> MAR["marquer_lot"]
    JOU --> MAR
```

- L'ordre suit les clés étrangères : une catégorie doit exister avant ses produits, un client et un produit avant leurs ventes.
- `dbt_build` passe **une fois par lot** : c'est ce passage qui fige l'état du lot et crée les nouvelles versions.
- `journal_dbt` tourne aussi quand le build échoue (règle `one_done`), mais pas quand il n'a jamais commencé. `marquer_lot` exige que tout ait réussi : un lot en échec sera repris à l'exécution suivante.
- `ventes.csv` absent (lot 1) : `skip` dans le journal, mais tâche **réussie**. L'état *skipped* d'Airflow se propagerait et sauterait l'entrepôt.
- Dans le journal, `pipeline` est le `dag_id` et `etape` le `task_id` (`journal_dbt` écrit au nom de `dbt_build`, qu'il décrit).

## 6. Alerte sur échec

```mermaid
sequenceDiagram
    participant T as Tâche (ex. clients)
    participant A as Airflow
    participant CB as on_failure_callback
    participant D as Discord
    T->>T: écrit sa ligne error dans etl_log.csv
    T->>A: lève une exception
    A->>CB: contexte (dag_id, task_id, run_id, exception)
    CB->>D: POST JSON sur l'URL du webhook
    D-->>CB: accusé de réception
```

L'URL du webhook est un secret (qui la détient peut écrire dans le salon) : elle est fournie par une variable d'environnement, jamais versionnée. Un envoi qui échoue est noté dans les logs de la tâche, sans l'URL, et ne change pas l'état de la tâche.

## 7. Déploiement

```mermaid
flowchart TB
    subgraph HOST["Poste hôte"]
        CRON["cron<br/>sauvegardes planifiées"]
        DUMP["pg_dump + ~/.pgpass"]
        ST["Streamlit"]
        PW["~/.config/nova_shop/pgpass"]
        DATA["data/<br/>lots, etl_log.csv, sauvegardes"]
        subgraph DC["Docker Compose"]
            PG["pg-novashop<br/>PostgreSQL 18, port 5434"]
            PGA["pg-airflow<br/>métadonnées Airflow"]
            API["airflow-apiserver<br/>port 8080"]
            SCH["airflow-scheduler<br/>LocalExecutor"]
            DP["airflow-dag-processor"]
        end
    end
    DISCORD["Discord"]

    CRON --> DUMP --> PG
    DUMP --> DATA
    SCH -- "ETL, EL, dbt" --> PG
    SCH & DP & API --> PGA
    SCH <-->|"volume monté"| DATA
    PW -- "lecture seule" --> SCH
    SCH -- "échec" --> DISCORD
    ST --> DATA
```

Les sauvegardes et le tableau de bord tournent sur l'hôte ; PostgreSQL et Airflow dans Docker. Le dossier `data/` est partagé entre l'hôte et les conteneurs Airflow (lecture des lots, écriture du journal), et n'est jamais versionné.
