"""La Lune partagée de No Man's Moon (Docs/12_Lune_partagee.md) : un registre de mille parcelles, qui les tient et ce qu'elles rapportent.

Tools/serveur.py s'en sert quand on le lance avec --lune <fichier>. Rien ne tourne ici entre deux visites : les parties se jouent chez les joueurs, la production se compte à l'heure.
Python 3.9 ou plus, sans rien à installer. Tout est dans un fichier SQLite ; le recopier, c'est sauvegarder la Lune.

Un échange : la lettre M, un numéro que la réponse répète (0 : une nouvelle que personne n'a demandée), puis du JSON.
    {"do": "hello", edition}                                {"nonce", "moon": {name, parcels, players, room}, "others": [adresse, ...]} ; edition : ce que ce jeu sait bâtir, 1 s'il n'en dit rien
    {"do": "join", name, camp, tint, key}                   première arrivée : {"me": {...}} ; la clé ne voyage que cette fois-là
    {"do": "prove", id, proof}                              retour : la preuve est HMAC-SHA1(clé, nonce) ; {"me": {...}}
    {"do": "map"}                                           plusieurs {"cells": [...]}, puis {"state": [...], "players": [...]}
    {"do": "enter", parcel, take}                           aller sur une des siennes : {"ticket", relief, plan, stock}
    {"do": "attack", parcel, take}                          ouvrir un assaut : {"ticket", relief, plan, camp, tint, level, stock}
    {"do": "leave", ticket, plan, stock, sent}              rentrer d'une des siennes, et la laisser dans cet état
    {"do": "save", ticket, plan, stock, sent}               la même chose sans la quitter : si le jeu s'arrête net, rien n'est perdu
    {"do": "won" ou "lost", ticket, plan, stock, sent}      la fin d'un assaut
Refus : {"no": raison}, dont « old » : cette base a été écrite par un jeu plus récent que le sien, qui en perdrait des morceaux. Nouvelles : {"state": [...], "players": [...]} et {"alert": parcelle, "by": nom}.
"""
import hashlib
import hmac
import json
import math
import random
import re
import secrets
import sqlite3
import time

PARCELS = 1000
ORES = 3                          # métal, glace, hécatite
RATE = (20.0, 10.0, 4.0)          # tonnes par heure, par étoile et par puits
WELLS, KEEPS = 3, 24 * 3600.0     # puits comptés par minerai ; une parcelle garde un jour de production
START = (240.0, 70.0, 20.0)       # réserve d'un nouvel arrivant, et dotation d'une expédition
LOAD = 300.0                      # ce qu'une base peut emporter ou garder, par minerai
DIG = 100.0                       # tonnes par minute qu'un joueur peut extraire au plus en jouant : au-delà, on ne le croit pas
TRUCE, BARRED = 12 * 3600.0, 2 * 3600.0
VALID, QUICK = 4 * 3600.0, 120.0  # durée d'un billet ; aucune parcelle ne se gagne plus vite
HOMES = 200                       # concessions, au plus
PLAN = 48 << 10                   # octets d'une base enregistrée
NAME = 20
# La plus récente édition du jeu que ce serveur connaisse (Edition, dans Source/Mecha/MechaPlan.h ; Tools/editions.py vérifie que les deux vont ensemble). Une base qui se dit plus
# récente encore s'ouvre toujours à son joueur, s'il a le jeu qu'il faut ; pour ceux qui l'attaquent, elle compte comme celle-ci : sinon, mentir la rendrait imprenable.
EDITION = 1

# Les vrais lieux : nom latin, latitude nord, longitude est, rayon en degrés, sorte.
PLACES = [
    ("Oceanus Procellarum", 18, -57, 21, "mare"), ("Mare Imbrium", 33, -16, 18, "mare"), ("Mare Serenitatis", 28, 17.5, 11, "mare"), ("Mare Tranquillitatis", 8.5, 31, 14, "mare"),
    ("Mare Crisium", 17, 59, 9, "mare"), ("Mare Fecunditatis", -8, 51, 12, "mare"), ("Mare Nectaris", -15, 35.5, 6, "mare"), ("Mare Nubium", -21, -17, 12, "mare"),
    ("Mare Humorum", -24, -38.6, 7, "mare"), ("Mare Frigoris", 57, -24, 7, "mare"), ("Mare Frigoris", 58, 1, 7, "mare"), ("Mare Frigoris", 55, 26, 6, "mare"), ("Mare Vaporum", 13, 3.6, 4.5, "mare"),
    ("Mare Cognitum", -10, -23, 6, "mare"), ("Mare Insularum", 7.5, -31, 8, "mare"), ("Mare Humboldtianum", 57, 81.5, 4.5, "mare"), ("Mare Marginis", 13, 86, 6, "mare"),
    ("Mare Smythii", 1.3, 87.5, 6, "mare"), ("Mare Australe", -39, 93, 10, "mare"), ("Mare Orientale", -19.4, -92.8, 5.5, "mare"), ("Mare Moscoviense", 27, 148, 4.5, "mare"), ("Mare Ingenii", -34, 163.5, 5, "mare"),
    ("Aitken", -53, -169, 30, "basin"), ("Apollo", -36, -151.5, 8, "basin"), ("Korolev", -4, -157.4, 7, "basin"), ("Hertzsprung", 2.6, -129, 8, "basin"), ("Mendeleev", 5.7, 141, 5, "basin"),
    ("Gagarin", -20, 149, 4.5, "basin"), ("Schrodinger", -75, 132.4, 5, "basin"), ("Planck", -58, 137, 5, "basin"), ("Poincare", -57, 163.6, 5, "basin"), ("Birkhoff", 58.7, -146, 5.5, "basin"),
    ("Tycho", -43.3, -11.4, 4, "young"), ("Copernicus", 9.6, -20, 4, "young"), ("Kepler", 8, -38, 3, "young"), ("Aristarchus", 23.7, -47.4, 3, "young"), ("Proclus", 16, 46.8, 2.5, "young"),
    ("Giordano Bruno", 36, 102.8, 3.5, "young"), ("Jackson", 22.4, -163, 4, "young"), ("King", 5, 120.5, 3.5, "young"), ("Ohm", 18.4, -113.5, 3.5, "young"), ("Stevinus", -32.5, 54, 3.5, "young"),
    ("Anaxagoras", 73.4, -10, 3.5, "young"), ("Crookes", -10.3, -164.5, 3.5, "young"), ("Necho", -5, 123, 3.5, "young"), ("Vavilov", -0.8, -138, 3.5, "young"), ("Glushko", 8.4, -77.6, 3, "young"),
    ("Thales", 61.8, 50.3, 3, "young"), ("Zucchius", -61.4, -50.3, 3.5, "young"), ("Tsiolkovskiy", -21, 129, 4, "young"),
    ("Shackleton", -89.9, 0, 5, "pole"), ("Cabeus", -84.9, -35.5, 4, "pole"), ("Peary", 88.6, 33, 5, "pole"), ("Hermite", 86, -90, 4, "pole"),
    ("Clavius", -58.4, -14.4, 3, "land"), ("Grimaldi", -5.5, -68.3, 3, "land"), ("Landau", 41.6, -118, 3, "land"), ("Campbell", 45.3, 151.4, 3, "land"), ("Fermi", -19.3, 122.6, 3, "land"),
    ("Leibnitz", -38.3, 179.2, 3, "land"), ("Fabry", 42.9, 100.7, 3, "land"), ("Hausen", -65, -88, 3, "land"), ("Humboldt", -27, 81, 3, "land"), ("Petavius", -25, 60.4, 3, "land"), ("Langrenus", -8.9, 61, 2, "land"),
    ("Theophilus", -11.4, 26.4, 2, "land"), ("Ptolemaeus", -9.2, -1.8, 3, "land"), ("Maginus", -50, -6, 3, "land"), ("Schickard", -44.4, -54.6, 3, "land"), ("Janssen", -45.4, 40.3, 3, "land"),
    ("Stofler", -41, 6, 3, "land"), ("Endymion", 53.9, 57, 3, "land"), ("Posidonius", 31.8, 30, 2, "land"), ("Gauss", 35.7, 79, 3, "land"), ("Pythagoras", 63.5, -63, 3, "land"), ("Mach", 18.5, -149, 3, "land"),
    ("Galois", -14.2, -152, 3, "land"), ("Fowler", 42.3, -145, 3, "land"), ("Cockcroft", 31, -162.6, 3, "land"), ("Joliot", 25.8, 93, 3, "land"), ("Hilbert", -17.9, 108.2, 3, "land"), ("Pasteur", -11.9, 104.6, 3, "land"),
    ("Milne", -31.4, 112, 3, "land"), ("Szilard", 34, 105.7, 2, "land"), ("Cantor", 38.2, 118.6, 3, "land"), ("Nernst", 35.3, -94.8, 3, "land"), ("Lorentz", 32.6, -95.3, 4, "land"), ("Riccioli", -3, -74.6, 3, "land"),
    ("Byrgius", -24.7, -65.3, 3, "land"), ("Inghirami", -47.5, -68.8, 3, "land"), ("Werner", -28, 3.3, 3, "land"), ("Sacrobosco", -23.7, 16.7, 3, "land"), ("Piccolomini", -29.7, 32.2, 3, "land"), ("Hipparchus", -5.5, 4.8, 3, "land"),
    ("Mutus", -63.6, 30, 3, "land"), ("Boguslawsky", -72.9, 43.2, 3, "land"), ("Meton", 73.6, 18.8, 3, "land"), ("Schwarzschild", 70, 121, 4, "land"), ("Sommerfeld", 65.2, -162.4, 3, "land"), ("Compton", 55.3, 103.8, 3, "land"),
    ("Becquerel", 40.7, 129.7, 3, "land"), ("Chaplygin", -6.2, 150.3, 3, "land"), ("Keeler", -10.2, 161.9, 3, "land"), ("Icarus", -5.3, -173.2, 3, "land"), ("Daedalus", -5.9, 179.4, 3, "land"), ("Vening Meinesz", -0.3, 162.6, 2, "land"),
    ("Papaleksi", 10.2, 164, 3, "land"), ("Spencer Jones", 13.3, 165.6, 2, "land"), ("Freundlich", 25, 171, 3, "land"), ("Kovalevskaya", 30.8, -129.6, 3, "land"), ("Brouwer", -36.2, -126, 3, "land"), ("Blackett", -37.5, -116.1, 3, "land"),
    ("Gerasimovich", -22.9, -122.6, 3, "land"), ("Paschen", -13.5, -139.8, 3, "land"), ("Michelson", 7.2, -120.7, 2, "land"),
]
# Étoiles de métal, de glace et d'hécatite ; puis les familles de relief qui y vont (FMechaRelief::EKind : rides, hautes terres, rainure, escarpement, grand cratère, fossé, chaîne, dômes).
WEALTH = {"mare": ((3, 1, 1), (3, 1, 1), (3, 2, 1), (2, 1, 1)), "land": ((2, 1, 1), (1, 1, 1), (2, 1, 2), (1, 2, 1), (2, 2, 1)), "pole": ((1, 3, 1), (1, 3, 2)),
          "basin": ((2, 1, 2), (1, 2, 2), (2, 2, 2)), "young": ((1, 1, 3), (2, 1, 3))}
GROUND = {"mare": (0, 2, 5, 7), "land": (1, 3, 4, 6), "pole": (1, 4, 6), "basin": (1, 4, 5, 6), "young": (3, 4)}
KINDS = ("mare", "land", "pole", "basin", "young")


def family(number):
    """Comme FMechaRelief::KindOf."""
    return ((number * 2654435761 & 0xffffffff) >> 16) % 8


def unit(lat, lon):
    a, b = math.radians(lat), math.radians(lon)
    return math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def scaled(a):
    size = math.sqrt(dot(a, a))
    return a[0] / size, a[1] / size, a[2] / size


def cell(points, i, near):
    """Ses voisines, dans l'ordre du tour, et les coins de la parcelle : vue depuis son centre, la frontière avec chaque voisine est une droite."""
    c = points[i]
    u = scaled(cross((0, 0, 1) if abs(c[2]) < 0.9 else (1, 0, 0), c))
    v = cross(c, u)
    shape = [((-1.0, -1.0), None), ((1.0, -1.0), None), ((1.0, 1.0), None), ((-1.0, 1.0), None)]   # un coin, et la voisine d'après
    for j in near:
        n = points[j]
        # Les points plus près de c que de n : (c - n)·(c + x u + y v) > 0.
        a, b, d = -dot(n, u), -dot(n, v), 1.0 - dot(c, n)
        side = [a * p[0] + b * p[1] + d for p, _ in shape]
        if min(side) >= 0:
            continue
        out = []
        for k, (p, edge) in enumerate(shape):
            q, t, s = shape[(k + 1) % len(shape)][0], side[(k + 1) % len(shape)], side[k]
            if s >= 0:
                out.append((p, edge))
            if (s >= 0) != (t >= 0):
                w = s / (s - t)
                out.append(((p[0] + w * (q[0] - p[0]), p[1] + w * (q[1] - p[1])), j if s >= 0 else edge))
        shape = out
    corners = [scaled(tuple(c[k] + p[0] * u[k] + p[1] * v[k] for k in range(3))) for p, _ in shape]
    return [edge for _, edge in shape], corners


def neighbours(points):
    """Les quatorze points les plus proches de chacun, sans comparer tout à tout : par tranches de hauteur."""
    order = sorted(range(len(points)), key=lambda i: points[i][2])
    reach = 3.2 * math.sqrt(4 * math.pi / len(points))
    out = [None] * len(points)
    for at, i in enumerate(order):
        close = []
        for step in (-1, 1):
            k = at + step
            while 0 <= k < len(order) and abs(points[order[k]][2] - points[i][2]) < reach:
                close.append(order[k])
                k += step
        out[i] = sorted(close, key=lambda j: -dot(points[i], points[j]))[:14]
    return out


def survey(seed, count=PARCELS):
    """Dessine la Lune de ce nombre : centre, voisines, nom, sorte, étoiles et relief de chaque parcelle."""
    dice = random.Random(seed)
    points = []
    for i in range(count):
        z, a = 1 - 2 * (i + 0.5) / count, i * 2.399963229728653
        r = math.sqrt(1 - z * z)
        wild = 0.55 * math.sqrt(4 * math.pi / count)
        points.append(scaled((r * math.cos(a) + wild * dice.uniform(-1, 1), r * math.sin(a) + wild * dice.uniform(-1, 1), z + wild * dice.uniform(-1, 1))))
    for _ in range(3):
        # Chaque centre va au milieu de sa parcelle : des tailles voisines, sans motif régulier.
        close = neighbours(points)
        shapes = [cell(points, i, close[i])[1] for i in range(count)]
        points = [scaled(tuple(sum(p[k] for p in shape) for k in range(3))) for shape in shapes]
    close = neighbours(points)
    sites = [(name, unit(lat, lon), radius, kind) for name, lat, lon, radius, kind in PLACES]
    out, tally = [], {}
    for i, p in enumerate(points):
        lat, lon = math.degrees(math.asin(p[2])), math.degrees(math.atan2(p[1], p[0]))
        reach = [(math.degrees(math.acos(max(-1.0, min(1.0, dot(p, at))))) - radius, name, kind) for name, at, radius, kind in sites]
        inside = [each for each in reach if each[0] < dice.uniform(-1.0, 1.5)]
        # Un jeune cratère se voit même au milieu d'une mer.
        kind = next((k for k in ("young", "pole", "mare", "basin") if any(each[2] == k for each in inside)), "pole" if abs(lat) > 80 else "land")
        name = min((each for each in inside if each[2] == kind), default=min(each for each in reach if each[2] not in ("mare", "pole")))[1]
        stars = list(dice.choice(WEALTH[kind]))
        if kind == "land" and abs(lon) > 90 and dice.random() < 0.3:
            stars[2] = min(stars[2] + 1, 3)
        number = next(n for n in iter(lambda: dice.randrange(1, 900000), None) if family(n) in GROUND[kind])
        tally[name] = tally.get(name, 0) + 1
        near = [j for j in cell(points, i, close[i])[0] if j is not None]
        total = sum(stars)
        out.append(dict(id=i, lat=round(lat, 2), lon=round(lon, 2), kind=kind, name=f"{name} {tally[name]}", stars=stars, relief=number, near=near, level=3 if stars[2] == 3 else 2 if stars[2] == 2 or total > 5 else 1))
    # Voisines l'une de l'autre, toujours dans les deux sens.
    for each in out:
        each["near"] = [j for j in each["near"] if each["id"] in out[j]["near"]]
    return out


class No(Exception):
    """Un refus, avec sa raison en un mot."""


def edition(said):
    """Un numéro d'édition venu d'ailleurs ; 1, la première, s'il manque ou ne veut rien dire."""
    return said if type(said) is int and 1 <= said <= 9999 else 1


def written(plan):
    """L'édition du jeu qui a écrit cette base."""
    try:
        return edition(json.loads(plan).get("e"))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return 1


class Moon:
    """Le registre. clock : l'heure, que les essais font avancer."""

    def __init__(self, path, name="Lune", clock=time.time, seed=None, quick=QUICK):
        self.quick = quick
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.clock = clock
        self.db.executescript("""
            PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS players(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, camp INTEGER, tint INTEGER, key BLOB, home INTEGER, m REAL, i REAL, h REAL, sent REAL DEFAULT 0, born REAL, seen REAL);
            CREATE TABLE IF NOT EXISTS parcels(id INTEGER PRIMARY KEY, lat REAL, lon REAL, kind TEXT, name TEXT, near TEXT, relief INTEGER, m INTEGER, i INTEGER, h INTEGER, level INTEGER,
                owner INTEGER, home INTEGER DEFAULT 0, since REAL, truce REAL DEFAULT 0, wells TEXT DEFAULT '[0,0,0]', reaped REAL DEFAULT 0, plan TEXT);
            CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY, player INTEGER, parcel INTEGER, kind TEXT, start REAL, m REAL, i REAL, h REAL, holder INTEGER);
            CREATE TABLE IF NOT EXISTS bars(player INTEGER, parcel INTEGER, until REAL, PRIMARY KEY(player, parcel));
            CREATE INDEX IF NOT EXISTS owners ON parcels(owner);""")
        if not self.db.execute("SELECT COUNT(*) FROM parcels").fetchone()[0]:
            seed = seed if seed is not None else secrets.randbelow(1 << 31)
            self.db.execute("BEGIN")
            self.db.executemany("INSERT INTO parcels(id, lat, lon, kind, name, near, relief, m, i, h, level) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(p["id"], p["lat"], p["lon"], p["kind"], p["name"], json.dumps(p["near"]), p["relief"], *p["stars"], p["level"]) for p in survey(seed)])
            self.db.executemany("INSERT OR REPLACE INTO facts VALUES(?, ?)", [("seed", str(seed)), ("name", name)])
            self.db.execute("COMMIT")
        self.name = self.db.execute("SELECT value FROM facts WHERE key='name'").fetchone()[0]
        self.near = {row["id"]: json.loads(row["near"]) for row in self.db.execute("SELECT id, near FROM parcels")}

    # Ce que l'on montre.

    def cells(self):
        """La carte, qui ne change jamais : numéro, latitude et longitude en centièmes, sorte, étoiles, nom, voisines dans l'ordre du tour."""
        return [[r["id"], round(100 * r["lat"]), round(100 * r["lon"]), KINDS.index(r["kind"]), r["m"], r["i"], r["h"], r["name"], self.near[r["id"]]] for r in self.db.execute("SELECT * FROM parcels ORDER BY id")]

    def state(self, only=None):
        """Ce qui change : numéro, qui la tient (0 : personne), concession, niveau de l'ordinateur, secondes de trêve, assaut en cours, puits."""
        now = self.clock()
        fought = {r[0] for r in self.db.execute("SELECT parcel FROM tickets WHERE kind='attack' AND start>?", (now - VALID,))}
        rows = self.db.execute("SELECT * FROM parcels ORDER BY id") if only is None else [self.parcel(p) for p in only]
        return [[r["id"], r["owner"] or 0, r["home"], r["level"], max(int(r["truce"] - now), 0), int(r["id"] in fought), json.loads(r["wells"])] for r in rows]

    def players(self, only=None):
        """Numéro, nom, camp, teinte, parcelles, hécatite envoyée sur Terre."""
        return [list(r) for r in self.db.execute("SELECT p.id, p.name, p.camp, p.tint, (SELECT COUNT(*) FROM parcels WHERE owner=p.id), ROUND(p.sent, 1) FROM players p" + ("" if only is None else " WHERE p.id=%d" % only))]

    def parcel(self, number):
        row = self.db.execute("SELECT * FROM parcels WHERE id=?", (number,)).fetchone() if isinstance(number, int) and not isinstance(number, bool) else None
        if not row:
            raise No("unknown")
        return row

    def me(self, player):
        self.reap(player)
        r = self.db.execute("SELECT * FROM players WHERE id=?", (player,)).fetchone()
        bars = {str(b["parcel"]): int(b["until"] - self.clock()) for b in self.db.execute("SELECT * FROM bars WHERE player=? AND until>?", (player, self.clock()))}
        return dict(id=r["id"], name=r["name"], camp=r["camp"], tint=r["tint"], home=r["home"], stock=[round(r[k], 1) for k in "mih"], rate=self.rate(player), sent=round(r["sent"], 1), bars=bars)

    # Arriver et revenir.

    def spot(self):
        """Une concession : assez de métal, de la place autour, et des voisins à portée, sans quoi personne ne se rencontrerait."""
        homes = [r[0] for r in self.db.execute("SELECT id FROM parcels WHERE home=1")]
        if len(homes) >= HOMES:
            raise No("full")
        steps, edge = {h: 0 for h in homes}, list(homes)
        while edge:
            edge = [j for i in edge for j in self.near[i] if steps.setdefault(j, steps[i] + 1) == steps[i] + 1 and j not in homes]
            edge = list(dict.fromkeys(edge))
            if len(steps) >= len(self.near):
                break
        best = []
        for r in self.db.execute("SELECT * FROM parcels WHERE owner IS NULL AND m>=2 AND kind IN ('mare','land')"):
            away = steps.get(r["id"], 99)
            free = sum(self.parcel(j)["owner"] is None for j in self.near[r["id"]])
            if away >= 2 and free >= 3:
                # La première de la Lune : face visible, loin du bord. Les suivantes : à trois ou quatre parcelles d'une autre.
                best.append(((away < 3, away) if homes else (r["kind"] != "mare", abs(r["lat"]) + abs(r["lon"])), -free, r["id"]))
        if not best:
            raise No("full")
        return min(best)[2]

    def join(self, name, camp, tint, key):
        name = re.sub(r"\s+", " ", "".join(c for c in str(name) if c.isprintable())).strip()[:NAME]
        if len(name) < 2:
            raise No("name")
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise No("proof")
        if self.db.execute("SELECT 1 FROM players WHERE name=?", (name,)).fetchone():
            raise No("taken")
        home, now = self.spot(), self.clock()
        player = self.db.execute("INSERT INTO players(name, camp, tint, key, home, m, i, h, born, seen) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, int(camp == 1), min(max(int(tint), 0), 5), bytes.fromhex(key), home, *START, now, now)).lastrowid
        self.db.execute("UPDATE parcels SET owner=?, home=1, since=?, reaped=? WHERE id=?", (player, now, now, home))
        # Ses premières conquêtes sont à sa portée : rien au-delà de Normale contre sa concession, rien au-delà de Difficile au second rang.
        first = [j for j in self.near[home] if self.parcel(j)["owner"] is None]
        for j in first:
            self.db.execute("UPDATE parcels SET level=MIN(level, 1) WHERE id=?", (j,))
        for j in {k for i in first for k in self.near[i]} - {home}:
            self.db.execute("UPDATE parcels SET level=MIN(level, 2) WHERE id=? AND owner IS NULL", (j,))
        return player

    def prove(self, player, nonce, proof):
        row = self.db.execute("SELECT key FROM players WHERE id=?", (player,)).fetchone() if isinstance(player, int) else None
        good = hmac.new(row["key"] if row else b"personne", nonce, hashlib.sha1).hexdigest()
        if not row or not isinstance(proof, str) or not hmac.compare_digest(good.encode(), proof.encode("utf-8", "replace")):
            raise No("proof")
        self.db.execute("UPDATE players SET seen=? WHERE id=?", (self.clock(), player))
        return player

    # Produire.

    def rate(self, player):
        """Tonnes par heure de toutes ses parcelles."""
        out = [0.0] * ORES
        for r in self.db.execute("SELECT * FROM parcels WHERE owner=?", (player,)):
            for k, each in enumerate(self.yields(r)):
                out[k] += each
        return [round(each, 1) for each in out]

    @staticmethod
    def yields(r):
        """Une concession rend la moitié, et jamais plus d'une étoile d'hécatite : pour s'enrichir, il faut sortir."""
        wells = json.loads(r["wells"])
        stars = (r["m"], r["i"], min(r["h"], 1) if r["home"] else r["h"])
        return [RATE[k] * stars[k] * min(wells[k], WELLS) * (0.5 if r["home"] else 1.0) for k in range(ORES)]

    def reap(self, player):
        now, more = self.clock(), [0.0] * ORES
        for r in self.db.execute("SELECT * FROM parcels WHERE owner=?", (player,)).fetchall():
            hours = min(max(now - r["reaped"], 0.0), KEEPS) / 3600
            for k, each in enumerate(self.yields(r)):
                more[k] += each * hours
            self.db.execute("UPDATE parcels SET reaped=? WHERE id=?", (now, r["id"]))
        self.db.execute("UPDATE players SET m=m+?, i=i+?, h=h+? WHERE id=?", (*more, player))

    def lend(self, player, want, free):
        """Ce qu'il emporte de sa réserve, sans dépasser ce qu'une base contient ; free : la dotation ordinaire, qui ne coûte rien."""
        self.reap(player)
        r = self.db.execute("SELECT m, i, h FROM players WHERE id=?", (player,)).fetchone()
        want = want if isinstance(want, list) and len(want) == ORES and all(isinstance(w, (int, float)) and math.isfinite(w) for w in want) else [0, 0, 0]
        lent = [max(0.0, min(float(want[k]), r[k], LOAD - free[k])) for k in range(ORES)]
        self.db.execute("UPDATE players SET m=m-?, i=i-?, h=h-? WHERE id=?", (*lent, player))
        return lent

    # Aller quelque part, et en revenir.

    def drop(self, player):
        """Un billet resté ouvert, jeu quitté ou planté : ce qu'il avait emporté lui revient, et rien n'a changé."""
        for t in self.db.execute("SELECT * FROM tickets WHERE player=?", (player,)).fetchall():
            self.db.execute("UPDATE players SET m=m+?, i=i+?, h=h+? WHERE id=?", (t["m"], t["i"], t["h"], player))
            self.db.execute("DELETE FROM tickets WHERE id=?", (t["id"],))

    def open(self, player, parcel, kind, lent):
        ticket = secrets.token_hex(12)
        self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?)", (ticket, player, parcel["id"], kind, self.clock(), *lent, parcel["owner"]))
        return ticket

    def enter(self, player, number, take, knows=1):
        """knows : l'édition de son jeu."""
        r = self.parcel(number)
        if r["owner"] != player:
            raise No("not yours")
        if written(r["plan"]) > knows:
            raise No("old")
        self.drop(player)
        lent = self.lend(player, take, (0, 0, 0))
        return dict(ticket=self.open(player, r, "visit", lent), parcel=number, relief=r["relief"], plan=r["plan"], stock=lent)

    def attack(self, player, number, take, knows=1):
        r, now = self.parcel(number), self.clock()
        if r["owner"] == player:
            raise No("yours")
        if r["home"]:
            raise No("home")
        if r["truce"] > now:
            raise No("truce")
        if not any(self.parcel(j)["owner"] == player for j in self.near[number]):
            raise No("far")
        if self.db.execute("SELECT 1 FROM bars WHERE player=? AND parcel=? AND until>?", (player, number, now)).fetchone():
            raise No("barred")
        if self.db.execute("SELECT 1 FROM tickets WHERE parcel=? AND kind='attack' AND player<>? AND start>?", (number, player, now - VALID)).fetchone():
            raise No("busy")
        if r["owner"] and min(written(r["plan"]), EDITION) > knows:
            raise No("old")
        self.drop(player)
        lent = self.lend(player, take, START)
        holder = self.db.execute("SELECT name, camp, tint FROM players WHERE id=?", (r["owner"],)).fetchone() if r["owner"] else None
        mine = self.db.execute("SELECT camp FROM players WHERE id=?", (player,)).fetchone()["camp"]
        return dict(ticket=self.open(player, r, "attack", lent), parcel=number, relief=r["relief"], plan=r["plan"] if holder else None, level=2 if holder else r["level"],
            camp=holder["camp"] if holder else 1 - mine, tint=holder["tint"] if holder else 0, holder=holder["name"] if holder else "", stock=[START[k] + lent[k] for k in range(ORES)])

    def close(self, player, ticket, kind):
        t = self.db.execute("SELECT * FROM tickets WHERE id=? AND player=?", (str(ticket), player)).fetchone()
        if not t or t["kind"] != kind or self.clock() - t["start"] > VALID:
            raise No("ticket")
        return t

    def count(self, t, stock, sent):
        """Ce qu'il rapporte : jamais plus que ce qu'il a emporté et pu extraire en ce temps-là."""
        minutes = (self.clock() - t["start"]) / 60
        base = [t[k] + (START[n] if t["kind"] == "attack" else 0) for n, k in enumerate("mih")]
        stock = stock if isinstance(stock, list) and len(stock) == ORES and all(isinstance(s, (int, float)) and math.isfinite(s) for s in stock) else [0, 0, 0]
        back = [max(0.0, min(float(stock[k]), base[k] + DIG * minutes, LOAD * 2)) for k in range(ORES)]
        sent = max(0.0, min(float(sent), 10.0 * minutes / 2)) if isinstance(sent, (int, float)) and math.isfinite(sent) else 0.0
        return back, sent

    def refund(self, player, t, stock, sent):
        back, sent = self.count(t, stock, sent)
        self.db.execute("UPDATE players SET m=m+?, i=i+?, h=h+?, sent=sent+? WHERE id=?", (*back, sent, player))
        self.db.execute("DELETE FROM tickets WHERE id=?", (t["id"],))

    def keep(self, number, plan):
        """Garde la base telle qu'il l'a laissée, et compte ses puits."""
        if not isinstance(plan, str) or len(plan.encode()) > PLAN:
            raise No("plan")
        try:
            wells = json.loads(plan)["wells"]
            wells = [min(max(int(w), 0), 9) for w in wells][:ORES]
            assert len(wells) == ORES
        except (ValueError, KeyError, TypeError, AssertionError, RecursionError):
            raise No("plan") from None
        self.db.execute("UPDATE parcels SET plan=?, wells=?, reaped=? WHERE id=?", (plan, json.dumps(wells), self.clock(), number))

    def leave(self, player, ticket, plan, stock, sent):
        t = self.close(player, ticket, "visit")
        if self.parcel(t["parcel"])["owner"] != player:
            # Elle a changé de main pendant la visite : il ne récupère que ce qu'il avait emporté.
            self.drop(player)
            raise No("not yours")
        self.reap(player)
        self.keep(t["parcel"], plan)
        self.refund(player, t, stock, sent)
        return t["parcel"]

    def save(self, player, ticket, plan, stock, sent):
        """En pleine visite : la base est notée telle quelle, et le billet repart de là. Ce qu'il porte encore est ce qui lui reviendrait si le jeu s'arrêtait net."""
        t = self.close(player, ticket, "visit")
        if self.parcel(t["parcel"])["owner"] != player:
            raise No("not yours")
        self.reap(player)
        self.keep(t["parcel"], plan)
        back, sent = self.count(t, stock, sent)
        self.db.execute("UPDATE tickets SET start=?, m=?, i=?, h=? WHERE id=?", (self.clock(), *back, t["id"]))
        self.db.execute("UPDATE players SET sent=sent+? WHERE id=?", (sent, player))

    def finish(self, player, ticket, won, plan, stock, sent):
        t, now = self.close(player, ticket, "attack"), self.clock()
        r = self.parcel(t["parcel"])
        if won and (now - t["start"] < self.quick or r["owner"] != t["holder"]):
            self.drop(player)
            raise No("ticket")
        if won:
            if t["holder"]:
                self.reap(t["holder"])
            self.keep(t["parcel"], plan)
            self.db.execute("UPDATE parcels SET owner=?, since=?, truce=? WHERE id=?", (player, now, now + TRUCE, t["parcel"]))
            self.refund(player, t, stock, sent)
        else:
            # Une expédition perdue ne rapporte rien, et ne rend rien.
            self.db.execute("INSERT OR REPLACE INTO bars VALUES(?,?,?)", (player, t["parcel"], now + BARRED))
            self.db.execute("DELETE FROM tickets WHERE id=?", (t["id"],))
        return t["parcel"], t["holder"]


class Desk:
    """Ceux qui regardent la Lune en ce moment, et ce qu'on leur répond."""

    def __init__(self, moon, others=()):
        self.moon, self.here, self.others = moon, {}, list(others)   # here, liaison : numéro du joueur, 0 tant qu'il n'a rien prouvé ; others : les autres Lunes à montrer

    def post(self, line, number, **words):
        line.send(b"M", number, json.dumps(words, ensure_ascii=False, separators=(",", ":")).encode())

    def spread(self, parcels, players=()):
        """Une nouvelle pour tous."""
        state, known = self.moon.state(parcels), [each for p in players if p for each in self.moon.players(p)]
        for line, who in self.here.items():
            if who:
                self.post(line, 0, state=state, players=known)

    async def sit(self, line, number, body):
        self.here[line], line.edition = 0, 1
        nonce = secrets.token_bytes(20)
        try:
            while True:
                try:
                    words = json.loads(body)
                    if not isinstance(words, dict):
                        raise ValueError("pas une demande")
                    self.answer(line, number, words, nonce)
                except No as why:
                    self.post(line, number, no=str(why))
                letter, number, body = await line.read()
                while letter == b"D":   # « je suis là »
                    letter, number, body = await line.read()
                if letter != b"M":
                    raise ValueError("lettre inattendue")
        finally:
            del self.here[line]

    def answer(self, line, number, words, nonce):
        moon, what, who = self.moon, words.get("do"), self.here[line]
        if what == "hello":
            line.edition = edition(words.get("edition"))
            count = moon.db.execute("SELECT COUNT(*) FROM players").fetchone()[0]
            self.post(line, number, nonce=nonce.hex(), moon=dict(name=moon.name, parcels=len(moon.near), players=count, room=max(HOMES - count, 0)), others=self.others)
        elif what in ("join", "prove") and not who:
            try:
                who = moon.join(words.get("name", ""), words.get("camp"), words.get("tint", 0), words.get("key")) if what == "join" else moon.prove(words.get("id"), nonce, words.get("proof"))
            except (TypeError, ValueError):
                raise No("name") from None
            self.here[line] = who
            line.patience = 90.0   # il dit qu'il est là toutes les trente secondes
            self.post(line, number, me=moon.me(who))
            if what == "join":
                home = moon.me(who)["home"]
                self.spread([home] + moon.near[home], [who])
        elif not who:
            raise No("proof")
        elif what == "map":
            cells = moon.cells()
            for k in range(0, len(cells), 200):
                self.post(line, number, cells=cells[k:k + 200])
            self.post(line, number, state=moon.state(), players=moon.players(), me=moon.me(who))
        elif what == "me":
            self.post(line, number, me=moon.me(who))
        elif what == "enter":
            self.post(line, number, go=moon.enter(who, words.get("parcel"), words.get("take"), line.edition), me=moon.me(who))
        elif what == "attack":
            go = moon.attack(who, words.get("parcel"), words.get("take"), line.edition)
            self.post(line, number, go=go, me=moon.me(who))
            self.spread([go["parcel"]])
            holder, mine = moon.parcel(go["parcel"])["owner"], moon.players(who)[0][1]
            for each, player in self.here.items():
                if holder and player == holder:
                    self.post(each, 0, alert=go["parcel"], by=mine)
        elif what == "leave":
            parcel = moon.leave(who, words.get("ticket"), words.get("plan"), words.get("stock"), words.get("sent", 0))
            self.post(line, number, done=parcel, me=moon.me(who))
            self.spread([parcel], [who])
        elif what == "save":
            moon.save(who, words.get("ticket"), words.get("plan"), words.get("stock"), words.get("sent", 0))
            self.post(line, number, me=moon.me(who))
        elif what in ("won", "lost"):
            parcel, holder = moon.finish(who, words.get("ticket"), what == "won", words.get("plan"), words.get("stock"), words.get("sent", 0))
            self.post(line, number, done=parcel, me=moon.me(who))
            self.spread([parcel], [who, holder])
        else:
            raise No("unknown")
