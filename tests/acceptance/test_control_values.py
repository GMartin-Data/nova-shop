"""Control values of the brief, after each batch.

Run after the copy and dbt, with PGHOST, PGPORT and PGUSER set:
    uv run pytest tests/acceptance --lot lot2 --schema-prefix dev_
Replaying the same batch must leave every test green.
"""

from __future__ import annotations

from typing import LiteralString

import psycopg
import pytest

COUNTS: dict[LiteralString, dict[str, int]] = {
    "select count(*) from dim_client": {"lot1": 500, "lot2": 595},
    "select count(*) from dim_produit": {"lot1": 80, "lot2": 95},
    "select count(*) from dim_categorie": {"lot1": 8, "lot2": 9},
    "select count(*) from fct_ventes": {"lot1": 0, "lot2": 5000},
    # One row per day from 2024-01-15 to 2025-10-30; no sale in the first batch.
    "select count(*) from dim_date": {"lot1": 0, "lot2": 655},
    "select count(*) from dim_client where est_courant": {"lot1": 500, "lot2": 550},
    "select count(*) from dim_produit where est_courant": {"lot1": 80, "lot2": 85},
    # 40 moves: the old address stays visible next to the new one.
    """
    select count(*)
    from dim_client as ancienne
    inner join dim_client as courante using (client_id)
    where not ancienne.est_courant and courante.est_courant
        and ancienne.adresse is distinct from courante.adresse
    """: {"lot1": 0, "lot2": 40},
    # 10 products moved to another category.
    """
    select count(*)
    from dim_produit as ancienne
    inner join dim_produit as courante using (produit_id)
    where not ancienne.est_courant and courante.est_courant
        and ancienne.categorie_id <> courante.categorie_id
    """: {"lot1": 0, "lot2": 10},
}

# Each query returns the number of violations: 0 whatever the batch.
VIOLATIONS: dict[str, LiteralString] = {
    "sale not linked to a current version": """
        select count(*)
        from fct_ventes as v
        left join dim_client as c on v.client_sk = c.client_sk and c.est_courant
        left join dim_produit as p on v.produit_sk = p.produit_sk and p.est_courant
        where c.client_sk is null or p.produit_sk is null
    """,
    "amount lost between the source and the facts": """
        select count(*)
        from (select coalesce(sum(montant), 0) as total from fct_ventes) as f
        cross join (select coalesce(sum(montant), 0) as total from ventes) as s
        where f.total <> s.total
    """,
    # A database left in UTC would date a version one or two hours before its own load.
    "version older than the load of its row": """
        select count(*)
        from dim_client as d
        inner join clients as c using (client_id)
        where d.est_courant and d.valide_du < c.date_traitement
    """,
}


@pytest.mark.parametrize("query", COUNTS)
def test_count_after_the_batch(
    warehouse: psycopg.Connection, lot: str, query: LiteralString
) -> None:
    assert warehouse.execute(query).fetchone() == (COUNTS[query][lot],)


@pytest.mark.parametrize("name", VIOLATIONS)
def test_no_violation(warehouse: psycopg.Connection, name: str) -> None:
    assert warehouse.execute(VIOLATIONS[name]).fetchone() == (0,)
