# Sauvegardes : planification, restauration, reprise

Ce qui est sauvegardé, quand, comment le prouver, et que faire quand l'entrepôt est perdu.

## Ce qui est sauvegardé

| | Complète | Partielle |
|---|---|---|
| Contenu | toute la base `novashop_olap` | le schéma `snapshots` seul |
| Pourquoi | tout retrouver d'un coup, droits compris | l'historique n'existe nulle part ailleurs : les CSV ne donnent que l'état du jour |
| Quand | chaque jour à 12 h 35, après la chaîne de 12 h | toutes les 4 h, à la minute 20 |
| Conservation | 14 jours | 7 jours |
| Fichier, dans `data/backups/` | `novashop_olap_full_AAAAMMJJTHHMMSS.dump` | `novashop_olap_snapshots_AAAAMMJJTHHMMSS.dump` |

La base de production (`novashop_oltp`) n'est pas sauvegardée : le brief ne demande que l'entrepôt, et les CSV la reconstruisent (voir [Limites](#limites)).

```mermaid
flowchart LR
    CRON["cron"] -- "toutes les 4 h : snapshots<br/>12 h 35 : full" --> B["ops/backup.sh"]
    PW["~/.pgpass"] -- "mot de passe" --> B
    DB["base novashop_olap"] -- "pg_dump" --> B
    B --> TMP["*.dump.partial"]
    TMP -- "historique présent" --> F["data/backups/*.dump"]
    F -- "trop ancien" --> X["supprimé"]
    B -- "une ligne" --> L["data/backup.log"]
    F --> R["ops/restore.sh"]
```

- **Format** `custom` de `pg_dump` : compressé, et restaurable en partie.
- **Mot de passe** : aucun dans les scripts ni dans la crontab. `pg_dump` le lit dans `~/.pgpass` ; s'il manque, la sauvegarde échoue au lieu de le demander.
- **Un `*.dump` est toujours entier** : le fichier porte le suffixe `.partial` tant qu'il n'est pas terminé.
- **Rotation après un succès seulement** : si les sauvegardes échouent, les dernières bonnes restent, même anciennes.
- **Un historique absent ou vide est un échec** : une telle sauvegarde paraîtrait récente et finirait par chasser les bonnes.
- **Jamais à cheval sur un chargement** : `pg_dump` enregistre vide, sans erreur, une table que la chaîne vient de vider (`truncate`). Le script compare l'état des tables avant et après ; s'il a changé, il recommence une minute plus tard, trois essais au plus.
- **Outils en version 18**, comme le serveur : si plusieurs versions sont installées, Debian et Ubuntu choisissent sinon la plus récente.
- **Accès** : dossier et fichiers lisibles par leur propriétaire seul. Ils contiennent des données personnelles, d'où une durée de conservation bornée.

## Mettre en place, retirer

```bash
ops/install_crontab.sh      # ajoute les deux lignes ; copie l'ancienne crontab dans data/
ops/backup.sh full          # une sauvegarde à la main
ops/backup.sh snapshots
tail data/backup.log        # une ligne par sauvegarde, « FAILED » en cas d'échec
```

Déplacer le dépôt oblige à retirer les lignes, puis à relancer `ops/install_crontab.sh` : elles contiennent son chemin. Pour les retirer, depuis la racine du dépôt :

```bash
crontab -l | grep -vF "$PWD/ops/backup.sh" | crontab -
```

## Preuve

```bash
ops/check_backup.sh         # sauvegarde, rotation, échecs, absence de mot de passe
ops/check_restore.sh        # restauration dans une base jetable, comparée à l'entrepôt
```

`check_backup.sh` lance `backup.sh` avec les seules variables que donne cron, dans un dossier temporaire. `check_restore.sh` prend les derniers fichiers, les restaure dans la base `restore_check`, puis la supprime. Pour chaque table et chaque vue, il compare le propriétaire, les droits, le nombre de lignes et une empreinte du contenu. Des données changées depuis la sauvegarde apparaissent comme une différence.

## Reprise après une perte

`ops/restore.sh FICHIER BASE` **remplace** ce que contient la sauvegarde, dans une seule transaction : en cas d'échec, la base reste comme avant. Mettre d'abord le DAG en pause.

**L'historique seul est abîmé** (`snapshots`). Prendre une partielle **postérieure au dernier lot qui a apporté des changements** : une plus ancienne n'a pas les versions créées depuis, et les ventes rattachées à ces versions pointeraient dans le vide. À défaut, restaurer une complète, où historique et ventes concordent.

```bash
docker compose exec airflow-scheduler airflow dags pause novashop_lot
ops/restore.sh data/backups/novashop_olap_snapshots_<date>.dump novashop_olap
docker compose exec airflow-scheduler airflow dags unpause novashop_lot
```

**Tout est perdu** (volume supprimé) :

```bash
docker compose up -d --wait pg-novashop
ops/bootstrap_db.sh && ops/set_passwords.sh             # bases vides, nouveaux mots de passe
ops/restore.sh data/backups/novashop_olap_full_<date>.dump novashop_olap
ops/restore.sh data/backups/novashop_olap_snapshots_<date>.dump novashop_olap   # si plus récente
docker compose up -d --wait
docker compose exec airflow-scheduler airflow dags unpause novashop_lot
```

Restaurer **avant** d'activer le DAG. La complète rend aussi la liste des lots chargés (`oltp_src.lots_charges`) : l'exécution suivante reprend le dernier lot, qui recharge l'OLTP sans créer de version. Sur un entrepôt vide, elle repartirait du lot 1 et l'historique restauré ensuite ne correspondrait plus aux ventes.

Reprise jouée le 2026-12-30 sur les vraies bases, supprimées puis recréées : entrepôt restauré en 6 secondes, chaîne relancée en moins d'une minute, versions et ventes identiques.

## Limites

- **Même disque.** Les sauvegardes protègent d'une erreur ou d'un volume supprimé, pas d'une panne du disque ni du vol du poste. Un vrai service en garderait une copie ailleurs, chiffrée.
- **Perte maximale (RPO)** : 4 heures d'historique, si le poste est allumé. cron ne rattrape pas une heure passée poste éteint.
- **Échec silencieux** : un échec s'écrit dans `data/backup.log`, sans alerte.
- **`date_traitement` de l'OLTP** : après une perte totale, l'OLTP est rechargé depuis les CSV avec la date du rechargement. Le contrôle d'acceptation « version older than the load of its row » échoue alors, à juste titre : la ligne a été rechargée après la création de sa version. Les autres valeurs sont identiques.
