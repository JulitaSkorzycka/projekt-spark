"""Uruchamia cały potok: przygotowanie danych -> EDA -> klasyfikacja -> FP-Growth -> sprawozdanie."""
import json
import os
import platform
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
STAGES = ["data_prep.py", "eda.py", "classification.py", "fpm.py"]


def env_info():
    import matplotlib, numpy, pandas, pyspark
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    return {"python": platform.python_version(), "pyspark": pyspark.__version__, "numpy": numpy.__version__,
            "pandas": pandas.__version__, "matplotlib": matplotlib.__version__,
            "java": java[0] if java else "?", "os": platform.platform()}


if __name__ == "__main__":
    if not os.path.exists(os.path.join(ROOT, "data", "adult.data")):
        sys.exit("Brak danych - uruchom najpierw: bash download_data.sh")
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    timings = {}
    for st in STAGES:
        print(f"\n=== {st} ===", flush=True)
        t0 = time.time()
        subprocess.run([sys.executable, os.path.join(ROOT, "src", st)], check=True, cwd=ROOT)
        timings[st] = round(time.time() - t0, 1)
    info = env_info()
    info["stage_times_s"] = timings
    with open(os.path.join(ROOT, "results", "environment.json"), "w") as f:
        json.dump(info, f, indent=2)
    if "--no-report" not in sys.argv:
        subprocess.run([sys.executable, os.path.join(ROOT, "make_report.py")], check=True, cwd=ROOT)
    print("Gotowe:", timings)
