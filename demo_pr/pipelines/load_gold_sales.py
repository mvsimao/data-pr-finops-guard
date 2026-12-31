"""Sample PySpark gold loader illustrating unsafe overwrite and unbounded collect."""

from pyspark.sql import SparkSession


def run_gold_load(spark: SparkSession, silver_path: str, gold_path: str) -> list:
    df = spark.read.format("delta").load(silver_path)

    # Unsafe full-table overwrite (missing replaceWhere / dynamic partition overwrite)
    df.write.format("delta").mode("overwrite").save(gold_path)

    # Unbounded driver collect without .limit()
    preview = df.filter("amount_usd > 0").collect()
    return preview
