"""Etap 4 - Problem 2: odkrywanie częstych wzorców i reguł asocjacyjnych (FP-Growth, pyspark.ml.fpm).

Cel (inny niż w problemie 1): opis współwystępowania cech demograficzno-zawodowych w populacji,
bez wyróżniania zmiennej celu. Ocena: wsparcie, ufność, lift, conviction, redundancja reguł,
stabilność reguł między dwoma niezależnymi próbami (adult.data vs adult.test).
"""
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pyspark.ml.fpm import FPGrowth, FPGrowthModel
from pyspark.sql import functions as F

from common import fig_path, get_spark, load_config, path, save_json, save_pdf_table

ITEM_ATTRS = ["age_grp", "workclass", "edu_grp", "marital_status", "occupation", "relationship",
              "race", "sex", "hours_grp", "capital", "native_region", "income"]


def to_transactions(df):
    """Dyskretyzacja atrybutów liczbowych i zamiana wiersza na zbiór elementów 'atrybut=wartość'."""
    d = (df.withColumn("age_grp", F.when(F.col("age") <= 25, "17-25").when(F.col("age") <= 35, "26-35")
                       .when(F.col("age") <= 45, "36-45").when(F.col("age") <= 55, "46-55")
                       .when(F.col("age") <= 65, "56-65").otherwise("66+"))
           .withColumn("edu_grp", F.when(F.col("education_num") <= 8, "below-HS")
                       .when(F.col("education_num") == 9, "HS-grad")
                       .when(F.col("education_num") <= 12, "some-college/assoc")
                       .when(F.col("education_num") == 13, "bachelors").otherwise("postgrad"))
           .withColumn("hours_grp", F.when(F.col("hours_per_week") < 35, "part-time(<35)")
                       .when(F.col("hours_per_week") <= 40, "full-time(35-40)")
                       .when(F.col("hours_per_week") <= 50, "overtime(41-50)").otherwise("long(>50)"))
           .withColumn("capital", F.when(F.col("capital_gain") > 0, "gain")
                       .when(F.col("capital_loss") > 0, "loss").otherwise("none")))
    items = F.array(*[F.concat(F.lit(c + "="), F.col(c)) for c in ITEM_ATTRS])
    # wartości "Unknown" (braki) nie są traktowane jako elementy
    return d.select(F.monotonically_increasing_id().alias("tid"),
                    F.filter(items, lambda x: ~x.endswith("=Unknown")).alias("items"))


def rules_with_measures(model):
    r = model.associationRules
    # conviction = (1 - supp(Y)) / (1 - conf);  supp(Y) = conf / lift
    return (r.withColumn("cons_support", F.col("confidence") / F.col("lift"))
             .withColumn("conviction", F.when(F.col("confidence") < 1,
                                              (1 - F.col("cons_support")) / (1 - F.col("confidence"))))
             .withColumn("antecedent_len", F.size("antecedent")))


def prune_redundant(rules, min_improvement=0.02):
    """Reguła X->Y jest redundantna, jeśli istnieje X'⊂X z X'->Y, a dodanie elementów do poprzednika
    poprawia ufność o mniej niż min_improvement (kryterium minimalnej poprawy, Bayardo i in. 1999)."""
    a = rules.select("antecedent", "consequent", "confidence").alias("a")
    b = rules.select("antecedent", "consequent", "confidence").alias("b")
    redundant = (a.join(b, (F.col("a.consequent") == F.col("b.consequent")) &
                        (F.size("b.antecedent") < F.size("a.antecedent")) &
                        (F.size(F.array_except("b.antecedent", "a.antecedent")) == 0) &
                        (F.col("b.confidence") >= F.col("a.confidence") - F.lit(min_improvement)))
                 .select(F.col("a.antecedent").alias("antecedent"),
                         F.col("a.consequent").alias("consequent")).distinct())
    return rules.join(redundant, ["antecedent", "consequent"], "left_anti")


def fmt(df):
    if "items" in df.columns:
        return df.withColumn("items", F.array_join(F.array_sort("items"), ", "))
    return (df.withColumn("antecedent", F.array_join(F.array_sort("antecedent"), ", "))
              .withColumn("consequent", F.array_join("consequent", ", ")))


def main():
    cfg = load_config()
    fc = cfg["fpm"]
    spark = get_spark(cfg)
    train = spark.read.parquet(path(cfg["paths"]["processed"], "train.parquet"))
    test = spark.read.parquet(path(cfg["paths"]["processed"], "test.parquet"))
    full = train.unionByName(test)
    # transakcje są przetwarzane wielokrotnie (siatka 4x3 + analiza) -> persist; ~49 tys. krótkich tablic
    tx = to_transactions(full).cache()
    n_tx = tx.count()
    avg_len = tx.agg(F.avg(F.size("items"))).first()[0]
    item_freq = (tx.select(F.explode("items").alias("item")).groupBy("item").count()
                   .withColumn("support", F.col("count") / n_tx).orderBy(F.desc("count")).toPandas())
    save_pdf_table(item_freq, "fpm_item_support.csv")

    # --- Porównanie ustawień parametrów ---
    grid_rows = []
    for ms in fc["grid"]["minSupport"]:
        t0 = time.time()
        model = FPGrowth(itemsCol="items", minSupport=ms, minConfidence=min(fc["grid"]["minConfidence"])).fit(tx)
        n_itemsets = model.freqItemsets.count()
        fit_time = time.time() - t0
        rules_all = rules_with_measures(model).cache()
        for mc in fc["grid"]["minConfidence"]:
            r = rules_all.filter(F.col("confidence") >= mc)
            n_r = r.count()
            s = r.agg(F.avg("lift").alias("avg_lift"), F.max("lift").alias("max_lift"),
                      F.sum((F.col("lift") >= fc["min_lift_useful"]).cast("int")).alias("n_lift_useful"),
                      F.sum(F.array_contains("consequent", "income=>50K").cast("int")).alias("n_to_gt50k")
                      ).first().asDict()
            n_nonred = prune_redundant(r, fc["min_improvement"]).count() if n_r else 0
            grid_rows.append({"minSupport": ms, "minConfidence": mc, "n_itemsets": n_itemsets, "n_rules": n_r,
                              "n_rules_non_redundant": n_nonred, "n_rules_lift_ge_1_2": s["n_lift_useful"],
                              "n_rules_to_income_gt50k": s["n_to_gt50k"], "avg_lift": s["avg_lift"],
                              "max_lift": s["max_lift"], "fit_time_s": round(fit_time, 2)})
        rules_all.unpersist()
        print(grid_rows[-3:])
    grid_df = pd.DataFrame(grid_rows)
    save_pdf_table(grid_df, "fpm_param_grid.csv")

    # --- Wybrana konfiguracja: pełna analiza i zapis wzorców ---
    ms, mc = fc["selected"]["minSupport"], fc["selected"]["minConfidence"]
    model = FPGrowth(itemsCol="items", minSupport=ms, minConfidence=mc).fit(tx)
    model.write().overwrite().save(path(cfg["paths"]["models"], "fpgrowth_selected"))
    rules = rules_with_measures(model).cache()
    useful = prune_redundant(rules.filter(F.col("lift") >= fc["min_lift_useful"]), fc["min_improvement"]).cache()

    fmt(model.freqItemsets).withColumn("support", F.col("freq") / n_tx).orderBy(F.desc("freq")) \
        .write.mode("overwrite").parquet(path("results", "fpm_freq_itemsets.parquet"))
    fmt(rules).write.mode("overwrite").parquet(path("results", "fpm_rules.parquet"))

    cols = ["antecedent", "consequent", "support", "confidence", "lift", "conviction"]
    top_lift = fmt(useful).orderBy(F.desc("lift"), F.desc("support")).select(cols).limit(15).toPandas()
    top_sup = fmt(useful).orderBy(F.desc("support")).select(cols).limit(15).toPandas()
    save_pdf_table(top_lift, "fpm_top_rules_lift.csv")
    save_pdf_table(top_sup, "fpm_top_rules_support.csv")
    top_items = fmt(model.freqItemsets.filter(F.size("items") >= 3)).withColumn("support", F.col("freq") / n_tx) \
        .orderBy(F.desc("freq")).limit(10).toPandas()
    save_pdf_table(top_items, "fpm_top_itemsets.csv")

    # Reguły dotyczące dochodu (dla porównania z problemem 1) - niższy próg, bo klasa >50K to ~24%
    m_inc = FPGrowth(itemsCol="items", minSupport=0.03, minConfidence=0.6).fit(tx)
    inc_rules = prune_redundant(rules_with_measures(m_inc).filter(
        F.array_contains("consequent", "income=>50K")), fc["min_improvement"])
    top_inc = fmt(inc_rules).orderBy(F.desc("lift")).select(cols).limit(10).toPandas()
    save_pdf_table(top_inc, "fpm_rules_income_gt50k.csv")

    # --- Stabilność: reguły z adult.data vs adult.test (dwie niezależne próby) ---
    def mine(df):
        m = FPGrowth(itemsCol="items", minSupport=ms, minConfidence=mc).fit(to_transactions(df).cache())
        return m.associationRules.select(F.array_sort("antecedent").alias("antecedent"), "consequent",
                                         "confidence", "lift", "support")
    ra, rb = mine(train).alias("a"), mine(test).alias("b")
    joined = ra.join(rb, ["antecedent", "consequent"], "inner")
    n_a, n_b, n_both = ra.count(), rb.count(), joined.count()
    stab = joined.agg(F.avg(F.abs(F.col("a.confidence") - F.col("b.confidence"))).alias("mad_conf"),
                      F.max(F.abs(F.col("a.confidence") - F.col("b.confidence"))).alias("max_ad_conf"),
                      F.avg(F.abs(F.col("a.lift") - F.col("b.lift"))).alias("mad_lift"),
                      F.corr("a.confidence", "b.confidence").alias("corr_conf")).first().asDict()
    stability = {"rules_train": n_a, "rules_test": n_b, "rules_common": n_both,
                 "jaccard": n_both / (n_a + n_b - n_both), **stab}

    # --- Wykresy ---
    pr = rules.select("support", "confidence", "lift").toPandas()  # kilkaset-kilka tys. reguł (mały wynik)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    sc = axes[0].scatter(pr.support, pr.confidence, c=pr.lift, cmap="viridis", s=8, alpha=0.7)
    fig.colorbar(sc, ax=axes[0], label="lift")
    axes[0].set(xlabel="wsparcie", ylabel="ufność",
                title=f"Reguły: minSupport={ms}, minConfidence={mc} (n={len(pr)})")
    for m_conf in fc["grid"]["minConfidence"]:
        d = grid_df[grid_df.minConfidence == m_conf]
        axes[1].plot(d.minSupport, d.n_rules, marker="o", label=f"wszystkie, minConf={m_conf}")
        axes[1].plot(d.minSupport, d.n_rules_non_redundant, marker="x", ls="--",
                     label=f"nieredundantne, minConf={m_conf}")
    axes[1].set(xlabel="minSupport", ylabel="liczba reguł (skala log)", yscale="log",
                title="Liczba reguł vs parametry FP-Growth")
    axes[1].legend(fontsize=7)
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(fig_path("fpm_rules_scatter_grid.png"), dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 6))
    t = top_lift.iloc[::-1]
    labels = [f"{a}  →  {c}" for a, c in zip(t.antecedent, t.consequent)]
    ax.barh(range(len(t)), t.lift, color="#8e44ad")
    ax.set_yticks(range(len(t)))
    ax.set_yticklabels(labels, fontsize=6.5)
    ax.set_xlabel("lift")
    ax.set_title("15 nieredundantnych reguł o najwyższym lifcie")
    fig.tight_layout()
    fig.savefig(fig_path("fpm_top_rules.png"), dpi=130)
    plt.close(fig)

    # weryfikacja ponownego odczytu modelu
    reloaded = FPGrowthModel.load(path(cfg["paths"]["models"], "fpgrowth_selected"))
    save_json({"n_transactions": n_tx, "avg_items_per_transaction": avg_len, "n_distinct_items": len(item_freq),
               "selected": fc["selected"], "n_itemsets_selected": model.freqItemsets.count(),
               "n_rules_selected": rules.count(), "n_useful_non_redundant": useful.count(),
               "reloaded_model_itemsets": reloaded.freqItemsets.count(), "stability_train_vs_test": stability},
              "results", "fpm_results.json")
    print(grid_df.to_string())
    print(top_lift.to_string())
    print(top_inc.to_string())
    print(stability)
    spark.stop()


if __name__ == "__main__":
    main()
