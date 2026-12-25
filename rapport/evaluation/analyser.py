"""Calcule les métriques du protocole à partir de mesures/*.jsonl et écrit resultats.json et RESULTATS.md."""
import json, pathlib, random, statistics as st
D = pathlib.Path(__file__).parent
def load(n): return [json.loads(l) for l in (D / f"mesures/{n}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
SYS = ["semantique", "mots_cles", "recherche_nom", "notoriete"]
P = load("pertinence"); Q = [r for r in P if r["type"] == "recherche" and r["R"]]
def m(r, s):
    k = r["rangs"][s]; h = sum(x <= 5 for x in k)
    return {"p5": h / 5, "r5": h / r["R"], "mrr": 1 / k[0] if k else 0.0}
def boot(v):
    rng = random.Random(2026); n = len(v); b = sorted(st.mean(rng.choices(v, k=n)) for _ in range(10000))
    return [round(b[250], 3), round(b[9749], 3)]
out = {"recherches": len(Q), "exclues": [r["texte"] for r in P if r["type"] == "recherche" and not r["R"]],
       "methodes": sorted({tuple(r["methodes"]) for r in Q}), "rappel5_max": round(st.mean(min(5, r["R"]) / r["R"] for r in Q), 3),
       "precision5_max": round(st.mean(min(5, r["R"]) / 5 for r in Q), 3), "systemes": {}, "ecarts": {}, "groupes": {}}
for s in SYS:
    out["systemes"][s] = {k: {"moyenne": round(st.mean(m(r, s)[k] for r in Q), 3), "ic95": boot([m(r, s)[k] for r in Q])} for k in ("p5", "r5", "mrr")}
for s in SYS[1:]:
    for k in ("p5", "r5", "mrr"):
        d = [m(r, "semantique")[k] - m(r, s)[k] for r in Q]
        out["ecarts"][f"{k} vs {s}"] = {"ecart": round(st.mean(d), 3), "ic95": boot(d), "mieux": sum(x > 1e-9 for x in d), "egal": sum(abs(x) < 1e-9 for x in d), "moins_bien": sum(x < -1e-9 for x in d)}
for g in dict.fromkeys(r["groupe"] for r in Q):
    R = [r for r in Q if r["groupe"] == g]
    out["groupes"][g] = {"n": len(R), **{f"{s}_{k}": round(st.mean(m(r, s)[k] for r in R), 2) for s in SYS[:2] for k in ("p5", "r5", "mrr")}}
H = [r for r in P if r["type"] == "hors_sujet"]
out["hors_sujet"] = [{k: r[k] for k in ("texte", "similarite_max", "mentions_proche", "premier")} for r in H]
out["similarite_max_sujet"] = {"min": min(r["similarite_max"] for r in Q), "mediane": round(st.median(r["similarite_max"] for r in Q), 3)}
C = load("contraintes"); A = [r for r in C if r["type"] == "contrainte"]; B = [r for r in C if r["type"] == "programme_itineraire"]
E = [r for r in B if "duree_totale" in r]
out["contraintes"] = {"cas": len(A), "depassements": sum(r["depassement"] for r in A), "vides": sum(r["vide"] for r in A), "avec_lieu_sans_tarif": sum(r["sans_tarif"] > 0 for r in A)}
out["programmes"] = {"cas": len(B), "itineraires": len(E), "trop_longs": sum(r["trop_long"] for r in E), "detail": [(r["texte"], r["minutes"], len(r["lieux"]), r.get("duree_totale"), r.get("fournisseur")) for r in B]}
I = [r for r in load("itineraires") if "optimum" in r]
g = lambda a, b: round(st.mean(100 * (r[a] - r[b]) / r[a] for r in I), 2)
out["itineraires"] = {"prevus": 20, "mesures": len(I), "tailles": [r["n"] for r in I], "gain_vs_tirage_pct": g("ordre_tire", "deux_opt"), "gain_vs_plus_proche_pct": g("plus_proche", "deux_opt"),
    "ameliores_par_2opt": sum(r["plus_proche"] - r["deux_opt"] > .5 for r in I), "plus_longs_que_plus_proche": sum(r["deux_opt"] > r["plus_proche"] + .5 for r in I), "plus_longs_que_tirage": sum(r["deux_opt"] > r["ordre_tire"] + .5 for r in I),
    "optimum_atteint": sum(r["deux_opt"] <= r["optimum"] + .5 for r in I), "ecart_optimum_moyen_pct": round(st.mean(100 * (r["deux_opt"] - r["optimum"]) / r["optimum"] for r in I), 2), "ecart_optimum_max_pct": round(max(100 * (r["deux_opt"] - r["optimum"]) / r["optimum"] for r in I), 2)}
L = load("latence"); out["latence_ms"] = {}
for r_ in ("liste", "recommandation", "itineraire"):
    v = sorted(r["ms"] for r in L if r.get("route") == r_)
    out["latence_ms"][r_] = {"n": len(v), "mediane": round(st.median(v)), "p95": round(v[max(0, -(-95 * len(v) // 100) - 1)]), "max": round(v[-1])}
(D / "resultats.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
f = lambda x: f"{x:.2f}".replace(".", ",")
md = ["# Résultats détaillés", "", "Produit par `analyser.py` à partir de `mesures/`. Protocole : `PROTOCOLE.md`. Synthèse : `resultats.json`.", "",
      "P@5, R@5 et RR (1 / rang) : moteur sémantique, puis repli par mots-clés. R = lieux pertinents du catalogue.", "",
      "| N° | Recherche | R | P@5 | R@5 | RR | P@5 mots-clés | RR mots-clés | Top 5 sémantique (✓ pertinent) |", "|---|---|---|---|---|---|---|---|---|"]
for r in Q:
    a, b = m(r, "semantique"), m(r, "mots_cles")
    md.append(f"| {r['id']} | {r['texte']} | {r['R']} | {f(a['p5'])} | {f(a['r5'])} | {f(a['mrr'])} | {f(b['p5'])} | {f(b['mrr'])} | " + " ; ".join(("✓ " if x["pertinent"] else "✗ ") + x["nom"].replace("|", "/") for x in r["top5"]["semantique"]) + " |")
(D / "RESULTATS.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=None)); print("\n".join(md[8:]))
