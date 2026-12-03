# NovaShop — chaîne de données d'un e-commerce fictif

Projet de formation Data Engineer. Des fichiers CSV arrivent par lots ; une chaîne les charge dans une base de production (OLTP), les recopie dans un entrepôt historisé (OLAP, SCD type 2 par dbt), sous l'orchestration d'Airflow, avec journal, alerte, rôles, sauvegardes et suivi de niveau de service.

Composants, décisions et diagrammes : [`docs/architecture.md`](docs/architecture.md). Sa colonne « Statut » dit ce qui est en place à chaque phase.

## État

Phase 1 (socle) : serveur PostgreSQL, rôles, bases et schémas, comptes de service, outillage qualité, projet dbt minimal. Les bases sont vides : l'ETL arrive en phase 2.

## Prérequis

- Docker et Docker Compose
- [uv](https://docs.astral.sh/uv/) (installe Python 3.12 et les dépendances dans `.venv`)
- client PostgreSQL 18 (`psql`, puis `pg_dump` pour les sauvegardes)
- `openssl` (génération des mots de passe)

## Démarrage

Chaque script est rejouable et dit, dans son en-tête, quand il a réussi.

```bash
# 1. Secret du superutilisateur, utilisé par l'image au premier démarrage seulement
cp .env.example .env              # puis renseigner POSTGRES_PASSWORD (openssl rand -base64 32)

# 2. Dépendances et contrôles avant commit
uv sync
uv run pre-commit install

# 3. Serveur PostgreSQL 18, sur 127.0.0.1:5434 uniquement
docker compose up -d
docker compose ps                 # pg-novashop doit être (healthy)

# 4. Rôles, bases, schémas et tables OLTP, joués en postgres par le socket du conteneur
ops/bootstrap_db.sh               # finit par « Bootstrap done »
ops/check_foundation.sh           # tout « OK » : bases et schémas possédés par engineer

# 5. Mots de passe des comptes de connexion, écrits dans ~/.pgpass (chmod 600)
ops/set_passwords.sh              # n'affiche aucun secret ; chaque relance les renouvelle
ops/check_logins.sh               # connexion depuis l'hôte sans saisir de mot de passe
```

Si `ops/bootstrap_db.sh` échoue sur `/sql/…: No such file or directory`, le dossier `sql/` a été supprimé puis recréé (par exemple par un `git checkout` vers un commit qui ne le contient pas) alors que le conteneur tournait : le montage pointe encore vers l'ancien dossier. `docker compose restart pg-novashop` refait le montage ; la base, dans son volume, n'est pas touchée.

Le superutilisateur ne sert que dans le conteneur : son mot de passe n'est jamais utilisé depuis l'hôte. Aucun script ne contient de mot de passe : `psql`, `pg_dump` et dbt les lisent dans `~/.pgpass`.

L'utilisateur nominatif créé par `sql/01_users.sql` est celui de l'auteur ; ajoutez le vôtre de la même façon (membre d'`engineer`, `set role engineer`) et à la liste `accounts` de `ops/set_passwords.sh`.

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

## Structure

```
docker-compose.yml   serveur pg-novashop (PostgreSQL 18, port hôte 5434)
pyproject.toml       dépendances Python, épinglées (uv.lock)
dbt_project.yml      projet dbt, à la racine ; sources dans dbt/
sql/                 NN_*.sql rejouables : rôles, utilisateurs, schémas
ops/                 amorçage, mots de passe, vérifications
tests/unit/          tests unitaires (pytest, sans base)
docs/                architecture
```

## Qualité

- **pre-commit**, à chaque commit : format des messages (Conventional Commits), ruff, pyright, sqlfluff, shellcheck, gitleaks.
- **Typage** : `uv run pyright` (mode `standard`, avec `pandas-stubs`), le moteur de Pylance : l'éditeur et la CI signalent les mêmes erreurs. pyright applique aussi `LiteralString` : une requête SQL construite à partir de données (f-string) est refusée, ce qui ferme la porte à l'injection SQL.
- **Tests unitaires** : `uv run pytest tests/unit` (sans base de données).
- **CI** (GitHub Actions, sur chaque PR et sur `main`) : rejoue les mêmes contrôles, lance les tests unitaires et cherche des secrets dans tout l'historique.
- **`main` protégée** (ruleset GitHub) : aucun push direct, même pour une correction d'une ligne ; tout passe par une PR, mergée seulement si la CI est verte.

## Écarts au brief

| Brief | Ici | Raison |
|---|---|---|
| projet d'équipe | mené seul, en AI-driven development | contexte de formation individuel |
| alerte Slack | webhook Discord (phase 4) | même mécanisme (une URL secrète, un `POST` JSON), sans espace ni application à créer |
