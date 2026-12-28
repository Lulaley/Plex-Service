"""
Hachage des mots de passe LDAP.

Argon2id quand [LDAP] argon2 = true (le serveur doit charger le module argon2),
sinon {SSHA} comme auparavant.
"""
from static.Controleur.ControleurConf import ControleurConf

ARGON2_PREFIX = '{ARGON2}'


def argon2_enabled():
    return str(ControleurConf().get_config('LDAP', 'argon2')).strip().lower() == 'true'


def hash_password(password):
    """Valeur à écrire dans userPassword."""
    if argon2_enabled():
        from argon2 import PasswordHasher
        # Mêmes paramètres que dans slapd.conf : 19 Mio, 2 passes, 1 fil
        return ARGON2_PREFIX + PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1).hash(password)
    from passlib.hash import ldap_salted_sha1
    return ldap_salted_sha1.hash(password)
