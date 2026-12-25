"""Mesures du protocole (PROTOCOLE.md). Une ligne JSON par mesure, écrite immédiatement.
Exécution : voir lancer.sh. Aucune écriture : transaction SQL READ ONLY, API en consultation."""
import itertools, json, random, sys, time, urllib.parse, urllib.request

GOLD = json.loads(sys.argv[2])
API = "http://localhost:8000/api/v1"

def emit(**k):
    print(json.dumps(k, ensure_ascii=False), flush=True)

def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(API + path, data, {"Content-Type": "application/json"})
    start = time.perf_counter()
    raw = urllib.request.urlopen(request, timeout=30).read()
    return json.loads(raw), (time.perf_counter() - start) * 1000

def reco(**body):
    return call("/recommendations", body)[0]

def session():
    from sqlalchemy import text
    from app.core.database import SessionLocal
    db = SessionLocal()
    db.execute(text("SET TRANSACTION READ ONLY"))
    return db

def relevant(rule, place):
    if "categorie" in rule:
        return place["cat"] in rule["categorie"]
    values = [v.strip() for v in str(place["tags"].get(rule["tag"]) or "").split(";") if v.strip()]
    return bool(values) if rule["valeurs"] == ["*"] else any(v in rule["valeurs"] for v in values)

def pertinence():
    from sqlalchemy import text
    from app.recommendation.service import recommend
    from app.schemas.recommendation import RecommendationRequest
    db = session()
    places = {r.id: {"nom": r.name, "cat": r.code, "tags": r.tags or {}} for r in db.execute(text(
        "SELECT p.id, p.name, c.code, p.tags FROM pois p JOIN categories c ON c.id = p.category_id WHERE p.is_active"))}
    by_fame = [i["place"]["id"] for i in reco(limit=100)["items"]]
    for q in GOLD["recherches"]:
        good = {i for i, p in places.items() if relevant(q["regle"], p)}
        sem = reco(interests=q["texte"], limit=100)
        kw = recommend(db, RecommendationRequest(interests=q["texte"], limit=100), None)
        name = call("/pois?limit=100&q=" + urllib.parse.quote(q["texte"]))[0]
        ranked = {
            "semantique": [i["place"]["id"] for i in sem["items"]],
            "mots_cles": [i.place.id for i in kw.items],
            "recherche_nom": [i["id"] for i in name["items"]],
            "notoriete": by_fame,
        }
        emit(type="recherche", id=q["id"], groupe=q["groupe"], texte=q["texte"], R=len(good),
             methodes=[sem["method"], kw.method],
             rangs={s: [k for k, i in enumerate(ids, 1) if i in good] for s, ids in ranked.items()},
             top5={s: [{"id": i, "nom": places[i]["nom"], "pertinent": i in good} for i in ids[:5]] for s, ids in ranked.items()},
             similarites=[i["semantic_similarity"] for i in sem["items"][:5]],
             similarite_max=max(i["semantic_similarity"] for i in sem["items"]))
    for text_ in GOLD["hors_sujet"]:
        r = reco(interests=text_, limit=100)
        emit(type="hors_sujet", texte=text_, similarite_max=max(i["semantic_similarity"] for i in r["items"]),
             mentions_proche=sum(any(x.startswith("Proche de vos") for x in i["reasons"]) for i in r["items"]),
             premier=r["items"][0]["place"]["name"], raisons=r["items"][0]["reasons"][:1])
    db.close()

def contraintes():
    info = {p["id"]: p for p in call("/pois?limit=200")[0]["items"]}
    def check(kind, query, budget, minutes, pace):
        plan = reco(interests=query, budget_mad=budget, available_minutes=minutes, pace=pace)["plan"]
        ids = plan["place_ids"]
        cost = sum((info[i]["cost_mad"] or {"value": 0})["value"] for i in ids)
        visit = sum((info[i]["visit_duration_min"] or {"value": 60})["value"] for i in ids)
        limit = round(minutes * {"relaxed": 0.6, "balanced": 0.75, "intense": 0.9}[pace])
        row = dict(type=kind, texte=query, budget=budget, minutes=minutes, rythme=pace, lieux=ids, cout=cost, visite=visit,
                   depassement=cost > budget or visit > limit, vide=not ids,
                   sans_tarif=sum(info[i]["cost_status"] in ("unknown", "paid_unknown") for i in ids))
        if kind == "programme_itineraire" and 2 <= len(ids) <= 12:
            r = call("/itineraries", {"poi_ids": ids})[0]
            row.update(fournisseur=r["routing_provider"], duree_totale=r["total_duration_min"], trop_long=r["total_duration_min"] > minutes)
            time.sleep(1)
        emit(**row)
    for q, b, m, p in itertools.product(("musées et expositions", "cuisine marocaine, tajine et couscous"),
                                        (0, 100, 200, 300, 500), (60, 120, 240, 480), ("relaxed", "balanced", "intense")):
        check("contrainte", q, b, m, p)
    for q, m in itertools.product(("musées et expositions", "jardins calmes et verdure", "monuments historiques", "souks, souvenirs et artisanat"), (120, 240, 480)):
        check("programme_itineraire", q, 300, m, "balanced")

def itineraires():
    from app.core.config import get_settings
    from app.routing.optimizer import nearest_neighbor, optimize, path_cost
    from app.routing.providers import OsrmProvider
    s = get_settings()
    osrm = OsrmProvider(s.osrm_base_url, s.osrm_profile, 15.0)
    info = {p["id"]: p for p in call("/pois?limit=200")[0]["items"]}
    rng = random.Random(2026)
    for n in (4, 5, 6, 7, 8) * 4:
        ids = rng.sample(sorted(info), n)
        try:
            m = osrm.table([(info[i]["latitude"], info[i]["longitude"]) for i in ids]).durations_s
        except Exception as error:
            emit(type="itineraire", lieux=ids, erreur=str(error)); continue
        emit(type="itineraire", n=n, lieux=ids, ordre_tire=path_cost(range(n), m, False),
             plus_proche=path_cost(nearest_neighbor(m), m, False), deux_opt=optimize(m).cost,
             optimum=min(path_cost([0, *p], m, False) for p in itertools.permutations(range(1, n))))
        time.sleep(1)

def latence():
    ids = sorted(p["id"] for p in call("/pois?limit=200")[0]["items"])
    rng = random.Random(2026)
    texts = [q["texte"] for q in GOLD["recherches"]]
    reco(interests=texts[0])
    for _ in range(40):
        emit(type="latence", route="liste", ms=round(call("/pois?limit=50")[1], 1))
    for t in texts:
        emit(type="latence", route="recommandation", ms=round(call("/recommendations", {"interests": t, "budget_mad": 300, "available_minutes": 240})[1], 1))
    for _ in range(10):
        r, ms = call("/itineraries", {"poi_ids": rng.sample(ids, 5)})
        emit(type="latence", route="itineraire", ms=round(ms, 1), fournisseur=r["routing_provider"]); time.sleep(1)

{"pertinence": pertinence, "contraintes": contraintes, "itineraires": itineraires, "latence": latence}[sys.argv[1]]()
emit(type="fin", etape=sys.argv[1])
