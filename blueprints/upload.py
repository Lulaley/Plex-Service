import os
import uuid
from functools import wraps

from flask import Blueprint, render_template, request, session, jsonify, send_file, abort
from flask_login import login_required

from static.Controleur.ControleurDroits import superadmin_required
from static.Controleur.ControleurErrors import handle_errors
from static.Controleur.ControleurLog import write_log
from static.Controleur.ControleurSeed import start_seed
from static.Controleur.ControleurEncodeJobs import encoded_list
from static.Controleur.ControleurUpload import (
    UploadError, MAX_TORRENT_BYTES, browse, preview, start_create, list_releases, release_file,
    save_tracker_torrent
)

upload_bp = Blueprint('upload', __name__)


def upload_errors(f):
    """Les erreurs prévues sont affichées telles quelles à l'utilisateur."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        try:
            return f(*args, **kwargs)
        except UploadError as e:
            return jsonify({'success': False, 'message': str(e)}), 400
    return wrapper


def _form():
    data = request.get_json(silent=True) or {}
    return data.get('path'), data


@upload_bp.route('/upload')
@login_required
@superadmin_required
def upload_page():
    session['from_index'] = False
    return render_template('upload.html')


@upload_bp.route('/upload/encoded')
@login_required
@superadmin_required
@handle_errors("Impossible de lister les encodages")
def upload_encoded():
    return jsonify({'success': True, 'entries': encoded_list()})


@upload_bp.route('/upload/browse')
@login_required
@superadmin_required
@handle_errors("Impossible de lire ce dossier")
@upload_errors
def upload_browse():
    return jsonify({'success': True, **browse(request.args.get('path'))})


@upload_bp.route('/upload/preview', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Impossible de préparer l'aperçu")
@upload_errors
def upload_preview():
    return jsonify({'success': True, **preview(*_form())})


@upload_bp.route('/upload/create', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Impossible de créer la release")
@upload_errors
def upload_create():
    path, options = _form()
    write_log(f"Création de release demandée par {session.get('username')}")
    return jsonify({'success': True, 'release': start_create(path, options)})


@upload_bp.route('/upload/releases')
@login_required
@superadmin_required
@handle_errors("Impossible de lister les releases")
def upload_releases():
    return jsonify({'success': True, 'releases': list_releases()})


@upload_bp.route('/upload/file/<name>/<kind>')
@login_required
@superadmin_required
@upload_errors
def upload_file(name, kind):
    path = release_file(name, kind)
    if not path:
        abort(404)
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@upload_bp.route('/upload/seed', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Impossible de démarrer le seed")
@upload_errors
def upload_seed():
    upload = request.files.get('torrent')
    if not upload:
        raise UploadError("Choisis le .torrent téléchargé sur le tracker")
    torrent, data_path = save_tracker_torrent(request.form.get('name', ''), upload.read(MAX_TORRENT_BYTES + 1))
    if not start_seed(str(uuid.uuid4()), torrent, data_path):
        raise UploadError("qBittorrent a refusé le seed, voir les logs")
    return jsonify({'success': True, 'message': 'Seed démarré'})
