"""Etap 3 - Problem 1: klasyfikacja binarna dochodu (>50K vs <=50K).

Algorytmy: regresja logistyczna, las losowy, gradient boosted trees (pyspark.ml).
Dobór parametrów: CrossValidator (k-fold) wyłącznie na zbiorze treningowym.
Ocena końcowa: oficjalny, wydzielony zbiór testowy.
"""
import itertools
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.classification import GBTClassifier, LogisticRegression, RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator, MulticlassClassificationEvaluator
from pyspark.ml.feature import OneHotEncoder, StandardScaler, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.ml.tuning import CrossValidator, ParamGridBuilder
from pyspark.sql import functions as F

from common import fig_path, get_spark, load_config, path, save_json, save_pdf_table, set_seeds

# Dobór cech (uzasadnienie w sprawozdaniu):
#  - pomijamy 'fnlwgt' (waga próby spisowej, |r|~0.01 z etykietą),
#  - pomijamy 'education' (relacja 1:1 z education_num - redundancja),
#  - capital_gain/loss w skali log1p (silna skośność),
#  - native_country -> native_region (91% rekordów to USA, 41 rzadkich poziomów).
CAT_FEATURES = ["workclass", "marital_status", "occupation", "relationship", "race", "sex", "native_region"]
NUM_FEATURES = ["age", "education_num", "hours_per_week", "capital_gain_log", "capital_loss_log"]


def indexers():
    return StringIndexer(inputCols=CAT_FEATURES, outputCols=[c + "_idx" for c in CAT_FEATURES],
                         handleInvalid="keep", stringOrderType="frequencyDesc")


def lr_pipeline(cfg):
    ohe = OneHotEncoder(inputCols=[c + "_idx" for c in CAT_FEATURES],
                        outputCols=[c + "_ohe" for c in CAT_FEATURES], dropLast=True, handleInvalid="keep")
    asm = VectorAssembler(inputCols=NUM_FEATURES + [c + "_ohe" for c in CAT_FEATURES], outputCol="raw_features")
    scaler = StandardScaler(inputCol="raw_features", outputCol="features", withMean=False, withStd=True)
    lr = LogisticRegression(featuresCol="features", labelCol="label",
                            maxIter=cfg["classification"]["logistic_regression"]["maxIter"])
    return Pipeline(stages=[indexers(), ohe, asm, scaler, lr]), lr


def tree_assembler():
    # Drzewa obsługują zmienne kategoryczne natywnie (metadane StringIndexer) - bez one-hot i skalowania
    return VectorAssembler(inputCols=NUM_FEATURES + [c + "_idx" for c in CAT_FEATURES], outputCol="features")


def rf_pipeline(cfg, seed):
    rf = RandomForestClassifier(featuresCol="features", labelCol="label", seed=seed,
                                maxBins=cfg["classification"]["random_forest"]["maxBins"])
    return Pipeline(stages=[indexers(), tree_assembler(), rf]), rf


def gbt_pipeline(cfg, seed):
    g = cfg["classification"]["gbt"]
    gbt = GBTClassifier(featuresCol="features", labelCol="label", seed=seed,
                        stepSize=g["stepSize"], maxBins=g["maxBins"])
    return Pipeline(stages=[indexers(), tree_assembler(), gbt]), gbt


def build_grid(est, grid_cfg):
    b = ParamGridBuilder()
    for name, values in grid_cfg.items():
        b = b.addGrid(est.getParam(name), values)
    return b.build()


def evaluate(pred):
    auc_roc = BinaryClassificationEvaluator(metricName="areaUnderROC").evaluate(pred)
    auc_pr = BinaryClassificationEvaluator(metricName="areaUnderPR").evaluate(pred)
    mc = MulticlassClassificationEvaluator(labelCol="label", predictionCol="prediction")
    cm = pred.groupBy("label", "prediction").count().toPandas()
    get = lambda l, p: int(cm[(cm.label == l) & (cm.prediction == p)]["count"].sum())
    tp, fp, fn, tn = get(1, 1), get(0, 1), get(1, 0), get(0, 0)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return {"auc_roc": auc_roc, "auc_pr": auc_pr,
            "accuracy": mc.evaluate(pred, {mc.metricName: "accuracy"}),
            "f1_weighted": mc.evaluate(pred, {mc.metricName: "f1"}),
            "precision_pos": prec, "recall_pos": rec,
            "f1_pos": 2 * prec * rec / (prec + rec) if prec + rec else 0.0,
            "specificity": tn / (tn + fp) if tn + fp else 0.0,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def roc_points(pred, bins=200):
    """ROC/PR z agregacji w Sparku: zliczenia klas w przedziałach prawdopodobieństwa."""
    agg = (pred.withColumn("p1", vector_to_array("probability")[1])
               .withColumn("b", F.least(F.floor(F.col("p1") * bins), F.lit(bins - 1)))
               .groupBy("b").agg(F.sum("label").alias("pos"), F.sum(1 - F.col("label")).alias("neg"))
               .toPandas().set_index("b").reindex(range(bins), fill_value=0).sort_index(ascending=False))
    tp = agg["pos"].cumsum().values
    fp = agg["neg"].cumsum().values
    P, N = tp[-1], fp[-1]
    tpr, fpr = np.r_[0, tp / P], np.r_[0, fp / N]
    precision = np.r_[1, tp / np.maximum(tp + fp, 1)]
    return fpr, tpr, precision


def cv_table(cv_model, name):
    rows = []
    for pm, m, s in zip(cv_model.getEstimatorParamMaps(), cv_model.avgMetrics, cv_model.stdMetrics):
        r = {p.name: v for p, v in pm.items()}
        r.update({"model": name, "cv_auc_mean": m, "cv_auc_std": s})
        rows.append(r)
    return pd.DataFrame(rows).sort_values("cv_auc_mean", ascending=False)


def feature_names(df_with_features, col="features"):
    attrs = df_with_features.schema[col].metadata["ml_attr"]["attrs"]
    names = {}
    for group in attrs.values():
        for a in group:
            names[a["idx"]] = a["name"]
    return [names[i] for i in sorted(names)]


def main():
    cfg = load_config()
    seed = cfg["seed"]
    set_seeds(seed)
    spark = get_spark(cfg)
    train = spark.read.parquet(path(cfg["paths"]["processed"], "train.parquet"))
    test = spark.read.parquet(path(cfg["paths"]["processed"], "test.parquet"))
    # train jest skanowany wielokrotnie (k foldów x siatka x 3 algorytmy) -> cache; ~32 tys. wierszy
    train.cache().count()
    test.cache().count()

    evaluator = BinaryClassificationEvaluator(labelCol="label", rawPredictionCol="rawPrediction",
                                              metricName=cfg["classification"]["metric_for_selection"])
    folds = cfg["data_split"]["cv_folds"]
    specs = {
        "LogisticRegression": (lr_pipeline(cfg), cfg["classification"]["logistic_regression"]["grid"]),
        "RandomForest": (rf_pipeline(cfg, seed), cfg["classification"]["random_forest"]["grid"]),
        "GBT": (gbt_pipeline(cfg, seed), cfg["classification"]["gbt"]["grid"]),
    }

    # Linia bazowa: zawsze klasa większościowa (wyznaczona na zbiorze treningowym)
    majority = 1.0 if train.agg(F.avg("label")).first()[0] > 0.5 else 0.0
    baseline_acc = test.agg(F.avg((F.col("label") == majority).cast("double"))).first()[0]

    results, cv_tables, preds, best_params = [], [], {}, {}
    for name, ((pipe, est), grid_cfg) in specs.items():
        grid = build_grid(est, grid_cfg)
        cv = CrossValidator(estimator=pipe, estimatorParamMaps=grid, evaluator=evaluator,
                            numFolds=folds, seed=seed, parallelism=4)
        t0 = time.time()
        cv_model = cv.fit(train)
        cv_time = time.time() - t0
        best = cv_model.bestModel
        best.write().overwrite().save(path(cfg["paths"]["models"], f"clf_{name}"))
        tab = cv_table(cv_model, name)
        cv_tables.append(tab)
        save_pdf_table(tab, f"clf_cv_{name}.csv")
        bp = {p.name: v for p, v in best.stages[-1].extractParamMap().items() if p.name in grid_cfg}
        best_params[name] = bp

        t0 = time.time()
        pred = best.transform(test).cache()
        m = evaluate(pred)
        m.update({"model": name, "cv_auc_best": float(tab["cv_auc_mean"].iloc[0]),
                  "cv_auc_std_best": float(tab["cv_auc_std"].iloc[0]),
                  "cv_time_s": round(cv_time, 1), "n_configs": len(grid), "best_params": bp})
        results.append(m)
        preds[name] = pred
        print(name, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()})

    res_df = pd.DataFrame(results)
    save_pdf_table(res_df.drop(columns=["best_params"]), "clf_test_metrics.csv")

    # --- Weryfikacja odtwarzalności: ponowne wczytanie zapisanego modelu ---
    reload_check = {}
    for name in specs:
        loaded = PipelineModel.load(path(cfg["paths"]["models"], f"clf_{name}"))
        reload_check[name] = BinaryClassificationEvaluator().evaluate(loaded.transform(test))

    # --- Wykresy: ROC, PR, macierze pomyłek ---
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for name, pred in preds.items():
        fpr, tpr, prec = roc_points(pred)
        auc = res_df.set_index("model").loc[name, "auc_roc"]
        aupr = res_df.set_index("model").loc[name, "auc_pr"]
        axes[0].plot(fpr, tpr, label=f"{name} (AUC={auc:.3f})")
        axes[1].plot(tpr, prec, label=f"{name} (AUC-PR={aupr:.3f})")
    axes[0].plot([0, 1], [0, 1], "k--", lw=0.8)
    axes[0].set(xlabel="FPR", ylabel="TPR (recall)", title="Krzywe ROC - zbiór testowy")
    axes[1].set(xlabel="Recall", ylabel="Precision", title="Krzywe Precision-Recall - zbiór testowy",
                ylim=(0, 1.02))
    axes[1].axhline(test.agg(F.avg("label")).first()[0], color="k", ls="--", lw=0.8)
    for ax in axes:
        ax.legend(loc="lower right" if ax is axes[0] else "lower left")
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(fig_path("clf_roc_pr.png"), dpi=130)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for ax, r in zip(axes, results):
        cm = np.array([[r["tn"], r["fp"]], [r["fn"], r["tp"]]])
        ax.imshow(cm, cmap="Blues")
        for i, j in itertools.product(range(2), range(2)):
            ax.text(j, i, f"{cm[i, j]}", ha="center", va="center",
                    color="white" if cm[i, j] > cm.max() / 2 else "black", fontsize=12)
        ax.set_xticks([0, 1]); ax.set_xticklabels(["<=50K", ">50K"])
        ax.set_yticks([0, 1]); ax.set_yticklabels(["<=50K", ">50K"])
        ax.set(xlabel="predykcja", ylabel="rzeczywista", title=r["model"])
    fig.suptitle("Macierze pomyłek (próg 0,5) - zbiór testowy")
    fig.tight_layout()
    fig.savefig(fig_path("clf_confusion.png"), dpi=130)
    plt.close(fig)

    # --- Interpretacja: współczynniki LR i ważność cech drzew ---
    interp = {}
    lr_model = PipelineModel.load(path(cfg["paths"]["models"], "clf_LogisticRegression"))
    names = feature_names(lr_model.transform(test.limit(5)), "raw_features")  # scaler gubi metadane
    coefs = lr_model.stages[-1].coefficients.toArray()
    lr_coef = pd.DataFrame({"feature": names, "coef_std": coefs}).assign(abs=lambda d: d.coef_std.abs())
    lr_coef = lr_coef.sort_values("abs", ascending=False).drop(columns="abs")
    save_pdf_table(lr_coef, "clf_lr_coefficients.csv")
    interp["lr_top"] = lr_coef.head(15)

    for name in ["RandomForest", "GBT"]:
        mdl = PipelineModel.load(path(cfg["paths"]["models"], f"clf_{name}"))
        names = feature_names(mdl.transform(test.limit(5)), "features")
        imp = pd.DataFrame({"feature": names, "importance": mdl.stages[-1].featureImportances.toArray()})
        imp = imp.sort_values("importance", ascending=False)
        save_pdf_table(imp, f"clf_importance_{name}.csv")
        interp[name] = imp

    fig, axes = plt.subplots(1, 3, figsize=(16, 5))
    t = interp["lr_top"].iloc[::-1]
    axes[0].barh(t.feature, t.coef_std, color=["#c0392b" if v < 0 else "#27ae60" for v in t.coef_std])
    axes[0].set_title("LR: 15 największych |współczynników| (cechy standaryzowane)")
    for ax, name in zip(axes[1:], ["RandomForest", "GBT"]):
        t = interp[name].iloc[::-1]
        ax.barh(t.feature.str.replace("_idx", ""), t.importance, color="#3b6ea5")
        ax.set_title(f"{name}: ważność cech")
    for ax in axes:
        ax.tick_params(axis="y", labelsize=8)
    fig.tight_layout()
    fig.savefig(fig_path("clf_feature_importance.png"), dpi=130)
    plt.close(fig)

    # --- Wpływ parametrów (CV) ---
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    lr_t = cv_tables[0]
    for en in sorted(lr_t.elasticNetParam.unique()):
        d = lr_t[lr_t.elasticNetParam == en].sort_values("regParam")
        axes[0].errorbar(d.regParam.astype(str), d.cv_auc_mean, yerr=d.cv_auc_std, marker="o", capsize=3,
                         label=f"elasticNet={en}")
    axes[0].set(title="LR: AUC w CV", xlabel="regParam", ylabel="AUC (średnia ± std)")
    rf_t = cv_tables[1]
    for nt in sorted(rf_t.numTrees.unique()):
        d = rf_t[rf_t.numTrees == nt].sort_values("maxDepth")
        axes[1].errorbar(d.maxDepth.astype(str), d.cv_auc_mean, yerr=d.cv_auc_std, marker="o", capsize=3,
                         label=f"numTrees={nt}")
    axes[1].set(title="RF: AUC w CV", xlabel="maxDepth")
    g_t = cv_tables[2]
    for it in sorted(g_t.maxIter.unique()):
        d = g_t[g_t.maxIter == it].sort_values("maxDepth")
        axes[2].errorbar(d.maxDepth.astype(str), d.cv_auc_mean, yerr=d.cv_auc_std, marker="o", capsize=3,
                         label=f"maxIter={it}")
    axes[2].set(title="GBT: AUC w CV", xlabel="maxDepth")
    for ax in axes:
        ax.legend(fontsize=8); ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(fig_path("clf_cv_params.png"), dpi=130)
    plt.close(fig)

    save_json({"seed": seed, "cv_folds": folds, "selection_metric": cfg["classification"]["metric_for_selection"],
               "features_categorical": CAT_FEATURES, "features_numeric": NUM_FEATURES,
               "train_rows": train.count(), "test_rows": test.count(),
               "baseline_majority_accuracy": baseline_acc, "best_params": best_params,
               "test_metrics": results, "reloaded_model_test_auc": reload_check},
              "results", "classification_results.json")
    spark.stop()


if __name__ == "__main__":
    main()
