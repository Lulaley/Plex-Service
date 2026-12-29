# Plex-Service

Portail web autour d'un serveur Plex : recherche, téléchargements, seeds, demandes des
utilisateurs, réencodage en x265 et préparation des releases.

## Sommaire

- [Ce que fait le site](#ce-que-fait-le-site)
- [Architecture](#architecture)
- [Première installation](#première-installation)
  - [1. Paquets système](#1-paquets-système)
  - [2. Dossiers et code](#2-dossiers-et-code)
  - [3. Annuaire OpenLDAP](#3-annuaire-openldap)
  - [4. Redis](#4-redis)
  - [5. qBittorrent](#5-qbittorrent)
  - [6. Configuration du site](#6-configuration-du-site)
  - [7. Services systemd](#7-services-systemd)
  - [8. nginx et HTTPS](#8-nginx-et-https)
  - [9. Vérifications](#9-vérifications)
- [Au quotidien](#au-quotidien)
- [Dépannage](#dépannage)

## Ce que fait le site

| Page | Rôle | Accès |
|---|---|---|
| Accueil | présentation et contact | tout compte validé |
| Recherche | films et séries via TMDB, puis demande | tout compte validé |
| Demandes | suivi et validation des demandes | tout compte validé |
| Téléchargement | envoi d'un `.torrent`, suivi en direct | Admin, SuperAdmin |
| Seed | ajout et suivi des seeds | SuperAdmin |
| Encodage | analyse de la bibliothèque, file x265, comparaison, validation | SuperAdmin |
| Upload | présentation BBCode, NFO et `.torrent` d'une release | SuperAdmin |
| Utilisateurs | validation, droits, suppression | SuperAdmin |

Un nouveau compte n'a aucun droit : il ne peut pas se connecter avant d'être validé.

## Architecture

```text
Navigateur ──HTTPS──> nginx ──> Gunicorn 127.0.0.1:5001  (service plex-service)
                                   ├── OpenLDAP     comptes et demandes
                                   ├── Redis        cache et limitation de débit
                                   ├── qBittorrent  127.0.0.1:8091, téléchargements et seeds
                                   └── SQLite       téléchargements, seeds, analyse, file d'encodage

                service plex-encode ──> ffmpeg / mkvmerge (file d'encodage)
```

| Dossier | Contenu |
|---|---|
| `app.py`, `blueprints/` | routes Flask |
| `static/Controleur/` | logique : LDAP, torrents, encodage, upload |
| `templates/`, `static/css`, `static/js` | interface |
| `static/Conf/config.ini` | configuration |
| `ldap/` | [installation de l'annuaire](ldap/README.md) |

Scripts utilisables aussi en ligne de commande : `encode_series_v5.py` (réencodage),
`blazeone_upload_v4.py` (release). Les règles de nommage sont dans `release_name.py`.

## Première installation

Serveur Debian ou dérivé, commandes en `root`.

> Le code attend d'être installé dans **`/var/www/public/Plex-Service`** : plusieurs chemins
> sont écrits en dur.

Variables utilisées dans la suite, à adapter :

```bash
export APP=/var/www/public/Plex-Service
export DEPOT_GIT=https://github.com/Lulaley/Plex-Service.git
export DOMAINE=exemple.fr
```

### 1. Paquets système

```bash
apt-get update
apt-get install -y git curl \
    python3 python3-venv python3-dev build-essential libldap2-dev libsasl2-dev libssl-dev \
    redis-server nginx certbot python3-certbot-nginx \
    qbittorrent-nox ffmpeg mediainfo mkvtoolnix mktorrent
```

`dovi_tool` est facultatif : sans lui, un fichier Dolby Vision est réencodé en HDR10.

`hdr10plus_tool` est requis pour encoder un fichier HDR10+ : sans lui, le travail est refusé, pour ne pas perdre les métadonnées.

### 2. Dossiers et code

```bash
git clone $DEPOT_GIT $APP
cd $APP
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

mkdir -p $APP/tmp $APP/data /var/log/plex-service
```

Les films et les séries doivent être sur **le même disque** que leur dossier parent : le site y
crée `.encode_work` (encodages en attente) et `.releases` (.torrent, .nfo et présentations). Créer une release range les vidéos dans la
bibliothèque sous leurs noms de release, et le seed part de là.

### 3. Annuaire OpenLDAP

Suivre **[ldap/README.md](ldap/README.md)**, jusqu'à la création du premier compte SuperAdmin.

### 4. Redis

```bash
systemctl enable --now redis-server
redis-cli ping        # PONG
```

Redis doit rester en écoute locale (réglage par défaut de Debian).

### 5. qBittorrent

Le site parle à l'API Web sur `127.0.0.1:8091`, **sans identifiants** : l'authentification doit
être levée pour les connexions locales, et l'interface ne doit écouter qu'en local.

L'utilisateur du service doit pouvoir lire et écrire dans les dossiers médias.

```bash
useradd -r -m -d /var/lib/qbittorrent -s /usr/sbin/nologin qbittorrent
groupadd -f media && usermod -a -G media qbittorrent

install -d -o qbittorrent -g qbittorrent /var/lib/qbittorrent/.config/qBittorrent
cat > /var/lib/qbittorrent/.config/qBittorrent/qBittorrent.conf <<'EOF'
[Preferences]
WebUI\Address=127.0.0.1
WebUI\LocalHostAuth=false
EOF
chown qbittorrent:qbittorrent /var/lib/qbittorrent/.config/qBittorrent/qBittorrent.conf

cat > /etc/systemd/system/qbittorrent.service <<'EOF'
[Unit]
Description=qBittorrent (sans interface)
After=network-online.target
Wants=network-online.target

[Service]
User=qbittorrent
Group=media
UMask=0002
ExecStart=/usr/bin/qbittorrent-nox --webui-port=8091 --confirm-legal-notice
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload && systemctl enable --now qbittorrent
curl -s http://127.0.0.1:8091/api/v2/app/version; echo
```

La dernière commande doit afficher un numéro de version. Avec un VPN, régler dans qBittorrent
l'interface réseau du VPN avant d'ajouter des torrents.

**Avec c411-seedbox à la place** (torrents c411 uniquement) : activer son API qBittorrent,
créer une clé, puis ajouter à `config.ini` :

```ini
[QBT]
url = http://127.0.0.1:7414
api_key = <clé de la seedbox>
```

Sans cette section, le site parle à qBittorrent sur `127.0.0.1:8091`.

### 6. Configuration du site

Le fichier `static/Conf/config.ini` du dépôt est un **exemple**. Le remplir avec les vraies
valeurs, puis le protéger :

```bash
nano $APP/static/Conf/config.ini
chmod 600 $APP/static/Conf/config.ini
```

| Section | Clé | Valeur |
|---|---|---|
| `[LDAP]` | `server` | `ldap://127.0.0.1` |
| | `root_dn` | le `rootdn` de `slapd.conf`, à l'identique |
| | `root_password` | son mot de passe |
| | `base_dn` | par exemple `dc=blaze-world,dc=fr` |
| | `argon2` | `true` (mots de passe en Argon2id) |
| `[LOG]` | `file` | `/var/log/plex-service/plex-service.log` |
| | `level` | `INFO` (obligatoire) |
| `[APP]` | `secret_key` | voir la commande ci-dessous |
| | `port` | `5001` |
| `[DLT]` | `movies`, `series` | dossiers des films et des séries |
| `[SAVE]` | `use_save` | `true` pour un second disque, sinon `false` |
| | `movies`, `series` | dossiers de ce second disque |
| | `movies_max_usage`, `series_max_usage` | pourcentage maximal du disque |
| `[TMDB]` | `api_key` | clé de [themoviedb.org](https://www.themoviedb.org/settings/api) |
| `[BDD]` | `sql` | `true` |
| | `db_path` | `/var/www/public/Plex-Service/data/plex_service.db` |
| `[TRACKER]` | `announce_url` | adresse d'annonce, avec la passkey (page Upload) |
| `[ENCODE]` | `parallel` | encodages simultanés, 1 à 8, défaut 2 (facultatif) |

Clé secrète :

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

La section `[YGG]` de l'exemple n'est plus utilisée.

### 7. Services systemd

**Le site** :

```bash
cat > /etc/systemd/system/plex-service.service <<'EOF'
[Unit]
Description=Plex-Service - site web
After=network.target redis-server.service slapd.service qbittorrent.service

[Service]
User=root
WorkingDirectory=/var/www/public/Plex-Service
ExecStart=/var/www/public/Plex-Service/.venv/bin/gunicorn -w 4 -b 127.0.0.1:5001 --timeout 7200 app:app --capture-output --log-level info --access-logfile - --access-logformat '%%({X-Forwarded-For}i)s - %%(r)s - %%(s)s'
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
```

**La file d'encodage** (fichier fourni), puis démarrage des deux :

```bash
cp $APP/plex-encode.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now plex-service plex-encode
```

`gunicorn.conf.py` (workers à threads) est lu automatiquement depuis le dossier de travail.

### 8. nginx et HTTPS

Le nom de domaine doit pointer vers le serveur, et la box rediriger les ports 80 et 443.

```bash
cat > /etc/nginx/sites-available/plex-service <<EOF
server {
    listen 80;
    server_name $DOMAINE;
    client_max_body_size 10m;

    location / {
        proxy_pass http://127.0.0.1:5001;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;

        # Suivi des téléchargements en direct
        proxy_buffering off;
        proxy_cache off;
        proxy_set_header Connection '';
        chunked_transfer_encoding off;
        proxy_read_timeout 7200s;
    }
}
EOF
ln -s /etc/nginx/sites-available/plex-service /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d $DOMAINE
```

Certbot ajoute le certificat et la redirection vers HTTPS.

N'ouvrir à Internet que les ports 80 et 443. LDAP (389), Redis (6379), qBittorrent (8091) et
Gunicorn (5001) ne doivent jamais être redirigés.

### 9. Vérifications

```bash
systemctl is-active slapd redis-server qbittorrent plex-service plex-encode nginx
curl -s -H 'X-Forwarded-Proto: https' http://127.0.0.1:5001/health; echo
tail -20 /var/log/plex-service/plex-service.log
```

Puis, dans le navigateur :

1. Se connecter avec le compte SuperAdmin créé dans l'annuaire.
2. Ouvrir **Encodage** et lancer l'analyse : aucun message sur le service d'encodage ne doit apparaître.
3. Créer un compte d'essai en navigation privée, le valider dans **Utilisateurs**, puis le supprimer.

## Au quotidien

### Mettre à jour

```bash
cd /var/www/public/Plex-Service && git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart plex-service
```

`plex-encode` ne se redémarre que si le code d'encodage a changé, **et quand aucun encodage
n'est en cours** : le redémarrage l'interrompt.

`config.ini` est modifié sur le serveur. Si `git pull` refuse à cause de lui :
`git stash && git pull && git stash pop`.

### Journaux

| Quoi | Commande |
|---|---|
| Site | `tail -f /var/log/plex-service/plex-service.log` |
| Démarrage du site | `journalctl -u plex-service -n 50` |
| File d'encodage | `journalctl -u plex-encode -n 50` |
| Un encodage | `tail -f <disque>/.encode_work/*/encode.log` |
| Annuaire | `tail -f /var/log/openldap/openldap.log` |

### Sauvegarder

- `static/Conf/config.ini`
- `data/plex_service.db`
- l'annuaire : `slapcat` (voir [ldap/README.md](ldap/README.md#sauvegarder))

## Dépannage

| Symptôme | Cause probable |
|---|---|
| Le site ne démarre pas | `[LOG] level` absent, ou `config.ini` mal formé |
| Connexion impossible pour tous | `slapd` arrêté, ou `root_password` différent de l'annuaire |
| « Ton compte attend la validation » | compte sans droit `PlexService::` |
| Seeds et téléchargements vides | qBittorrent arrêté, ou authentification locale non levée |
| « Le service d'encodage ne répond pas » | `plex-encode` arrêté |
| Création de release refusée | `[TRACKER] announce_url` absente, ou médias sur un autre disque |
| Ancienne apparence après mise à jour | redémarrer `plex-service`, puis Ctrl+F5 |
| Boutons sans effet, erreur CSP en console | fichier JavaScript en cache : Ctrl+F5 |

Si `fail2ban` est installé, placer le réseau local dans `ignoreip` : quelques requêtes en erreur
suffisent à bannir une adresse.
