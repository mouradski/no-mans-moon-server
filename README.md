# No Man's Moon : serveur de parties

*[English below](#no-mans-moon-game-server)*

Le petit serveur qui met en relation les joueurs de **No Man's Moon**, pour tenir ses propres parties. Il ne calcule rien : chaque Mac fait tourner toute la
partie, le serveur ne fait que passer les ordres, quelques centaines d'octets par seconde et par joueur. Une toute petite machine suffit.

## Lancer

Avec Docker :

```bash
docker compose up -d
```

Sans Docker, avec Python 3.9 ou plus, et rien d'autre à installer :

```bash
python3 serveur.py --lune lune.sqlite --nom "Notre Lune"
```

Il écoute sur le **port 7788 en TCP**. Par Internet, ce port doit être ouvert dans le pare-feu de la machine et, chez soi, dirigé vers elle dans les réglages de la box.

## Jouer dessus

Dans le jeu : **À plusieurs**, **Par un serveur**, **Personnaliser le serveur**, puis l'adresse de la machine (`exemple.fr`, ou `exemple.fr:7000` si le port a changé).
Un joueur ouvre la partie sous un nom, les autres la rejoignent avec la même adresse et le même nom. Tous doivent avoir la même version du jeu.

## La Lune partagée

Ce serveur tient aussi sa propre Lune : mille parcelles, une concession inattaquable pour chaque joueur, et tout le reste à conquérir. Dans le jeu : **Lune partagée**, **Un autre serveur**, l'adresse, **Ajouter**.

Le registre (qui tient quoi, les bases laissées, les réserves) est un fichier SQLite : `lune.sqlite`, ou le volume `lune` avec Docker. C'est la seule chose à sauvegarder. Le supprimer, c'est tout recommencer. Sans `--lune`, le
serveur ne tient que des parties et ne garde rien.

La liste « Parties ouvertes » du jeu montre les parties hébergées chez un joueur ; elle est tenue par le serveur du jeu, pas par celui-ci.

## Régler

Dans un fichier `.env` à côté de `compose.yaml`, puis `docker compose up -d` :

| Nom | D'office | Ce que c'est |
|---|---|---|
| `PORT` | 7788 | Port ouvert sur la machine |
| `PARTIES` | 50 | Parties en même temps, au plus |
| `PAR_ADRESSE` | 64 | Liaisons en même temps depuis une même adresse, au plus. Selon l'installation de Docker, tous les joueurs peuvent paraître venir de la même : prévoir quatre liaisons par partie |
| `LUNE` | Notre Lune | Nom de la Lune, donné une seule fois, à sa création |

`docker compose logs` dit ce qui se passe, `docker compose down` l'arrête.

## Bon à savoir

- Il ne garde que la Lune : noms choisis, parcelles, bases, réserves. Aucune adresse ni aucun nom de partie n'est noté.
- Rien n'est chiffré : il n'y passe que des ordres de jeu.
- Il n'y a pas de mot de passe : qui connaît l'adresse peut ouvrir une partie, et qui connaît le nom d'une partie peut la rejoindre tant qu'elle n'a pas commencé.
- Contre les abus : nombre de parties et de liaisons limité, débit freiné à 64 Ko par seconde et par joueur, liaisons muettes raccrochées.
- `python3 essai_serveur.py` l'essaie comme de vrais joueurs, puis comme des gens mal intentionnés ; il doit finir par `SERVEUR BON`. `python3 essai_lune.py` en fait autant pour la Lune : `LUNE BONNE`.
- Mets le serveur à jour quand le jeu gagne des bâtiments : `git pull`, puis `docker compose up -d --build`. Une base laissée par un jeu récent ne s'ouvre pas avec un jeu plus ancien, qui en effacerait ce qu'il ne connaît pas ; le joueur est prévenu.
- La Lune n'a pas de mot de passe non plus : le jeu garde une clé sur le Mac du joueur. Le serveur croit le jeu qui annonce une victoire, après des contrôles simples : à tenir entre gens de confiance.

---

# No Man's Moon: game server

The small server that connects **No Man's Moon** players, for hosting your own games. It computes nothing: every Mac runs the whole game, the server only relays
orders, a few hundred bytes per second per player. A tiny machine is enough.

## Run

With Docker:

```bash
docker compose up -d
```

Without Docker, with Python 3.9 or later and nothing else to install:

```bash
python3 serveur.py --lune lune.sqlite --nom "Our Moon"
```

It listens on **TCP port 7788**. Over the Internet, that port must be open in the machine's firewall and, at home, forwarded to it in your router settings.

## Play on it

In the game: **Multiplayer**, **Through a server**, **Customize the server**, then the address of the machine (`example.com`, or `example.com:7000` if you changed the port).
One player opens the game under a name, the others join with the same address and the same name. Everyone needs the same version of the game.

## The shared Moon

This server also holds its own Moon: a thousand parcels, one concession nobody can attack for each player, and all the rest to conquer. In the game: **Shared Moon**, **Another server**, the address, **Add**.

The registry (who holds what, the bases left behind, the reserves) is one SQLite file: `lune.sqlite`, or the `lune` volume with Docker. It is the only thing to back up. Deleting it starts everything over. Without `--lune`, the server only
relays games and keeps nothing.

The in-game "Open games" list shows games hosted on a player's Mac; the official server keeps it, not this one.

## Settings

In a `.env` file next to `compose.yaml`, then `docker compose up -d`:

| Name | Default | What it is |
|---|---|---|
| `PORT` | 7788 | Port opened on the machine |
| `PARTIES` | 50 | Most games at the same time |
| `PAR_ADRESSE` | 64 | Most connections at the same time from one address. Depending on how Docker is set up, all players may seem to share one: allow four connections per game |
| `LUNE` | Notre Lune | Name of the Moon, given only once, when it is created |

`docker compose logs` shows what is going on, `docker compose down` stops it.

## Good to know

- It only keeps the Moon: chosen names, parcels, bases, reserves. No address and no game name is logged.
- Nothing is encrypted: only game orders go through it.
- There is no password: anyone with the address can open a game, and anyone with the name of a game can join it until it starts.
- Against abuse: limited games and connections, 64 KB per second per player, silent connections dropped.
- `python3 essai_serveur.py` tests it like real players, then like people with bad intentions; it must end with `SERVEUR BON`. `python3 essai_lune.py` does the same for the Moon: `LUNE BONNE`.
- Update the server when the game gains new buildings: `git pull`, then `docker compose up -d --build`. A base left by a newer game does not open with an older one, which would erase what it does not know; the player is told to update.
- The Moon has no password either: the game keeps a key on the player's Mac. The server believes a game that reports a victory, after simple checks: meant for people who trust each other.
