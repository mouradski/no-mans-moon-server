#!/usr/bin/env python3
"""Essaie la Lune partagée (lune.py) : la carte, les règles, la production, puis de vrais échanges avec un serveur lancé ici. Doit finir par « LUNE BONNE » (dix secondes).

    python3 essai_lune.py                    tout, sur ce Mac
    python3 essai_lune.py <adresse[:port]>   regarde seulement si un serveur en place tient une Lune ; n'y inscrit personne
"""
import asyncio
import hashlib
import hmac
import json
import pathlib
import secrets
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lune
from essai_serveur import pack, Player

bad = 0


def say(what, good, note=""):
    global bad
    bad += not good
    print(("bon    " if good else "ECHEC  ") + what + (f" : {note}" if note != "" else ""), flush=True)


def refused(why, call, *args):
    try:
        call(*args)
    except lune.No as no:
        return str(no) == why
    return False


PLAN = json.dumps({"wells": [2, 1, 0], "units": []})


def rules(folder):
    now = [1_000_000.0]
    moon = lune.Moon(str(folder / "regles.sqlite"), clock=lambda: now[0], seed=7)
    near = moon.near
    say("mille parcelles, chacune entourée", len(near) == 1000 and min(map(len, near.values())) >= 3, f"{min(map(len, near.values()))} à {max(map(len, near.values()))} voisines")
    say("le voisinage vaut dans les deux sens", all(i in near[j] for i in near for j in near[i]))
    seen, edge = {0}, [0]
    while edge:
        edge = [j for i in edge for j in near[i] if j not in seen and not seen.add(j)]
    say("on peut aller partout de proche en proche", len(seen) == 1000)
    say("la même Lune pour le même nombre", [p["name"] for p in lune.survey(7)] == [r["name"] for r in moon.db.execute("SELECT name FROM parcels ORDER BY id")])
    kinds = {r["id"]: r for r in moon.db.execute("SELECT * FROM parcels")}
    say("le relief va avec le lieu", all(lune.family(r["relief"]) in lune.GROUND[r["kind"]] for r in kinds.values()))
    say("Tycho porte de l'hécatite, les pôles de la glace", any(r["name"].startswith("Tycho") and r["h"] == 3 for r in kinds.values()) and all(r["i"] == 3 for r in kinds.values() if r["kind"] == "pole"))

    ana, bob = moon.join("Ana", 0, 1, "aa" * 32), moon.join("  Bob\n ", 1, 2, "bb" * 32)
    mine, his = moon.me(ana), moon.me(bob)
    say("chacun reçoit sa concession", mine["home"] != his["home"] and kinds[mine["home"]]["m"] >= 2 and his["name"] == "Bob", f"{kinds[mine['home']]['name']} et {kinds[his['home']]['name']}")
    say("un nom déjà pris est refusé, à la casse près", refused("taken", moon.join, "ana", 0, 0, "cc" * 32))
    say("un nom vide aussi, et une clé fausse", refused("name", moon.join, " \t", 0, 0, "cc" * 32) and refused("proof", moon.join, "Cy", 0, 0, "zz"))
    nonce = b"n" * 20
    say("le retour se prouve", moon.prove(ana, nonce, hmac.new(bytes.fromhex("aa" * 32), nonce, hashlib.sha1).hexdigest()) == ana)
    say("une fausse preuve est refusée", refused("proof", moon.prove, ana, nonce, "0" * 40) and refused("proof", moon.prove, 99, nonce, "é") and refused("proof", moon.prove, None, nonce, None))

    # Bâtir chez soi, puis produire.
    go = moon.enter(ana, mine["home"], [200, 50, 10])
    left = moon.me(ana)["stock"]
    say("on emporte de sa réserve", go["stock"] == [200, 50, 10] and left == [40, 20, 10])
    now[0] += 600
    moon.leave(ana, go["ticket"], PLAN, [150, 30, 10], 0)
    say("on y rapporte ce qui reste", moon.me(ana)["stock"] == [190, 50, 20])
    home = kinds[mine["home"]]
    want = [round(20 * home["m"] * 2 * 0.5, 1), round(10 * home["i"] * 0.5, 1), 0.0]
    say("la concession produit, à moitié", moon.me(ana)["rate"] == want, want)
    now[0] += 3600
    say("une heure passe, la réserve monte", moon.me(ana)["stock"] == [190 + want[0], 50 + want[1], 20])
    before = moon.me(ana)["stock"][0]
    now[0] += 10 * 24 * 3600
    say("dix jours d'absence n'en rapportent qu'un", abs(moon.me(ana)["stock"][0] - before - 24 * want[0]) < 0.2)
    go = moon.enter(ana, mine["home"], [100, 0, 0])
    now[0] += 60
    before = moon.me(ana)["stock"][0]
    moon.leave(ana, go["ticket"], PLAN, [1e9, float(5), -3], 1e9)
    gain = moon.me(ana)["stock"][0] - before
    say("on ne rapporte pas l'impossible", gain < 100 + lune.DIG + 2 and moon.me(ana)["sent"] <= 5, round(gain))
    go = moon.enter(ana, mine["home"], [100, 0, 0])
    have = moon.me(ana)["stock"][0]
    now[0] += 60
    moon.save(ana, go["ticket"], json.dumps({"wells": [3, 0, 0]}), [20, 0, 0], 0)
    moon.enter(ana, mine["home"], None)
    say("base notée en pleine visite, puis jeu planté : elle y est, et rien ne compte deux fois", moon.parcel(mine["home"])["wells"] == "[3, 0, 0]" and 19 < moon.me(ana)["stock"][0] - have < 23)
    say("un billet ne sert qu'une fois", refused("ticket", moon.leave, ana, go["ticket"], PLAN, [0, 0, 0], 0))

    # Conquérir.
    target = next(j for j in near[mine["home"]] if kinds[j]["owner"] is None and not moon.parcel(j)["owner"])
    afar = next(r["id"] for r in moon.db.execute("SELECT id FROM parcels WHERE owner IS NULL") if not any(moon.parcel(j)["owner"] == ana for j in near[r["id"]]))
    say("on n'attaque que ce qui touche", refused("far", moon.attack, ana, afar, None))
    say("jamais une concession, ni la sienne", refused("home", moon.attack, ana, his["home"], None) and refused("yours", moon.attack, ana, mine["home"], None))
    say("ni une parcelle qui n'existe pas", all(refused("unknown", moon.attack, ana, p, None) for p in (-1, 1000, "3", None, True, 2.5)))
    go = moon.attack(ana, target, [1000, "x", 0])
    say("une expédition part avec la dotation", go["stock"] == [240, 70, 20] and go["level"] == 1 and go["camp"] == 1)
    now[0] += 30
    say("pas de victoire en trente secondes", refused("ticket", moon.finish, ana, go["ticket"], True, PLAN, [0, 0, 0], 0) and moon.parcel(target)["owner"] is None)
    go = moon.attack(ana, target, [60, 0, 0])
    now[0] += 900
    say("une base illisible est refusée", all(refused("plan", moon.finish, ana, go["ticket"], True, p, [0, 0, 0], 0) for p in (None, "", "[]", "{}", '{"wells":[1]}', '{"wells":["a",1,2]}', "x" * 99999, "[" * 40000)))
    moon.finish(ana, go["ticket"], True, PLAN, [30, 0, 0], 20)
    say("gagnée : elle change de main, avec une trêve", moon.parcel(target)["owner"] == ana and moon.state([target])[0][4] > 11 * 3600 and moon.players(ana)[0][4:] == [2, 25.0])
    say("trop tôt pour la reprendre", refused("truce", moon.attack, bob, target, None))
    now[0] += lune.TRUCE + 1
    link = next(j for j in near[target] if j not in near[mine["home"]] and j != mine["home"] and not moon.parcel(j)["home"])
    moon.db.execute("UPDATE parcels SET owner=? WHERE id=?", (bob, link))
    go = moon.attack(bob, target, None)
    say("un autre joueur l'attaque : il trouve la base d'Ana", go["plan"] == PLAN and go["holder"] == "Ana" and go["level"] == 2 and go["camp"] == 0)
    now[0] += 300
    moon.finish(bob, go["ticket"], False, None, None, None)
    say("perdu : deux heures avant de revenir", refused("barred", moon.attack, bob, target, None) and moon.parcel(target)["owner"] == ana)
    now[0] += lune.BARRED + 1
    go = moon.attack(bob, target, None)
    now[0] += 300
    moon.finish(bob, go["ticket"], True, PLAN, [0, 0, 0], 20)
    say("gagné : elle passe à Bob", moon.parcel(target)["owner"] == bob and moon.players(ana)[0][4] == 1)
    go = moon.enter(bob, his["home"], [100, 0, 0])
    now[0] += 60
    have = moon.me(bob)["stock"][0]
    go = moon.enter(bob, his["home"], [0, 0, 0])
    say("jeu planté en visite : rien n'est perdu", moon.me(bob)["stock"][0] >= have + 100)

    # Deux éditions du jeu sur la même Lune : une base récente ne s'ouvre pas avec un jeu ancien, qui en effacerait ce qu'il ne connaît pas.
    newer, home = json.dumps({"v": 1, "e": 2, "wells": [1, 0, 0]}), his["home"]
    say("une base sans numéro, ou au numéro absurde, compte comme la première", [lune.written(p) for p in (None, "", "[]", PLAN, '{"e":"9"}', '{"e":true}', '{"e":-4}', '{"e":1e9}', newer)] == [1] * 8 + [2])
    go = moon.enter(bob, home, None, 2)
    moon.leave(bob, go["ticket"], newer, [0, 0, 0], 0)
    have = moon.me(bob)["stock"]
    say("jeu ancien, base récente : refusé, sans rien prendre ni effacer", refused("old", moon.enter, bob, home, [50, 0, 0]) and moon.me(bob)["stock"] == have and moon.parcel(home)["plan"] == newer)
    say("le jeu à jour y entre, et un plus récent aussi", all(moon.enter(bob, home, None, k)["plan"] == newer for k in (2, 3)))
    now[0] += lune.TRUCE + lune.BARRED + 1
    moon.db.execute("UPDATE parcels SET plan=? WHERE id=?", (newer, target))
    moon.drop(bob)
    known, lune.EDITION = lune.EDITION, 2
    say("un jeu ancien n'attaque pas une base récente", refused("old", moon.attack, ana, target, [50, 0, 0]) and not moon.db.execute("SELECT 1 FROM tickets WHERE player=?", (ana,)).fetchone())
    moon.db.execute("UPDATE parcels SET plan=? WHERE id=?", (newer.replace('"e": 2', '"e": 999'), target))
    say("mentir sur son numéro ne rend pas imprenable", moon.attack(ana, target, None, 2)["holder"] == "Bob")
    lune.EDITION = known
    moon.drop(ana)

    # Le plein de joueurs.
    count = 2
    try:
        while True:
            count += 1
            moon.join(f"joueur {count}", count % 2, 0, secrets.token_hex(32))
    except lune.No as no:
        homes = [r[0] for r in moon.db.execute("SELECT id FROM parcels WHERE home=1")]
        say("la Lune se remplit, et jamais deux concessions côte à côte", str(no) == "full" and count > 120 and not any(j in homes for h in homes for j in near[h]), f"{count - 1} joueurs")
    again = lune.Moon(str(folder / "regles.sqlite"), clock=lambda: now[0])
    say("le fichier relu dit la même chose", again.state() == moon.state() and again.players() == moon.players())


class Guest(Player):
    """Un jeu qui parle à la Lune. says : ce qu'il ajoute à son bonjour ; les jeux d'avant la 0.9.14 n'y disaient pas leur édition."""

    def __init__(self, **says):
        super().__init__()
        self.says = says

    async def reach(self, door):
        self.r, self.w = await asyncio.wait_for(asyncio.open_connection(*door), 8)
        self.n = 0
        return await self.ask(do="hello", **self.says)

    async def ask(self, **words):
        self.n += 1
        self.w.write(pack("M", self.n, json.dumps(words).encode()))
        while True:
            got = await self.hear()
            if got is None or got[0] != "M":
                return got
            if got[1] == self.n:
                return json.loads(got[2])
            self.news = json.loads(got[2])


async def wire(folder):
    door = ("127.0.0.1", 7793)
    run = lambda *more: subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "serveur.py"), "--adresse", door[0], "--port", str(door[1]), *more], stdout=subprocess.DEVNULL)
    server = run("--lune", str(folder / "fil.sqlite"), "--nom", "Essai", "--autres-lunes", "lune.exemple:7788")
    try:
        for _ in range(60):
            await asyncio.sleep(0.1)
            try:
                (await asyncio.open_connection(*door))[1].close()
                break
            except OSError:
                pass
        ana, bob = Guest(), Guest()
        hello = await ana.reach(door)
        say("le serveur présente sa Lune, et les autres qu'il connaît", hello["moon"] == {"name": "Essai", "parcels": 1000, "players": 0, "room": lune.HOMES} and hello["others"] == ["lune.exemple:7788"])
        say("sans se présenter, on ne voit rien", (await ana.ask(do="map")) == {"no": "proof"})
        me = (await ana.ask(do="join", name="Ana", camp=0, tint=1, key="ab" * 32))["me"]
        cells = []
        while True:
            got = await ana.ask(do="map") if not cells else json.loads((await ana.hear())[2])
            if "cells" not in got:
                break
            cells += got["cells"]
        say("la carte arrive entière", len(cells) == 1000 and len(got["state"]) == 1000 and got["players"][0][1] == "Ana")
        await bob.reach(door)
        his = (await bob.ask(do="join", name="Bob", camp=1, tint=2, key="cd" * 32))["me"]
        news = json.loads((await ana.hear())[2])
        say("Ana apprend l'arrivée de Bob", news["players"][0][1] == "Bob" and any(p[0] == his["home"] and p[1] == his["id"] for p in news["state"]))
        target = next(j for j in cells[me["home"]][8] if j not in cells[his["home"]][8])
        go = (await ana.ask(do="attack", parcel=target))["go"]
        news = json.loads((await bob.hear())[2])
        while len(news["state"]) > 1:   # celle de sa propre arrivée
            news = json.loads((await bob.hear())[2])
        say("Bob voit l'assaut", news["state"][0][0] == target and news["state"][0][5] == 1)
        say("une demande absurde ne fait que refuser", [(await ana.ask(do=w))["no"] for w in ("danse", None)] == ["unknown"] * 2 and "no" in await ana.ask(do="won", ticket=[1], plan=3))
        ana.quit()
        back = Guest()
        nonce = bytes.fromhex((await back.reach(door))["nonce"])
        again = await back.ask(do="prove", id=me["id"], proof=hmac.new(bytes.fromhex("ab" * 32), nonce, hashlib.sha1).hexdigest())
        say("Ana revient avec sa clé", again["me"]["home"] == me["home"])
        thief = Guest()
        await thief.reach(door)
        say("sans la clé, personne n'est Ana", (await thief.ask(do="prove", id=me["id"], proof="0" * 40)) == {"no": "proof"})
        ticket = (await back.ask(do="enter", parcel=me["home"], take=None))["go"]["ticket"]
        await back.ask(do="leave", ticket=ticket, plan='{"v":1,"e":7,"wells":[0,0,0]}', stock=[0, 0, 0], sent=0)
        fresh = {}
        for says in (dict(), dict(edition=6), dict(edition="7"), dict(edition=7)):
            late = Guest(**says)
            nonce = bytes.fromhex((await late.reach(door))["nonce"])
            await late.ask(do="prove", id=me["id"], proof=hmac.new(bytes.fromhex("ab" * 32), nonce, hashlib.sha1).hexdigest())
            got = await late.ask(do="enter", parcel=me["home"], take=None)
            fresh[str(says)] = got.get("no") or "go" in got
            late.quit()
        say("le serveur compare l'édition de chaque jeu à celle de la base", list(fresh.values()) == ["old"] * 3 + [True], list(fresh.values()))
        for junk in (b"", b"{", b"[1]", b"\xff\xfe", b"[" * 60000):
            rude = Guest()
            await rude.reach(door)
            rude.w.write(pack("M", 9, junk))
            if await rude.hear() is not None:
                say("du bruit fait raccrocher", False, junk[:8])
        say("du bruit fait raccrocher, et le serveur tient", "me" in await back.ask(do="me"))
    finally:
        server.terminate()
        server.wait()
    server = run()
    try:
        await asyncio.sleep(1)
        say("un serveur sans Lune le dit", (await Guest().reach(door))[:2] == ("N", 2))
    finally:
        server.terminate()
        server.wait()


async def look(where):
    host, _, port = where.partition(":")
    got = await Guest(edition=lune.EDITION).reach((host, int(port or 7788)))
    say(f"{host} tient une Lune", isinstance(got, dict) and "moon" in got, got["moon"] if isinstance(got, dict) else got)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        asyncio.run(look(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as at:
            rules(pathlib.Path(at))
            asyncio.run(wire(pathlib.Path(at)))
    print("LUNE BONNE" if not bad else f"{bad} ECHECS")
    sys.exit(bool(bad))
