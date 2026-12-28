"""
Analyse des fichiers candidats au réencodage x265 (lecture seule).

Le scan (ffprobe / mediainfo) tourne dans un thread et met ses résultats en cache
dans SQLite : un fichier inchangé (même taille, même date) n'est pas relu.
Un verrou fichier garantit un seul scan à la fois entre les workers Gunicorn.
Le statut "partagé" est lu dans qBittorrent à chaque affichage.
"""
import json
import os
import re
import subprocess
import tempfile
import threading

from static.Controleur import qbittorrent_client
from static.Controleur.ControleurConf import ControleurConf
from static.Controleur.ControleurDatabase import get_db
from static.Controleur.ControleurLog import write_log

LOCK_PATH = os.path.join(tempfile.gettempdir(), 'plex-encode-scan.lock')
RELEASE_TEAM = 'BlazeOne'
# Mention du codec dans un nom de release
CODEC_TOKEN = r'(?<=[.\s_\-\[(])(H\.?264|x264|AVC)(?=$|[.\s_\-\])])'
# Sources déjà recompressées : à vérifier avant de les réencoder
DOUBTFUL_SOURCE = r'hdlight|4klight|webrip'
BATCH_SIZE = 20


def output_name(filename):
    """Nom de la release produite : codec x265 et team BlazeOne."""
    stem = os.path.splitext(filename)[0]
    stem, found = re.subn(CODEC_TOKEN, 'x265', stem, flags=re.IGNORECASE)
    if not found:
        return f'{stem}.x265-{RELEASE_TEAM}.mkv'
    # Dans un nom de release, le dernier "-xxx" collé est la team d'origine
    stem, replaced = re.subn(r'-[^-.\s]+$', f'-{RELEASE_TEAM}', stem)
    if not replaced:
        stem = f'{stem}-{RELEASE_TEAM}'
    return stem + '.mkv'


def _roots():
    """Dossiers médias déclarés dans config.ini."""
    conf = ControleurConf()
    sections = ['DLT']
    if str(conf.get_config('SAVE', 'use_save')).lower() == 'true':
        sections.append('SAVE')
    roots = []
    for section in sections:
        for key in ('movies', 'series'):
            path = conf.get_config(section, key)
            if path and os.path.isdir(path) and path not in roots:
                roots.append(path)
    return roots


def _ensure_tables():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS media_scan (
                path TEXT PRIMARY KEY,
                size INTEGER NOT NULL,
                mtime INTEGER NOT NULL,
                codec TEXT,
                width INTEGER,
                height INTEGER,
                duration REAL,
                has_settings INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS media_scan_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                done INTEGER NOT NULL,
                total INTEGER NOT NULL,
                finished_at TEXT,
                error TEXT
            )
        """)


def _set_state(done, total, finished=False, error=None):
    with get_db() as db:
        db.execute(
            "INSERT OR REPLACE INTO media_scan_state (id, done, total, finished_at, error) "
            "VALUES (1, ?, ?, CASE WHEN ? THEN datetime('now', 'localtime') END, ?)",
            (done, total, finished, error))


def _probe(path):
    """Lit codec, résolution, durée et, pour le h264, la présence d'Encoding settings."""
    info = {'codec': None, 'width': None, 'height': None, 'duration': None, 'has_settings': None}
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=codec_name,width,height:format=duration', '-of', 'json', path],
            capture_output=True, text=True, check=True, timeout=60)
        data = json.loads(result.stdout)
        stream = data['streams'][0]
        info.update(codec=stream.get('codec_name'), width=stream.get('width'), height=stream.get('height'))
        info['duration'] = float(data.get('format', {}).get('duration') or 0) or None
    except Exception as e:
        write_log(f"Analyse ffprobe impossible pour {path}: {e}", "WARNING")
        return info

    if info['codec'] == 'h264':
        try:
            result = subprocess.run(
                ['mediainfo', '--Inform=Video;%Encoded_Library_Settings%', path],
                capture_output=True, text=True, check=True, timeout=60)
            info['has_settings'] = 1 if result.stdout.strip() else 0
        except Exception as e:
            write_log(f"Analyse mediainfo impossible pour {path}: {e}", "WARNING")
    return info


def _list_videos():
    for root in _roots():
        for folder, subfolders, files in os.walk(root):
            subfolders[:] = [d for d in subfolders if not d.startswith('.')]
            for name in files:
                if name.lower().endswith('.mkv') and not name.lower().endswith('.part.mkv'):
                    yield os.path.join(folder, name)


def _scan(lock_file):
    try:
        _ensure_tables()
        paths = list(_list_videos())
        with get_db() as db:
            known = {r['path']: (r['size'], r['mtime'])
                     for r in db.execute("SELECT path, size, mtime FROM media_scan")}
        _set_state(0, len(paths))

        rows = []
        for index, path in enumerate(paths, 1):
            try:
                stat = os.stat(path)
            except OSError:
                continue
            key = (stat.st_size, int(stat.st_mtime))
            if known.get(path) != key:
                info = _probe(path)
                rows.append((path, *key, info['codec'], info['width'], info['height'],
                             info['duration'], info['has_settings']))
            if index % BATCH_SIZE == 0 or index == len(paths):
                if rows:
                    with get_db() as db:
                        db.executemany("INSERT OR REPLACE INTO media_scan VALUES (?,?,?,?,?,?,?,?)", rows)
                    rows = []
                _set_state(index, len(paths))

        gone = [(p,) for p in set(known) - set(paths)]
        with get_db() as db:
            db.executemany("DELETE FROM media_scan WHERE path = ?", gone)
        _set_state(len(paths), len(paths), finished=True)
        write_log(f"Analyse des médias terminée : {len(paths)} fichiers")
    except Exception as e:
        write_log(f"Erreur pendant l'analyse des médias: {e}", "ERROR")
        _set_state(0, 0, finished=True, error=str(e))
    finally:
        lock_file.close()  # libère le verrou


def _try_lock():
    """Retourne le fichier verrouillé, ou None si un scan est déjà en cours."""
    import fcntl
    lock_file = open(LOCK_PATH, 'w')
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        return None
    return lock_file


def start_scan():
    """Lance le scan en arrière-plan. False si un scan tourne déjà."""
    lock_file = _try_lock()
    if lock_file is None:
        return False
    threading.Thread(target=_scan, args=(lock_file,), daemon=True).start()
    return True


def is_scanning():
    lock_file = _try_lock()
    if lock_file is None:
        return True
    lock_file.close()
    return False


def _status(row, shared):
    """Classe un fichier h264 HD. L'ordre compte : la protection d'abord."""
    if shared is None:
        return 'inconnu'
    if os.path.realpath(row['path']) in shared:
        return 'partage'
    folder, name = os.path.split(row['path'])
    if os.path.exists(os.path.join(folder, output_name(name))):
        return 'sortie_presente'
    if row['has_settings'] is None:
        return 'inconnu'
    if row['has_settings']:
        return 'deja_encode'
    if re.search(DOUBTFUL_SOURCE, name, re.IGNORECASE):
        return 'a_verifier'
    return 'pret'


def get_report():
    """Résultats du dernier scan, limités au h264 HD (le SD n'est pas réencodé)."""
    _ensure_tables()
    scanning = is_scanning()
    try:
        shared = {os.path.realpath(p) for p in qbittorrent_client.get_torrent_files()}
    except Exception as e:
        write_log(f"qBittorrent injoignable, statut partagé inconnu: {e}", "WARNING")
        shared = None

    with get_db() as db:
        state = db.execute("SELECT done, total, finished_at, error FROM media_scan_state").fetchone()
        rows = db.execute(
            "SELECT * FROM media_scan WHERE codec = 'h264' AND (width >= 1200 OR height >= 700) "
            "ORDER BY size DESC").fetchall()

    files = []
    for row in rows:
        folder, name = os.path.split(row['path'])
        mbps = row['size'] * 8 / row['duration'] / 1e6 if row['duration'] else None
        files.append({
            'name': name,
            'folder': folder,
            'output': output_name(name),
            'size': row['size'],
            'resolution': f"{row['width']}x{row['height']}",
            'bitrate': round(mbps, 1) if mbps else None,
            'status': _status(row, shared),
        })

    return {
        'scanning': scanning,
        'done': state['done'] if state else 0,
        'total': state['total'] if state else 0,
        'finished_at': state['finished_at'] if state else None,
        'error': state['error'] if state else None,
        'qbittorrent': shared is not None,
        'files': files,
    }
