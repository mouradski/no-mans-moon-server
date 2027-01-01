#!/usr/bin/env python3
"""Serveur de No Man's Moon : il met en relation des joueurs et transmet leurs paquets, sans rien savoir de la partie. Il tient aussi la liste des
parties que des joueurs hébergent chez eux : on les y voit et on va droit chez eux, rien de la partie ne passe alors par ici.

    python3 serveur.py [--adresse 0.0.0.0] [--port 7788] [--parties 50] [--par-adresse 16] [--lune lune.sqlite]

Avec --lune, il tient aussi la Lune partagée : mille parcelles, qui les tient et ce qu'elles rapportent (lune.py, à côté de lui). C'est la seule chose qu'il garde, dans ce fichier.

Un seul serveur tient toutes les parties, chacune sous son nom, sur un seul port. Chaque Mac calcule toute la partie ; le serveur ne fait que
passer des ordres, quelques centaines d'octets par seconde et par joueur.
Rien à installer : Python 3.9 ou plus suffit. Sans --lune, rien n'est gardé ni écrit sur le disque. Aucune adresse ni aucun nom n'est noté dans le journal.
Les échanges ne sont pas chiffrés : ils ne contiennent que des ordres de jeu, et l'état de la Lune.

Il est fait pour rester ouvert à tout Internet : nombre de parties et de liaisons limité, en tout et par adresse, débit de chacun freiné,
paquets courts, et liaisons muettes raccrochées. Celui qui abuse n'attend que lui-même.

Un paquet : sa longueur sur quatre octets (petit bout d'abord), une lettre, un numéro de joueur sur quatre octets, puis des octets.
    R <1 ouvrir, 0 rejoindre> nom de la partie    la demande du jeu ; ce qu'il transmettrait avant est ignoré
    O                                             entendu
    N <1 nom pris, 2 inconnue, 3 serveur complet, 4 partie complète>    refusé, puis raccroché
    A <joueur>, L <joueur>                        à celui qui a ouvert : quelqu'un arrive, quelqu'un part
    K <joueur>                                    de celui qui a ouvert : raccrocher avec lui
    D <joueur> octets                             à transmettre tel quel ; un invité ne parle qu'à celui qui a ouvert

La liste des parties hébergées chez un joueur. Son adresse est celle d'où il appelle, jamais une autre ; elle n'est donnée qu'à qui demande à rejoindre cette partie-là.
    P <port> version(16) joueurs(1) traits(1) taille(1) adresse-chez-lui nom    annoncer sa partie, puis dire ce qui change ; elle quitte la liste quand il raccroche
    T <1 joignable, 2 non>                        à celui qui annonce : le serveur a essayé d'entrer chez lui, et réessaie tant que c'est non
    V <0> version(16)                             voir la liste, autant de fois que l'on veut
    E <combien> puis, pour chacune : numéro(4) joueurs(1) traits(1) taille(1) nom      traits : 1 chacun sa base, 2 brouillard, 4 même version que celui qui demande
    G <numéro>                                    où la trouver ; réponse : G <port> adresse, ou N 2
    M <numéro> JSON                               la Lune partagée : voir lune.py ; N 2 si ce serveur n'en tient pas
Une partie n'est montrée qu'à ceux qui peuvent y entrer : à tous si sa box laisse passer, sinon à ceux qui appellent de la même adresse que lui, donc de chez lui.
"""
import argparse
import asyncio
import ipaddress
import pathlib
import random
import secrets
import signal
import socket
import struct
import sys
import time

GUESTS = 3                # places à côté de celui qui ouvre
FIRST = 160               # octets d'un nom de partie
HEAVIEST = 64 << 10       # octets d'un paquet ; un tour de jeu en fait quelques dizaines, une armée entière commandée quelques centaines
BACKLOG = 512 << 10       # octets en attente pour quelqu'un qui ne lit plus : on raccroche
SPEED, BURST = 64 << 10, 256 << 10   # octets par seconde et par joueur, et l'avance permise ; au-delà, on lit moins vite
HELLO = 10.0              # secondes pour dire ce que l'on veut
EARLY = 16                # paquets lus avant cette demande, au plus
SILENT = 300.0            # secondes sans un mot : le jeu parle à chaque seconde, et charge sa carte en bien moins
LONELY = 3600.0           # secondes qu'une partie peut attendre son premier invité
SHOWN = 60                # parties d'une liste, au plus
AT_HOME = 4               # parties annoncées depuis une même adresse, au plus
KNOCK, AGAIN = 4.0, 20.0  # secondes pour entrer chez celui qui annonce ; secondes entre deux essais
GONE = 90.0               # secondes sans un mot de lui : il répète son annonce toutes les trente, son Mac s'est donc éteint
NAME = 24                 # lettres d'un nom de partie annoncée

rooms = {}
homes = {}                # numéro : partie hébergée chez un joueur
lines = set()
calls = {}                # adresse : liaisons ouvertes, appels récents
moon = None               # la Lune partagée, si ce serveur en tient une
late = 0.0                # essais : secondes de retard ajoutées à chaque paquet


class Line:
    """Une liaison avec un joueur."""

    def __init__(self, reader, writer):
        self.reader, self.writer, self.due = reader, writer, 0.0
        self.heard, self.credit, self.waits, self.patience = time.monotonic(), BURST, False, SILENT

    def send(self, letter, peer=0, body=b""):
        if self.writer.is_closing():
            return
        if self.writer.transport.get_write_buffer_size() > BACKLOG:
            self.writer.transport.abort()
            return
        whole = struct.pack("<IcI", 5 + len(body), letter, peer) + body
        if late:
            # Un réseau lointain et irrégulier, mais qui garde l'ordre.
            loop = asyncio.get_running_loop()
            self.due = max(self.due + 1e-6, loop.time() + late * random.uniform(0.7, 1.3))
            loop.call_at(self.due, lambda: self.writer.is_closing() or self.writer.write(whole))
        else:
            self.writer.write(whole)

    async def read(self, most=HEAVIEST):
        size, = struct.unpack("<I", await self.reader.readexactly(4))
        if not 5 <= size <= most + 5:
            raise ValueError("paquet de taille impossible")
        whole = await self.reader.readexactly(size)
        now = time.monotonic()
        self.credit = min(BURST, self.credit + (now - self.heard) * SPEED) - size - 4
        self.heard = now
        if self.credit < 0:
            await asyncio.sleep(-self.credit / SPEED)
        return whole[:1], struct.unpack("<I", whole[1:5])[0], whole[5:]

    def close(self):
        if not self.writer.is_closing():
            self.writer.close()


class Room:
    """Une partie : celui qui l'a ouverte, et ses invités par numéro."""

    def __init__(self, owner):
        self.owner, self.guests, self.next = owner, {}, 1


async def own(name, line):
    room = rooms[name] = Room(line)
    line.waits = True
    line.send(b"O")
    try:
        while True:
            letter, peer, body = await line.read()
            guest = room.guests.get(peer)
            if guest and letter == b"D":
                guest.send(b"D", 0, body)
            elif guest and letter == b"K":
                guest.close()
    finally:
        del rooms[name]
        for guest in list(room.guests.values()):
            guest.close()


async def visit(room, line):
    peer, room.next = room.next, room.next + 1
    room.guests[peer] = line
    room.owner.waits, room.owner.heard = False, time.monotonic()
    line.send(b"O")
    room.owner.send(b"A", peer)
    try:
        while True:
            letter, _, body = await line.read()
            if letter == b"D":
                room.owner.send(b"D", peer, body)
    finally:
        del room.guests[peer]
        room.owner.waits, room.owner.heard = not room.guests, time.monotonic()
        room.owner.send(b"L", peer)


class Home:
    """Une partie tenue chez un joueur."""

    def __init__(self, where):
        self.where, self.port, self.near, self.open = where, 0, "", False
        self.build, self.players, self.traits, self.name = b"", 1, 0, ""

    def read(self, port, body):
        """Ce qu'il dit de sa partie. Rien n'est cru sans contrôle : d'autres Mac iront à cette adresse."""
        size = body[18]
        near, name = body[19:19 + size].decode("ascii"), body[19 + size:].decode("utf-8")
        if not 1024 <= port <= 65535:
            raise ValueError("porte impossible")
        # Chez lui : une adresse de réseau privé, sinon aucune. Il ne peut envoyer personne chez un tiers.
        at = ipaddress.IPv4Address(near) if near else None
        same = ipaddress.ip_address(self.where).is_loopback
        self.near = str(at) if at and at.is_private and not at.is_unspecified and (same or not at.is_loopback) else ""
        moved, self.port = port != self.port, port
        self.build, self.players, self.traits = body[:16], min(max(body[16], 1), GUESTS + 1), body[17] & 3
        self.name = "".join(c for c in name if c.isprintable())[:NAME].strip() or "partie"
        self.open = self.open and not moved
        return moved


async def knock(home, line):
    """Essaie d'entrer chez celui qui annonce, à l'adresse d'où il appelle et nulle part ailleurs, pour lui dire si les autres le pourront."""
    while True:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(home.where, home.port), KNOCK)
            writer.close()
            home.open = True
        except (OSError, asyncio.TimeoutError):
            home.open = False
        line.send(b"T", 1 if home.open else 2)
        if home.open:
            return
        await asyncio.sleep(AGAIN)


async def announce(line, where, port, body, most):
    home = Home(where)
    home.read(port, body)
    if len(homes) >= most or sum(each.where == where for each in homes.values()) >= AT_HOME:
        line.send(b"N", 3)
        return
    number = secrets.randbits(32)
    homes[number] = home
    line.patience = GONE
    line.send(b"O")
    print(f"partie annoncée ({len(homes)} dans la liste)", flush=True)
    trying = asyncio.create_task(knock(home, line))
    try:
        while True:
            letter, port, body = await line.read(FIRST)
            if letter == b"P" and home.read(port, body):
                trying.cancel()
                trying = asyncio.create_task(knock(home, line))
    finally:
        trying.cancel()
        del homes[number]


async def browse(line, where, letter, number, body):
    while True:
        if letter == b"V":
            seen = [(n, each) for n, each in homes.items() if each.open or (each.where == where and each.near)]
            # Celles que l'on peut rejoindre d'abord : même version, puis la moins remplie.
            seen.sort(key=lambda one: (one[1].build != body[:16], one[1].players))
            out = b""
            for n, each in seen[:SHOWN]:
                name = each.name.encode()
                out += struct.pack("<IBBB", n, each.players, each.traits | (4 if each.build == body[:16] else 0), len(name)) + name
            line.send(b"E", min(len(seen), SHOWN), out)
        elif letter == b"G":
            home = homes.get(number)
            near = home and home.where == where and home.near
            if near or (home and home.open):
                line.send(b"G", home.port, (near or home.where).encode())
            else:
                line.send(b"N", 2)
        letter, number, body = await line.read(FIRST)


async def ask(line):
    """Ce que veut celui qui arrive. Le jeu 0.5 et les précédents peuvent dire « je suis là » avant : cela ne compte pas."""
    for _ in range(EARLY):
        letter, opens, name = await line.read(FIRST)
        if letter != b"D":
            return letter, opens, name
    raise ValueError("bavard")


async def talk(line, where, most):
    letter, opens, name = await asyncio.wait_for(ask(line), HELLO)
    if letter == b"P":
        await announce(line, where, opens, name, 4 * most)
    if letter in (b"V", b"G"):
        await browse(line, where, letter, opens, name)
    if letter == b"M":
        if moon:
            await moon.sit(line, opens, name)
        else:
            line.send(b"N", 2)
    if letter != b"R":
        return
    room = rooms.get(name)
    if opens == 1:
        if room or len(rooms) >= most:
            line.send(b"N", 1 if room else 3)
            return
        print(f"partie ouverte ({len(rooms) + 1} en cours)", flush=True)
        await own(name, line)
    elif not room or len(room.guests) >= GUESTS:
        line.send(b"N", 4 if room else 2)
    else:
        await visit(room, line)


async def serve(reader, writer, want):
    where, now = (writer.get_extra_info("peername") or ("?",))[0], time.monotonic()
    here = calls.setdefault(where, [0, []])
    here[1] = [at for at in here[1] if now - at < 60.0] + [now]
    # Personne ne prend toute la place, ni n'essaie des noms de partie à la chaîne.
    if here[0] >= want.par_adresse or len(here[1]) > 4 * want.par_adresse or len(lines) >= want.parties * (GUESTS + 1 + 4) + 32:
        writer.transport.abort()
        return
    line = Line(reader, writer)
    here[0] += 1
    lines.add(line)
    wire = writer.get_extra_info("socket")
    wire.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    try:
        await talk(line, where, want.parties)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError, IndexError):
        pass
    finally:
        here[0] -= 1
        lines.discard(line)
        line.close()


async def sweep():
    """Raccroche avec ceux qui ne disent plus rien, et oublie les adresses parties."""
    while True:
        await asyncio.sleep(10)
        now = time.monotonic()
        for line in list(lines):
            if now - line.heard > (LONELY if line.waits else line.patience):
                line.writer.transport.abort()
        for where in [w for w, (count, at) in calls.items() if not count and now - at[-1] > 60.0]:
            del calls[where]


async def main():
    ask = argparse.ArgumentParser(description="Met en relation des joueurs de No Man's Moon.")
    ask.add_argument("--adresse", default="0.0.0.0", help="adresse où écouter")
    ask.add_argument("--port", type=int, default=7788)
    ask.add_argument("--parties", type=int, default=50, help="parties en même temps, au plus")
    ask.add_argument("--par-adresse", type=int, default=16, help="liaisons en même temps depuis une même adresse, au plus ; quatre fois plus d'appels par minute")
    ask.add_argument("--retard", type=float, default=0.0, help="essais : millisecondes de retard ajoutées à chaque paquet")
    ask.add_argument("--lune", default="", help="fichier de la Lune partagée, créé s'il n'existe pas ; sans lui, ce serveur n'en tient pas")
    ask.add_argument("--nom", default="Lune", help="nom de cette Lune, donné à sa création")
    ask.add_argument("--autres-lunes", default="", help="adresses d'autres serveurs qui tiennent une Lune, séparées par des virgules : le jeu les montre dans sa liste")
    ask.add_argument("--victoire-minimale", type=float, default=120.0, help="essais : secondes sous lesquelles une parcelle ne peut pas être gagnée")
    want = ask.parse_args()
    global late, moon
    late = want.retard / 1000
    if want.lune:
        # Lancé à l'écart des autres (-I), Python ne cherche plus à côté de ce fichier.
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import lune
        moon = lune.Desk(lune.Moon(want.lune, want.nom, quick=want.victoire_minimale), [each.strip() for each in want.autres_lunes.split(",") if each.strip()])
    server = await asyncio.start_server(lambda r, w: serve(r, w, want), want.adresse, want.port)
    print(f"serveur prêt sur {want.adresse}:{want.port}", flush=True)
    sweeper = asyncio.create_task(sweep())
    stop = asyncio.Event()
    for each in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(each, stop.set)
    await stop.wait()
    sweeper.cancel()
    server.close()
    for line in list(lines):
        line.writer.transport.abort()


if __name__ == "__main__":
    asyncio.run(main())
