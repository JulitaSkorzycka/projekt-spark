"""Etap 2: analiza statystyczna (wyłącznie zbiór treningowy - zbiór testowy pozostaje nietknięty).

Obliczenia wykonywane są w Sparku; do wykresów trafiają tylko małe, zagregowane wyniki.
"""
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from pyspark.ml.feature import StringIndexer, VectorAssembler
from pyspark.ml.stat import ChiSquareTest, Correlation
from pyspark.sql import functions as F

from common import fig_path, get_spark, load_config, path, save_json, save_pdf_table
from data_prep import CAT_COLS, NUM_COLS


def numeric_summary(df):
    rows = []
    for c in NUM_COLS + ["label"]:
        a = df.agg(F.count(c).alias("n"), F.mean(c).alias("mean"), F.stddev(c).alias("std"),
                   F.min(c).alias("min"), F.max(c).alias("max"),
                   F.skewness(c).alias("skewness"), F.kurtosis(c).alias("kurtosis"),
                   F.mean((F.col(c) == 0).cast("int")).alias("share_zero")).first().asDict()
        q = df.approxQuantile(c, [0.25, 0.5, 0.75], 0.001)
        a.update({"attribute": c, "q25": q[0], "median": q[1], "q75": q[2]})
        rows.append(a)
    cols = ["attribute", "n", "mean", "std", "min", "q25", "median", "q75", "max",
            "skewness", "kurtosis", "share_zero"]
    return pd.DataFrame(rows)[cols]


def histograms(df):
    fig, axes = plt.subplots(2, 3, figsize=(13, 7))
    for ax, c in zip(axes.ravel(), NUM_COLS):
        edges, counts = df.select(F.col(c).cast("double")).rdd.flatMap(lambda r: r).histogram(30)
        ax.bar(edges[:-1], counts, width=np.diff(edges), align="edge", color="#3b6ea5", edgecolor="white")
        ax.set_title(c)
        ax.set_ylabel("liczba rekordów")
        if c in ("capital_gain", "capital_loss"):
            ax.set_yscale("log")
            ax.set_title(c + " (oś Y log)")
    fig.suptitle("Rozkłady atrybutów liczbowych (zbiór treningowy)")
    fig.tight_layout()
    fig.savefig(fig_path("eda_histograms.png"), dpi=130)
    plt.close(fig)


def box_by_income(df):
    """Kwartyle w podziale na klasę dochodu (agregacja Spark -> wykres pudełkowy)."""
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    for ax, c in zip(axes, ["age", "education_num", "hours_per_week"]):
        stats = []
        for lab in ["<=50K", ">50K"]:
            q = df.filter(F.col("income") == lab).approxQuantile(c, [0.05, 0.25, 0.5, 0.75, 0.95], 0.001)
            stats.append({"label": lab, "whislo": q[0], "q1": q[1], "med": q[2], "q3": q[3],
                          "whishi": q[4], "fliers": []})
        ax.bxp(stats, showfliers=False)
        ax.set_title(c)
    fig.suptitle("Rozkład wybranych atrybutów wg klasy dochodu (wąsy: 5. i 95. percentyl)")
    fig.tight_layout()
    fig.savefig(fig_path("eda_box_by_income.png"), dpi=130)
    plt.close(fig)


def categorical_tables(df):
    out = {}
    for c in CAT_COLS + ["native_region"]:
        pdf = (df.groupBy(c).agg(F.count("*").alias("count"), F.avg("label").alias("share_gt50k"))
                 .withColumn("share", F.col("count") / F.lit(df.count()))
                 .orderBy(F.desc("count")).toPandas())
        out[c] = pdf
        save_pdf_table(pdf, f"eda_cat_{c}.csv")
    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    for ax, c in zip(axes.ravel(), ["education", "marital_status", "occupation", "relationship"]):
        pdf = out[c].sort_values("share_gt50k")
        ax.barh(pdf[c], pdf["share_gt50k"], color="#d9822b")
        ax.set_title(f"Udział dochodu >50K wg {c}")
        ax.set_xlim(0, 1)
        for y, (v, n) in enumerate(zip(pdf["share_gt50k"], pdf["count"])):
            ax.text(v + 0.01, y, f"{v:.2f} (n={n})", va="center", fontsize=7)
    fig.tight_layout()
    fig.savefig(fig_path("eda_income_rate_by_category.png"), dpi=130)
    plt.close(fig)
    return out


def correlations(df):
    cols = NUM_COLS + ["capital_gain_log", "capital_loss_log", "label"]
    vec = VectorAssembler(inputCols=cols, outputCol="v").transform(df.select(cols)).select("v")
    res = {}
    for method in ["pearson", "spearman"]:
        m = Correlation.corr(vec, "v", method).first()[0].toArray()
        pdf = pd.DataFrame(m, index=cols, columns=cols)
        res[method] = pdf
        pdf.round(4).reset_index().rename(columns={"index": "attribute"}).pipe(
            save_pdf_table, f"eda_corr_{method}.csv")
    fig, axes = plt.subplots(1, 2, figsize=(15, 6))
    for ax, method in zip(axes, ["pearson", "spearman"]):
        m = res[method].values
        im = ax.imshow(m, cmap="RdBu_r", vmin=-1, vmax=1)
        ax.set_xticks(range(len(cols)))
        ax.set_xticklabels(cols, rotation=60, ha="right", fontsize=8)
        ax.set_yticks(range(len(cols)))
        ax.set_yticklabels(cols, fontsize=8)
        for i in range(len(cols)):
            for j in range(len(cols)):
                ax.text(j, i, f"{m[i, j]:.2f}", ha="center", va="center", fontsize=6)
        ax.set_title(f"Macierz korelacji: {method}")
    fig.colorbar(im, ax=axes, shrink=0.8)
    fig.savefig(fig_path("eda_correlation.png"), dpi=130, bbox_inches="tight")
    plt.close(fig)
    return res


def categorical_association(df, n):
    """Test chi-kwadrat (Spark ChiSquareTest) i V Cramera dla atrybutów kategorycznych vs dochód."""
    cats = CAT_COLS + ["native_region"]
    idx_cols = [c + "_idx" for c in cats]
    indexed = StringIndexer(inputCols=cats, outputCols=idx_cols).fit(df).transform(df)
    vec = VectorAssembler(inputCols=idx_cols, outputCol="cv").transform(indexed)
    chi = ChiSquareTest.test(vec, "cv", "label").first()
    rows = []
    for i, c in enumerate(cats):
        k = df.select(c).distinct().count()
        stat = float(chi.statistics[i])
        cramers_v = math.sqrt(stat / (n * (min(k, 2) - 1)))
        rows.append({"attribute": c, "levels": k, "chi2": stat, "dof": int(chi.degreesOfFreedom[i]),
                     "p_value": float(chi.pValues[i]), "cramers_v": cramers_v})
    pdf = pd.DataFrame(rows).sort_values("cramers_v", ascending=False)
    save_pdf_table(pdf, "eda_chi2_cramers_v.csv")
    return pdf


def main():
    cfg = load_config()
    spark = get_spark(cfg)
    train = spark.read.parquet(path(cfg["paths"]["processed"], "train.parquet"))
    # DataFrame używany w kilkunastu agregacjach -> cache (ok. 32 tys. wierszy, kilka MB)
    train.cache()
    n = train.count()

    summary = numeric_summary(train)
    save_pdf_table(summary, "eda_numeric_summary.csv")
    histograms(train)
    box_by_income(train)
    categorical_tables(train)
    corr = correlations(train)
    assoc = categorical_association(train, n)
    edu_map = (train.groupBy("education", "education_num").count().orderBy("education_num").toPandas())
    save_pdf_table(edu_map, "eda_education_mapping.csv")
    means = (train.groupBy("income").agg(*[F.round(F.mean(c), 2).alias(c) for c in NUM_COLS])
             .orderBy("income").toPandas())
    save_pdf_table(means, "eda_means_by_income.csv")
    sex_income = train.crosstab("sex", "income").toPandas()
    save_pdf_table(sex_income, "eda_crosstab_sex_income.csv")

    save_json({"n_train": n,
               "pearson_with_label": corr["pearson"]["label"].round(4).to_dict(),
               "spearman_with_label": corr["spearman"]["label"].round(4).to_dict(),
               "cramers_v": dict(zip(assoc["attribute"], assoc["cramers_v"].round(4)))},
              "results", "eda_summary.json")
    print(summary.round(3).to_string())
    print(assoc.round(4).to_string())
    print(corr["pearson"]["label"].round(3))
    train.unpersist()
    spark.stop()


if __name__ == "__main__":
    main()
