# Projekt 2 – Inteligentny system analizy danych w Apache Spark

Zbiór **UCI Adult (Census Income)**, PySpark 3.5 + `pyspark.ml`:

1. **Klasyfikacja** dochodu >50K: LogisticRegression, RandomForest, GBT; dobór parametrów przez `CrossValidator` (3 foldy), ocena na oficjalnym zbiorze testowym.
2. **Frequent Pattern Mining**: FP-Growth, siatka minSupport × minConfidence, miary support/confidence/lift/conviction, usuwanie redundancji, test stabilności.

## Wymagania
- Python 3.9–3.11, **Java 17** (OpenJDK), ok. 4 GB RAM
- biblioteki: `requirements.txt` (pyspark 3.5.3, numpy 2.0.2, pandas 2.3.3, matplotlib 3.9.4, python-docx 1.2.0)

## Uruchomienie
```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17   # macOS/Homebrew; Linux np. /usr/lib/jvm/java-17-openjdk-amd64
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
bash download_data.sh        # pobiera dane z https://archive.ics.uci.edu/dataset/2/adult
python run_all.py --no-report  # cały potok bez generowania sprawozdania (ok. 5–15 min)
```
Etapy można uruchamiać osobno: `src/data_prep.py` → `src/eda.py` → `src/classification.py` → `src/fpm.py` → `make_report.py`.

## Struktura
| Ścieżka | Zawartość |
|---|---|
| `config.json` | ziarno (42), konfiguracja Spark, siatki parametrów, progi FP-Growth |
| `src/` | kod etapów |
| `data/` | dane surowe i `processed/*.parquet` |
| `models/` | zapisane `PipelineModel` (clf_*) i `FPGrowthModel` |
| `results/` | metryki (`*.json`, `tables/*.csv`), wykresy (`figures/`), reguły/zbiory częste (`*.parquet`) |

## Najważniejsze wyniki (zbiór testowy)
| Model | AUC-ROC | AUC-PR | Accuracy | F1 (>50K) |
|---|---|---|---|---|
| LogisticRegression | 0.898 | 0.735 | 0.847 | 0.646 |
| RandomForest | 0.917 | 0.803 | 0.865 | 0.682 |
| **GBT** | **0.922** | **0.813** | **0.867** | **0.698** |

FP-Growth (minSupport 0.05, minConfidence 0.7): 4 922 zbiory częste, 11 778 reguł, 93 nieredundantne reguły z lift ≥ 1.2; stabilność reguł między adult.data a adult.test: Jaccard 0.94.

## Ponowne wczytanie modeli
```python
from pyspark.ml import PipelineModel
model = PipelineModel.load("models/clf_GBT")
```
