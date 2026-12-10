"""Wspólne narzędzia: konfiguracja, sesja Spark, zapis wyników."""
import json
import os
import random

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def path(*parts):
    return os.path.join(ROOT, *parts)


def get_spark(cfg):
    from pyspark.sql import SparkSession

    s = cfg["spark"]
    spark = (
        SparkSession.builder.master(s["master"])
        .appName(s["app_name"])
        .config("spark.driver.memory", s["driver_memory"])
        .config("spark.sql.shuffle.partitions", s["shuffle_partitions"])
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def set_seeds(seed):
    random.seed(seed)
    np.random.seed(seed)


def save_json(obj, *parts):
    p = path(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=str)


def save_pdf_table(pdf, name):
    """Zapis małej, zagregowanej tabeli (pandas) do results/tables."""
    p = path("results", "tables", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    pdf.to_csv(p, index=False)


def fig_path(name):
    p = path("results", "figures", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p
