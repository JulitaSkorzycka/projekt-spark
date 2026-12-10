"""Generuje sprawozdanie (sprawozdanie.docx) na podstawie zapisanych wyników w katalogu results/."""
import json
import os
import platform

import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = os.path.dirname(os.path.abspath(__file__))
R = lambda *p: os.path.join(ROOT, "results", *p)
J = lambda name: json.load(open(R(name), encoding="utf-8"))
T = lambda name: pd.read_csv(R("tables", name))

cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
dq, eda, clf, fpm = J("data_quality.json"), J("eda_summary.json"), J("classification_results.json"), J("fpm_results.json")
if os.path.exists(R("environment.json")):
    env = J("environment.json")
else:
    import matplotlib, numpy, pyspark
    env = {"python": platform.python_version(), "pyspark": pyspark.__version__, "numpy": numpy.__version__,
           "pandas": pd.__version__, "matplotlib": matplotlib.__version__, "java": "OpenJDK 17",
           "os": platform.platform()}


def n(x, d=3):
    """Liczba w zapisie polskim (przecinek dziesiętny, spacja tysięcy)."""
    if isinstance(x, (int,)) or (isinstance(x, float) and float(x).is_integer() and d == 0):
        return f"{int(x):,}".replace(",", " ")
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def pct(x, d=1):
    return n(100 * x, d) + "%"


doc = Document()
sec = doc.sections[0]
sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
    setattr(sec, side, Cm(2.2))

st = doc.styles["Normal"]
st.font.name = "Calibri"
st.font.size = Pt(11)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
st.paragraph_format.space_after = Pt(6)
st.paragraph_format.line_spacing = 1.15
for lvl, size in ((1, 16), (2, 13), (3, 11.5)):
    hs = doc.styles[f"Heading {lvl}"]
    hs.font.name = "Calibri"
    hs.font.size = Pt(size)
    hs.font.bold = True
    hs.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
    hs.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    hs.paragraph_format.space_before = Pt(14 if lvl == 1 else 10)
    hs.paragraph_format.space_after = Pt(6)
    hs.paragraph_format.keep_with_next = True

counters = {"tab": 0, "fig": 0}


def H(text, lvl=1):
    doc.add_heading(text, level=lvl)


def P(text, bold_prefix=None, italic=False, align=None):
    p = doc.add_paragraph()
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    r = p.add_run(text)
    r.italic = italic
    if align:
        p.alignment = align
    else:
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    return p


def B(text, bold_prefix=None, style="List Bullet"):
    p = doc.add_paragraph(style=style)
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    p.add_run(text)
    p.paragraph_format.space_after = Pt(2)
    return p


def code(text):
    for line in text.strip("\n").split("\n"):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.left_indent = Cm(0.6)
        r = p.add_run(line)
        r.font.name = "Consolas"
        r.font.size = Pt(9)
        r.element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def shade(cell, hex_color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def caption(text, kind):
    counters[kind] += 1
    label = "Tabela" if kind == "tab" else "Rysunek"
    p = doc.add_paragraph()
    r = p.add_run(f"{label} {counters[kind]}. ")
    r.bold = True
    r.font.size = Pt(9.5)
    r2 = p.add_run(text)
    r2.font.size = Pt(9.5)
    r2.italic = True
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if kind == "fig" else WD_ALIGN_PARAGRAPH.LEFT
    if kind == "tab":
        p.paragraph_format.keep_with_next = True
    return counters[kind]


def table(rows, headers, title, widths=None, font=9):
    caption(title, "tab")
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]
        c.text = ""
        run = c.paragraphs[0].add_run(str(h))
        run.bold = True
        run.font.size = Pt(font)
        shade(c, "D9E2F3")
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(str(v))
            run.font.size = Pt(font)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def figure(name, title, width=16.0):
    doc.add_picture(R("figures", name), width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.paragraphs[-1].paragraph_format.keep_with_next = True
    return caption(title, "fig")


def page_break():
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


# ------------------------------------------------------------------ dane pomocnicze
tr_q, te_q = dq["before"]
after = dq["after"]
metrics = {m["model"]: m for m in clf["test_metrics"]}
best = max(metrics.values(), key=lambda m: m["auc_roc"])
lr, rf, gbt = metrics["LogisticRegression"], metrics["RandomForest"], metrics["GBT"]
stab = fpm["stability_train_vs_test"]
grid = T("fpm_param_grid.csv")
num = T("eda_numeric_summary.csv")
chi = T("eda_chi2_cramers_v.csv")
means = T("eda_means_by_income.csv").set_index("income")
pear, spear = eda["pearson_with_label"], eda["spearman_with_label"]
cat_mar = T("eda_cat_marital_status.csv").set_index("marital_status")
cat_edu = T("eda_cat_education.csv").set_index("education")
cat_sex = T("eda_cat_sex.csv").set_index("sex")
cat_nr = T("eda_cat_native_region.csv").set_index("native_region")
imp_g = T("clf_importance_GBT.csv")
imp_r = T("clf_importance_RandomForest.csv")
coef = T("clf_lr_coefficients.csv")
sel = cfg["fpm"]["selected"]
sel_row = grid[(grid.minSupport == sel["minSupport"]) & (grid.minConfidence == sel["minConfidence"])].iloc[0]

# ------------------------------------------------------------------ strona tytułowa
for _ in range(4):
    doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("Politechnika Krakowska\nWydział Informatyki i Matematyki\nInformatyka – Data Science")
r.font.size = Pt(13)
doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("Big Data – Projekt 2")
r.font.size = Pt(14)
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("Inteligentny system analizy danych w Apache Spark")
r.bold = True
r.font.size = Pt(22)
r.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("Klasyfikacja dochodu oraz odkrywanie reguł asocjacyjnych\nna zbiorze UCI Adult (Census Income) z użyciem PySpark i pyspark.ml")
r.font.size = Pt(13)
for _ in range(5):
    doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.add_run("Skład zespołu:\n").bold = True
p.add_run("[Imię i nazwisko 1, nr albumu]\n[Imię i nazwisko 2, nr albumu]\n[Imię i nazwisko 3, nr albumu]")
doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.add_run("Prowadząca: Maryna Łukaczyk\nKraków, 2026/2027")
page_break()

# ------------------------------------------------------------------ spis treści (pole Word)
H("Spis treści", 1)
p = doc.add_paragraph()
fld = OxmlElement("w:fldSimple")
fld.set(qn("w:instr"), 'TOC \\o "1-2" \\h \\z \\u')
rr = OxmlElement("w:r")
tt = OxmlElement("w:t")
tt.text = "Kliknij prawym przyciskiem → „Aktualizuj pole”, aby wygenerować spis treści."
rr.append(tt)
fld.append(rr)
p._p.append(fld)
page_break()

# ------------------------------------------------------------------ 1. Wstęp
H("1. Cel projektu i problemy analityczne", 1)
P("Celem projektu jest aplikacja w Apache Spark (PySpark), która wczytuje i czyści dane, wykonuje analizę "
  "statystyczną, a następnie rozwiązuje dwa odrębne problemy analityczne z wykorzystaniem API pyspark.ml "
  "(MLlib oparte na DataFrame). Aplikacja ocenia zastosowane metody, porównuje je i zapisuje wyniki, modele "
  "oraz wykresy w sposób umożliwiający ich ponowne odczytanie.")
P("Analizowany jest spis ludności USA (zbiór Adult). Rozwiązywane są dwa problemy o różnych celach i "
  "osobnej ocenie wyników:")
B(" przewidzenie, czy roczny dochód osoby przekracza 50 000 USD, na podstawie cech demograficznych i "
  "zawodowych. Uczenie nadzorowane, 3 algorytmy: regresja logistyczna, las losowy, Gradient-Boosted Trees. "
  "Ocena: AUC-ROC, AUC-PR, accuracy, precision, recall, F1 na wydzielonym zbiorze testowym.",
  "Problem 1 – klasyfikacja binarna:")
B(" znalezienie zbiorów cech, które często współwystępują w populacji, oraz reguł postaci X → Y opisujących "
  "strukturę populacji (bez wyróżnionej zmiennej celu). Algorytm FP-Growth. Ocena: wsparcie, ufność, lift, "
  "conviction, redundancja reguł i stabilność reguł między dwiema niezależnymi próbami.",
  "Problem 2 – odkrywanie częstych wzorców (Frequent Pattern Mining):")
P("Praktyczne zastosowanie: problem 1 to typowe zadanie scoringowe, np. targetowanie ofert finansowych albo "
  "szacowanie zdolności kredytowej, gdy dochód nie jest znany. Problem 2 daje interpretowalny opis segmentów "
  "populacji, przydatny w segmentacji rynku i analizie nierówności dochodowych.")

# ------------------------------------------------------------------ 2. Dane
H("2. Dane i ich źródło", 1)
P("Zbiór „Adult” (znany też jako „Census Income”) pochodzi z UCI Machine Learning Repository. Autorzy: "
  "Barry Becker i Ronny Kohavi (1996). DOI: 10.24432/C5XW20, adres: https://archive.ics.uci.edu/dataset/2/adult. "
  "Dane wyekstrahowano z bazy US Census Bureau z 1994 r. Licencja: CC BY 4.0. Zbiór jest standardowym "
  "benchmarkiem klasyfikacji, opisanym w pracy Kohavi (1996), „Scaling Up the Accuracy of Naive-Bayes "
  "Classifiers: a Decision-Tree Hybrid”, KDD-96.")
P(f"Dane są udostępnione w dwóch plikach z oficjalnym podziałem: adult.data ({n(tr_q['rows'],0)} rekordów, "
  f"zbiór treningowy) oraz adult.test ({n(te_q['rows'],0)} rekordów, zbiór testowy). Pliki są w formacie CSV, "
  "bez nagłówka. Braki danych oznaczono znakiem „?”. W pliku testowym pierwsza linia jest komentarzem, a "
  "etykiety kończą się kropką („>50K.”). Dane można pobrać skryptem download_data.sh.")
attrs = [
    ("age", "liczbowy (int)", "wiek w latach"),
    ("workclass", "kategoryczny (8)", "typ zatrudnienia (Private, Self-emp, Gov…)"),
    ("fnlwgt", "liczbowy (int)", "waga próby spisowej (ile osób reprezentuje rekord)"),
    ("education", "kategoryczny (16)", "najwyższy poziom wykształcenia"),
    ("education_num", "liczbowy (1–16)", "wykształcenie zakodowane porządkowo"),
    ("marital_status", "kategoryczny (7)", "stan cywilny"),
    ("occupation", "kategoryczny (14)", "zawód"),
    ("relationship", "kategoryczny (6)", "rola w gospodarstwie domowym (Husband, Wife, Own-child…)"),
    ("race", "kategoryczny (5)", "rasa"),
    ("sex", "kategoryczny (2)", "płeć"),
    ("capital_gain", "liczbowy (int)", "zyski kapitałowe [USD]"),
    ("capital_loss", "liczbowy (int)", "straty kapitałowe [USD]"),
    ("hours_per_week", "liczbowy (int)", "tygodniowy czas pracy [h]"),
    ("native_country", "kategoryczny (41)", "kraj pochodzenia"),
    ("income", "etykieta (2)", "dochód roczny: <=50K / >50K"),
]
table(attrs, ["Atrybut", "Typ", "Opis"], "Atrybuty zbioru Adult.", widths=[3.5, 3.5, 9.5])

# ------------------------------------------------------------------ 3. Architektura
H("3. Architektura aplikacji i środowisko", 1)
P("Aplikacja składa się z czterech etapów (skrypty w katalogu src/), które uruchamia run_all.py. Całość "
  "przetwarzania i uczenia odbywa się w Spark DataFrame i pyspark.ml. Pandas i matplotlib dostają tylko "
  "małe, już zagregowane wyniki (statystyki, zliczenia w przedziałach, metryki) do tabel i wykresów.")
for a, b in [("data_prep.py", " – wczytanie CSV ze stałym schematem (StructType), raport jakości, czyszczenie, "
                              "cechy pochodne, zapis do Parquet."),
             ("eda.py", " – statystyki opisowe, rozkłady, korelacje Pearsona i Spearmana (pyspark.ml.stat.Correlation), "
                        "test χ² (ChiSquareTest), V Craméra."),
             ("classification.py", " – potoki (Pipeline) z transformacją cech, CrossValidator, ocena na zbiorze testowym, "
                                   "zapis modeli, krzywe ROC/PR, ważność cech."),
             ("fpm.py", " – budowa transakcji, FP-Growth dla siatki parametrów, miary jakości reguł, usuwanie redundancji, "
                        "test stabilności, zapis wzorców i modelu."),
             ("make_report.py", " – generuje to sprawozdanie z zapisanych plików wynikowych.")]:
    B(b, a)
P("Użycie cache(): zbiór treningowy w etapie klasyfikacji jest skanowany wielokrotnie (3 algorytmy × siatka "
  "parametrów × 3 foldy, łącznie ok. 63 trenowania), dlatego trzymamy go w pamięci. Podobnie DataFrame "
  "transakcji w FP-Growth (12 konfiguracji parametrów, test stabilności) i zbiór treningowy w EDA (kilkanaście "
  "agregacji). Dane po czyszczeniu zajmują kilka MB, więc przy driver.memory = 4 GB nie ma ryzyka braku "
  "pamięci. Tam, gdzie wynik nie jest już potrzebny, wywołujemy unpersist(). Konfiguracja Spark: local[*], "
  f"spark.sql.shuffle.partitions = {cfg['spark']['shuffle_partitions']} (wartość domyślna 200 jest za duża "
  "dla tak małego zbioru i generuje narzut).")
table([("Python", env["python"]), ("Apache Spark / PySpark", env["pyspark"]), ("Java", env["java"]),
       ("numpy / pandas / matplotlib", f"{env['numpy']} / {env['pandas']} / {env['matplotlib']}"),
       ("python-docx", "1.2.0"), ("System", env["os"])],
      ["Komponent", "Wersja"], "Środowisko, w którym uzyskano wyniki.", widths=[6, 10.5])

# ------------------------------------------------------------------ 4. Czyszczenie
H("4. Sprawdzanie i czyszczenie danych", 1)
P("Dane wczytujemy z jawnie zdefiniowanym schematem, a nie z automatycznym wnioskowaniem typów. Opcje "
  "ignoreLeadingWhiteSpace/ignoreTrailingWhiteSpace usuwają spacje po przecinkach, nullValue=\"?\" zamienia "
  "znacznik braku na null, a comment=\"|\" pomija linię komentarza w adult.test. Kropkę na końcu etykiet "
  "w zbiorze testowym usuwamy funkcją regexp_replace. Następnie dla każdego zbioru liczymy raport jakości.")
nul_tr, nul_te = tr_q["nulls_per_column"], te_q["nulls_per_column"]
rows = [
    ("Liczba rekordów", n(tr_q["rows"], 0), n(te_q["rows"], 0)),
    ("Braki: workclass", n(nul_tr["workclass"], 0), n(nul_te["workclass"], 0)),
    ("Braki: occupation", n(nul_tr["occupation"], 0), n(nul_te["occupation"], 0)),
    ("Braki: native_country", n(nul_tr["native_country"], 0), n(nul_te["native_country"], 0)),
    ("Braki w pozostałych kolumnach", "0", "0"),
    ("Pełne duplikaty", n(tr_q["duplicates"], 0), n(te_q["duplicates"], 0)),
    ("Wartości spoza zakresu (wiek 17–90, edu 1–16, godz. 1–99, kapitał ≥ 0)",
     n(sum(v for k, v in tr_q["invalid_values"].items()), 0), n(sum(v for k, v in te_q["invalid_values"].items()), 0)),
    ("Nieoczekiwane etykiety", n(tr_q["invalid_values"]["income_unexpected"], 0), n(te_q["invalid_values"]["income_unexpected"], 0)),
    ("capital_gain = 99999 (wartość cenzurowana)", n(tr_q["capital_gain_99999"], 0), n(te_q["capital_gain_99999"], 0)),
    ("Liczba rekordów po czyszczeniu", n(after["train_rows"], 0), n(after["test_rows"], 0)),
    ("Udział klasy >50K po czyszczeniu", pct(after["train_positive_rate"]), pct(after["test_positive_rate"])),
]
table(rows, ["Kontrola", "adult.data", "adult.test"], "Raport jakości danych przed i po czyszczeniu.",
      widths=[10, 3.2, 3.2])
P("Decyzje dotyczące czyszczenia:", bold_prefix=None)
B(f" usunięto pełne duplikaty wierszy (train: {tr_q['duplicates']}, test: {te_q['duplicates']}). "
  "Duplikaty w treningu sztucznie zwiększają wagę rekordów, a w teście zawyżają wiarygodność oceny. Usuwamy "
  "je osobno w każdym zbiorze. Dodatkowo stwierdzono "
  f"{after['identical_rows_train_test']} rekordów identycznych między zbiorami. Pozostawiono je, bo to "
  "naturalna zbieżność różnych osób o takich samych cechach (rekord nie zawiera identyfikatora), a ich udział "
  "(0,14% testu) nie wpływa na ocenę.", "Duplikaty:")
B(" braki występują tylko w trzech atrybutach kategorycznych. Nie usuwamy tych wierszy (to ok. 7% danych), "
  "tylko zastępujemy brak kategorią „Unknown”. Uzasadnienie z analizy: braki workclass i occupation pokrywają "
  f"się niemal całkowicie ({dq['missing_pattern_train']['workclass_and_occupation_unknown']} wspólnych "
  "rekordów). Dotyczą głównie osób niepracujących zawodowo, a udział dochodu >50K wynosi wśród nich tylko "
  f"{pct(dq['missing_pattern_train']['positive_rate_when_occupation_unknown'])} (średnio "
  f"{pct(after['train_positive_rate'])}). Brak niesie więc informację (missing not at random), a imputacja "
  "modą by ją zatarła. Zamiana na stałą kategorię działa na pojedynczym wierszu, więc nie przenosi "
  "informacji ze zbioru testowego.", "Braki:")
B(" sprawdzono zakresy z dokumentacji (adult.names) i logikę dziedziny. Nie wykryto wartości spoza zakresu "
  "ani nieoczekiwanych etykiet. Filtr pozostaje w kodzie jako zabezpieczenie. Wartość capital_gain = 99999 "
  "jest górnym limitem kodowania w spisie (top-coding), a nie błędem. Pozostawiono ją, a jej wpływ łagodzi "
  "transformacja log1p.", "Niepoprawne wartości:")
B(" atrybuty education (tekst) i education_num (liczba) mają dokładnie "
  f"{tr_q['education_pairs_distinct']} par dla {tr_q['education_levels']} poziomów, czyli są w relacji 1:1. "
  "To redundancja, którą uwzględniono przy doborze cech.", "Spójność:")
P("Po czyszczeniu dodajemy cechy pochodne liczone osobno dla każdego wiersza (bez wycieku między zbiorami): "
  "label (0/1), capital_gain_log = log(1+x), capital_loss_log = log(1+x) oraz native_region (US / Non-US / "
  "Unknown). Wynik zapisujemy w formacie Parquet (data/processed/).")

# ------------------------------------------------------------------ 5. EDA
H("5. Analiza statystyczna", 1)
P(f"Całą analizę statystyczną wykonano tylko na zbiorze treningowym ({n(eda['n_train'],0)} rekordów). "
  "Wszystkie decyzje o cechach zapadły bez wglądu w zbiór testowy.")
H("5.1. Statystyki opisowe i rozkłady atrybutów liczbowych", 2)
rows = [(r.attribute, n(r["mean"], 2), n(r["std"], 2), n(r["min"], 0), n(r["median"], 0), n(r["max"], 0),
         n(r["skewness"], 2), n(r["kurtosis"], 2), pct(r["share_zero"])) for _, r in num.iterrows()]
table(rows, ["Atrybut", "Średnia", "Odch. std", "Min", "Mediana", "Max", "Skośność", "Kurtoza", "Udział zer"],
      "Statystyki opisowe (F.mean, F.stddev, F.skewness, F.kurtosis, approxQuantile).", font=8.5)
figure("eda_histograms.png", "Histogramy atrybutów liczbowych (RDD.histogram, 30 przedziałów).")
P(f"Wnioski: age ma rozkład prawoskośny (skośność {n(num.set_index('attribute').loc['age','skewness'],2)}, "
  "mediana 37 lat). hours_per_week jest silnie skupiony na wartości 40 (mediana i oba kwartyle blisko 40). "
  "capital_gain i capital_loss to zmienne bardzo skośne, z przewagą zer "
  f"({pct(num.set_index('attribute').loc['capital_gain','share_zero'])} i "
  f"{pct(num.set_index('attribute').loc['capital_loss','share_zero'])} rekordów). Skośność capital_gain "
  f"wynosi {n(num.set_index('attribute').loc['capital_gain','skewness'],1)}, a kurtoza "
  f"{n(num.set_index('attribute').loc['capital_gain','kurtosis'],0)}. Dlatego stosujemy transformację log1p. "
  "fnlwgt jest prawoskośna i, jak pokazano niżej, nie wiąże się z dochodem. Klasy są niezbalansowane: "
  f"{pct(after['train_positive_rate'])} rekordów ma dochód >50K. Dlatego obok accuracy używamy AUC-PR, "
  "precision, recall i F1 dla klasy pozytywnej.")
figure("eda_box_by_income.png", "Rozkład wieku, wykształcenia i czasu pracy w podziale na klasy dochodu (kwantyle liczone w Spark).", 15)
P(f"Osoby o dochodzie >50K są średnio starsze ({n(means.loc['>50K','age'],1)} vs "
  f"{n(means.loc['<=50K','age'],1)} lat), lepiej wykształcone (education_num {n(means.loc['>50K','education_num'],1)} vs "
  f"{n(means.loc['<=50K','education_num'],1)}) i pracują dłużej ({n(means.loc['>50K','hours_per_week'],1)} vs "
  f"{n(means.loc['<=50K','hours_per_week'],1)} h/tydz.). Średnie fnlwgt są w obu klasach praktycznie równe.")

H("5.2. Atrybuty kategoryczne", 2)
figure("eda_income_rate_by_category.png", "Udział dochodu >50K w kategoriach wybranych atrybutów (groupBy + avg).", 16.5)
P(f"Największe różnice widać dla stanu cywilnego: wśród osób Married-civ-spouse udział >50K wynosi "
  f"{pct(cat_mar.loc['Married-civ-spouse','share_gt50k'])}, a wśród Never-married tylko "
  f"{pct(cat_mar.loc['Never-married','share_gt50k'])}. Podobnie jest z wykształceniem: Doctorate "
  f"{pct(cat_edu.loc['Doctorate','share_gt50k'])}, Masters {pct(cat_edu.loc['Masters','share_gt50k'])}, "
  f"HS-grad {pct(cat_edu.loc['HS-grad','share_gt50k'])}. Dla płci: mężczyźni "
  f"{pct(cat_sex.loc['Male','share_gt50k'])}, kobiety {pct(cat_sex.loc['Female','share_gt50k'])}. "
  f"native_country ma 42 poziomy, ale {pct(cat_nr.loc['US','share'])} rekordów to USA, a pozostałe kraje "
  "są nieliczne (często kilkadziesiąt rekordów).")

H("5.3. Zależności i korelacje", 2)
P("Dla atrybutów liczbowych policzono macierze korelacji Pearsona (zależność liniowa) i Spearmana "
  "(zależność monotoniczna, odporna na skośność i wartości odstające) funkcją pyspark.ml.stat.Correlation. "
  "Korelacja z etykietą binarną to korelacja punktowo-dwuseryjna.")
figure("eda_correlation.png", "Macierze korelacji Pearsona i Spearmana (z etykietą label).", 16.5)
rows = [(k, n(pear[k], 3), n(spear[k], 3)) for k in pear if k != "label"]
table(rows, ["Atrybut", "Pearson z label", "Spearman z label"], "Korelacja atrybutów liczbowych z etykietą.",
      widths=[5, 4, 4])
P(f"Najsilniej z dochodem wiążą się education_num (r = {n(pear['education_num'],2)}), age, hours_per_week "
  f"i capital_gain. Dla capital_gain logarytm podnosi korelację Pearsona z {n(pear['capital_gain'],2)} do "
  f"{n(pear['capital_gain_log'],2)}: transformacja linearyzuje zależność, co pomaga regresji logistycznej. "
  f"fnlwgt praktycznie nie koreluje z etykietą (r = {n(pear['fnlwgt'],3)}, ρ = {n(spear['fnlwgt'],3)}). "
  "Atrybuty liczbowe są słabo skorelowane między sobą (|r| < 0,16, nie licząc par zmienna–jej logarytm), "
  "więc współliniowość nie stanowi problemu.")
P("Zależność atrybutów kategorycznych od dochodu zbadano testem niezależności χ² (pyspark.ml.stat."
  "ChiSquareTest). Siłę związku opisuje współczynnik V Craméra = √(χ²/(n·(min(k,2)−1))), który jest "
  "porównywalny między atrybutami o różnej liczbie poziomów.")
rows = [(r.attribute, int(r.levels), n(r.chi2, 1), int(r.dof), "< 0,001" if r.p_value < 0.001 else n(r.p_value, 3),
         n(r.cramers_v, 3)) for _, r in chi.iterrows()]
table(rows, ["Atrybut", "Poziomy", "χ²", "df", "p-value", "V Craméra"],
      "Test χ² niezależności atrybutów kategorycznych od dochodu.", font=9)
P("Wszystkie zależności są istotne statystycznie (p < 0,001), co przy n ≈ 32 tys. nie jest zaskoczeniem. "
  "Siła związku jest jednak bardzo różna: relationship i marital_status mają silny związek (V ≈ 0,45), "
  "education i occupation umiarkowany (≈ 0,35–0,37), sex i workclass słaby, a race i native_country bardzo "
  "słaby. relationship i marital_status niosą częściowo tę samą informację (Husband/Wife ⇒ Married-civ-spouse), "
  "co pokazują też reguły asocjacyjne w rozdz. 7.")

# ------------------------------------------------------------------ 6. Klasyfikacja
page_break()
H("6. Problem 1: klasyfikacja dochodu (>50K)", 1)
H("6.1. Dobór i przekształcenie cech", 2)
P("Na podstawie analizy z rozdz. 5 przyjęto następujący zestaw cech:")
B(" age, education_num, hours_per_week, capital_gain_log, capital_loss_log.", "Liczbowe (5):")
B(" workclass, marital_status, occupation, relationship, race, sex, native_region.", "Kategoryczne (7):")
B(" fnlwgt to waga próby spisowej, a nie cecha osoby; korelacja z etykietą ≈ 0, ta sama średnia w obu "
  "klasach. Pominięto też education, bo jest w relacji 1:1 z education_num, a postać porządkowa zachowuje "
  "uporządkowanie poziomów i nie dodaje 15 kolumn one-hot.", "Odrzucone:")
B(" capital_gain/capital_loss → log1p (skośność ≈ 12 i 4,6; wyraźny wzrost korelacji z etykietą). "
  "native_country (42 poziomy, 91% USA) → native_region (US / Non-US / Unknown), co ogranicza rzadkie poziomy "
  "i ryzyko przeuczenia.", "Transformacje:")
P("Kodowanie i skalowanie zależą od algorytmu. Wszystkie kroki są etapami jednego obiektu Pipeline, więc "
  "w walidacji krzyżowej są dopasowywane od nowa w każdym foldzie, tylko na jego części treningowej (brak "
  "wycieku danych):")
B(" StringIndexer (handleInvalid=\"keep\", kategorie niewidziane w treningu dostają osobny indeks) → "
  "OneHotEncoder (dropLast) → VectorAssembler → StandardScaler (withStd) → LogisticRegression. "
  "One-hot jest konieczny, bo model liniowy nie może traktować indeksu kategorii jako liczby. Skalowanie "
  "wyrównuje wpływ regularyzacji L1/L2 na współczynniki i pozwala porównywać ich wartości.",
  "Regresja logistyczna:")
B(" StringIndexer → VectorAssembler → klasyfikator. Drzewa w Spark obsługują zmienne kategoryczne natywnie "
  "(dzięki metadanym z StringIndexer), więc one-hot nie jest potrzebny. Skalowanie też nie jest potrzebne, "
  "bo podziały drzew nie zależą od skali. Ustawiono maxBins = 64.", "Las losowy i GBT:")

H("6.2. Metody i sposób oceny", 2)
P(f"Zbiór testowy to oficjalny adult.test ({n(clf['test_rows'],0)} rekordów po czyszczeniu). Nie był używany "
  "ani w EDA, ani przy doborze cech i parametrów. Parametry dobierano 3-krotną walidacją krzyżową "
  f"(CrossValidator, numFolds = {clf['cv_folds']}, seed = {clf['seed']}) na zbiorze treningowym "
  f"({n(clf['train_rows'],0)} rekordów). Kryterium wyboru było AUC-ROC: nie zależy od progu decyzyjnego i "
  "jest odporne na niezbalansowanie klas. Najlepsza konfiguracja jest automatycznie trenowana ponownie na "
  "całym zbiorze treningowym, a potem jednokrotnie oceniana na zbiorze testowym.")
P("Na zbiorze testowym liczymy: AUC-ROC i AUC-PR (BinaryClassificationEvaluator), accuracy i ważone F1 "
  "(MulticlassClassificationEvaluator) oraz precision, recall, F1 i specyficzność dla klasy >50K (z macierzy "
  "pomyłek liczonej w Spark, próg 0,5). Punktem odniesienia jest klasyfikator większościowy, który zawsze "
  f"zwraca „<=50K” (accuracy {pct(clf['baseline_majority_accuracy'])}).")
lrg = cfg["classification"]["logistic_regression"]["grid"]
rfg = cfg["classification"]["random_forest"]["grid"]
gg = cfg["classification"]["gbt"]["grid"]
rows = [
    ("LogisticRegression", f"regParam ∈ {lrg['regParam']}, elasticNetParam ∈ {lrg['elasticNetParam']}",
     "maxIter = 100", len(lrg["regParam"]) * len(lrg["elasticNetParam"])),
    ("RandomForestClassifier", f"numTrees ∈ {rfg['numTrees']}, maxDepth ∈ {rfg['maxDepth']}",
     "maxBins = 64, featureSubsetStrategy = auto (√p), seed = 42", len(rfg["numTrees"]) * len(rfg["maxDepth"])),
    ("GBTClassifier", f"maxIter ∈ {gg['maxIter']}, maxDepth ∈ {gg['maxDepth']}",
     "stepSize = 0,1, maxBins = 64, logistic loss, seed = 42", len(gg["maxIter"]) * len(gg["maxDepth"])),
]
table(rows, ["Algorytm", "Siatka parametrów (CV)", "Parametry stałe", "Konfiguracji"],
      "Algorytmy i przeszukiwane parametry.", widths=[3.8, 5.6, 5.2, 2], font=8.5)
P("Uzasadnienie wyboru algorytmów: regresja logistyczna to interpretowalny model liniowy i mocny punkt "
  "odniesienia. elasticNetParam przełącza karę między L2 (0) a L1 (1), a regParam ustala jej siłę. Las "
  "losowy (bagging drzew) modeluje interakcje i nieliniowości oraz ma niską wariancję; jego kluczowe "
  "parametry to liczba i głębokość drzew. GBT (boosting) buduje drzewa sekwencyjnie, poprawiając błędy "
  "poprzednich. Zwykle daje najwyższą jakość na danych tabelarycznych, ale łatwiej go przeuczyć, dlatego "
  "dobieramy głębokość i liczbę iteracji.")

H("6.3. Dobór parametrów – wyniki walidacji krzyżowej", 2)
figure("clf_cv_params.png", "AUC-ROC w 3-krotnej walidacji krzyżowej (średnia ± odchylenie std między foldami).", 16.5)
rows = []
for name, file in [("LR", "clf_cv_LogisticRegression.csv"), ("RF", "clf_cv_RandomForest.csv"), ("GBT", "clf_cv_GBT.csv")]:
    d = T(file)
    pcols = [c for c in d.columns if c not in ("model", "cv_auc_mean", "cv_auc_std")]
    for i, (_, r) in enumerate(d.iterrows()):
        rows.append((name, ", ".join(f"{c}={r[c]:g}" for c in pcols), n(r.cv_auc_mean, 4), n(r.cv_auc_std, 4),
                     "✔ najlepsza" if i == 0 else ""))
table(rows, ["Model", "Konfiguracja", "AUC (CV) średnia", "std", ""],
      "Wszystkie porównane konfiguracje (posortowane wg AUC w CV w obrębie modelu).", widths=[1.6, 7.2, 3, 2, 2.5], font=8.5)
P("Obserwacje: w regresji logistycznej regularyzacja nie poprawia wyniku: najlepsze jest regParam = 0, a "
  "silna kara L1 (0,1; elasticNet = 1) obniża AUC do 0,859, bo zeruje współczynniki części informatywnych "
  "cech. Przy ~32 tys. rekordów i ~40 cechach model liniowy nie jest przeuczony, więc regularyzacja nie ma "
  "czego naprawiać. W lesie losowym głębokość ma dużo większy wpływ niż liczba drzew (5 → 15: +0,016 AUC; "
  "50 → 100 drzew: +0,001). W GBT optimum leży wewnątrz siatki (maxDepth = 5). Głębsze drzewa (7) pogarszają "
  "wynik, a przy maxDepth = 7 więcej iteracji już nie pomaga, co jest typowym objawem przeuczenia. Odchylenia "
  "między foldami (≈ 0,001–0,002) są dużo mniejsze niż różnice między algorytmami, więc ranking jest stabilny.")

H("6.4. Wyniki na zbiorze testowym i porównanie metod", 2)
order = ["LogisticRegression", "RandomForest", "GBT"]
rows = []
for k in order:
    m = metrics[k]
    bp = ", ".join(f"{a}={b:g}" for a, b in m["best_params"].items())
    rows.append((k, bp, n(m["cv_auc_best"], 4), n(m["auc_roc"], 4), n(m["auc_pr"], 4), n(m["accuracy"], 4),
                 n(m["precision_pos"], 3), n(m["recall_pos"], 3), n(m["f1_pos"], 3), n(m["cv_time_s"], 0) + " s"))
rows.append(("Klasa większościowa", "–", "–", "0,5", "–", n(clf["baseline_majority_accuracy"], 4), "–", "0", "0", "–"))
table(rows, ["Model", "Najlepsze parametry", "AUC CV", "AUC-ROC test", "AUC-PR test", "Accuracy", "Precision >50K",
             "Recall >50K", "F1 >50K", "Czas CV"],
      "Porównanie metod na wydzielonym zbiorze testowym (próg 0,5).", font=7.5,
      widths=[2.6, 2.6, 1.3, 1.4, 1.4, 1.4, 1.5, 1.4, 1.2, 1.2])
figure("clf_roc_pr.png", "Krzywe ROC i Precision-Recall na zbiorze testowym (liczone z agregacji w Spark; linia przerywana – klasyfikator losowy).", 16.5)
figure("clf_confusion.png", "Macierze pomyłek najlepszych modeli na zbiorze testowym.", 15)
P(f"Wszystkie modele wyraźnie przewyższają klasyfikator większościowy (accuracy {pct(clf['baseline_majority_accuracy'])}). "
  f"Najlepszy jest GBT (AUC-ROC {n(gbt['auc_roc'],4)}, AUC-PR {n(gbt['auc_pr'],4)}, accuracy {pct(gbt['accuracy'])}). "
  f"Drugi jest las losowy (AUC {n(rf['auc_roc'],4)}), a regresja logistyczna wypada najsłabiej (AUC {n(lr['auc_roc'],4)}). "
  "Większa różnica w AUC-PR (0,735 vs 0,813) niż w AUC-ROC pokazuje, że modele drzewiaste lepiej porządkują "
  "przypadki z rzadszej klasy >50K. Wyniki testowe są bardzo bliskie wynikom z walidacji krzyżowej (różnica "
  "≤ 0,003 AUC), więc modele nie są przeuczone, a procedura doboru parametrów nie dała zbyt optymistycznej "
  "oceny.")
P(f"Przy progu 0,5 wszystkie modele mają wysoką specyficzność ({pct(lr['specificity'])}–{pct(rf['specificity'])}) "
  f"i umiarkowaną czułość dla klasy >50K ({pct(lr['recall_pos'])}–{pct(gbt['recall_pos'])}). GBT wykrywa "
  f"{gbt['tp']} z {gbt['tp']+gbt['fn']} osób o wysokim dochodzie przy {gbt['fp']} fałszywych alarmach. Las "
  "losowy ma najwyższą precyzję, ale niższą czułość. Próg można przesunąć zależnie od kosztów błędów (krzywa "
  "PR pokazuje możliwe kompromisy); taki próg należy wtedy wybrać na zbiorze walidacyjnym, nie testowym.")

H("6.5. Interpretacja modeli", 2)
figure("clf_feature_importance.png", "Lewy: współczynniki regresji logistycznej (cechy standaryzowane). Środek/prawy: ważność cech (impurity-based) w RF i GBT.", 16.5)
top_c = coef.head(6)
P("Współczynniki regresji logistycznej (na cechach standaryzowanych) pokazują kierunek wpływu. Największy "
  "dodatni wpływ mają: " + ", ".join(f"{r.feature} ({n(r.coef_std,2)})" for _, r in top_c[top_c.coef_std > 0].iterrows()) +
  ". Ujemny: " + ", ".join(f"{r.feature} ({n(r.coef_std,2)})" for _, r in top_c[top_c.coef_std < 0].iterrows()) +
  ". W modelach drzewiastych najważniejsze są: " + ", ".join(f"{r.feature.replace('_idx','')} ({n(r.importance,3)})" for _, r in imp_g.head(5).iterrows()) +
  " (GBT) oraz " + ", ".join(f"{r.feature.replace('_idx','')} ({n(r.importance,3)})" for _, r in imp_r.head(5).iterrows()) +
  " (RF). Wszystkie trzy modele zgadzają się co do kluczowych czynników: wykształcenia, stanu cywilnego "
  "(małżeństwo) lub roli w gospodarstwie, zysków kapitałowych, wieku i czasu pracy. To zgadza się z analizą "
  "korelacji i testem χ². race i native_region mają marginalny wpływ, co też odpowiada niskim wartościom "
  "V Craméra.")
P("Dlaczego drzewa są lepsze: zależność dochodu od wieku jest niemonotoniczna (udział >50K rośnie od 0,1% "
  "w grupie 17–19 lat do 41% w grupie 50–54 lata, a potem spada do ok. 19% po 70. roku życia), a wpływ wykształcenia zależy od zawodu i stanu cywilnego. Model liniowy na surowych cechach nie "
  "uwzględnia takich interakcji, a drzewa uczą się ich automatycznie.")

H("6.6. Wybór końcowego rozwiązania", 2)
P(f"Jako rozwiązanie końcowe wybrano GBTClassifier (maxDepth = {gbt['best_params']['maxDepth']}, maxIter = "
  f"{gbt['best_params']['maxIter']}, stepSize = 0,1). Ma najwyższe AUC-ROC i AUC-PR, zarówno w CV, jak i na "
  "teście, oraz najwyższe F1 dla klasy >50K. Koszt: najdłuższy czas treningu wśród trzech modeli (boosting "
  "jest sekwencyjny) i słabsza interpretowalność. Gdy priorytetem jest wyjaśnialność (np. decyzje kredytowe "
  "z obowiązkiem uzasadnienia), rozsądną alternatywą jest regresja logistyczna: traci ok. 0,024 AUC, ale ma "
  "w pełni czytelne współczynniki.")

# ------------------------------------------------------------------ 7. FPM
page_break()
H("7. Problem 2: częste wzorce i reguły asocjacyjne (FP-Growth)", 1)
H("7.1. Przygotowanie danych (transakcje)", 2)
P("Cel tego problemu to opis struktury populacji, a nie predykcja, dlatego dane przygotowano inaczej niż "
  f"w problemie 1. Użyto obu plików po czyszczeniu ({n(fpm['n_transactions'],0)} rekordów). Każdy rekord "
  "zamieniono na transakcję, czyli zbiór elementów postaci „atrybut=wartość”. Atrybuty liczbowe "
  "zdyskretyzowano na przedziały interpretowalne dziedzinowo:")
B(" 17–25, 26–35, 36–45, 46–55, 56–65, 66+.", "age_grp:")
B(" below-HS (≤ 8), HS-grad (9), some-college/assoc (10–12), bachelors (13), postgrad (14–16). Grupy "
  "zastępują 16 poziomów education, co podnosi wsparcie wzorców.", "edu_grp:")
B(" part-time (< 35), full-time (35–40), overtime (41–50), long (> 50).", "hours_grp:")
B(" gain (capital_gain > 0), loss (capital_loss > 0), none.", "capital:")
B(" workclass, marital_status, occupation, relationship, race, sex, native_region, income.", "Bez zmian:")
P("fnlwgt pominięto, bo nie jest cechą osoby. Wartości „Unknown” (braki) usunięto z transakcji funkcją "
  "F.filter, żeby nie powstawały pozorne wzorce typu „brak zawodu ⇒ brak typu zatrudnienia”. Otrzymano "
  f"{fpm['n_distinct_items']} różnych elementów, średnio {n(fpm['avg_items_per_transaction'],2)} elementów "
  "w transakcji. Elementy dominujące mają bardzo wysokie wsparcie (native_region=US 0,90; capital=none 0,87; "
  "race=White 0,86). Jest to istotne przy interpretacji reguł, bo wysoka ufność reguły z takim następnikiem "
  "wynika z samej częstości następnika.")

H("7.2. Metoda i miary oceny", 2)
P("Użyto algorytmu FP-Growth (pyspark.ml.fpm.FPGrowth; Han i in., 2000, w wersji równoległej PFP; Li i in., "
  "2008). Algorytm buduje skompresowane drzewo FP-tree i wyznacza zbiory częste bez generowania kandydatów "
  "(w przeciwieństwie do Apriori), a następnie tworzy reguły o ufności ≥ minConfidence. Każdą regułę X → Y "
  "oceniamy miarami:")
B(" supp(X ∪ Y): jak często wzorzec występuje (czy reguła dotyczy istotnej części populacji).", "wsparcie")
B(" P(Y | X) = supp(X∪Y)/supp(X): jak często reguła jest prawdziwa.", "ufność")
B(" conf/supp(Y): ile razy częściej Y występuje przy X niż w całej populacji. Lift = 1 oznacza "
  "niezależność; za użyteczne uznajemy reguły z lift ≥ 1,2.", "lift")
B(" (1 − supp(Y))/(1 − conf): odporna na częste następniki, mierzy, jak bardzo reguła byłaby błędna, "
  "gdyby X i Y były niezależne.", "conviction")
B(" reguła X → Y jest redundantna, jeśli istnieje reguła X' → Y z X' ⊂ X, a dołożenie elementów do "
  f"poprzednika poprawia ufność o mniej niż {n(cfg['fpm']['min_improvement'],2)} (kryterium minimalnej "
  "poprawy, Bayardo i in. 1999). Redundancję wykrywa self-join w Spark.", "redundancja")
B(" reguły wydobyte osobno z adult.data i adult.test (dwie niezależne próby) porównujemy pod kątem pokrycia "
  "(indeks Jaccarda) i zgodności ufności. Stabilne reguły opisują populację, a nie przypadkowe cechy próby.",
  "stabilność")

H("7.3. Porównanie ustawień parametrów", 2)
rows = [(n(r.minSupport, 2), n(r.minConfidence, 1), n(int(r.n_itemsets), 0), n(int(r.n_rules), 0),
         n(int(r.n_rules_non_redundant), 0), n(int(r.n_rules_lift_ge_1_2), 0), n(int(r.n_rules_to_income_gt50k), 0),
         n(r.avg_lift, 2), n(r.max_lift, 2), n(r.fit_time_s, 2)) for _, r in grid.iterrows()]
table(rows, ["minSupport", "minConf", "Zbiory częste", "Reguły", "Nieredund.", "Lift ≥ 1,2", "→ income=>50K",
             "Śr. lift", "Max lift", "Czas [s]"],
      "Wpływ minSupport i minConfidence na liczbę i jakość wzorców.", font=8)
figure("fpm_rules_scatter_grid.png", "Lewy: wsparcie vs ufność reguł wybranej konfiguracji (kolor – lift). Prawy: liczba reguł wszystkich i nieredundantnych w funkcji parametrów.", 16.5)
P("Liczba zbiorów częstych i reguł rośnie wykładniczo, gdy minSupport maleje: od 324 zbiorów przy 0,2 do "
  "11 082 przy 0,03. Większość reguł jest jednak redundantna. Po usunięciu redundancji zostaje ok. 2–13% "
  "reguł, czyli kilkaset zamiast kilkudziesięciu tysięcy. Wyższy próg ufności podnosi średni lift, ale "
  "usuwa reguły o rzadkich następnikach. Przy minConfidence ≥ 0,7 i minSupport ≥ 0,05 nie ma żadnej reguły "
  "z następnikiem income=>50K, bo ta klasa stanowi tylko ~24% populacji, a najsilniejsze profile osób "
  "zamożnych mają wsparcie 3–5%. Przy progu 0,03 maksymalny lift rośnie do ok. 19,8, ale jest to reguła "
  "definicyjna (sex=Female, marital_status=Married-civ-spouse → relationship=Wife), bo element Wife jest "
  "rzadki (wsparcie ok. 0,05). Wysoki lift przy rzadkim następniku nie musi więc oznaczać ciekawej wiedzy.")
P(f"Konfiguracja wybrana do szczegółowej analizy: minSupport = {sel['minSupport']}, minConfidence = "
  f"{sel['minConfidence']}. Każdy wzorzec dotyczy co najmniej ok. 2 400 osób, a liczba reguł "
  f"({n(int(sel_row.n_rules),0)}, w tym {fpm['n_useful_non_redundant']} nieredundantnych z lift ≥ 1,2) "
  "pozwala jeszcze na ręczną analizę. Do reguł o dochodzie użyto dodatkowo niższych progów (0,03 / 0,6). "
  "Model FP-Growth, zbiory częste i reguły zapisano (models/fpgrowth_selected, results/fpm_*.parquet).")

H("7.4. Odkryte wzorce i reguły", 2)
ti = T("fpm_top_itemsets.csv")
table([(r["items"], n(r.support, 3)) for _, r in ti.iterrows()], ["Zbiór częsty (≥ 3 elementy)", "Wsparcie"],
      "Najczęstsze zbiory co najmniej 3-elementowe.", widths=[13.5, 2.5], font=8.5)
ts = T("fpm_top_rules_support.csv").head(10)
table([(r.antecedent, r.consequent, n(r.support, 3), n(r.confidence, 3), n(r.lift, 2), n(r.conviction, 1))
       for _, r in ts.iterrows()], ["Poprzednik X", "Następnik Y", "Wsparcie", "Ufność", "Lift", "Conviction"],
      "Nieredundantne reguły (lift ≥ 1,2) o najwyższym wsparciu.", widths=[6.2, 4, 1.6, 1.5, 1.3, 1.6], font=8)
tl = T("fpm_top_rules_lift.csv").head(10)
table([(r.antecedent, r.consequent, n(r.support, 3), n(r.confidence, 3), n(r.lift, 2), n(r.conviction, 1))
       for _, r in tl.iterrows()], ["Poprzednik X", "Następnik Y", "Wsparcie", "Ufność", "Lift", "Conviction"],
      "Nieredundantne reguły o najwyższym lifcie.", widths=[6.2, 4, 1.6, 1.5, 1.3, 1.6], font=8)
figure("fpm_top_rules.png", "15 nieredundantnych reguł o najwyższym lifcie.", 15)
inc = T("fpm_rules_income_gt50k.csv")
table([(r.antecedent, n(r.support, 3), n(r.confidence, 3), n(r.lift, 2)) for _, r in inc.iterrows()],
      ["Poprzednik X (Y = income=>50K)", "Wsparcie", "Ufność", "Lift"],
      "Profile osób o dochodzie >50K (minSupport 0,03, minConfidence 0,6, nieredundantne).",
      widths=[11, 1.8, 1.6, 1.4], font=8)

H("7.5. Ocena jakości i użyteczności wzorców", 2)
P("Reguły o najwyższym wsparciu (Tabela 12) są w większości trywialne lub "
  "definicyjne: relationship=Husband → sex=Male (ufność ≈ 1,0) i relationship=Husband → "
  "marital_status=Married-civ-spouse wynikają z definicji atrybutów. Mają lift > 1 i ogromne conviction, ale "
  "nie wnoszą wiedzy. Są jednak użyteczne technicznie, bo potwierdzają redundancję relationship i "
  "marital_status zauważoną w teście χ² i wskazują pary cech, które w modelu liniowym są częściowo "
  "współliniowe. To przykład, że sama wysoka ufność nie świadczy o wartości reguły.")
P("Reguły o najwyższym lifcie opisują wyraźny segment: młode osoby (17–25 lat), stanu wolnego, pracujące "
  "w niepełnym wymiarze i mieszkające z rodzicami (relationship=Own-child). Lift ok. 4,6–4,8 oznacza, że "
  "w tej grupie kombinacja cech występuje prawie 5 razy częściej niż w populacji. Segment obejmuje ok. "
  "5,5% populacji, a dochód tych osób prawie zawsze wynosi <=50K (age_grp=17-25 → income=<=50K, ufność "
  "0,98). To praktyczny opis grupy studentów i osób wchodzących na rynek pracy.")
P("Profile osób zamożnych (Tabela 14) to przede wszystkim osoby w związku małżeńskim z "
  "wykształceniem podyplomowym (ufność 0,79, lift 3,3), z dochodami kapitałowymi (0,74–0,75) lub na "
  "stanowiskach kierowniczych lub specjalistycznych w sektorze prywatnym (0,71–0,72). Wynik jest spójny "
  "z modelami klasyfikacji: te same cechy (education, marital_status/relationship, capital_gain, "
  "occupation) dominują w ważności cech GBT. Reguły dają jednak czytelne, ilościowe profile segmentów "
  "zamiast czarnej skrzynki. Pokrywają za to tylko część osób zamożnych (każda reguła ma wsparcie 3–5% "
  "przy 24% udziale klasy), dlatego nie zastępują klasyfikatora.")
P(f"Stabilność: reguły wydobyte osobno z adult.data ({n(stab['rules_train'],0)}) i adult.test "
  f"({n(stab['rules_test'],0)}) w {n(stab['rules_common'],0)} przypadkach pokrywają się "
  f"(Jaccard = {n(stab['jaccard'],3)}). Średnia bezwzględna różnica ufności wspólnych reguł wynosi "
  f"{n(stab['mad_conf'],4)} (maksymalna {n(stab['max_ad_conf'],3)}), a korelacja ufności między próbami "
  f"{n(stab['corr_conf'],4)}. Odkryte wzorce są więc cechą populacji, a nie przypadkowej próby. Reguły "
  "występujące tylko w jednej próbie to głównie reguły bliskie progów minSupport/minConfidence.")

# ------------------------------------------------------------------ 8. Powtarzalność
H("8. Powtarzalność eksperymentów i zapis wyników", 1)
B(" wszystkie parametry (ścieżki, konfiguracja Spark, ziarno, siatki parametrów, progi FP-Growth) są w "
  "config.json i są odczytywane przez skrypty.", "Konfiguracja:")
B(f" ziarno {cfg['seed']} ustawione w CrossValidator (podział na foldy), RandomForestClassifier i "
  "GBTClassifier (losowanie próbek i cech) oraz w numpy/random. Podział trening/test jest stały i "
  "oficjalny (adult.data/adult.test), więc nie zależy od losowania. Dwukrotne uruchomienie dało identyczne "
  "metryki.", "Losowość:")
B(" najlepsze potoki zapisano jako PipelineModel (models/clf_LogisticRegression, clf_RandomForest, clf_GBT; "
  "zawierają też dopasowane StringIndexer/OneHotEncoder/StandardScaler), a model FP-Growth jako "
  "models/fpgrowth_selected. Skrypty po zapisie wczytują modele ponownie i sprawdzają wynik: AUC "
  f"wczytanego GBT = {n(clf['reloaded_model_test_auc']['GBT'],4)} (identyczne), liczba zbiorów częstych "
  f"wczytanego modelu = {fpm['reloaded_model_itemsets']}.", "Modele:")
B(" metryki i wyniki CV dla każdej konfiguracji (results/tables/*.csv, results/*.json), zbiory częste i "
  "reguły (results/fpm_freq_itemsets.parquet, fpm_rules.parquet), wykresy (results/figures/), raport "
  "jakości danych (results/data_quality.json), wersje środowiska (results/environment.json).", "Wyniki:")
code("""from pyspark.ml import PipelineModel
from pyspark.ml.fpm import FPGrowthModel
gbt = PipelineModel.load("models/clf_GBT")
pred = gbt.transform(spark.read.parquet("data/processed/test.parquet"))
rules = spark.read.parquet("results/fpm_rules.parquet")""")

# ------------------------------------------------------------------ 9. Ograniczenia
H("9. Ograniczenia", 1)
for a, b in [
    ("Dane:", " spis z 1994 r., kwoty nominalne bez korekty inflacji; próg 50 tys. USD ma dziś inne znaczenie. "
              "Zbiór jest silnie niezbalansowany pod względem kraju i rasy, więc wnioski dla mniejszości mają "
              "małą liczebność. Wartość capital_gain = 99999 jest cenzurowana."),
    ("Etyka i fairness:", " atrybuty sex, race i native_region są cechami wrażliwymi. Model uczy się "
                          "historycznych nierówności (np. różnicy dochodów kobiet i mężczyzn). W zastosowaniach "
                          "decyzyjnych należałoby zbadać metryki sprawiedliwości lub usunąć te cechy. W tym "
                          "projekcie mają one niewielką ważność, więc ich usunięcie obniżyłoby jakość "
                          "nieznacznie."),
    ("Klasyfikacja:", " próg decyzyjny 0,5 nie jest optymalny przy niezbalansowanych klasach. Nie "
                      "stosowano wag klas ani strojenia progu (wymagałoby to osobnego zbioru walidacyjnego). "
                      "Siatki parametrów są małe (koszt obliczeń lokalnych); dla RF optimum leży na brzegu "
                      "siatki (maxDepth = 15), więc głębsze drzewa mogłyby dać niewielki zysk. Ważność cech "
                      "typu impurity faworyzuje cechy o wielu wartościach; dokładniejsza byłaby permutation "
                      "importance lub SHAP."),
    ("FP-Growth:", " wyniki zależą od dyskretyzacji (granice przedziałów wybrano arbitralnie, choć "
                   "interpretowalnie). Reguły opisują współwystępowanie, nie przyczynowość. Dominujące "
                   "elementy (US, White, capital=none) generują wiele reguł o wysokiej ufności, ale małej "
                   "wartości informacyjnej, dlatego konieczne są lift i filtr redundancji. Wybrana konfiguracja "
                   "nie wychwytuje profili rzadkich podgrup (< 5% populacji)."),
    ("Skala:", " zbiór (~49 tys. rekordów, kilka MB) mieści się w pamięci jednego komputera. Spark działa "
               "w trybie local[*], więc nie mierzono skalowalności na klastrze. Kod nie zależy jednak od "
               "rozmiaru danych (brak collect() na pełnych danych) i może działać na klastrze po zmianie "
               "spark.master."),
]:
    B(b, a)

# ------------------------------------------------------------------ 10. Wnioski
H("10. Wnioski i praktyczne znaczenie", 1)
B(f" GBT osiąga AUC-ROC {n(gbt['auc_roc'],3)} i accuracy {pct(gbt['accuracy'])} na niezależnym zbiorze "
  f"testowym (wobec {pct(clf['baseline_majority_accuracy'])} dla klasyfikatora większościowego). Metody "
  "zespołowe drzew przewyższają model liniowy dzięki modelowaniu interakcji. Zgodność wyników CV i testu "
  "potwierdza poprawność procedury oceny.", "Problem 1:")
B(" FP-Growth ujawnił stabilne (Jaccard 0,94 między próbami), interpretowalne segmenty populacji: młodych "
  "pracujących w niepełnym wymiarze o niskich dochodach oraz profile osób zamożnych (małżeństwo + "
  "wykształcenie wyższe/podyplomowe, dochody kapitałowe, stanowiska kierownicze). Pokazał też, że reguły "
  "o najwyższym wsparciu są często trywialne, więc ocena wymaga liftu i usuwania redundancji.",
  "Problem 2:")
B(" oba podejścia wskazują te same czynniki dochodu: wykształcenie, stan cywilny lub rolę w rodzinie, "
  "kapitał, wiek i czas pracy. Klasyfikator służy do predykcji dla pojedynczych osób (scoring), a reguły "
  "asocjacyjne do opisu i komunikacji segmentów (np. marketing, polityka społeczna). Rozwiązania się "
  "uzupełniają.", "Spójność:")
B(" PySpark z pyspark.ml pozwala zbudować cały potok: od czyszczenia i statystyk po strojenie modeli i "
  "odkrywanie wzorców, zgodnie z zasadą braku wycieku informacji (Pipeline + CrossValidator) i z pełną "
  "powtarzalnością (konfiguracja, ziarno, zapis modeli).", "Technicznie:")

# ------------------------------------------------------------------ 11. Instrukcja
H("11. Instrukcja uruchomienia", 1)
P("Wymagania: Python 3.9–3.11, Java 17 (OpenJDK; Spark 3.5 obsługuje Java 8/11/17), ok. 4 GB RAM, dostęp "
  "do internetu przy pobieraniu danych. Wersje bibliotek są w pliku requirements.txt (pyspark 3.5.3, "
  "numpy 2.0.2, pandas 2.3.3, matplotlib 3.9.4, python-docx 1.2.0).")
code("""# 1. Java 17 (macOS: brew install openjdk@17; Ubuntu: sudo apt install openjdk-17-jdk)
export JAVA_HOME=/opt/homebrew/opt/openjdk@17      # ścieżka zależna od systemu

# 2. Środowisko Pythona
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. Dane (UCI Adult) -> data/
bash download_data.sh

# 4. Cały potok + sprawozdanie (ok. 5–15 min, zależnie od komputera)
python run_all.py

# lub poszczególne etapy:
python src/data_prep.py
python src/eda.py
python src/classification.py
python src/fpm.py
python make_report.py""")
P("Struktura katalogów projektu:")
code("""projekt_spark/
├── config.json            # parametry, ziarno, siatki, progi
├── requirements.txt       # zależności (wersje)
├── download_data.sh       # pobranie danych z UCI
├── run_all.py             # uruchomienie całego potoku
├── make_report.py         # generator sprawozdania .docx
├── README.md
├── src/  common.py, data_prep.py, eda.py, classification.py, fpm.py
├── data/ adult.data, adult.test, adult.names, processed/*.parquet
├── models/ clf_LogisticRegression, clf_RandomForest, clf_GBT, fpgrowth_selected
└── results/ figures/*.png, tables/*.csv, *.json, fpm_*.parquet""")

# ------------------------------------------------------------------ 12. Spełnienie wymagań
H("12. Zestawienie spełnienia wymagań", 1)
req = [
    ("3,0", "Problem i udokumentowane źródło danych", "rozdz. 1–2"),
    ("3,0", "Wczytanie i przetwarzanie w Spark DataFrame", "rozdz. 3–4, data_prep.py"),
    ("3,0", "Braki, duplikaty, niepoprawne wartości", "rozdz. 4, Tabela 3"),
    ("3,0", "Statystyki, rozkłady, korelacje i zależności", "rozdz. 5"),
    ("3,0", "≥ 1 problem, ≥ 2 algorytmy, ocena na wydzielonym zbiorze testowym", "rozdz. 6 (3 algorytmy)"),
    ("3,0", "Tabele, wizualizacje, sprawozdanie, instrukcja", "całość, rozdz. 11"),
    ("4,0", "Dobór i przekształcenie cech z uzasadnieniem", "rozdz. 6.1, 7.1"),
    ("4,0", "Dobór parametrów, walidacja krzyżowa, porównanie konfiguracji", "rozdz. 6.3, 7.3"),
    ("4,0", "Powtarzalność: konfiguracja, ziarno, sposób podziału", "rozdz. 8, config.json"),
    ("4,0", "Zapis modeli, wzorców i wyników oceny z możliwością odczytu", "rozdz. 8, models/, results/"),
    ("5,0", "Dwa różne problemy o odrębnych celach i ocenie", "rozdz. 6 (klasyfikacja), 7 (FPM)"),
    ("5,0", "Osobne przygotowanie danych i ocena dla każdego problemu", "rozdz. 6.1–6.2, 7.1–7.2"),
    ("5,0", "FPM: wsparcie, ufność, lift, różne ustawienia parametrów", "rozdz. 7.3–7.5"),
    ("5,0", "Pogłębiona interpretacja, ograniczenia, praktyczne znaczenie", "rozdz. 6.5, 7.5, 9, 10"),
    ("5,0", "Uzasadnienie wyboru końcowych rozwiązań", "rozdz. 6.6, 7.3"),
    ("dod.", "Uzasadnione cache()/persist()", "rozdz. 3"),
]
table(req, ["Ocena", "Wymaganie", "Gdzie zrealizowano"], "Mapowanie wymagań projektu na sprawozdanie.",
      widths=[1.5, 9.5, 5.5], font=9)

# ------------------------------------------------------------------ Bibliografia
H("Bibliografia", 1)
for ref in [
    "Becker B., Kohavi R. (1996). Adult [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5XW20",
    "Kohavi R. (1996). Scaling Up the Accuracy of Naive-Bayes Classifiers: a Decision-Tree Hybrid. Proc. KDD-96, s. 202–207.",
    "Han J., Pei J., Yin Y. (2000). Mining Frequent Patterns without Candidate Generation. Proc. ACM SIGMOD, s. 1–12.",
    "Li H., Wang Y., Zhang D., Zhang M., Chang E. (2008). PFP: Parallel FP-Growth for Query Recommendation. Proc. ACM RecSys.",
    "Bayardo R., Agrawal R., Gunopulos D. (1999). Constraint-Based Rule Mining in Large, Dense Databases. Proc. ICDE.",
    "Apache Spark 3.5 – MLlib Guide: Classification, ML Tuning, Frequent Pattern Mining. https://spark.apache.org/docs/3.5.3/ml-guide.html",
    "Zaharia M. i in. (2016). Apache Spark: A Unified Engine for Big Data Processing. Communications of the ACM 59(11).",
]:
    B(ref, style="List Number")

# stopka z numerem strony
for s in doc.sections:
    fp = s.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = fp.add_run()
    for tag, txt in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = txt
        run._r.append(el)

out = os.path.join(ROOT, "sprawozdanie.docx")
doc.save(out)
print("Zapisano:", out)
