# One image: Java 17 (Spark), Python, PySpark, dbt-duckdb, Dagster, scikit-learn.
FROM eclipse-temurin:17-jre-noble

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/workspace/src:/workspace \
    DAGSTER_HOME=/workspace/.dagster_home \
    SPARK_DRIVER_MEMORY=1536m

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv make git curl \
 && apt-get clean \
 && python3 -m venv $VIRTUAL_ENV

WORKDIR /workspace

# Dependencies first (cached layer); the code is mounted at runtime.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --upgrade pip \
 && pip install ".[spark,dbt,orchestration,dev]" \
 && pip uninstall -y pumpwatch

CMD ["bash"]
