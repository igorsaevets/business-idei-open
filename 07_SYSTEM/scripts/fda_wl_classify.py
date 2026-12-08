# Classifies FDA warning letters (listing scraped 2026-11-21 from fda.gov warning-letters
# datatable) into human-food segments and prints counts by issue year.
# Input: fda_warning_letters_2026-11-21.json (same folder). Prints aggregates only.
# Run: python -I fda_wl_classify.py fda_warning_letters_2026-11-21.json
import collections
import json
import re
import sys

NON_FOOD_OFFICES = re.compile(r"Tobacco|Drug Evaluation|CDER|Devices and Radiological|Veterinary|Biologics|CBER|Pharmaceutical Quality", re.I)
FSVP = re.compile(r"Foreign Supplier Verification|FSVP", re.I)
SUPP = re.compile(r"Dietary Supplement", re.I)
FOOD_CGMP = re.compile(r"CGMP/Food|Food/Prepared|Insanitary|Seafood HACCP|Juice HACCP|HACCP|Acidified|Low[- ]Acid|LACF|Preventive Controls|Hazard Analysis|Infant Formula|Sprouts|Produce Safety|Shell Egg|Food Safety Modernization|Current Good Manufacturing Practice.*Food", re.I)
FOOD_LABEL = re.compile(r"Food Label|Misbranded Food|Food/Misbranded|Allergen|Nutrition Label|Food/Adulterated|Adulterated Food|Food Additive|Color Additive|Unsafe Food", re.I)


def classify(x):
    subj, office = x["subject"], x["office"]
    if FSVP.search(subj):
        return "FSVP"
    if SUPP.search(subj):
        return "supplement"
    if NON_FOOD_OFFICES.search(office):
        return None
    if FOOD_CGMP.search(subj):
        return "food_cgmp_haccp"
    if FOOD_LABEL.search(subj):
        return "food_label_adult"
    if re.search(r"Human Foods|Food Safety and Applied Nutrition|Human and Animal Food|Imports", office, re.I):
        return "food_other"
    return None


def main():
    rows = json.load(open(sys.argv[1], encoding="utf-8"))
    by = collections.Counter()
    office_of = collections.defaultdict(collections.Counter)
    subj_other = collections.Counter()
    closeout = collections.Counter()
    for x in rows:
        c = classify(x)
        if not c:
            continue
        y = x["issued"][:4]
        by[(c, y)] += 1
        office_of[c][x["office"]] += 1
        if c == "food_other":
            subj_other[x["subject"]] += 1
        closeout[(c, y, x["closeout"])] += 1
    cats = ["FSVP", "food_cgmp_haccp", "supplement", "food_label_adult", "food_other"]
    years = ["2021", "2022", "2023", "2024", "2025", "2026"]
    print("category | " + " | ".join(years))
    for c in cats:
        print(c, "|", " | ".join(str(by[(c, y)]) for y in years))
    print("all food+supp |", " | ".join(str(sum(by[(c, y)] for c in cats)) for y in years))
    for c in cats:
        print(c, "top offices:", office_of[c].most_common(6))
    print("food_other subjects:", subj_other.most_common(15))
    print("closeout share by year (all food+supp):")
    for y in years:
        tot = sum(closeout[(c, y, k)] for c in cats for k in (0, 1))
        cl = sum(closeout[(c, y, 1)] for c in cats)
        print(" ", y, cl, "/", tot)
    # posting lag check: last issue months
    months = collections.Counter(x["issued"][:7] for x in rows if classify(x))
    print("food+supp by issue month 2025-06..2026-11:", [(m, months[m]) for m in sorted(months) if m >= "2025-06"])


if __name__ == "__main__":
    main()
