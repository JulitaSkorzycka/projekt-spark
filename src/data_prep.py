"""Etap 1: wczytanie, kontrola jakości i czyszczenie danych (Spark DataFrame)."""
from pyspark.sql import functions as F
from pyspark.sql.types import IntegerType, StringType, StructField, StructType

from common import get_spark, load_config, path, save_json

NUM_COLS = ["age", "fnlwgt", "education_num", "capital_gain", "capital_loss", "hours_per_week"]
CAT_COLS = ["workclass", "education", "marital_status", "occupation",
            "relationship", "race", "sex", "native_country"]
ALL_COLS = ["age", "workclass", "fnlwgt", "education", "education_num", "marital_status",
            "occupation", "relationship", "race", "sex", "capital_gain", "capital_loss",
            "hours_per_week", "native_country", "income"]

SCHEMA = StructType([
    StructField(c, IntegerType() if c in NUM_COLS else StringType(), True) for c in ALL_COLS
])

# Dopuszczalne zakresy (z dokumentacji adult.names i logiki dziedziny)
VALID_RANGES = {
    "age": (17, 90),
    "education_num": (1, 16),
    "hours_per_week": (1, 99),
    "capital_gain": (0, 99999),
    "capital_loss": (0, 4356),
    "fnlwgt": (1, None),
}


def read_raw(spark, p):
    return (spark.read.csv(p, schema=SCHEMA, header=False,
                           ignoreLeadingWhiteSpace=True, ignoreTrailingWhiteSpace=True,
                           nullValue="?", comment="|", mode="PERMISSIVE")
            # w adult.test etykiety mają kropkę na końcu (">50K.")
            .withColumn("income", F.regexp_replace("income", r"\.$", "")))


def quality_report(df, name):
    total = df.count()
    nulls = df.select([F.sum(F.col(c).isNull().cast("int")).alias(c) for c in ALL_COLS]).first().asDict()
    empty_rows = df.filter(F.coalesce(*[F.col(c).cast("string") for c in ALL_COLS]).isNull()).count()
    dup = total - df.dropDuplicates().count()
    invalid = {}
    for c, (lo, hi) in VALID_RANGES.items():
        cond = F.col(c) < lo
        if hi is not None:
            cond = cond | (F.col(c) > hi)
        invalid[c] = df.filter(cond).count()
    invalid["income_unexpected"] = df.filter(
        F.col("income").isNotNull() & ~F.col("income").isin("<=50K", ">50K")).count()
    top_coded_gain = df.filter(F.col("capital_gain") == 99999).count()
    edu_pairs = df.select("education", "education_num").distinct().count()
    edu_levels = df.select("education").distinct().count()
    return {"dataset": name, "rows": total, "nulls_per_column": nulls, "empty_rows": empty_rows,
            "duplicates": dup, "invalid_values": invalid, "capital_gain_99999": top_coded_gain,
            "education_pairs_distinct": edu_pairs, "education_levels": edu_levels}


def clean(df):
    # 1) usuń wiersze puste / bez etykiety oraz z niepoprawnymi wartościami liczbowymi
    df = df.filter(F.col("income").isin("<=50K", ">50K"))
    for c, (lo, hi) in VALID_RANGES.items():
        cond = F.col(c).isNotNull() & (F.col(c) >= lo)
        if hi is not None:
            cond = cond & (F.col(c) <= hi)
        df = df.filter(cond)
    # 2) duplikaty
    df = df.dropDuplicates()
    # 3) braki w zmiennych kategorycznych -> osobna kategoria "Unknown"
    #    (brak workclass/occupation niesie informację: dotyczy głównie osób niepracujących)
    df = df.fillna("Unknown", subset=["workclass", "occupation", "native_country"])
    # 4) cechy pochodne liczone wierszowo (bez wycieku informacji między zbiorami)
    df = (df.withColumn("label", (F.col("income") == ">50K").cast("double"))
            .withColumn("capital_gain_log", F.log1p("capital_gain"))
            .withColumn("capital_loss_log", F.log1p("capital_loss"))
            .withColumn("native_region", F.when(F.col("native_country") == "United-States", "US")
                        .when(F.col("native_country") == "Unknown", "Unknown").otherwise("Non-US")))
    return df


def main():
    cfg = load_config()
    spark = get_spark(cfg)
    raw_train = read_raw(spark, path(cfg["paths"]["raw_train"]))
    raw_test = read_raw(spark, path(cfg["paths"]["raw_test"]))

    report = {"before": [quality_report(raw_train, "train"), quality_report(raw_test, "test")]}
    train, test = clean(raw_train), clean(raw_test)
    train.write.mode("overwrite").parquet(path(cfg["paths"]["processed"], "train.parquet"))
    test.write.mode("overwrite").parquet(path(cfg["paths"]["processed"], "test.parquet"))

    train = spark.read.parquet(path(cfg["paths"]["processed"], "train.parquet"))
    test = spark.read.parquet(path(cfg["paths"]["processed"], "test.parquet"))
    overlap = train.select(ALL_COLS).intersect(test.select(ALL_COLS)).count()
    report["after"] = {
        "train_rows": train.count(), "test_rows": test.count(),
        "train_positive_rate": train.agg(F.avg("label")).first()[0],
        "test_positive_rate": test.agg(F.avg("label")).first()[0],
        "identical_rows_train_test": overlap,
        "unknown_counts_train": {c: train.filter(F.col(c) == "Unknown").count()
                                 for c in ["workclass", "occupation", "native_country"]},
    }
    # Czy braki workclass i occupation pokrywają się?
    report["missing_pattern_train"] = {
        "workclass_and_occupation_unknown": train.filter((F.col("workclass") == "Unknown") &
                                                         (F.col("occupation") == "Unknown")).count(),
        "positive_rate_when_occupation_unknown": train.filter(F.col("occupation") == "Unknown")
        .agg(F.avg("label")).first()[0],
    }
    save_json(report, "results", "data_quality.json")
    print(report)
    spark.stop()


if __name__ == "__main__":
    main()
