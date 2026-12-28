# Faire tourner Plex-Service sans root

Le site et la file d'encodage passent sous un compte dédié, `plexsvc`, qui n'a le droit
d'écrire que dans les dossiers médias, ses données et ses journaux. Le code reste à `root`,
en lecture seule pour le service.

**À faire seulement quand aucun encodage n'est en cours ni en attente de validation.**
Toutes les commandes se lancent en `root`.

## 1. Préparer (sans effet sur le service en marche)

```bash
cd /var/www/public/Plex-Service && git pull
apt install -y acl
useradd -r -M -s /usr/sbin/nologin plexsvc
usermod -a -G media plexsvc

# Sauvegarde des droits actuels et des unités
getfacl -R -p /plex2 | gzip > /root/droits-plex2-avant.acl.gz
cp -p /etc/systemd/system/plex-service.service /root/plex-service.service.avant
cp -p /etc/systemd/system/plex-encode.service /root/plex-encode.service.avant
```

## 2. Droits sur les médias

Le groupe `media` doit pouvoir écrire partout, y compris sur les futurs fichiers (ACL par défaut).

```bash
mkdir -p /plex2/.releases /plex2/.encode_work
chown -R plexsvc:media /plex2/.releases /plex2/.encode_work
chgrp -R media /plex2/Films /plex2/Series
chmod -R g+rwX /plex2/Films /plex2/Series /plex2/.releases /plex2/.encode_work
find /plex2/Films /plex2/Series /plex2/.releases /plex2/.encode_work -type d -exec chmod g+s {} +
setfacl -R -m g:media:rwX -m d:g:media:rwX /plex2/Films /plex2/Series /plex2/.releases /plex2/.encode_work
```

## 3. Arrêter et donner au compte ce qu'il doit écrire

```bash
systemctl stop plex-service plex-encode
APP=/var/www/public/Plex-Service

chown -R plexsvc:plexsvc $APP/data $APP/tmp
chown -R plexsvc:plexsvc /var/log/plex-service
chown root:plexsvc $APP/static/Conf/config.ini && chmod 640 $APP/static/Conf/config.ini
rm -f /tmp/plex-encode-scan.lock /tmp/plex_service_stats_update.lock /tmp/plex-upload.lock
```

## 4. Faire tourner les services sous `plexsvc`

```bash
for u in plex-service plex-encode; do
    mkdir -p /etc/systemd/system/$u.service.d
    cat > /etc/systemd/system/$u.service.d/compte.conf <<'FIN'
[Service]
User=plexsvc
Group=plexsvc
SupplementaryGroups=media
UMask=0002
# Gunicorn crée un fichier dans HOME : le compte n'a pas de dossier personnel
Environment=HOME=/var/www/public/Plex-Service/tmp
PrivateTmp=true
NoNewPrivileges=true
ProtectHome=true
ProtectSystem=full
FIN
done
systemctl daemon-reload && systemctl start plex-service plex-encode
sleep 5; systemctl is-active plex-service plex-encode
ps -o user,cmd -C gunicorn | grep Plex-Service | head -2
```

## 5. Vérifier

```bash
curl -s -o /dev/null -w 'site %{http_code}\n' https://blazeone.fr/index
tail -20 /var/log/plex-service/plex-service.log
sudo -u plexsvc touch /plex2/Films/.essai && rm /plex2/Films/.essai && echo "écriture OK"
```

Puis, sur le site :

1. se connecter, ouvrir **Utilisateurs** ;
2. **Recherche** ;
3. **Encodage** : relancer l'analyse, puis encoder un petit fichier et aller jusqu'à **Tester dans Plex** ;
4. **Upload** : **Aperçu** seulement ; créer une release déplace le film, ne le fais que pour un vrai envoi ;
5. **Téléchargement** : lancer un torrent d'essai, dans une série qui n'a pas encore de dossier.

## Retour arrière

```bash
rm -rf /etc/systemd/system/plex-service.service.d /etc/systemd/system/plex-encode.service.d
systemctl daemon-reload && systemctl restart plex-service plex-encode
```

`root` peut toujours tout lire et écrire : les droits modifiés sur `/plex2` n'empêchent rien.
Pour les rétablir malgré tout : `zcat /root/droits-plex2-avant.acl.gz | setfacl --restore=-`.
