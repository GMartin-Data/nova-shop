# Airflow image of the project: Airflow in its own environment, the ETL and dbt in another.
# Built by docker compose (context: repository root, filtered by .dockerignore).
# Good when: `docker compose build` succeeds and ops/check_airflow.sh passes.
FROM apache/airflow:slim-3.4.1-python3.12

# PostgreSQL driver of the Airflow metadata, at the version Airflow was tested with.
RUN pip install --no-cache-dir "psycopg[binary]" \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.12.txt"

# Second environment: pandas and dbt would conflict with the dependencies of Airflow.
# Same versions as on the host (uv.lock). Group 0 writes: the containers run as <host user>:0.
USER root
RUN install -d -o airflow -g 0 -m 775 /opt/nova
USER airflow
WORKDIR /opt/nova
COPY --chown=airflow:0 pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-install-project --no-cache --no-python-downloads

COPY --chown=airflow:0 etl/ etl/
COPY --chown=airflow:0 dbt_project.yml ./
COPY --chown=airflow:0 dbt/ dbt/
COPY --chown=airflow:0 airflow/profiles.yml profiles/profiles.yml

# Airflow imports etl.alert, the callback of the DAG.
ENV PYTHONPATH=/opt/nova
WORKDIR /opt/airflow
