"""
File d'attente des encodages lancés depuis le site.

Le site ajoute des travaux dans SQLite, le service plex-encode (encode_worker.py)
les exécute un par un. La sortie est écrite dans un dossier ".encode_work" à côté
du dossier média, invisible de Plex. L'original n'est supprimé que sur validation.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time

import encode_series_v5 as encoder
from static.Controleur import qbittorrent_client
from static.Controleur.ControleurCompare import SAMPLES, compare
from static.Controleur.ControleurDatabase import get_db
from static.Controleur.ControleurEncode import _episode, _video_kbps, get_report
from static.Controleur.ControleurLog import write_log
from static.Controleur.ControleurUpload import _root_of

WORK_DIR = '.encode_work'
TEST_SUFFIX = '.NOUVEAU.mkv'
# Statuts de l'analyse depuis lesquels un encodage peut être demandé
ENCODABLE = ('pret',)
CRF_CHOICES = (20, 21, 22, 23, 24, 26)  # réglages proposés ; sans choix, le CRF est automatique
ACTIVE = ('queued', 'running', 'done', 'placed')
HEARTBEAT_TIMEOUT = 30


class EncodeError(Exception):
    """Erreur dont le message peut être affiché à l'utilisateur."""


def ensure_tables():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS encode_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                input TEXT NOT NULL,
                output TEXT,
                work_dir TEXT NOT NULL,
                convert_audio INTEGER NOT NULL,
                status TEXT NOT NULL,
                cancel INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                info TEXT,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                crf INTEGER
            )
        """)
        if 'crf' not in {r['name'] for r in db.execute("PRAGMA table_info(encode_jobs)")}:
            try:
                db.execute("ALTER TABLE encode_jobs ADD COLUMN crf INTEGER")
            except sqlite3.OperationalError:
                pass  # un autre worker vient de l'ajouter
        db.execute("CREATE TABLE IF NOT EXISTS encode_worker (id INTEGER PRIMARY KEY CHECK (id = 1), seen REAL)")


def _set(job_id, **values):
    columns = ', '.join(f'{name} = ?' for name in values)
    with get_db() as db:
        db.execute(f"UPDATE encode_jobs SET {columns} WHERE id = ?", (*values.values(), job_id))


def get_job(job_id):
    ensure_tables()
    with get_db() as db:
        row = db.execute("SELECT * FROM encode_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        raise EncodeError("Travail introuvable")
    return dict(row)


def _shared_files():
    """Fichiers présents dans qBittorrent. Refuse d'agir si l'API ne répond pas."""
    try:
        return {os.path.realpath(p) for p in qbittorrent_client.get_torrent_files()}
    except Exception:
        raise EncodeError("qBittorrent injoignable : impossible de vérifier les seeds")


def add_jobs(paths, convert_audio, crf=None):
    """Ajoute des fichiers à la file. Seuls ceux de l'analyse, non partagés, sont acceptés."""
    if crf is not None and crf not in CRF_CHOICES:
        raise EncodeError("CRF non autorisé")
    ensure_tables()
    allowed = {os.path.join(f['folder'], f['name']) for f in get_report()['files'] if f['status'] in ENCODABLE}
    with get_db() as db:
        busy = {r['input'] for r in db.execute(
            f"SELECT input FROM encode_jobs WHERE status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}

    selected = [p for p in dict.fromkeys(paths) if p in allowed and p not in busy]
    if not selected:
        raise EncodeError("Aucun fichier à ajouter : partagé, déjà dans la file ou absent de l'analyse")
    for path in selected:
        work_root = os.path.join(os.path.dirname(_root_of(path)), WORK_DIR)
        with get_db() as db:
            cursor = db.execute(
                "INSERT INTO encode_jobs (input, work_dir, convert_audio, status, crf) VALUES (?, ?, ?, 'queued', ?)",
                (path, work_root, 1 if convert_audio else 0, crf))
            job_id = cursor.lastrowid
        _set(job_id, work_dir=os.path.join(work_root, str(job_id)))
    return len(selected)


def _describe(path):
    """Résumé d'un fichier pour comparer l'original et la sortie."""
    command = ['ffprobe', '-v', 'error', '-show_entries',
               'stream=codec_type,codec_name,channels,pix_fmt,bit_rate:stream_tags=BPS,language'
               ':format=duration,size', '-of', 'json', path]
    data = json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)
    streams = data['streams']
    video = next(s for s in streams if s['codec_type'] == 'video')
    size = int(data['format'].get('size') or 0)
    duration = float(data['format'].get('duration') or 0)
    return {
        'size': size,
        'duration': round(duration),
        'video': f"{video.get('codec_name')} {video.get('pix_fmt', '')}".strip(),
        'video_kbps': _video_kbps(video, streams, size, duration),
        'audio': [f"{(s.get('tags') or {}).get('language', '?')} {s.get('codec_name')} {s.get('channels')}ch"
                  for s in streams if s['codec_type'] == 'audio'],
        'subtitles': sum(s['codec_type'] == 'subtitle' for s in streams),
    }


def _set_phase(work, label):
    """Étape affichée à la place de la progression ; None pour revenir à l'encodage."""
    path = os.path.join(work, 'phase.txt')
    if label:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(label)
    elif os.path.exists(path):
        os.remove(path)


def _quality(source, output, work):
    """Comparaison avec la source. Son échec n'invalide pas l'encodage."""
    try:
        return compare(source, output, work, lambda label: _set_phase(work, label))
    except Exception as e:
        write_log(f"Comparaison impossible pour {output}: {e}", "WARNING")
        return None


def sample_file(job_id, name):
    """Image ou extrait audio de comparaison, ou None."""
    if name not in SAMPLES:
        return None
    path = os.path.join(get_job(job_id)['work_dir'], name)
    return path if os.path.isfile(path) else None


def run_job(job_id):
    """Encode un travail (appelé par le service, dans un processus dédié)."""
    job = get_job(job_id)
    source, work = job['input'], job['work_dir']
    started = time.time()
    try:
        os.makedirs(work, exist_ok=True)
        if shutil.disk_usage(work).free < os.path.getsize(source) * 1.2:
            raise EncodeError("Pas assez d'espace libre pour encoder ce fichier")
        convert = bool(job['convert_audio'])
        output = os.path.join(work, encoder.output_name(os.path.basename(source), source, convert))

        bitrate = encoder.get_video_bitrate(source)
        if bitrate is None:
            raise EncodeError("Débit de la source illisible")
        resolution, _ = encoder.get_video_resolution(source)
        metadata, is_hdr, is_dv = encoder.get_hdr_metadata(source)
        if resolution == '4K' and (is_hdr or is_dv):
            resolution = '4K_HDR'
        if is_hdr and not shutil.which('hdr10plus_tool') and encoder.has_hdr10plus(source):
            raise EncodeError("Source HDR10+ : installe hdr10plus_tool avant de l'encoder")
        target = min(bitrate, encoder.PLAFONDS_H265.get(resolution, 1200))
        command, temp_video = encoder.build_ffmpeg_command(
            source, output, target, metadata, is_dv and encoder.DOVI_TOOL_AVAILABLE,
            uhd=resolution.startswith('4K'))
        command[1:1] = ['-progress', os.path.join(work, 'progress.txt'), '-nostats']
        _set(job_id, output=output)

        item = {'input': source, 'output': output, 'command': (command, temp_video), 'target_bitrate': target,
                'is_hdr': is_hdr, 'is_dv': is_dv, 'convert_audio': convert,
                'progress': lambda label: _set_phase(work, label), 'crf_choisi': job['crf']}
        if not encoder.encode_file(item):
            raise EncodeError("L'encodage a échoué, voir encode.log dans le dossier de travail")
        valid, message = encoder.validate_encoded_file(source, output)
        if not valid:
            raise EncodeError(f"Sortie non conforme : {message}")
        info = {'source': _describe(source), 'output': _describe(output),
                'quality': _quality(source, output, work),
                'crf': item.get('crf'), 'sample_kbps': item.get('sample_kbps'),
                # Durée totale, mesures de qualité comprises
                'elapsed': int(time.time() - started), 'finished': int(time.time())}
        _set(job_id, status='done', info=json.dumps(info))
        write_log(f"Encodage terminé, en attente de validation : {output}")
    except Exception as e:
        message = str(e) if isinstance(e, EncodeError) else f"{type(e).__name__} : {e}"
        write_log(f"Encodage de {source} : {message}", "ERROR")
        _set(job_id, status='error', error=message[:300])


def _progress(job):
    """Pourcentage d'après le fichier -progress de ffmpeg, ou étape de comparaison."""
    try:
        with open(os.path.join(job['work_dir'], 'phase.txt'), encoding='utf-8') as f:
            return {'phase': f.read()[:60]}
    except OSError:
        pass
    try:
        with open(os.path.join(job['work_dir'], 'progress.txt'), encoding='utf-8') as f:
            values = dict(line.strip().split('=', 1) for line in f.read()[-600:].splitlines() if '=' in line)
        with get_db() as db:
            row = db.execute("SELECT duration FROM media_scan WHERE path = ?", (job['input'],)).fetchone()
        done = int(values['out_time_us']) / 1e6
        percent = int(done / row['duration'] * 100)
        speed = values.get('speed', '').strip()
        try:
            # "1.3x" : secondes de film encodées par seconde
            remaining = int(max(row['duration'] - done, 0) / float(speed.rstrip('x')))
        except (ValueError, ZeroDivisionError):
            remaining = None
        return {'percent': min(percent, 99), 'speed': speed, 'remaining': remaining}
    except (OSError, KeyError, ValueError, TypeError, ZeroDivisionError):
        return None


def list_jobs():
    ensure_tables()
    with get_db() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM encode_jobs ORDER BY id DESC LIMIT 100")]
        seen = db.execute("SELECT seen FROM encode_worker WHERE id = 1").fetchone()
    jobs = [{
        'id': job['id'],
        'name': os.path.basename(job['input']),
        'output': os.path.basename(job['output']) if job['output'] else None,
        'status': job['status'],
        'error': job['error'],
        'convert_audio': bool(job['convert_audio']),
        'crf': job['crf'],
        'info': json.loads(job['info']) if job['info'] else None,
        'progress': _progress(job) if job['status'] == 'running' else None,
    } for job in rows]
    return {'jobs': jobs, 'worker': bool(seen and time.time() - seen['seen'] < HEARTBEAT_TIMEOUT)}


def _count_videos(folder):
    return sum(name.lower().endswith(('.mkv', '.mp4', '.avi'))
               for _, _, files in os.walk(folder) for name in files)


def vmaf_scores(videos):
    """
    Note VMAF d'une release, pour la présentation : [(nom, "96.7 / 100")].
    Vide si une des vidéos n'a pas été notée ou si les modèles diffèrent.
    """
    ensure_tables()
    scores = []
    with get_db() as db:
        for video in videos:
            row = db.execute("SELECT info FROM encode_jobs WHERE output = ? AND info IS NOT NULL "
                             "ORDER BY id DESC LIMIT 1", (video,)).fetchone()
            vmaf = ((json.loads(row['info']).get('quality') or {}).get('vmaf')) if row else None
            if not vmaf:
                return []
            scores.append(vmaf)
    if not scores or len({s['name'] for s in scores}) != 1:
        return []
    mean = sum(s['score'] for s in scores) / len(scores)
    return [(scores[0]['name'], f"{mean:.1f} / 100")]


def encoded_list():
    """
    Encodages validés ou en cours de test, regroupés par film ou par saison,
    avec de quoi préremplir la page Upload.
    """
    ensure_tables()
    with get_db() as db:
        rows = [dict(r) for r in db.execute(
            "SELECT input, output FROM encode_jobs WHERE status IN ('placed', 'replaced') ORDER BY id DESC")]

    groups = {}
    for job in rows:
        if not (job['output'] and os.path.isfile(job['output'])):
            continue
        found = _episode(os.path.basename(job['input']))
        key = (found[0].lower(), found[1]) if found else job['output']
        group = groups.setdefault(key, {'season': found[:2] if found else None, 'jobs': {}})
        group['jobs'].setdefault(job['output'], job['input'])

    entries = []
    for group in groups.values():
        outputs = list(group['jobs'])
        source = os.path.splitext(os.path.basename(group['jobs'][outputs[0]]))[0]
        if group['season']:
            title, season = group['season']
            path = os.path.commonpath([os.path.dirname(o) for o in outputs])
            label = f'{title} · Saison {season}'
            source = re.sub(r'(S\d{1,2})E\d{1,4}', r'\1', source, flags=re.IGNORECASE)
            total = _count_videos(path)
        else:
            path, total = outputs[0], 1
            label = os.path.splitext(os.path.basename(path))[0]
        entries.append({'label': label, 'path': path, 'origin': source,
                        'encoded': len(outputs), 'total': total})
    return entries


def _clean_work(job):
    if os.path.basename(os.path.dirname(job['work_dir'])) == WORK_DIR:
        shutil.rmtree(job['work_dir'], ignore_errors=True)


def cancel(job_id):
    """Annule un travail en attente, ou demande l'arrêt de celui en cours."""
    job = get_job(job_id)
    if job['status'] == 'queued':
        _set(job_id, status='cancelled')
    elif job['status'] == 'running':
        _set(job_id, cancel=1)
    else:
        raise EncodeError("Ce travail n'est ni en attente ni en cours")


def _copy_ownership(source, target):
    """Donne à la sortie les droits de l'original, autant que le compte du service le permet."""
    stat = os.stat(source)
    # Toujours inscriptible par le groupe média : release (lien physique) et remplacement
    os.chmod(target, (stat.st_mode & 0o777) | 0o660)
    if not hasattr(os, 'chown'):
        return
    try:
        os.chown(target, stat.st_uid, stat.st_gid)
    except PermissionError:
        try:  # hors root : seul le groupe peut être repris
            os.chown(target, -1, stat.st_gid)
        except PermissionError:
            write_log(f"Propriétaire non repris pour {target}", "WARNING")


def place(job_id):
    """Pose la sortie à côté de l'original, pour la tester dans Plex avant de décider."""
    job = get_job(job_id)
    if job['status'] != 'done':
        raise EncodeError("Aucune sortie à placer")
    target = os.path.join(os.path.dirname(job['input']), os.path.basename(job['output']))
    if target == job['input']:
        # x265 recompressé sous le même nom : nom provisoire tant que l'original est là
        target = target[:-len('.mkv')] + TEST_SUFFIX
    if os.path.exists(target):
        raise EncodeError("Un fichier porte déjà ce nom à côté de l'original")
    _copy_ownership(job['input'], job['output'])
    os.rename(job['output'], target)  # même disque : instantané
    _set(job_id, output=target, status='placed')


def replace(job_id):
    """Validation : la sortie prend la place de l'original, qui est supprimé."""
    job = get_job(job_id)
    if job['status'] not in ('done', 'placed'):
        raise EncodeError("Rien à valider")
    if os.path.realpath(job['input']) in _shared_files():
        raise EncodeError("L'original est partagé dans qBittorrent : arrête d'abord le seed")
    if not os.path.isfile(job['output']) or not os.path.isfile(job['input']):
        raise EncodeError("L'original ou la sortie a disparu")
    if job['status'] == 'done':
        place(job_id)
        job = get_job(job_id)
    if job['output'] == job['input'][:-len('.mkv')] + TEST_SUFFIX:
        os.replace(job['output'], job['input'])  # reprend le nom de l'original
        _set(job_id, output=job['input'])
        job['output'] = job['input']
    else:
        os.remove(job['input'])
    _clean_work(job)
    with get_db() as db:
        db.execute("DELETE FROM media_scan WHERE path = ?", (job['input'],))
    _set(job_id, status='replaced')
    write_log(f"Original remplacé : {job['input']} -> {job['output']}")


def reject(job_id):
    """Supprime la sortie (ou l'entrée d'un travail terminé en échec). L'original reste."""
    job = get_job(job_id)
    if job['status'] in ('queued', 'running', 'replaced'):
        raise EncodeError("Impossible de rejeter ce travail")
    if job['status'] == 'placed':
        if os.path.realpath(job['output']) in _shared_files():
            raise EncodeError("La sortie est partagée dans qBittorrent : arrête d'abord le seed")
        if os.path.isfile(job['output']) and os.path.isfile(job['input']):
            os.remove(job['output'])
    _clean_work(job)
    _set(job_id, status='rejected')


ACTIONS = {'cancel': cancel, 'place': place, 'replace': replace, 'reject': reject}


def heartbeat():
    with get_db() as db:
        db.execute("INSERT OR REPLACE INTO encode_worker (id, seen) VALUES (1, ?)", (time.time(),))


def recover():
    """Au démarrage du service : un travail resté 'running' a été interrompu."""
    ensure_tables()
    with get_db() as db:
        interrupted = [dict(r) for r in db.execute("SELECT * FROM encode_jobs WHERE status = 'running'")]
    for job in interrupted:
        _clean_work(job)
        _set(job['id'], status='error', error="Interrompu par un redémarrage, relance-le")


def is_4k(job_id):
    """Vrai si la source est en 4K, d'après l'analyse."""
    with get_db() as db:
        row = db.execute("SELECT s.width, s.height FROM encode_jobs j JOIN media_scan s ON s.path = j.input "
                         "WHERE j.id = ?", (job_id,)).fetchone()
    return bool(row and ((row['width'] or 0) >= 3200 or (row['height'] or 0) >= 2000))


def peek_job():
    """Prochain travail en attente, sans le démarrer."""
    with get_db() as db:
        row = db.execute("SELECT id FROM encode_jobs WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    return row['id'] if row else None


def next_job():
    with get_db() as db:
        row = db.execute("SELECT id FROM encode_jobs WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    if row:
        _set(row['id'], status='running', cancel=0, error=None)
        return row['id']
    return None


def finish(job_id, cancelled):
    """Après la fin du processus d'encodage : nettoie l'annulation ou l'arrêt anormal."""
    job = get_job(job_id)
    if cancelled:
        _clean_work(job)
        _set(job_id, status='cancelled')
    elif job['status'] == 'running':
        _set(job_id, status='error', error="Le processus d'encodage s'est arrêté, voir encode.log")
