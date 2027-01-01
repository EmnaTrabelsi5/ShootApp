"""Prépare les dessins de l'onglet « Analyse » : le gabarit _analyse.html n'a plus qu'à les afficher.

Entrée : le dictionnaire de analyse.analyser_match. Sortie : des positions, des tailles et des
phrases. Les dessins sont en SVG, dans un repère de 120 x 80 (la taille du terrain StatsBomb).
"""
import math

RAYON_MIN = 0.9            # un tout petit tir reste visible
RAYON_MIN_BUT = 1.4        # un but doit toujours se voir
RAYON_TIR = 4.5            # rayon d'un tir à xG = 1 : la SURFACE du cercle est proportionnelle à l'xG
DISTANCE_JOUEURS = 7       # distance minimale entre deux joueurs dessinés dans le réseau
NOM_LARGEUR, NOM_HAUTEUR = 11, 8   # zone où deux noms (écrits sous les joueurs) se cacheraient
ECART_XG = 0.3             # en dessous, on considère que les occasions se valent
ZONES = {
    "défensif": "près de son propre but",
    "milieu": "au milieu du terrain",
    "offensif": "près du but adverse",
}


def nombre_fr(nombre, decimales=2):
    """0.6 -> « 0,60 »."""
    return f"{nombre:.{decimales}f}".replace(".", ",")


def phrase_occasions(nom_dom, nom_ext, score_dom, score_ext, xg_dom, xg_ext):
    """Compare les occasions (xG) et le score, en une phrase simple."""
    gagnant = None
    if score_dom is not None and score_ext is not None and score_dom != score_ext:
        gagnant = nom_dom if score_dom > score_ext else nom_ext
    if abs(xg_dom - xg_ext) < ECART_XG:
        debut = "Les deux équipes ont eu des occasions équivalentes"
        return f"{debut}, mais {gagnant} en a mieux profité." if gagnant else f"{debut}."
    dominant = nom_dom if xg_dom > xg_ext else nom_ext
    if gagnant is None:
        return f"{dominant} a eu les meilleures occasions, sans réussir à gagner."
    if gagnant == dominant:
        return f"{dominant} a eu les meilleures occasions et a gagné."
    return f"{dominant} a eu les meilleures occasions, mais {gagnant} a gagné."


def mi_temps(minute):
    """« 45+2 » -> "1", « 67 » -> "2", « 105 » -> "prolongation" (pour les filtres de la carte des tirs)."""
    base = int(str(minute).split("+")[0] or 0)
    return "1" if base <= 45 else "2" if base <= 90 else "prolongation"


def tireurs(cercles):
    """Joueurs qui ont tiré, pour le filtre : équipe à domicile d'abord, puis le plus de tirs."""
    compte = {}
    for c in cercles:
        cle = (c["cote"], c["joueur_id"] if c["joueur_id"] is not None else c["joueur"])
        compte.setdefault(cle, {"cle": f"{cle[0]}-{cle[1]}", "nom": c["joueur"], "cote": c["cote"], "equipe": c["equipe"], "tirs": 0})
        compte[cle]["tirs"] += 1
    return sorted(compte.values(), key=lambda t: (t["cote"] != "domicile", -t["tirs"], t["nom"]))


def dessiner_tirs(tirs, noms):
    """Un cercle par tir. Les plus gros d'abord : les petits restent visibles par-dessus."""
    cercles = [{
        **t,
        "mi_temps": mi_temps(t["minute"]),
        "cle_joueur": f"{t['cote']}-{t['joueur_id'] if t['joueur_id'] is not None else t['joueur']}",
        "equipe": noms[t["cote"]],
        "rayon": round(max(RAYON_MIN_BUT if t["but"] else RAYON_MIN, RAYON_TIR * math.sqrt(t["xg"])), 2),
        "xg_texte": nombre_fr(t["xg"]),
        "resultat": f"{t['resultat']} (penalty)" if t["penalty"] else t["resultat"],
    } for t in tirs]
    return sorted(cercles, key=lambda c: -c["rayon"])


def dessiner_heatmap(heatmap):
    """96 cases ; la plus utilisée est la plus foncée."""
    maximum = max(max(ligne) for ligne in heatmap["cases"]) or 1
    zone = heatmap["tiers_principal"]
    return {
        "cases": [{"x": 10 * colonne, "y": 10 * ligne, "opacite": round(0.9 * part / maximum, 3),
                   "titre": f"{nombre_fr(part, 1)}\u00a0% des actions"}
                  for ligne, parts in enumerate(heatmap["cases"]) for colonne, part in enumerate(parts)],
        "phrase": f"a surtout joué {ZONES[zone]} ({round(heatmap['tiers'][zone])}\u00a0% de ses actions)" if zone else None,
        "tiers": [{"zone": ZONES[nom], "part": round(part)} for nom, part in heatmap["tiers"].items()],
    }


def ecarter(joueurs):
    """Deux joueurs presque au même endroit se cacheraient : on les éloigne un peu l'un de l'autre."""
    joueurs = [dict(j) for j in joueurs]
    for _ in range(20):
        for i, a in enumerate(joueurs):
            for b in joueurs[i + 1:]:
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                distance = math.hypot(dx, dy)
                if distance >= DISTANCE_JOUEURS:
                    continue
                if distance == 0:
                    dx, distance = 1, 1
                pas = max(DISTANCE_JOUEURS - distance, 0.1) / 2 / distance
                a["x"], a["y"] = a["x"] - dx * pas, a["y"] - dy * pas
                b["x"], b["y"] = b["x"] + dx * pas, b["y"] + dy * pas
    for j in joueurs:
        j["x"], j["y"] = round(min(max(j["x"], 3), 117), 1), round(min(max(j["y"], 3), 74), 1)
    return joueurs


def noms_au_dessus(joueurs):
    """Deux joueurs proches : le nom écrit sous le plus haut cacherait l'autre joueur.
    On écrit donc le nom du plus haut au-dessus de lui. Renvoie les ids concernés."""
    dessus = set()
    for i, a in enumerate(joueurs):
        for b in joueurs[i + 1:]:
            if abs(a["x"] - b["x"]) < NOM_LARGEUR and abs(a["y"] - b["y"]) < NOM_HAUTEUR:
                dessus.add((a if a["y"] <= b["y"] else b)["id"])
    return dessus


def dessiner_reseau(reseau):
    """Traits (épaisseur selon le nombre de passes) et joueurs (position moyenne)."""
    joueurs = {j["id"]: j for j in ecarter(reseau["joueurs"])}
    dessus = noms_au_dessus(list(joueurs.values()))
    maximum = max((lien["nombre"] for lien in reseau["liens"]), default=1)
    central = reseau["joueur_central"]
    return {
        "liens": [{
            "de": lien["de"], "vers": lien["vers"], "nombre": lien["nombre"],
            "x1": joueurs[lien["de"]]["x"], "y1": joueurs[lien["de"]]["y"],
            "x2": joueurs[lien["vers"]]["x"], "y2": joueurs[lien["vers"]]["y"],
            "epaisseur": round(0.25 + 1.75 * lien["nombre"] / maximum, 2),
            "opacite": round(0.3 + 0.65 * lien["nombre"] / maximum, 2),     # les passes nombreuses ressortent
            "titre": f"{joueurs[lien['de']]['nom']} – {joueurs[lien['vers']]['nom']} : {lien['nombre']} passes",
        } for lien in reseau["liens"] if lien["de"] in joueurs and lien["vers"] in joueurs],
        "joueurs": [{
            **j,
            "nom_court": j["nom"].split()[-1],
            "nom_dessus": j["id"] in dessus,
            "central": bool(central) and j["id"] == central["id"],
        } for j in joueurs.values()],
        "central": central,
        "jusqu_a": reseau["jusqu_a"],
    }


def preparer_dessins(match, analyse, cote):
    """Tout ce que le gabarit affiche. `cote` : équipe choisie (« domicile » ou « exterieur »)."""
    noms = {"domicile": match.equipe_domicile.nom, "exterieur": match.equipe_exterieur.nom}
    chiffres = {c: analyse[c]["indicateurs"] for c in noms}
    buts_tires = sum(t["but"] for t in analyse["tirs"])
    cle = analyse["joueur_cle"]
    tirs = dessiner_tirs(analyse["tirs"], noms)
    return {
        "cote": cote,
        "equipe": noms[cote],
        "equipes": [{"cote": c, "nom": noms[c], "xg": nombre_fr(chiffres[c]["xg"]), **{
            k: chiffres[c][k] for k in ("tirs", "tirs_cadres")}, "joueurs": analyse[c]["joueurs"]} for c in noms],
        "phrase": phrase_occasions(*noms.values(), match.score_domicile, match.score_exterieur,
                                   chiffres["domicile"]["xg"], chiffres["exterieur"]["xg"]),
        "joueur_cle": {**cle, "equipe": noms[cle["cote"]]} if cle else None,
        "tirs": tirs,
        "tireurs": tireurs(tirs),
        "prolongation": any(t["mi_temps"] == "prolongation" for t in tirs),
        "buts_contre_son_camp": sum(c["buts"] for c in chiffres.values()) - buts_tires,
        "heatmap": dessiner_heatmap(analyse[cote]["heatmap"]),
        "reseau": dessiner_reseau(analyse[cote]["reseau"]),
    }
