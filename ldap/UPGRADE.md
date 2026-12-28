# Mettre à jour un OpenLDAP existant

La base (`/ldap/base-fr`) et la configuration en place sont conservées. Cette procédure suppose
un fichier `slapd.conf` et le lien `/opt/openldap` vers la version active. Si
`systemctl cat slapd` montre `-F` au lieu de `-f`, ne pas la suivre.

## 1. Compiler la nouvelle version

Suivre les parties [1](README.md#1-paquets-et-utilisateur) et [2](README.md#2-compiler) du
README avec la nouvelle valeur de `VERSION`. La version en service n'est pas touchée.

## 2. Sauvegarder et reprendre la configuration

```bash
ANCIEN=$(readlink -f /opt/openldap)
NOUVEAU=/opt/openldap-$VERSION
SAUVEGARDE=/root/sauvegarde-ldap; mkdir -p -m 700 $SAUVEGARDE

$ANCIEN/sbin/slapcat -f $ANCIEN/etc/openldap/slapd.conf -b dc=fr -l $SAUVEGARDE/base.ldif
grep -c '^dn:' $SAUVEGARDE/base.ldif          # noter le nombre d'entrées

cd $ANCIEN/etc/openldap
cp -a . $SAUVEGARDE/etc
cp -p slapd.conf ldap.conf $NOUVEAU/etc/openldap/
cp -p *.acl $NOUVEAU/etc/openldap/ 2>/dev/null
cp -pn schema/* $NOUVEAU/etc/openldap/schema/
mkdir -p $NOUVEAU/var/run && chown -R ldap:root $NOUVEAU/var $NOUVEAU/etc/openldap/slapd.conf

grep -rn "$(basename $ANCIEN)" $NOUVEAU/etc/openldap/slapd.conf /etc/systemd/system/slapd.service
$NOUVEAU/sbin/slaptest -u -f $NOUVEAU/etc/openldap/slapd.conf
```

Le `grep` ne doit rien afficher et le test doit réussir avant de continuer.

## 3. Basculer

```bash
systemctl stop slapd
tar -C /ldap -czf $SAUVEGARDE/base-fr.tgz base-fr
ln -sfn $NOUVEAU /opt/openldap
systemctl start slapd && systemctl is-active slapd
/opt/openldap/sbin/slapcat -f /opt/openldap/etc/openldap/slapd.conf -b dc=fr | grep -c '^dn:'
```

Tester la connexion au site.

Retour arrière : `systemctl stop slapd; ln -sfn $ANCIEN /opt/openldap; systemctl start slapd`.

Pour un changement de branche (2.6 vers 2.7), recharger la base avec `slapadd` depuis
`base.ldif` dans un dossier `/ldap/base-fr` vide.

## 4. Passer les mots de passe en Argon2id

```bash
CONF=/opt/openldap/etc/openldap/slapd.conf
cp -p $CONF $CONF.avant-argon2
sed -i '/^password-hash/d' $CONF
sed -i '1i modulepath /opt/openldap/libexec/openldap\nmoduleload argon2 m=19456 t=2 p=1\npassword-hash {ARGON2}' $CONF
/opt/openldap/sbin/slaptest -u -f $CONF && systemctl restart slapd
```

Puis changer le mot de passe root ([partie 5](README.md#5-mot-de-passe-root)) et activer le site :
`[LDAP] argon2 = true` dans `config.ini`, `pip install -r requirements.txt`, redémarrage.
Chaque compte est converti à sa connexion suivante.

## 5. Vérifier les droits d'accès

Sans règle `access`, tout l'annuaire est lisible sans authentification.

```bash
grep -nE '^(access|include.*acl)' $CONF
```

Si rien ne s'affiche, ajouter à la fin de `slapd.conf` les règles de [`slapd.conf`](slapd.conf)
(section « Droits »), puis redémarrer. Contrôle : la commande suivante doit afficher `0`.

```bash
/opt/openldap/bin/ldapsearch -ZZ -x -LLL -H ldap://127.0.0.1 -b dc=fr '(userPassword=*)' dn | grep -c '^dn:'
```

## Ménage

Après quelques jours : supprimer `/root/sauvegarde-ldap` (il contient les anciens hash) et
l'ancienne version dans `/opt`.
