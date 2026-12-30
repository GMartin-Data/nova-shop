# Accès : rôles, utilisateurs et droits

Qui peut faire quoi sur les deux bases, comment c'est prouvé, comment ajouter ou retirer quelqu'un. Les droits sont posés par `sql/00_roles.sql` (groupes et comptes de service), `sql/01_users.sql` (personnes) et `sql/30_access.sql` (droits), tous joués par `ops/bootstrap_db.sh`.

## Qui est qui

Les droits vont à un **groupe** ; une personne les obtient en devenant membre du groupe. Chacune a son propre compte : les connexions restent attribuables.

```mermaid
flowchart LR
    GREG["greg"] & NORA["nora"] & ETL["etl_service<br/>Airflow"] --> ENG["engineer"]
    LEA["lea"] & SAMIR["samir"] --> ANA["analyst"]
    RO["dbt_ro<br/>développement"]
    ENG -- "propriétaire" --> OLTP["base novashop_oltp"]
    ENG -- "propriétaire" --> OLAP["base novashop_olap"]
    ANA -- "select" --> MARTS["schéma marts"]
    RO -- "select" --> SRC["schémas oltp_src, dev_*"]
```

| Compte | Nature | OLTP | OLAP |
|---|---|---|---|
| `engineer` | groupe, sans connexion, **pas superutilisateur** | tous les droits (propriétaire) | tous les droits (propriétaire) |
| `greg`, `nora` | personnes, membres d'`engineer` | comme `engineer` | comme `engineer` |
| `etl_service` | service (Airflow, ETL), membre d'`engineer` | comme `engineer` | comme `engineer` |
| `analyst` | groupe, sans connexion | **connexion refusée** | `select` sur `marts` |
| `lea`, `samir` | personnes, membres d'`analyst` | **connexion refusée** | comme `analyst` |
| `dbt_ro` | service (cible dbt `ro`) | **connexion refusée** | `select` sur `oltp_src` et `dev_*` |

`postgres`, le superutilisateur, ne sert qu'à l'amorçage, dans le conteneur.

## Trois règles à connaître

**Les deux bases du projet sont fermées par défaut.** PostgreSQL ouvre toute base neuve à tous les comptes (`PUBLIC`). `revoke all on database … from public` retire ce droit, puis `connect` est rendu à qui en a besoin. Sans cette ligne, un analyst se connecte à l'OLTP. La base de maintenance `postgres`, qui ne contient aucune donnée du projet, garde le réglage d'origine.

**Tout appartient à `engineer`.** Ses membres ouvrent chaque session en son nom (`alter role … set role engineer`) : ce que l'un crée, les autres peuvent le modifier. Le compte réel reste visible (`session_user`).

**Les droits portent aussi sur les tables à venir.** dbt recrée les dimensions à chaque exécution, et un `grant` disparaît avec sa table. `alter default privileges for role engineer in schema marts` donne `select` à `analyst` dès la création de chaque table. Cette règle ne vaut que pour les objets créés par `engineer`, et pour des schémas qui existent : c'est pourquoi `sql/11_olap_schemas.sql` crée aussi les schémas `dev_*`. Supprimer un schéma supprime ses règles : rejouer `ops/bootstrap_db.sh`.

## Pourquoi `marts` seulement pour l'analyst

Le brief donne à l'analyst la lecture de l'OLAP. Ici, elle se limite à `marts` : `oltp_src` et `snapshots` contiennent les téléphones et les dates de naissance, inutiles à l'analyse (minimisation, RGPD). `marts` garde les noms et e-mails, demandés par le brief, et l'adresse, ajoutée pour que l'ancienne adresse d'un client qui déménage reste visible.

Pour ouvrir tout l'entrepôt, il suffirait d'ajouter les autres schémas aux trois instructions de `sql/30_access.sql` qui ouvrent le schéma `marts` à `analyst`.

## Preuve

```bash
ops/check_access.sh      # finit par « All checks passed »
```

Le script se connecte depuis le poste avec chaque compte, tente chaque action et exige le **motif** du refus (`permission denied …`) : une table absente ou un mot de passe faux ne passe pas pour un refus. Il ne change rien. Il lui faut un lot chargé par Airflow, sinon `marts` est vide.

| Contrôle | Analysts | Engineers | `dbt_ro` |
|---|---|---|---|
| lire ses schémas | oui, les 5 tables de `marts` | — | oui |
| `insert` | refusé | oui | refusé |
| `update`, `delete`, `truncate`, table temporaire | refusés | `update`, `delete` : oui | non testé |
| lire une table qui vient d'être créée | oui (`marts`) | — | oui |
| créer une table | refusé | oui, dans les deux bases | refusé |
| lire `snapshots` | refusé | — | refusé |
| lire `oltp_src`, `staging` | refusé | — | `oltp_src` : oui |
| devenir `engineer` | refusé | — | non testé |
| se connecter à l'OLTP | refusé | oui | refusé |

## Ajouter ou retirer une personne

**Ajouter** : la déclarer dans `sql/01_users.sql` (création, groupe, et `set role engineer` pour un engineer), l'ajouter à `accounts` dans `ops/set_passwords.sh` et aux trois scripts `ops/check_*.sh` qui listent les comptes, puis :

```bash
ops/bootstrap_db.sh && ops/set_passwords.sh && ops/check_access.sh
```

`set_passwords.sh` renouvelle **tous** les mots de passe et les écrit dans `~/.pgpass`. Sur un poste unique, tous les comptes s'y trouvent ; avec une vraie équipe, chacun n'aurait que le sien.

**Retirer** : l'enlever des mêmes fichiers, puis, en `postgres` dans le conteneur :

```sql
drop role lea;
```

Rien à réattribuer, puisque les objets appartiennent à `engineer`. Une session déjà ouverte le reste jusqu'à sa fermeture.
