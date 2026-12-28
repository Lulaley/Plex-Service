# OpenLDAP pour Plex-Service

Installation neuve d'OpenLDAP **2.6.16** (LTS) compilé depuis les sources : mots de passe en
**Argon2id**, chiffrement obligatoire, aucun accès anonyme.

Pour mettre à jour un annuaire existant, voir **[UPGRADE.md](UPGRADE.md)**.

- [1. Paquets et utilisateur](#1-paquets-et-utilisateur)
- [2. Compiler](#2-compiler)
- [3. Installer la configuration](#3-installer-la-configuration)
- [4. Certificat](#4-certificat)
- [5. Mot de passe root](#5-mot-de-passe-root)
- [6. Démarrer](#6-démarrer)
- [7. Premier compte SuperAdmin](#7-premier-compte-superadmin)
- [8. Journaux](#8-journaux)
- [Sauvegarder](#sauvegarder)
- [Gérer l'annuaire depuis un PC](#gérer-lannuaire-depuis-un-pc)

Toutes les commandes se lancent en `root`.

```bash
export VERSION=2.6.16
export DEPOT=/var/www/public/Plex-Service
```

| Fichier du dossier | Rôle |
|---|---|
| `slapd.conf` | configuration du serveur |
| `slapd.service` | service systemd |
| `blaze.schema` | attributs propres au site (droits, demandes) |
| `base.ldif` | arborescence de départ |
| `ldap.conf` | réglages des clients sur le serveur |
| `openldap.conf`, `openldap` | rsyslog et logrotate |

Le domaine est `dc=blaze-world,dc=fr`. Pour un autre, le remplacer dans `slapd.conf`,
`base.ldif`, `ldap.conf` et `static/Conf/config.ini`.

## 1. Paquets et utilisateur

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

## 2. Compiler

```bash
cd /opt/src
BASE=https://www.openldap.org/software/download/OpenLDAP/openldap-release
curl -fLO $BASE/openldap-$VERSION.tgz
curl -fLO $BASE/openldap-$VERSION.tgz.asc
```

Vérifier la signature avec la clé publiée sur <https://www.openldap.org/software/download/> :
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

ls /opt/openldap-$VERSION/libexec/openldap/ | grep argon2   # le module doit apparaître
```

## 3. Installer la configuration

Le lien `/opt/openldap` désigne la version active.

```bash
ln -sfn /opt/openldap-$VERSION /opt/openldap
mkdir -p /opt/openldap/var/run /etc/ldap
cp $DEPOT/ldap/slapd.conf    /opt/openldap/etc/openldap/slapd.conf
cp $DEPOT/ldap/blaze.schema  /opt/openldap/etc/openldap/schema/
cp $DEPOT/ldap/ldap.conf     /opt/openldap/etc/openldap/ldap.conf
ln -sfn /opt/openldap/etc/openldap/ldap.conf /etc/ldap/ldap.conf
cp $DEPOT/ldap/slapd.service /etc/systemd/system/slapd.service
```

## 4. Certificat

Le site se connecte en StartTLS : un certificat est obligatoire.

Avec un certificat Let's Encrypt existant, copier la chaîne complète et la clé vers les chemins
de `slapd.conf`. Sinon, un certificat auto-signé suffit :

```bash
openssl req -x509 -newkey rsa:4096 -nodes -days 825 -subj "/CN=127.0.0.1" \
    -addext "subjectAltName=IP:127.0.0.1" \
    -keyout /etc/ssl/private/key.pem -out /etc/ssl/certs/cert.pem
```

```bash
chown root:ssl-cert /etc/ssl/private/key.pem && chmod 640 /etc/ssl/private/key.pem
```

`slapd` lit le certificat au démarrage : le redémarrer après chaque renouvellement.

Ne pas ajouter de liste `TLSCipherSuite` restrictive : une liste limitée à RSA bloque tout client
en TLS 1.2 quand le certificat est en ECDSA.

## 5. Mot de passe root

La saisie est demandée, elle ne reste pas dans l'historique :

```bash
CONF=/opt/openldap/etc/openldap/slapd.conf
HASH=$(/opt/openldap/sbin/slappasswd -o module-path=/opt/openldap/libexec/openldap \
    -o module-load="argon2 m=19456 t=2 p=1" -h '{ARGON2}')
```

Puis :

```bash
[ -n "$HASH" ] && sed -i "s|^\(rootpw[[:space:]]*\).*|\1$HASH|" $CONF
unset HASH
grep -oE '^rootpw[[:space:]]+\{[A-Z0-9]+\}' $CONF     # rootpw  {ARGON2}
```

Ce mot de passe va aussi, en clair, dans `static/Conf/config.ini` (`[LDAP] root_password`).

## 6. Démarrer

```bash
chown -R root:root /opt/openldap-$VERSION
chown -R ldap:ldap /opt/openldap/var
chown ldap:ldap $CONF && chmod 600 $CONF
chmod 644 /opt/openldap/etc/openldap/ldap.conf
chmod 444 /opt/openldap/etc/openldap/schema/*

/opt/openldap/sbin/slaptest -u -f $CONF                          # testing succeeded
/opt/openldap/sbin/slapadd -f $CONF -b dc=fr -l $DEPOT/ldap/base.ldif
chown -R ldap:ldap /ldap/base-fr
systemctl daemon-reload && systemctl enable --now slapd
```

Vérification (le mot de passe root est demandé) :

```bash
/opt/openldap/bin/ldapsearch -ZZ -H ldap://127.0.0.1 -D cn=root,dc=blaze-world,dc=fr -W \
    -b dc=fr dn | grep -c '^dn:'                                  # 4

/opt/openldap/bin/ldapsearch -ZZ -x -H ldap://127.0.0.1 -b dc=fr dn
# doit échouer avec "No such object" : l'accès anonyme est fermé
```

## 7. Premier compte SuperAdmin

Les comptes créés par le site attendent une validation : le premier se crée dans l'annuaire.
Remplacer `admin` et l'adresse.

```bash
HASH=$(/opt/openldap/sbin/slappasswd -o module-path=/opt/openldap/libexec/openldap \
    -o module-load="argon2 m=19456 t=2 p=1" -h '{ARGON2}')
```

Puis :

```bash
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
rm /root/admin.ldif; unset HASH
```

`rightsAgreement` est multivalué : d'autres applications peuvent partager l'annuaire. Le site ne
lit et ne modifie que les valeurs commençant par `PlexService::`.

## 8. Journaux

```bash
mkdir -p /var/log/openldap
cp $DEPOT/ldap/openldap.conf /etc/rsyslog.d/openldap.conf
cp $DEPOT/ldap/openldap      /etc/logrotate.d/openldap
apt-get install -y rsyslog && systemctl restart rsyslog slapd
```

## Sauvegarder

```bash
mkdir -p -m 700 /root/sauvegarde-ldap
/opt/openldap/sbin/slapcat -f /opt/openldap/etc/openldap/slapd.conf -b dc=fr \
    -l /root/sauvegarde-ldap/base-$(date +%F).ldif
```

Ce fichier contient les hash des mots de passe : le garder privé.

## Gérer l'annuaire depuis un PC

Par défaut, `slapd` n'écoute que sur le serveur. Pour l'atteindre depuis le réseau local ou un
VPN, ajouter l'adresse locale du serveur dans `slapd.service`, puis redémarrer :

```ini
After=network-online.target
Wants=network-online.target
ExecStart=/opt/openldap/libexec/slapd -h "ldap://127.0.0.1:389/ ldap://192.168.1.10:389/ ldapi:///" ...
```

Ne jamais rediriger le port 389 depuis la box.

Réglages du client : StartTLS, port 389, authentification simple avec le `rootdn`,
base `dc=fr`. Ne pas changer un mot de passe depuis un client graphique : utiliser `ldappasswd`
sur le serveur, qui le hache en Argon2.

### Apache Directory Studio

- Il lui faut Java 11 ou plus : indiquer le bon avec `-vm` dans `ApacheDirectoryStudio.ini`.
- Avec TLS 1.3, l'identification reste sans réponse (`ERR_04169_RESPONSE_QUEUE_EMPTIED`) alors
  que le journal du serveur indique `err=0`. Désactiver TLS 1.3 pour Studio seul :
  1. copier la ligne `jdk.tls.disabledAlgorithms=...` du fichier `conf/security/java.security`
     du JDK dans un fichier `studio-tls12.security`, et ajouter `TLSv1.3` à la liste ;
  2. ajouter sous `-vmargs`, dans le `.ini` :
     `-Djava.security.properties=C:\Users\<nom>\studio-tls12.security`
