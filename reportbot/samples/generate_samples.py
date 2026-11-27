"""Regenere les 4 fichiers d'exemple (deterministe). Usage : python generate_samples.py"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(42)
out = Path(__file__).parent

# 1) Cas normal : ventes d'un magasin
produits = {"Cahier": ("Papeterie", 2.5), "Stylo": ("Papeterie", 1.2), "Sac a dos": ("Bagagerie", 35.0),
            "Calculatrice": ("Electronique", 18.0), "Clé USB": ("Electronique", 9.9), "Classeur": ("Papeterie", 4.0)}
magasins = ["Centre", "Nord", "Sud"]
with open(out / "ventes_magasin.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["date", "produit", "categorie", "magasin", "quantite", "prix_unitaire", "montant"])
    d0 = date(2025, 1, 1)
    for i in range(240):
        d = d0 + timedelta(days=i * 365 // 240)
        p = random.choice(list(produits))
        cat, prix = produits[p]
        q = max(1, int(random.gauss(5 + i / 40, 2)))
        w.writerow([d.isoformat(), p, cat, random.choice(magasins), q, prix, round(q * prix, 2)])

# 2) Cas transfert : notes d'etudiants
with open(out / "notes_etudiants.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["etudiant", "groupe", "heures_revision", "note_math", "note_info", "absences"])
    for i in range(60):
        h = round(max(0, random.gauss(8, 3)), 1)
        w.writerow([f"E{i+1:03d}", random.choice(["A", "B", "C"]), h,
                    round(min(20, max(0, 6 + h * 0.7 + random.gauss(0, 2))), 1),
                    round(min(20, max(0, 7 + h * 0.5 + random.gauss(0, 2.5))), 1),
                    random.randint(0, 8)])

# 3) Cas degrade : NaN, virgules decimales, types mixtes, doublons
rows = []
for i in range(80):
    rows.append([f"T{i:03d}", random.choice(["Ouvert", "Ferme", "En cours", ""]),
                 random.choice(["12,5", "8", "n/a", "", "30,25", "4,0"]),
                 random.choice(["2025-03-01", "02/03/2025", "", "2025-04-15"]),
                 random.choice(["haute", "basse", "moyenne", None])])
rows += rows[:5]  # doublons
with open(out / "donnees_sales.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, delimiter=";")
    w.writerow(["ticket", "statut", "duree_h", "date_ouverture", "priorite"])
    w.writerows([["" if v is None else v for v in r] for r in rows])

# 4) Cas d'echec
(out / "fichier_invalide.txt").write_text("Ceci n'est pas un CSV.\nJuste une ligne de texte.\n", encoding="utf-8")
print("ok")
