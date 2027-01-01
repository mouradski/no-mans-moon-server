#!/usr/bin/env python3
"""Essaie le serveur de jeu comme le feraient de vrais joueurs, puis des gens mal intentionnés. Doit finir par « SERVEUR BON » (quinze secondes).

    python3 essai_serveur.py                    lance un serveur sur ce Mac et l'essaie, abus compris
    python3 essai_serveur.py <adresse[:port]>   essaie un serveur déjà en place, sans les abus : une partie à quatre, les refus, le délai
"""
import asyncio
import os
import struct
import subprocess
import sys
import time

bad = 0


def say(what, good, note=""):
    global bad
    bad += not good
    print(("bon    " if good else "ECHEC  ") + what + (f" : {note}" if note else ""), flush=True)


def pack(letter, peer=0, body=b""):
    return struct.pack("<IBI", 5 + len(body), ord(letter), peer) + body


class Player:
    async def call(self, opens, name, door, early=0):
        self.r, self.w = await asyncio.wait_for(asyncio.open_connection(*door), 8)
        for _ in range(early):
            self.tell(0, b"je suis la")
        self.w.write(pack("R", opens, name.encode()))
        return await self.hear()

    async def hear(self, wait=8.0):
        """(lettre, joueur, octets), ou None si l'on a raccroché."""
        try:
            size, = struct.unpack("<I", await asyncio.wait_for(self.r.readexactly(4), wait))
            b = await asyncio.wait_for(self.r.readexactly(size), wait)
            return chr(b[0]), struct.unpack("<I", b[1:5])[0], b[5:]
        except (asyncio.IncompleteReadError, ConnectionError):
            return None

    def tell(self, peer, body):
        self.w.write(pack("D", peer, body))

    def quit(self):
        self.w.close()


async def play(door):
    name = f"essai-{os.getpid()}-{time.time_ns() % 100000}"
    host, twin, lost = Player(), Player(), Player()
    say("ouvrir une partie", (await host.call(1, name, door))[0] == "O")
    say("le même nom est refusé", (await twin.call(1, name, door))[:2] == ("N", 1))
    say("une partie inconnue aussi", (await lost.call(0, name + "x", door))[:2] == ("N", 2))
    guests, seats = [Player() for _ in range(3)], []
    for each in guests:
        good = (await each.call(0, name, door, early=len(seats)))[0] == "O"   # le jeu 0.5 peut parler avant sa demande
        seats.append((await host.hear())[1] if good else None)
    say("trois joueurs rejoignent", None not in seats and len(set(seats)) == 3)
    fifth = Player()
    say("le cinquième est refusé", (await fifth.call(0, name, door))[:2] == ("N", 4))
    trips, right = [], True
    for turn in range(40):
        for seat, each in zip(seats, guests):
            each.tell(0, b"tour%d de %d" % (turn, seat))
        for _ in guests:
            _, seat, body = await host.hear()
            right &= body == b"tour%d de %d" % (turn, seat)
        t = time.perf_counter()
        for seat in seats:
            host.tell(seat, b"%d:%d" % (seat, turn) * 40)
        for seat, each in zip(seats, guests):
            right &= (await each.hear())[2] == b"%d:%d" % (seat, turn) * 40
        trips.append(time.perf_counter() - t)
    trips.sort()
    say("quarante tours à quatre, chacun reçoit les siens et dans l'ordre", right, f"aller et retour médian {1000 * trips[20]:.1f} ms, le pire {1000 * trips[-1]:.1f} ms")
    guests[0].quit()
    say("un départ est annoncé", (await host.hear())[:2] == ("L", seats[0]))
    host.quit()
    say("celui qui a ouvert s'en va : la partie se ferme", await guests[1].hear() is None and await guests[2].hear() is None)
    [each.quit() for each in guests[1:]]


def card(port, name, near="", build=b"v" * 16, players=1, traits=1):
    return pack("P", port, build + bytes([players, traits, len(near)]) + near.encode() + name.encode())


async def listing(door, here):
    """La liste des parties hébergées chez un joueur. here : le serveur est sur ce Mac, il peut donc entrer ici."""
    async def see(each, build=b"v" * 16):
        each.w.write(pack("V", 0, build))
        letter, count, body = await each.hear()
        out, at = {}, 0
        for _ in range(count):
            number, players, traits, size = struct.unpack_from("<IBBB", body, at)
            out[body[at + 7:at + 7 + size].decode()] = (number, players, traits)
            at += 7 + size
        return out
    name = f"essai-{os.getpid()}"
    ear = await asyncio.start_server(lambda r, w: w.close(), "0.0.0.0", 0)
    port = ear.sockets[0].getsockname()[1]
    host, eye = Player(), Player()
    for each in (host, eye):
        each.r, each.w = await asyncio.wait_for(asyncio.open_connection(*door), 8)
    host.w.write(card(port, name, "192.168.7.7"))
    say("annoncer une partie hébergée ici", (await host.hear())[0] == "O")
    reach = await host.hear()
    say("le serveur dit si l'on peut entrer", reach[0] == "T" and (reach[1] == 1 if here else reach[1] in (1, 2)), "oui" if reach[1] == 1 else "non, la box ferme ce port")
    seen = await see(eye)
    say("elle est dans la liste", name in seen and seen[name][1:] == (1, 1 | 4))
    host.w.write(card(port, name, "192.168.7.7", players=3, traits=2))
    await asyncio.sleep(0.5)
    say("ce qui change se voit ; une autre version aussi", (await see(eye, b"w" * 16))[name][1:] == (3, 2))
    eye.w.write(pack("G", seen[name][0]))
    say("du même réseau, on reçoit l'adresse de ce réseau", await eye.hear() == ("G", port, b"192.168.7.7"))
    eye.w.write(pack("G", seen[name][0] ^ 1))
    say("un numéro inventé ne donne rien", (await eye.hear())[:2] == ("N", 2))
    if here:
        host.w.write(card(port, "a\x00\n\u202eb" + "n" * 60, "8.8.8.8"))
        await asyncio.sleep(0.5)
        seen = await see(eye)
        say("un nom piégé est nettoyé et raccourci", list(seen) == ["ab" + "n" * 22], str(list(seen)))
        eye.w.write(pack("G", list(seen.values())[0][0]))
        say("l'adresse d'un tiers n'est jamais donnée", await eye.hear() == ("G", port, b"127.0.0.1"))
        ear.close()
        await ear.wait_closed()
        host.w.write(card(port + 1 if port < 65535 else port - 1, name))
        say("une porte fermée : il l'apprend", (await host.hear())[:2] == ("T", 2))
        say("et personne ne la voit plus", not await see(eye))
        bad_ = Player()
        for what, packet in (("porte d'un service", card(22, "x")), ("annonce tronquée", pack("P", port, b"v" * 9)), ("adresse mal écrite", card(port, "x", "1.2.3"))):
            bad_.r, bad_.w = await asyncio.open_connection(*door)
            bad_.w.write(packet)
            say(f"{what} : raccroché", await bad_.hear() is None)
        many = [Player() for _ in range(5)]
        for each in many:
            each.r, each.w = await asyncio.open_connection(*door)
            each.w.write(card(port, "x"))
        say("pas plus de quatre annonces d'une même adresse", [(await each.hear())[0] for each in many] == ["O", "O", "O", "N", "N"])
        [each.quit() for each in many]
    host.quit()
    await asyncio.sleep(0.5)
    say("il raccroche : elle quitte la liste", name not in await see(eye))
    eye.quit()
    ear.close()


async def abuse(door):
    async def raw(what, keep=2.0):
        r, w = await asyncio.open_connection(*door)
        w.write(what)
        try:
            return await asyncio.wait_for(r.read(100), keep) == b""
        except asyncio.TimeoutError:
            return False
        except ConnectionError:
            return True
        finally:
            w.close()
    say("une page web demandée ici : raccroché", await raw(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"))
    say("un premier paquet énorme : raccroché", await raw(struct.pack("<I", 1 << 30) + b"x"))
    say("un nom trop long : raccroché", await raw(pack("R", 1, b"n" * 5000)))
    say("quelqu'un qui parle sans rien demander : raccroché", await raw(pack("D", 0, b"x") * 40))
    held = [await asyncio.open_connection(*door) for _ in range(30)]
    await asyncio.sleep(0.4)
    say("trente liaisons d'une adresse : pas plus que permis", sum(not r.at_eof() for r, _ in held) <= 16, f"{sum(not r.at_eof() for r, _ in held)} gardées")
    [w.close() for _, w in held]
    await asyncio.sleep(0.3)


async def flood(door):
    host, guest = Player(), Player()
    await host.call(1, "deluge", door)
    await guest.call(0, "deluge", door)
    seat, got, sent = (await host.hear())[1], 0, 0
    t = time.perf_counter()

    async def pour():
        nonlocal sent
        while time.perf_counter() - t < 4.0:
            guest.tell(0, bytes(8000))
            sent += 8000
            await guest.w.drain()
    job = asyncio.create_task(pour())
    while time.perf_counter() - t < 4.0:
        try:
            got += len((await host.hear(0.5))[2])
        except asyncio.TimeoutError:
            pass
    job.cancel()
    say("un déluge est freiné", got < 700_000, f"{got // 1000} ko passés en 4 s")
    host.quit()
    guest.quit()
    return seat


async def main():
    if len(sys.argv) > 1:
        host, _, port = sys.argv[1].partition(":")
        try:
            await play((host, int(port or 7788)))
            await listing((host, int(port or 7788)), False)
        except (asyncio.TimeoutError, OSError) as why:
            say("le serveur répond", False, f"{type(why).__name__} {why}")
    else:
        door, child = ("127.0.0.1", 7813), None
        try:
            child = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "serveur.py"), "--adresse", door[0], "--port", str(door[1])], stdout=subprocess.PIPE)
            child.stdout.readline()
            await play(door)
            await listing(door, True)
            await abuse(door)
            await flood(door)
            await play(door)
            child.terminate()
            say("s'arrête proprement quand on le lui demande", child.wait(5) == 0)
        finally:
            child and child.poll() is None and child.kill()
    print("SERVEUR BON" if not bad else f"{bad} ECHEC(S)")
    sys.exit(bool(bad))


if __name__ == "__main__":
    asyncio.run(main())
