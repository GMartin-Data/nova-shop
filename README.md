# NovaShop — chaîne de données d'un e-commerce fictif

Projet de formation Data Engineer. Des fichiers CSV arrivent par lots ; une chaîne les charge dans une base de production (OLTP), les recopie dans un entrepôt historisé (OLAP, SCD type 2 par dbt), sous l'orchestration d'Airflow, avec journal, alerte, rôles, sauvegardes et suivi de niveau de service.

Composants, décisions et diagrammes : [`docs/architecture.md`](docs/architecture.md). Sa colonne « Statut » dit ce qui est en place à chaque phase.

## État

Phase 1 (socle) : serveur PostgreSQL, rôles, bases et schémas, comptes de service, outillage qualité, projet dbt minimal.

Phase 2 (ETL 1) : les lots CSV se chargent dans la base de production (OLTP), avec rejets tracés et journal.

Phase 3 (entrepôt) : les tables OLTP sont copiées dans l'entrepôt, où dbt historise clients et produits et construit le flocon. Les valeurs de contrôle du brief sont atteintes après chaque lot sur la cible de développement (`dev_*`).

Phase 4 (orchestration) : Airflow enchaîne toute la chaîne d'un lot, chaque jour ou à la demande, remplit les schémas réels, journalise chaque étape et prévient sur Discord en cas d'échec.

Phase 5 (accès) : quatre utilisateurs nominatifs dans les rôles `engineer` et `analyst`, OLTP fermé aux analystes, droits conservés quand dbt recrée les tables, le tout prouvé par des connexions réelles.

Phase 6 (sauvegardes) : `cron` sauvegarde l'historique toutes les 4 heures et tout l'entrepôt chaque jour ; la restauration est prouvée dans une base jetable, table par table.

Phase 7 (niveau de service) : six indicateurs calculés depuis le journal et les sauvegardes, comparés à leur cible sur un tableau de bord.

## Prérequis

- Docker et Docker Compose
- [uv](https://docs.astral.sh/uv/) (installe Python 3.12 et les dépendances dans `.venv`)
- client PostgreSQL 18 (`psql`, puis `pg_dump` pour les sauvegardes)
- `openssl` (génération des mots de passe)

## Démarrage

Chaque script est rejouable et dit, dans son en-tête, quand il a réussi.

```bash
# 1. Secrets, dans .env (jamais versionné) : voir le tableau ci-dessous
cp .env.example .env

# 2. Dépendances et contrôles avant commit
uv sync
uv run pre-commit install

# 3. Serveur PostgreSQL 18 seul, sur 127.0.0.1:5434 uniquement (Airflow attend l'étape 5)
docker compose up -d --wait pg-novashop

# 4. Rôles, bases, schémas et tables OLTP, joués en postgres par le socket du conteneur
ops/bootstrap_db.sh               # finit par « Bootstrap done »
ops/check_foundation.sh           # tout « OK » : bases et schémas possédés par engineer

# 5. Mots de passe des comptes de connexion, écrits dans ~/.pgpass (chmod 600) ;
#    celui d'etl_service aussi dans ~/.config/nova_shop/pgpass, pour Airflow
ops/set_passwords.sh              # n'affiche aucun secret ; chaque relance les renouvelle
ops/check_logins.sh               # connexion depuis l'hôte sans saisir de mot de passe

# 6. Airflow (construit l'image au premier lancement)
docker compose up -d --wait
ops/check_airflow.sh              # tout « OK » : DAG importé, horloge, accès aux deux bases
```

| Variable de `.env` | Rôle | Valeur |
|---|---|---|
| `POSTGRES_PASSWORD` | superutilisateur, utilisé par l'image au premier démarrage | `openssl rand -hex 32` |
| `AIRFLOW_DB_PASSWORD` | base interne d'Airflow ; lettres et chiffres seulement (placé dans une URL) | `openssl rand -hex 32` |
| `AIRFLOW_FERNET_KEY` | chiffrement des secrets dans cette base | `openssl rand -base64 32 \| tr '+/' '-_'` |
| `AIRFLOW_JWT_SECRET`, `AIRFLOW_API_SECRET` | jetons entre services Airflow, sessions de l'interface | `openssl rand -hex 32` |
| `DISCORD_WEBHOOK_URL` | salon qui reçoit les alertes ; vide : échec noté dans les logs seulement | paramètres du salon, « Intégrations » |
| `AIRFLOW_UID` | facultatif, si `id -u` n'est pas 1000 : les conteneurs écrivent dans `data/` à votre nom | `id -u` |

Si Airflow refuse de démarrer avec `bind source path does not exist: …/.config/nova_shop`, l'étape 5 n'a pas été faite.

Si `ops/bootstrap_db.sh` échoue sur `/sql/…: No such file or directory`, le dossier `sql/` a été supprimé puis recréé (par exemple par un `git checkout` vers un commit qui ne le contient pas) alors que le conteneur tournait : le montage pointe encore vers l'ancien dossier. `docker compose restart pg-novashop` refait le montage ; la base, dans son volume, n'est pas touchée.

Le superutilisateur ne sert que dans le conteneur : son mot de passe n'est jamais utilisé depuis l'hôte. Aucun script ne contient de mot de passe : `psql`, `pg_dump` et dbt les lisent dans `~/.pgpass`.

Les utilisateurs nominatifs de `sql/01_users.sql` sont ceux du projet (deux par rôle, `greg` est l'auteur). Rôles, droits, ajout ou retrait d'une personne : [`docs/acces.md`](docs/acces.md).

### dbt

Le profil vit hors du dépôt, dans `~/.dbt/profiles.yml`. Mot de passe vide : libpq le lit dans `~/.pgpass`.

```yaml
nova_shop:
  target: dev
  outputs:
    dev:                        # développement : schémas dev_*
      type: postgres
      host: localhost
      port: 5434
      user: <votre utilisateur nominatif>
      password: ""
      dbname: novashop_olap
      schema: dev
      threads: 4
    ro:                         # lecture seule
      type: postgres
      host: localhost
      port: 5434
      user: dbt_ro
      password: ""
      dbname: novashop_olap
      schema: dev
      threads: 4
```

Vérification : `uv run dbt debug` doit finir par `All checks passed!`.

### Données

Les lots CSV, fournis avec le brief, ne sont pas versionnés (données personnelles, même fictives). Les placer dans `data/lot1/` et `data/lot2/`. Tout `data/` est ignoré par git.

## Charger un lot (ETL 1)

```bash
export PGHOST=localhost PGPORT=5434 PGDATABASE=novashop_oltp PGUSER=<votre utilisateur>
uv run python -m etl --lot lot1                     # catégories, produits, clients, ventes
uv run python -m etl --lot lot2
uv run python -m etl --lot lot2 --fichier clients   # un seul fichier
uv run python -m etl --help                         # chemins des données et du journal
```

- Connexion par les variables standard de libpq ; le mot de passe vient de `~/.pgpass`.
- Les fichiers sont chargés dans l'ordre des clés étrangères (les produits ont besoin des catégories, les ventes des clients et des prix), chacun dans **une transaction** : chargé entièrement, rejets compris, ou pas du tout.
- Au premier échec : ligne `error` au journal, arrêt, code de sortie 1 (les fichiers suivants dépendent des précédents). Un fichier absent donne `skip` s'il s'agit de `ventes.csv` (absent du lot 1) et `error` sinon.
- **Relancer un lot ne change rien** : une ligne inchangée n'est pas réécrite (upsert avec garde `is distinct from`), une vente déjà chargée est ignorée (une vente n'est jamais modifiée). Relancer un lot **plus ancien** n'écrase pas des valeurs plus récentes : une ligne n'est écrite que si son `updated_at` est au moins égal à celui de la base.

### Ce que fait l'ETL

Pour chaque fichier : lecture **tout en texte** (`06000` garde son zéro, un texte comme `NULL` reste une valeur), nettoyage (espaces, valeur vide → `NULL`, nom en majuscules, prénom en initiales, e-mail en minuscules), typage, dédoublonnage (la version la plus récente selon `updated_at`), validations, puis chargement.

Une ligne refusée va dans `oltp.rejets` avec sa **ligne brute** (`donnees`, en `jsonb`) et **un seul motif** : le premier défaut trouvé, dans un ordre fixe. Pour chaque lot et chaque fichier, la table garde les rejets de la **dernière exécution** : une ligne qui passe à la relance (règle corrigée, fichier lancé avant ceux dont il dépend) en sort, un rejet inchangé garde sa date.

| Fichier | Motifs, dans l'ordre des contrôles |
|---|---|
| `categories.csv` | `categorie_id_invalide`, `updated_at_invalide`, `libelle_manquant` |
| `produits.csv` | `produit_id_invalide`, `categorie_id_invalide`, `prix_invalide`, `updated_at_invalide`, `libelle_manquant`, `categorie_inconnue` |
| `clients.csv` | `client_id_invalide`, `updated_at_invalide`, `date_naissance_invalide`, `nom_manquant`, `prenom_manquant`, `email_invalide`, `code_postal_invalide` |
| `ventes.csv` | `vente_id_invalide`, `date_vente_invalide`, `client_id_invalide`, `produit_id_invalide`, `quantite_invalide`, `montant_invalide`, `vente_contradictoire`, `client_inconnu`, `produit_inconnu`, `date_future`, `montant_incoherent` |

Les valeurs sont bornées aux types des colonnes : identifiants et quantités à 2 147 483 647 (`integer`), prix et montants à 99 999 999,99 (`numeric(10, 2)`). Une valeur plus grande est rejetée avec le motif `…_invalide` de sa colonne, au lieu d'être refusée par la base, ce qui annulerait tout le fichier.

```sql
-- psql -d novashop_oltp
select fichier, numero_ligne, motif, donnees ->> 'email' as email_lu
from oltp.rejets
where lot = 'lot2'
order by fichier, numero_ligne;
```

Les doublons ne sont pas des rejets : un dédoublonnage est une transformation prévue, pas une erreur. Leur nombre figure dans le journal.

### Le journal `data/etl_log.csv`

Une ligne par fichier et par exécution, avec les 12 colonnes du brief (`date_traitement`, `pipeline`, `etape`, `fichier_entree`, `cible`, `heure_debut`, `heure_fin`, `duree_s`, `lignes_traitees`, `lignes_rejetees`, `statut`, `message`).

- `lignes_traitees` compte les lignes **lues** ; `lignes_rejetees`, les lignes rejetées parmi elles.
- `message` donne le reste du bilan : `valides : 550 ; doublons écartés : 3 ; écrites : 95 ; inchangées : 455`. À la relance d'un lot, `écrites` vaut 0.
- `date_traitement` est la même valeur que dans les tables : le journal se relie aux lignes que chaque exécution a écrites.

Les étapes de l'entrepôt y ajoutent **une ligne par table alimentée** : `fichier_entree` nomme alors la table lue (`oltp.clients`), `cible` la table écrite, `lignes_traitees` les lignes lues.

### Sens de `date_traitement`

Dans les tables `oltp`, `date_traitement` est la date du **dernier changement** de la ligne : posée à l'insertion, remise à jour seulement si une valeur change. Pour une ligne jamais modifiée, c'est sa date d'entrée ; pour une ligne modifiée, la date du lot qui a apporté ses valeurs actuelles. `updated_at` est le temps de la source ; `date_traitement`, celui de la chaîne.

### Limites connues

**Contrôle des montants.** `montant` doit valoir `quantite × prix` à 0,01 près, avec le prix **actuel** de `oltp.produits` : la base de production ne garde pas l'historique des prix. Si le prix d'un produit changeait dans un lot futur, ses anciennes ventes, redonnées à chaque lot, seraient contrôlées au nouveau prix et rejetées à tort. Sans effet sur les lots fournis (aucun changement de prix). Un vrai système enregistrerait le prix unitaire dans la ligne de vente.

**Vente corrigée par la source.** Une vente déjà chargée n'est jamais modifiée ni comparée (`on conflict do nothing`) : si un lot futur la redonnait avec d'autres valeurs, l'écart passerait inaperçu et le journal la compterait parmi les `inchangées`. Sans effet sur les lots fournis (le lot 2 est le premier à contenir des ventes). Un vrai système comparerait la vente reçue à celle en base et rejetterait l'écart.

## Lancer la chaîne avec Airflow

C'est la voie normale : elle seule remplit les schémas réels (`snapshots`, `staging`, `marts`). Les commandes à la main des sections voisines servent au développement.

```bash
airflow() { docker compose exec airflow-scheduler airflow "$@"; }

airflow dags unpause novashop_lot                            # activer : lance AUSSITÔT une exécution
airflow dags trigger novashop_lot                            # prochain lot
airflow dags trigger novashop_lot --conf '{"lot": "lot2"}'   # un lot précis
```

Interface : <http://localhost:8080>. Elle n'a pas de page de connexion : elle n'est publiée que sur la boucle locale du poste.

- **Quel lot ?** Sans paramètre : le premier dont la chaîne n'a pas encore abouti (table `oltp_src.lots_charges`), sinon le dernier. Un lot en échec est donc repris à l'exécution suivante. Avec `lot`, l'ordre est à votre charge : charger le lot 2 avant le lot 1 perdrait l'historique du premier.
- **Planification** : chaque jour à 12 h, heure de Paris ; une seule exécution et une seule tâche à la fois, car `etl_log.csv` n'a pas de verrou.
- **Échec** : la tâche passe en rouge, les suivantes ne partent pas, une ligne `error` est écrite au journal et un message part sur Discord. Il nomme le pipeline et l'étape, sans le texte de l'erreur, qui peut citer des données : le détail est dans le journal et dans les logs de la tâche. Une étape arrêtée après 10 minutes laisse aussi sa ligne `error`.
- **Après une modification** de `etl/` ou de `dbt/` : `docker compose up -d --build`, car le code est dans l'image. Les DAG, eux, sont relus automatiquement.

Contrôle, avec le dernier lot chargé (`PGHOST`, `PGPORT` et `PGUSER` posés comme ci-dessous) :

```bash
uv run pytest tests/acceptance --lot lot2
```

## Alimenter l'entrepôt à la main (ETL 2)

Après **chaque** lot, trois commandes, dans cet ordre :

```bash
export PGHOST=localhost PGPORT=5434 PGUSER=<votre utilisateur>
uv run python -m etl.warehouse      # copie intégrale oltp → oltp_src
uv run dbt build                    # snapshots, modèles et tests (cible dev : schémas dev_*)
uv run python -m etl.dbt_journal    # une ligne de journal par table alimentée
```

- **Un passage par lot.** Le snapshot ne voit que l'état présent : charger deux lots avant de le lancer perdrait les versions du premier, sans moyen de les retrouver.
- **Relancer ne change rien** : aucune valeur modifiée, donc aucune version ; aucune vente nouvelle, donc aucun ajout.
- **`--full-refresh` est sans effet** sur `fct_ventes` (`full_refresh=false`) : il rattacherait les anciennes ventes aux versions du jour.
- **Toujours `dbt build` en entier** (ou `--select source:oltp_src+`) : les tests de la copie brute passent d'abord et arrêtent la chaîne avant qu'une vente sans client ou sans produit n'entre dans `fct_ventes`.
- `etl.dbt_journal` traite chaque exécution **une seule fois** : si dbt s'arrête avant de rien construire, il écrit une ligne `error` et sort en erreur, au lieu de rejournaliser l'exécution précédente.

Contrôle, avec le dernier lot chargé :

```bash
uv run pytest tests/acceptance --lot lot2 --schema-prefix dev_
```

| Table | Après lot 1 | Après lot 2 |
|---|---|---|
| `dim_client` | 500 | 595 |
| `dim_produit` | 80 | 95 |
| `dim_categorie` | 8 | 9 |
| `fct_ventes` | 0 | 5 000 |

## Rejouer depuis zéro

**Efface les deux bases, historique compris.** Les lots CSV suffisent à tout reconstruire, sauf les dates de version (`valide_du`), qui seront celles du rejeu. Pour retrouver l'historique d'origine, suivre plutôt [`docs/sauvegardes.md`](docs/sauvegardes.md#reprise-après-une-perte).

```bash
ls sql/                             # doit exister AVANT le démarrage (voir plus bas)
docker compose down -v              # supprime les conteneurs et leurs volumes, Airflow compris
docker compose up -d --wait pg-novashop
ops/bootstrap_db.sh
ops/check_foundation.sh
ops/set_passwords.sh                # les mots de passe vivaient dans le volume
ops/check_logins.sh
mv data/etl_log.csv data/etl_log_ancien.csv   # facultatif : repartir d'un journal vide
docker compose up -d --wait
ops/check_airflow.sh
```

Puis [activer le DAG](#lancer-la-chaîne-avec-airflow) : l'exécution qui part aussitôt charge le lot 1. Contrôler, déclencher le lot 2, contrôler. Enfin `ops/check_access.sh`, qui a besoin de tables chargées.

Si le dossier `sql/` manque au premier `docker compose up`, Docker le crée lui-même, vide et propriété de `root` : `docker compose down`, `sudo rmdir sql`, restaurer le dossier (`git restore sql`), puis redémarrer.

## Sauvegarder et restaurer

```bash
ops/install_crontab.sh            # deux lignes dans la crontab : partielle (4 h), complète (chaque jour)
ops/backup.sh full                # ou : snapshots ; à la main, en plus de cron
ops/check_restore.sh              # restaure les derniers fichiers dans une base jetable et compare
```

Contenu, conservation, reprise après une perte, limites : [`docs/sauvegardes.md`](docs/sauvegardes.md).

## Suivre le niveau de service

```bash
uv run streamlit run dashboard/app.py     # http://localhost:8501
```

Six indicateurs avec leur cible et leur état, les dernières exécutions, les échecs récents. Définitions, mode de calcul, conduite à tenir : [`docs/sla.md`](docs/sla.md).

## Structure

```
docker-compose.yml   serveur pg-novashop (PostgreSQL 18, port hôte 5434), Airflow et sa base
airflow/             image (Dockerfile), profil dbt de production, DAG (dags/)
pyproject.toml       dépendances Python, épinglées (uv.lock)
dbt_project.yml      projet dbt, à la racine ; sources dans dbt/
sql/                 NN_*.sql rejouables : rôles, utilisateurs, fuseau, schémas, tables OLTP, copie brute, droits
etl/                 ETL 1 (CSV → OLTP), copie OLTP → entrepôt, journal, choix du lot, alerte
dbt/                 snapshots, modèles (staging, marts), macros, tests
ops/                 amorçage, mots de passe, sauvegardes et restauration, vérifications
dashboard/           indicateurs de service (sli.py) et page Streamlit (app.py)
tests/unit/          tests unitaires (pytest, sans base)
tests/acceptance/    valeurs de contrôle du brief, sur l'entrepôt chargé
docs/                architecture, accès, sauvegardes, niveau de service
data/                ignoré par git : lots CSV, etl_log.csv, sauvegardes
```

## Qualité

- **pre-commit**, à chaque commit : format des messages (Conventional Commits), ruff, pyright, sqlfluff, shellcheck, gitleaks.
- **Typage** : `uv run pyright` sur `etl/`, `dashboard/` et `tests/` (mode `standard`, avec `pandas-stubs` ; le DAG, lui, est importé dans l'image par `ops/check_airflow.sh`), le moteur de Pylance : l'éditeur et la CI signalent les mêmes erreurs. pyright applique aussi `LiteralString` : une requête SQL construite à partir de données (f-string) est refusée, ce qui ferme la porte à l'injection SQL.
- **Tests unitaires** : `uv run pytest tests/unit` (sans base de données).
- **CI** (GitHub Actions, sur chaque PR et sur `main`) : rejoue les mêmes contrôles, lance les tests unitaires et cherche des secrets dans tout l'historique.
- **`main` protégée** (ruleset GitHub) : aucun push direct, même pour une correction d'une ligne ; tout passe par une PR, mergée seulement si la CI est verte.

## Écarts au brief

| Brief | Ici | Raison |
|---|---|---|
| projet d'équipe | mené seul, en AI-driven development | contexte de formation individuel |
| `dim_client` sans adresse | colonne `adresse` ajoutée | le brief veut garder l'ancienne adresse d'un client qui déménage : sans la colonne, elle n'est pas visible |
| analyst : lecture sur tout l'OLAP | lecture sur `marts` seulement | `oltp_src` et `snapshots` contiennent téléphones et dates de naissance, inutiles à l'analyse (minimisation, RGPD) |
| alerte Slack | webhook Discord | même mécanisme (une URL secrète, un `POST` JSON), sans espace ni application à créer |
