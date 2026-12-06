from __future__ import annotations


#!/usr/bin/env python3
# -*- coding: utf-8 -*-


"""H2 — Recherche Locale pour SALBP-1 (Descente et Iterated Local Search).

Principe :
  Part d'une solution initiale valide (par défaut h1.meilleure_solution) et
  explore deux voisinages préservant la faisabilité (précédence + capacité) :
    - Relocate (1-0) : déplace une tâche vers une autre station de sa fenêtre [E(i), L(i)].
    - Swap     (1-1) : échange deux tâches entre deux stations distinctes.

  Critère d'évaluation lexicographique (à minimiser) :
    (nb_stations, -sum_k L_k^2)
  Lorsqu'un déplacement vide entièrement une station, celle-ci est supprimée.

Paramètres étudiés :
  strategie       : "descente"  descente locale pure (Best Improvement)
                    "ils"       Iterated Local Search (descente + perturbations faisables)
  voisinage       : "relocate"       déplacements simples uniquement
                    "relocate_swap"  déplacements + échanges 1-1
  nb_iterations   : nombre d'itérations ILS (ignoré en mode "descente")
  force_perturb   : nombre de mouvements aléatoires par perturbation ILS
  temps_max       : budget temps optionnel en secondes (None = pas de limite)
  graine          : graine aléatoire pour la reproductibilité d'ILS
"""


from collections import deque
import math
import random
import time
from typing import Dict, List, Optional, Set, Tuple

import h1_amelioree
import h1_rpw
import instance
from instance import Instance
from resultat import HEURISTIQUE, Resultat

STRATEGIES = ("descente", "ils")
VOISINAGES = ("relocate", "relocate_swap")

import os
os.chdir("/Users/Antoine/Documents/Antoine/Cours/4. M2 IA/Graphes/projetGCC-CoulibalyAndSalazar-main/src")
print("Dossier actif :", os.getcwd())
print("Fichiers vus  :", os.listdir())


def _ordre_topologique(inst: Instance) -> Dict[int, int]:
    """Renvoie un rang topologique pour chaque tâche (tri interne des stations)."""
    deg = {i: len(inst.predecesseurs[i]) for i in inst.taches}
    file = deque(i for i in inst.taches if deg[i] == 0)
    rang: Dict[int, int] = {}
    idx = 0
    while file:
        u = file.popleft()
        rang[u] = idx
        idx += 1
        for v in inst.successeurs[u]:
            deg[v] -= 1
            if deg[v] == 0:
                file.append(v)
    return rang


def _construire_etat(
    inst: Instance, stations: List[List[int]]
) -> Tuple[List[List[int]], List[int], Dict[int, int]]:
    """Copie mutable des stations + charges par station + dictionnaire pos[tâche]."""
    st_copie = [list(st) for st in stations if st]
    charges = [sum(inst.duree(i) for i in st) for st in st_copie]
    pos = {i: k for k, st in enumerate(st_copie) for i in st}
    return st_copie, charges, pos


def _fenetre(inst: Instance, pos: Dict[int, int], m: int, i: int) -> Tuple[int, int]:
    """Fenêtre [E(i), L(i)] des indices de stations autorisés par la précédence."""
    e = max((pos[p] for p in inst.predecesseurs[i]), default=0)
    l = min((pos[q] for q in inst.successeurs[i]), default=m - 1)
    return e, l


def _appliquer_relocate(
    inst: Instance,
    stations: List[List[int]],
    charges: List[int],
    pos: Dict[int, int],
    i: int,
    b: int,
) -> bool:
    """Déplace la tâche i vers la station b. Renvoie True si une station a été vidée."""
    a = pos[i]
    ti = inst.duree(i)
    stations[a].remove(i)
    stations[b].append(i)
    charges[a] -= ti
    charges[b] += ti
    pos[i] = b

    if not stations[a]:
        del stations[a]
        del charges[a]
        for t, k in pos.items():
            if k > a:
                pos[t] = k - 1
        return True
    return False


def _appliquer_swap(
    inst: Instance,
    stations: List[List[int]],
    charges: List[int],
    pos: Dict[int, int],
    i: int,
    j: int,
) -> None:
    """Échange la tâche i (dans a) et la tâche j (dans b)."""
    a, b = pos[i], pos[j]
    ti, tj = inst.duree(i), inst.duree(j)
    stations[a].remove(i)
    stations[b].remove(j)
    stations[a].append(j)
    stations[b].append(i)
    charges[a] += tj - ti
    charges[b] += ti - tj
    pos[i], pos[j] = b, a


def _descente(
    inst: Instance,
    stations: List[List[int]],
    charges: List[int],
    pos: Dict[int, int],
    succ_sets: Dict[int, Set[int]],
    voisinage: str,
    lb1: int,
    max_plateaux: int = 20,
    rng: Optional[random.Random] = None,
) -> int:
    """Descente locale (Best Improvement) avec exploration limitée des plateaux.

    Renvoie le nombre total de mouvements appliqués.
    """
    nb_mouvements = 0
    plateaux_consecutifs = 0
    utiliser_swap = voisinage == "relocate_swap"

    while True:
        m = len(stations)
        if m <= lb1:
            break

        # Précalcul des fenêtres pour l'itération courante
        fenetres = {i: _fenetre(inst, pos, m, i) for i in inst.taches}

        meilleur_gain: Tuple[int, float] = (0, 0.0)  # (gain_stations, delta_score)
        meilleur_mvt: Optional[Tuple] = None
        plateaux: List[Tuple] = []

        # 1. Exploration du voisinage Relocate (1-0)
        for i in inst.taches:
            a = pos[i]
            ti = inst.duree(i)
            e, l = fenetres[i]
            vide = 1 if len(stations[a]) == 1 else 0
            for b in range(e, l + 1):
                if b == a or charges[b] + ti > inst.c:
                    continue
                delta = 2 * ti * (charges[b] - charges[a] + ti)
                gain = (vide, delta)
                if gain > meilleur_gain:
                    meilleur_gain = gain
                    meilleur_mvt = ("relocate", i, b)
                elif vide == 0 and delta == 0 and meilleur_gain == (0, 0.0):
                    plateaux.append(("relocate", i, b))

        # 2. Exploration du voisinage Swap (1-1)
        if utiliser_swap and meilleur_gain[0] == 0:
            for a in range(m):
                for b in range(a + 1, m):
                    for i in stations[a]:
                        ti = inst.duree(i)
                        if b > fenetres[i][1]:
                            continue
                        succ_i = succ_sets[i]
                        for j in stations[b]:
                            if j in succ_i or a < fenetres[j][0]:
                                continue
                            tj = inst.duree(j)
                            if charges[a] - ti + tj > inst.c or charges[b] - tj + ti > inst.c:
                                continue
                            d = tj - ti
                            delta = 2 * d * (charges[a] - charges[b] + d)
                            gain = (0, delta)
                            if gain > meilleur_gain:
                                meilleur_gain = gain
                                meilleur_mvt = ("swap", i, j)
                            elif delta == 0 and meilleur_gain == (0, 0.0):
                                plateaux.append(("swap", i, j))

        if meilleur_mvt is not None:
            if meilleur_mvt[0] == "relocate":
                _appliquer_relocate(inst, stations, charges, pos, meilleur_mvt[1], meilleur_mvt[2])
            else:
                _appliquer_swap(inst, stations, charges, pos, meilleur_mvt[1], meilleur_mvt[2])
            nb_mouvements += 1
            plateaux_consecutifs = 0
        elif plateaux and plateaux_consecutifs < max_plateaux:
            # Mouvement neutre (plateau) pour débloquer d'autres déplacements
            mvt = rng.choice(plateaux) if rng is not None else plateaux[0]
            if mvt[0] == "relocate":
                _appliquer_relocate(inst, stations, charges, pos, mvt[1], mvt[2])
            else:
                _appliquer_swap(inst, stations, charges, pos, mvt[1], mvt[2])
            nb_mouvements += 1
            plateaux_consecutifs += 1
        else:
            break

    return nb_mouvements


def _perturber(
    inst: Instance,
    stations: List[List[int]],
    charges: List[int],
    pos: Dict[int, int],
    succ_sets: Dict[int, Set[int]],
    force: int,
    rng: random.Random,
    utiliser_swap: bool,
) -> int:
    """Applique jusqu'à `force` mouvements aléatoires faisables pour quitter un optimum local."""
    appliques = 0
    for _ in range(force):
        m = len(stations)
        if m <= 1:
            break
        fenetres = {i: _fenetre(inst, pos, m, i) for i in inst.taches}
        mouvements: List[Tuple] = []

        for i in inst.taches:
            a = pos[i]
            ti = inst.duree(i)
            e, l = fenetres[i]
            for b in range(e, l + 1):
                if b != a and charges[b] + ti <= inst.c:
                    mouvements.append(("relocate", i, b))

        if utiliser_swap:
            for a in range(m):
                for b in range(a + 1, m):
                    for i in stations[a]:
                        if b > fenetres[i][1]:
                            continue
                        ti = inst.duree(i)
                        succ_i = succ_sets[i]
                        for j in stations[b]:
                            if j in succ_i or a < fenetres[j][0]:
                                continue
                            tj = inst.duree(j)
                            if charges[a] - ti + tj <= inst.c and charges[b] - tj + ti <= inst.c:
                                mouvements.append(("swap", i, j))

        if not mouvements:
            break
        mvt = rng.choice(mouvements)
        if mvt[0] == "relocate":
            _appliquer_relocate(inst, stations, charges, pos, mvt[1], mvt[2])
        else:
            _appliquer_swap(inst, stations, charges, pos, mvt[1], mvt[2])
        appliques += 1
    return appliques


def _cle_solution(charges: List[int]) -> Tuple[int, float]:
    """Clé à minimiser : (nb_stations, -sum(L_k^2))."""
    return (len(charges), -sum(c * c for c in charges))


def rechercher(
    inst: Instance,
    stations_init: Optional[List[List[int]]] = None,
    strategie: str = "ils",
    voisinage: str = "relocate_swap",
    nb_iterations: int = 50,
    force_perturb: int = 3,
    temps_max: Optional[float] = None,
    graine: Optional[int] = 0,
) -> Tuple[List[List[int]], Dict]:
    """Améliore une solution initiale par recherche locale et renvoie (stations, stats)."""
    if strategie not in STRATEGIES:
        raise ValueError(f"Stratégie inconnue : {strategie} (choix : {STRATEGIES})")
    if voisinage not in VOISINAGES:
        raise ValueError(f"Voisinage inconnu : {voisinage} (choix : {VOISINAGES})")
    if inst.n == 0:
        return [], {"nb_init": 0, "nb_mouvements": 0, "iterations": 0}

    debut = time.perf_counter()
    rng = random.Random(graine)
    succ_sets = {i: set(inst.successeurs[i]) for i in inst.taches}
    lb1 = math.ceil(sum(inst.duree(i) for i in inst.taches) / inst.c)

    if stations_init is None:
        r_init = h1_rpw.meilleure_solution(inst)
        assert r_init.stations is not None
        stations_init = r_init.stations

    nb_init = len(stations_init)
    stations, charges, pos = _construire_etat(inst, stations_init)
    nb_mouvements = _descente(
        inst, stations, charges, pos, succ_sets, voisinage, lb1, rng=rng
    )

    meilleures_st = [list(st) for st in stations]
    meilleure_cle = _cle_solution(charges)
    iterations_faites = 0

    if strategie == "ils" and meilleure_cle[0] > lb1:
        utiliser_swap = voisinage == "relocate_swap"
        for it in range(1, nb_iterations + 1):
            if temps_max is not None and (time.perf_counter() - debut) >= temps_max:
                break
            iterations_faites = it

            # Redémarre de la meilleure solution connue puis perturbe
            st_cand, ch_cand, pos_cand = _construire_etat(inst, meilleures_st)
            _perturber(
                inst, st_cand, ch_cand, pos_cand, succ_sets, force_perturb, rng, utiliser_swap
            )
            nb_mouvements += _descente(
                inst, st_cand, ch_cand, pos_cand, succ_sets, voisinage, lb1, rng=rng
            )

            cle_cand = _cle_solution(ch_cand)
            if cle_cand < meilleure_cle:
                meilleures_st = [list(st) for st in st_cand]
                meilleure_cle = cle_cand
                if meilleure_cle[0] <= lb1:
                    break

    # Tri topologique à l'intérieur de chaque station pour garantir la validité stricte
    rang = _ordre_topologique(inst)
    meilleures_st = [sorted(st, key=rang.__getitem__) for st in meilleures_st]

    stats = {
        "nb_init": nb_init,
        "gain_stations": nb_init - len(meilleures_st),
        "nb_mouvements": nb_mouvements,
        "iterations": iterations_faites,
        "lb1": lb1,
    }
    return meilleures_st, stats


def resoudre(
    inst: Instance,
    strategie: str = "ils",
    voisinage: str = "relocate_swap",
    nb_iterations: int = 50,
    force_perturb: int = 3,
    temps_max: Optional[float] = None,
    graine: Optional[int] = 0,
    stations_init: Optional[List[List[int]]] = None,
) -> Resultat:
    debut = time.perf_counter()
    stations, stats = rechercher(
        inst,
        stations_init=stations_init,
        strategie=strategie,
        voisinage=voisinage,
        nb_iterations=nb_iterations,
        force_perturb=force_perturb,
        temps_max=temps_max,
        graine=graine,
    )
    temps = time.perf_counter() - debut
    params = {
        "strategie": strategie,
        "voisinage": voisinage,
        "graine": graine,
        **stats,
    }
    if strategie == "ils":
        params["nb_iterations"] = nb_iterations
        params["force_perturb"] = force_perturb
    if temps_max is not None:
        params["temps_max"] = temps_max
    return Resultat("H2", inst.nom, HEURISTIQUE, len(stations), stations, temps, params)


if __name__ == "__main__":
    import sys

    from instance import charger
    from verificateur import verifier

    inst = charger(sys.argv[1] if len(sys.argv) > 1 else "Mertens_c6")
    r_h1 = h1_rpw.meilleure_solution(inst)
    print(f"{inst.nom} H1 (init)       -> {r_h1.nb_stations} stations (optimum {inst.optimum})")

    for strategie in STRATEGIES:
        for voisinage in VOISINAGES:
            r = resoudre(
                inst,
                strategie=strategie,
                voisinage=voisinage,
                stations_init=r_h1.stations,
                graine=0,
            )
            print(
                f"{inst.nom} {strategie:8s} {voisinage:13s} -> {r.nb_stations} stations "
                f"(gain={r.params['gain_stations']}, {r.temps_s * 1000:.2f} ms) "
                f"erreurs={verifier(inst, r.stations)}"
            )