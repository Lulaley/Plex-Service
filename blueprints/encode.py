from flask import Blueprint, render_template, request, session, jsonify, send_file, abort
from flask_login import login_required
from static.Controleur.ControleurDroits import superadmin_required
from static.Controleur.ControleurErrors import handle_errors
from static.Controleur.ControleurEncode import start_scan, get_report
from static.Controleur.ControleurEncodeJobs import ACTIONS, EncodeError, add_jobs, list_jobs, sample_file
from static.Controleur.ControleurLog import write_log

encode_bp = Blueprint('encode', __name__)


@encode_bp.route('/encode')
@login_required
@superadmin_required
def encode_page():
    session['from_index'] = False
    return render_template('encode.html')


@encode_bp.route('/encode/report')
@login_required
@superadmin_required
@handle_errors("Impossible de lire l'analyse")
def encode_report():
    return jsonify({'success': True, **get_report()})


@encode_bp.route('/encode/scan', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Impossible de lancer l'analyse")
def encode_scan():
    write_log(f"Analyse des médias demandée par {session.get('username')}")
    if not start_scan():
        return jsonify({'success': False, 'message': 'Une analyse est déjà en cours'}), 409
    return jsonify({'success': True})


@encode_bp.route('/encode/jobs')
@login_required
@superadmin_required
@handle_errors("Impossible de lire la file d'encodage")
def encode_jobs():
    return jsonify({'success': True, **list_jobs()})


@encode_bp.route('/encode/jobs', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Impossible d'ajouter à la file")
def encode_add():
    data = request.get_json(silent=True) or {}
    paths = [p for p in data.get('paths') or [] if isinstance(p, str)]
    try:
        crf = data.get('crf')
        added = add_jobs(paths, bool(data.get('convert_audio')), crf if isinstance(crf, int) else None)
    except EncodeError as e:
        return jsonify({'success': False, 'message': str(e)}), 400
    write_log(f"{added} encodage(s) demandé(s) par {session.get('username')}")
    return jsonify({'success': True, 'added': added})


@encode_bp.route('/encode/jobs/<int:job_id>/sample/<name>')
@login_required
@superadmin_required
def encode_sample(job_id, name):
    try:
        path = sample_file(job_id, name)
    except EncodeError:
        path = None
    if not path:
        abort(404)
    return send_file(path, max_age=0)


@encode_bp.route('/encode/jobs/<int:job_id>/<action>', methods=['POST'])
@login_required
@superadmin_required
@handle_errors("Action impossible")
def encode_action(job_id, action):
    if action not in ACTIONS:
        return jsonify({'success': False, 'message': 'Action inconnue'}), 404
    write_log(f"Encodage {job_id} : {action} par {session.get('username')}")
    try:
        ACTIONS[action](job_id)
    except EncodeError as e:
        return jsonify({'success': False, 'message': str(e)}), 400
    return jsonify({'success': True})
