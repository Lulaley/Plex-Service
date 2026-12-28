# Installer OpenLDAP pour Plex-Service

OpenLDAP compilé depuis les sources, mots de passe en **Argon2id**, TLS obligatoire.

- Version : **2.6.16** (LTS). La 2.7.2 est la nouvelle branche : pour l'utiliser, change `VERSION`.
- Toutes les commandes se lancent en `root`.
- **Mise à jour d'un serveur existant** : suis la section ci-dessous. **Installation neuve** : passe à la partie B.

```bash
export VERSION=2.6.16
export DEPOT=/var/www/public/Plex-Service
```

## Mise à jour d'un serveur existant (lien `/opt/openldap`)

La base (`/ldap/base-fr`) et la configuration actuelle sont conservées. Faire d'abord les parties
B et C (paquets et compilation), puis :

```bash
ANCIEN=$(readlink -f /opt/openldap)          # ex. /opt/openldap-2.6.9
NOUVEAU=/opt/openldap-$VERSION

# Sauvegarde
SAUVEGARDE=/root/sauvegarde-ldap-$(date +%F); mkdir -p -m 700 $SAUVEGARDE
$ANCIEN/sbin/slapcat -f $ANCIEN/etc/openldap/slapd.conf -b dc=fr -l $SAUVEGARDE/base.ldif
cp -a $ANCIEN/etc/openldap $SAUVEGARDE/etc

# Reprise de la configuration et des schémas personnels
cd $ANCIEN/etc/openldap
cp -p slapd.conf ldap.conf $NOUVEAU/etc/openldap/
cp -p *.acl $NOUVEAU/etc/openldap/ 2>/dev/null
cp -pn schema/* $NOUVEAU/etc/openldap/schema/
mkdir -p $NOUVEAU/var/run
chown -R ldap:root $NOUVEAU/var $NOUVEAU/etc/openldap/slapd.conf

# Aucun chemin ne doit désigner l'ancien dossier par son numéro de version
grep -rn "$(basename $ANCIEN)" $NOUVEAU/etc/openldap/slapd.conf /etc/systemd/system/slapd.service
$NOUVEAU/sbin/slaptest -u -f $NOUVEAU/etc/openldap/slapd.conf

# Bascule
systemctl stop slapd
tar -C /ldap -czf $SAUVEGARDE/base-fr.tgz base-fr
ln -sfn $NOUVEAU /opt/openldap
systemctl start slapd && systemctl status slapd --no-pager | head -5
```

Retour arrière : `systemctl stop slapd; ln -sfn $ANCIEN /opt/openldap; systemctl start slapd`.

### Puis activer Argon2

Une fois la connexion au site vérifiée avec la nouvelle version :

```bash
CONF=/opt/openldap/etc/openldap/slapd.conf
cp -p $CONF $CONF.avant-argon2
sed -i '/^password-hash/d' $CONF
sed -i '1i modulepath /opt/openldap/libexec/openldap\nmoduleload argon2 m=19456 t=2 p=1\npassword-hash {ARGON2}' $CONF
/opt/openldap/sbin/slaptest -u -f $CONF && systemctl restart slapd
```

Ensuite, partie F (site). Le mot de passe root peut rester tel quel, ou être remplacé par un hash
Argon2 (partie D).

### Puis fermer l'accès anonyme et limiter l'écoute

Sans règle `access`, n'importe qui peut lire l'annuaire, hash compris. Un fichier `.acl` qui n'est
pas inclus ne sert à rien. Vérifier la configuration :

```bash
CONF=/opt/openldap/etc/openldap/slapd.conf
grep -nE '^(access|include.*acl)' $CONF
```

Si rien ne s'affiche :

```bash
cp -p $CONF $CONF.avant-acl
cat >> $CONF <<'FIN'

access to attrs=userPassword
        by self write
        by anonymous auth
        by * none
access to *
        by self read
        by * none
FIN
/opt/openldap/sbin/slaptest -u -f $CONF && systemctl restart slapd
```

Si seul ce serveur utilise l'annuaire, écouter en local uniquement :

```bash
UNIT=/etc/systemd/system/slapd.service
cp -p $UNIT $UNIT.avant-local
sed -i 's|-h "[^"]*"|-h "ldap://127.0.0.1:389/ ldapi:///"|' $UNIT
systemctl daemon-reload && systemctl restart slapd
ss -ltnp | grep slapd      # doit afficher 127.0.0.1:389
```

Les parties A, D, E et G ci-dessous concernent surtout une installation neuve. Le `slapd.conf` du
dépôt est une configuration complète : sur un serveur existant, garder la sienne.

## A. Avant de mettre à jour : relever l'existant et sauvegarder

La configuration du serveur peut différer de celle du dépôt. Relève-la d'abord.

```bash
systemctl cat slapd            # noter le binaire, et le fichier donné après -f (ou -F)
ls -l /opt/ | grep openldap
```

Définis le fichier de configuration actuel, puis sauvegarde tout :

```bash
export ANCIEN_CONF=/chemin/releve/slapd.conf
export SAUVEGARDE=/root/sauvegarde-ldap-$(date +%F)
mkdir -p $SAUVEGARDE && chmod 700 $SAUVEGARDE

# Export lisible de toute la base (contient les hash : garder ce dossier privé)
/opt/openldap*/sbin/slapcat -f $ANCIEN_CONF -b dc=fr -l $SAUVEGARDE/base.ldif
cp -a $ANCIEN_CONF $SAUVEGARDE/
cp -a /etc/systemd/system/slapd.service $SAUVEGARDE/
systemctl stop slapd && tar -C /ldap -czf $SAUVEGARDE/base-fr.tgz base-fr && systemctl start slapd

grep -c '^dn:' $SAUVEGARDE/base.ldif   # nombre d'entrées, à comparer après la mise à jour
grep -E '^(include|suffix|rootdn|directory)' $ANCIEN_CONF
```

Compare `suffix`, `rootdn`, `directory` et les `include` avec `ldap/slapd.conf`. Reporte tout schéma
ou réglage propre à ton serveur avant de continuer. Si `systemctl cat slapd` montre `-F` (configuration
`slapd.d`) au lieu de `-f`, arrête-toi ici : cette procédure suppose un `slapd.conf`.

## B. Installer les paquets et l'utilisateur

```bash
apt-get update
apt-get install -y build-essential libssl-dev zlib1g-dev libwrap0-dev libltdl-dev groff groff-base \
    libevent-dev libsasl2-dev libsystemd-dev libargon2-dev pkg-config curl gnupg ssl-cert

getent group ldap >/dev/null || groupadd ldap
id ldap >/dev/null 2>&1 || useradd -r -d /ldap -s /usr/sbin/nologin -g ldap ldap
usermod -a -G ssl-cert ldap
mkdir -p /opt/src /ldap/base-fr
chown -R ldap:ldap /ldap
chmod 700 /ldap/base-fr
```

## C. Télécharger et compiler

```bash
cd /opt/src
BASE=https://www.openldap.org/software/download/OpenLDAP/openldap-release
curl -fLO $BASE/openldap-$VERSION.tgz
curl -fLO $BASE/openldap-$VERSION.tgz.asc
```

Vérifie la signature avec la clé publiée sur <https://www.openldap.org/software/download/> :
`gpg --verify openldap-$VERSION.tgz.asc openldap-$VERSION.tgz`.

```bash
tar xzf openldap-$VERSION.tgz
chown -R root:root openldap-$VERSION
cd openldap-$VERSION

CFLAGS="-O2" ./configure --prefix=/opt/openldap-$VERSION \
    --disable-ipv6 --enable-debug --enable-syslog --enable-slapd --enable-cleartext \
    --enable-crypt --enable-wrappers --enable-backends=no --enable-overlays --with-tls \
    --enable-mdb --enable-modules --enable-argon2 --with-argon2=libargon2
make depend
make -j"$(nproc)"
make install

ls /opt/openldap-$VERSION/libexec/openldap/ | grep argon2   # doit afficher le module
```

`--enable-modules`, `--enable-argon2` et `--with-argon2=libargon2` sont les seuls ajouts par rapport
à l'ancienne compilation. L'ancienne version installée n'est pas modifiée.

## D. Configurer

Le lien `/opt/openldap` désigne la version active.

```bash
ln -sfn /opt/openldap-$VERSION /opt/openldap
mkdir -p /opt/openldap/var/run
cp $DEPOT/ldap/slapd.conf      /opt/openldap/etc/openldap/slapd.conf
cp $DEPOT/ldap/blaze.schema   /opt/openldap/etc/openldap/schema/
cp $DEPOT/ldap/ldap.conf       /opt/openldap/etc/openldap/ldap.conf
ln -sfn /opt/openldap/etc/openldap/ldap.conf /etc/ldap/ldap.conf
```

Dans `/etc/ldap/ldap.conf`, la ligne `URI` doit valoir `ldapi:///`.

### Mot de passe du compte root

Choisis un **nouveau** mot de passe (l'ancien hash est passé par git). La saisie est demandée,
elle ne reste pas dans l'historique :

```bash
/opt/openldap/sbin/slappasswd -o module-path=/opt/openldap/libexec/openldap \
    -o module-load="argon2 m=19456 t=2 p=1" -h '{ARGON2}'
```

Colle la ligne `{ARGON2}$argon2id$...` après `rootpw` dans `slapd.conf`, puis mets le même mot de
passe **en clair** dans `static/Conf/config.ini` (`[LDAP] root_password`). Protège ce fichier :
`chmod 600 $DEPOT/static/Conf/config.ini`. `[LDAP] root_dn` doit être exactement le `rootdn`.

### Certificat TLS

Le site se connecte en StartTLS, un certificat est obligatoire. S'ils existent déjà, garde-les.
Sinon, un certificat auto-signé suffit pour une connexion locale :

```bash
openssl req -x509 -newkey rsa:4096 -nodes -days 825 -subj "/CN=127.0.0.1" \
    -addext "subjectAltName=IP:127.0.0.1" \
    -keyout /etc/ssl/private/key.pem -out /etc/ssl/certs/cert.pem
chown root:ssl-cert /etc/ssl/private/key.pem && chmod 640 /etc/ssl/private/key.pem
```

### Droits et vérification

```bash
chown -R root:root /opt/openldap-$VERSION
chown -R ldap:ldap /opt/openldap/var
chown ldap:ldap /opt/openldap/etc/openldap/slapd.conf
chmod 600 /opt/openldap/etc/openldap/slapd.conf
chmod 644 /opt/openldap/etc/openldap/ldap.conf
chmod 444 /opt/openldap/etc/openldap/schema/*

/opt/openldap/sbin/slaptest -u -f /opt/openldap/etc/openldap/slapd.conf   # "config file testing succeeded"
```

## E. Démarrer

```bash
systemctl stop slapd 2>/dev/null
cp $DEPOT/ldap/slapd.service /etc/systemd/system/slapd.service
chmod 644 /etc/systemd/system/slapd.service
systemctl daemon-reload
```

**Installation neuve** : charger l'arborescence, puis démarrer.

```bash
/opt/openldap/sbin/slapadd -f /opt/openldap/etc/openldap/slapd.conf -b dc=fr -l $DEPOT/ldap/base.ldif
chown -R ldap:ldap /ldap/base-fr
systemctl enable --now slapd
```

**Mise à jour 2.6 vers 2.6** : la base de `/ldap/base-fr` est réutilisée telle quelle.

```bash
chown -R ldap:ldap /ldap/base-fr
systemctl enable --now slapd
```

**Passage en 2.7** : recharger la base depuis l'export, dans un dossier vidé.

```bash
mv /ldap/base-fr $SAUVEGARDE/base-fr.ancienne && mkdir -m 700 /ldap/base-fr
/opt/openldap/sbin/slapadd -f /opt/openldap/etc/openldap/slapd.conf -b dc=fr -l $SAUVEGARDE/base.ldif
chown -R ldap:ldap /ldap/base-fr
systemctl enable --now slapd
```

Vérification (le mot de passe root est demandé) :

```bash
systemctl status slapd --no-pager | head -5
/opt/openldap/bin/ldapsearch -ZZ -H ldap://127.0.0.1 -D cn=root,dc=blaze-world,dc=fr -W \
    -b dc=fr dn | grep -c '^dn:'
```

## F. Activer Argon2 dans le site

Seulement une fois `slapd` à jour et la connexion au site vérifiée avec un compte existant.

```bash
$DEPOT/.venv/bin/pip install argon2-cffi==25.1.0
```

Dans `static/Conf/config.ini`, section `[LDAP]`, ajoute :

```ini
argon2 = true
```

```bash
systemctl restart plex-service
```

Chaque compte encore en `{SSHA}` est converti à sa prochaine connexion réussie. Le site vérifie
la nouvelle valeur et remet l'ancienne si la connexion échoue avec elle.

Contrôler le format d'un compte :

```bash
/opt/openldap/bin/ldapsearch -ZZ -H ldap://127.0.0.1 -D cn=root,dc=blaze-world,dc=fr -W -LLL \
    -b uid=NOM,dmdName=users,dc=blaze-world,dc=fr -s base userPassword \
    | grep '^userPassword::' | awk '{print $2}' | base64 -d | cut -c1-17
```

Résultat attendu : `{ARGON2}$argon2id`.

## G. Premier compte administrateur (installation neuve)

```bash
HASH=$(/opt/openldap/sbin/slappasswd -o module-path=/opt/openldap/libexec/openldap \
    -o module-load="argon2 m=19456 t=2 p=1" -h '{ARGON2}')
cat > /root/admin.ldif <<EOF
dn: uid=admin,dmdName=users,dc=blaze-world,dc=fr
objectClass: inetOrgPerson
objectClass: otherUserInfos
uid: admin
cn: admin
sn: admin
mail: admin@example.org
userPassword: $HASH
rightsAgreement: PlexService::SuperAdmin
EOF
/opt/openldap/bin/ldapadd -ZZ -H ldap://127.0.0.1 -D cn=root,dc=blaze-world,dc=fr -W -f /root/admin.ldif
rm /root/admin.ldif
```

## H. Journaux (facultatif)

```bash
mkdir -p /var/log/openldap
cp $DEPOT/ldap/openldap.conf /etc/rsyslog.d/openldap.conf
cp $DEPOT/ldap/openldap      /etc/logrotate.d/openldap
systemctl restart rsyslog
```

## Revenir en arrière

```bash
systemctl stop slapd
cp $SAUVEGARDE/slapd.service /etc/systemd/system/slapd.service
# Si la base a été modifiée par la nouvelle version :
rm -rf /ldap/base-fr && tar -C /ldap -xzf $SAUVEGARDE/base-fr.tgz
chown -R ldap:ldap /ldap/base-fr
systemctl daemon-reload && systemctl start slapd
```

Remets l'ancien mot de passe root dans `config.ini` et passe `argon2 = false`. L'ancienne version
ne sait pas vérifier les comptes déjà convertis en Argon2 : la sauvegarde de la base les rétablit.
