from flask_login import login_required
from static.Controleur.ControleurDroits import superadmin_required
from flask import Blueprint, request, jsonify, render_template, session, redirect, url_for
from static.Controleur.ControleurLdap import ControleurLdap, RIGHTS_PREFIX, plex_rights
from static.Controleur.ControleurLog import write_log

# Blueprint pour les routes admin (users)
admin_bp = Blueprint('admin', __name__)

def _rights(entry):
    """Droit de ce site, chaîne vide si le compte attend sa validation."""
    return plex_rights(entry[1].get('rightsAgreement')) or ''

def _used_elsewhere(entry):
    """Vrai si une autre application a des droits sur ce compte."""
    return any(not v.startswith(RIGHTS_PREFIX.encode()) for v in entry[1].get('rightsAgreement', []))

def _ensure_user_class(ldap, username, entry):
    """rightsAgreement exige l'objectClass otherUserInfos."""
    if b'otherUserInfos' in entry[1].get('objectClass', []):
        return True
    return ldap.add_attribute(username, 'objectClass', 'otherUserInfos')

@admin_bp.route('/users', methods=['GET', 'DELETE', 'POST'])
@login_required
@superadmin_required
def manage_users():
    if 'username' not in session:
        write_log("Aucun utilisateur connecté, redirection vers l'index")
        return redirect(url_for('auth.login'))

    username = session.get('username')
    rights_agreement = session.get('rights_agreement')

    if rights_agreement != 'PlexService::SuperAdmin':
        write_log(f"Accès refusé pour l'utilisateur {username} avec droits {rights_agreement}, redirection vers /home", 'ERROR')
        session['from_index'] = False
        return redirect(url_for('home.home'))

    write_log(f"Affichage de la page de gestion des utilisateurs pour l'utilisateur: {username}")
    session['from_index'] = False

    if request.method == 'GET':
        return list_users()
    elif request.method == 'DELETE':
        return delete_user()
    elif request.method == 'POST':
        action = request.json.get('action')
        if action == 'validate':
            return validate_user()
        elif action == 'make_admin':
            return make_admin()

@admin_bp.route('/check_new_users', methods=['GET'])
@login_required
@superadmin_required
def check_new_users():
    if 'username' not in session:
        return jsonify({'new_users_count': 0})

    ldap = ControleurLdap()
    users = ldap.get_all_users()
    new_users_count = sum(1 for user in users if not user.get('rightsAgreement') and not user.get('other_app'))
    ldap.disconnect()
    return jsonify({'new_users_count': new_users_count})

@login_required
@superadmin_required
def make_admin():
    if 'username' not in session or session.get('rights_agreement') != 'PlexService::SuperAdmin':
        write_log("Accès refusé: l'utilisateur n'est pas SuperAdmin", 'ERROR')
        return jsonify({'error': 'Accès refusé'}), 403

    data = request.json
    username = data.get('username')

    if not username:
        write_log("Informations manquantes pour rendre l'utilisateur admin", 'ERROR')
        return jsonify({'error': 'Informations manquantes'}), 400

    ldap = ControleurLdap()
    user_entry = ldap.get_user_entry(username)
    if not user_entry:
        write_log(f"Utilisateur {username} non trouvé", 'ERROR')
        return jsonify({'error': 'Utilisateur non trouvé'}), 404

    # Vérifier si l'utilisateur est déjà admin
    rights = _rights(user_entry)
    if rights == 'PlexService::SuperAdmin':
        return jsonify({'error': 'Utilisateur déjà SuperAdmin'}), 400
    if rights == 'PlexService::Admin':
        write_log(f"L'utilisateur {username} est déjà admin", 'ERROR')
        return jsonify({'error': 'Utilisateur déjà admin'}), 400

    if not _ensure_user_class(ldap, username, user_entry):
        return jsonify({'error': 'Erreur lors de la mise à jour du compte'}), 500

    # Remplacer l'attribut rightsAgreement avec la valeur PlexService::Admin
    ldap_attribute_replaced = ldap.set_rights(username, 'PlexService::Admin')
    if not ldap_attribute_replaced:
        write_log("Erreur lors de la mise à jour de l'attribut LDAP", 'ERROR')
        return jsonify({'error': 'Erreur lors de la mise à jour du compte'}), 500

    write_log(f"Utilisateur {username} est maintenant admin")
    ldap.disconnect()
    return jsonify({'message': 'Utilisateur promu admin avec succès'}), 200

@login_required
@superadmin_required
def validate_user():
    data = request.json
    username = data.get('username')

    if not username:
        write_log("Informations manquantes pour la validation du compte", 'ERROR')
        return jsonify({'error': 'Informations manquantes'}), 400

    ldap = ControleurLdap()
    user_entry = ldap.get_user_entry(username)
    if not user_entry:
        write_log(f"Utilisateur {username} non trouvé", 'ERROR')
        return jsonify({'error': 'Utilisateur non trouvé'}), 404

    # Vérifier si l'utilisateur a déjà un attribut rightsAgreement
    if _rights(user_entry):
        write_log(f"L'utilisateur {username} a déjà un attribut rightsAgreement", 'ERROR')
        return jsonify({'error': 'Utilisateur déjà validé'}), 400

    if not _ensure_user_class(ldap, username, user_entry):
        return jsonify({'error': 'Erreur lors de la validation du compte'}), 500

    # Ajouter l'attribut rightsAgreement
    ldap_attribute_added = ldap.set_rights(username, 'PlexService::User')
    if not ldap_attribute_added:
        write_log("Erreur lors de l'ajout de l'attribut LDAP", 'ERROR')
        return jsonify({'error': 'Erreur lors de la validation du compte'}), 500

    write_log(f"Compte validé pour l'utilisateur {username}")
    ldap.disconnect()
    return jsonify({'message': 'Compte validé avec succès'}), 200

@login_required
@superadmin_required
def list_users():
    """Liste tous les utilisateurs avec pagination"""
    # Récupérer les paramètres de pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    
    ldap = ControleurLdap()
    all_users = ldap.get_all_users()
    ldap.disconnect()
    
    # Calculer pagination
    total_users = len(all_users)
    total_pages = (total_users + per_page - 1) // per_page  # Arrondi supérieur
    start_idx = (page - 1) * per_page
    end_idx = start_idx + per_page
    
    paginated_users = all_users[start_idx:end_idx]
    
    write_log(f"Liste des utilisateurs récupérée: page {page}/{total_pages}, {len(paginated_users)} users")
    
    return render_template('users.html', 
                         users=paginated_users,
                         current_page=page,
                         total_pages=total_pages,
                         total_users=total_users,
                         per_page=per_page)

@login_required
@superadmin_required
def delete_user():
    data = request.json
    username = data.get('username')

    if not username:
        write_log("Informations manquantes pour la suppression du compte", 'ERROR')
        return jsonify({'error': 'Informations manquantes'}), 400

    ldap = ControleurLdap()
    user_entry = ldap.get_user_entry(username)
    if not user_entry:
        write_log(f"Utilisateur {username} non trouvé", 'ERROR')
        return jsonify({'error': 'Utilisateur non trouvé'}), 404

    # Vérifier les droits de l'utilisateur connecté
    current_user_rights = session.get('rights_agreement')
    user_rights = _rights(user_entry)

    if current_user_rights == 'PlexService::SuperAdmin':
        if user_rights == 'PlexService::SuperAdmin':
            write_log(f"Impossible de supprimer l'utilisateur {username} car il est SuperAdmin", 'ERROR')
            return jsonify({'error': 'Impossible de supprimer un SuperAdmin'}), 403
    elif current_user_rights == 'PlexService::Admin':
        if user_rights in ['PlexService::Admin', 'PlexService::SuperAdmin']:
            write_log(f"Impossible de supprimer l'utilisateur {username} car il a des droits égaux ou supérieurs", 'ERROR')
            return jsonify({'error': 'Impossible de supprimer cet utilisateur'}), 403

    # Compte partagé : on retire l'accès à ce site sans toucher aux autres applications
    if _used_elsewhere(user_entry):
        if not user_rights:
            return jsonify({'error': 'Compte utilisé par une autre application, sans accès à ce site'}), 400
        if not ldap.set_rights(username, None):
            return jsonify({'error': 'Erreur lors de la suppression du compte'}), 500
        write_log(f"Accès PlexService retiré à {username}, compte conservé")
        ldap.disconnect()
        return jsonify({'message': 'Accès retiré. Le compte reste utilisé par une autre application'}), 200

    user_deleted = ldap.delete_user(username)
    if not user_deleted:
        write_log("Erreur lors de la suppression de l'utilisateur dans la base LDAP", 'ERROR')
        return jsonify({'error': 'Erreur lors de la suppression du compte'}), 500

    write_log(f"Compte supprimé pour l'utilisateur {username}")
    ldap.disconnect()
    return jsonify({'message': 'Compte supprimé avec succès'}), 200
