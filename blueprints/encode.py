from flask import Blueprint, render_template, session, jsonify
from flask_login import login_required
from static.Controleur.ControleurDroits import superadmin_required
from static.Controleur.ControleurErrors import handle_errors
from static.Controleur.ControleurEncode import start_scan, get_report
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
