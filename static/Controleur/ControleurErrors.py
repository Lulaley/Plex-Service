"""
Module de gestion uniforme des erreurs.
Fournit un décorateur et des handlers Flask pour logger les erreurs de manière cohérente.
"""
from functools import wraps
from flask import jsonify
from flask_wtf.csrf import CSRFError
from static.Controleur.ControleurLog import write_log
import traceback


def handle_errors(default_message="Une erreur est survenue"):
    """
    Décorateur pour gérer les erreurs de manière uniforme dans les routes Flask.
    
    Args:
        default_message (str): Message d'erreur générique à retourner à l'utilisateur
    
    Usage:
        @app.route('/my_route')
        @handle_errors("Erreur lors du traitement")
        def my_route():
            # code susceptible de lever des exceptions
            pass
    
    Returns:
        Décorateur qui wrap la fonction et gère les exceptions
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                # Log complet avec stack trace pour debug serveur
                error_msg = f"Erreur dans {func.__name__}: {str(e)}\n{traceback.format_exc()}"
                write_log(error_msg, "ERROR")
                
                # Réponse utilisateur sans détails sensibles
                return jsonify({
                    'success': False,
                    'message': default_message
                }), 500
        return wrapper
    return decorator


def _reponse_erreur(code, titre, message):
    """
    Page HTML pour une navigation du navigateur, JSON pour les scripts.
    Aucun détail technique n'est renvoyé : il reste dans les logs.
    """
    from flask import request, render_template

    # Navigation navigateur (Accept: text/html) → page HTML
    # fetch/AJAX (Accept: */* ou JSON) → JSON pour les scripts
    wants_html = request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html'
    if wants_html and not request.is_json and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        return render_template('errors/error.html', code=code, titre=titre, message=message), code
    return jsonify({'error': titre}), code


def _erreur_500():
    return _reponse_erreur(500, 'Erreur serveur interne',
                           "Quelque chose s'est mal passé. Le détail est dans les logs du serveur.")


def register_error_handlers(app):
    """
    Enregistre les handlers d'erreurs globaux pour l'application Flask.
    
    Args:
        app: Instance Flask
    
    Usage:
        from static.Controleur.ControleurErrors import register_error_handlers
        app = Flask(__name__)
        register_error_handlers(app)
    """
    
    @app.errorhandler(Exception)
    def handle_exception(e):
        """Handler global pour toutes les exceptions non gérées."""
        # Les erreurs HTTP (400 CSRF, 405, 429 rate limit...) gardent leur vrai code
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            write_log(f"Erreur HTTP {e.code}: {e.name}", "WARNING")
            return e

        # Log détaillé serveur
        error_msg = f"Exception non gérée: {str(e)}\n{traceback.format_exc()}"
        write_log(error_msg, "ERROR")
        
        # Réponse utilisateur
        if app.debug:
            # Mode dev : montrer l'erreur complète
            return jsonify({'error': str(e), 'trace': traceback.format_exc()}), 500
        # Mode prod : message générique sécurisé
        return _erreur_500()

    @app.errorhandler(CSRFError)
    def handle_csrf(e):
        """
        Jeton CSRF refusé : la requête reste rejetée.
        Sur la connexion et l'inscription, on recharge le formulaire au lieu de
        répondre 400, sinon fail2ban bannit un utilisateur dont la page a expiré.
        """
        from flask import request, flash, redirect, url_for
        write_log(f"Jeton CSRF refusé: {e.description} - URL: {request.path}", "WARNING")
        if request.endpoint in ('auth.login', 'auth.register'):
            flash('La page avait expiré. Recommencez.', 'error')
            return redirect(url_for('auth.login'))
        return e

    @app.errorhandler(404)
    def handle_404(e):
        """Handler pour les erreurs 404."""
        from flask import request
        write_log(f"Erreur 404: {e} - URL: {request.url if request else 'unknown'}", "WARNING")
        return _reponse_erreur(404, 'Page non trouvée',
                               "Cette page n'existe pas ou a été déplacée.")

    @app.errorhandler(403)
    def handle_403(e):
        """Handler pour les erreurs 403 Forbidden."""
        from flask import request
        write_log(f"Erreur 403: Accès refusé - URL: {request.url}", "WARNING")
        return _reponse_erreur(403, 'Accès refusé',
                               "Vous n'avez pas les droits nécessaires pour cette page.")

    @app.errorhandler(429)
    def handle_429(e):
        """Handler pour les dépassements de rate limit (Flask-Limiter)."""
        from flask import request, render_template, flash
        from flask_limiter.util import get_remote_address
        write_log(f"Rate limit dépassé pour IP: {get_remote_address()} - URL: {request.path}", "WARNING")

        # Page de connexion : message affiché dans le formulaire
        if request.endpoint == 'auth.login':
            flash('Trop de tentatives de connexion. Réessayez dans 1 minute.', 'error')
            return render_template('index.html'), 429

        return jsonify({'error': 'Trop de requêtes, réessayez plus tard'}), 429

    @app.errorhandler(500)
    def handle_500(e):
        """Handler pour les erreurs 500."""
        error_msg = f"Erreur 500: {str(e)}"
        write_log(error_msg, "ERROR")
        return _erreur_500()
    
    write_log("Handlers d'erreurs globaux enregistrés")
