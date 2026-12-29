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
import shutil
import subprocess
import tempfile
import threading

from static.Controleur import qbittorrent_client
from static.Controleur.ControleurConf import ControleurConf
from static.Controleur.ControleurDatabase import get_db
from static.Controleur.ControleurLog import write_log
from release_name import TEAM, main_audio_tag, release_name, resolution_label

LOCK_PATH = os.path.join(tempfile.gettempdir(), 'plex-encode-scan.lock')
# Noms de sources déjà compressées
# x264 et x265 désignent l'encodeur : une source d'origine s'appelle AVC, HEVC ou H.265
COMPRESSED_NAME = r'hdlight|4klight|webrip|x26[45]'
BATCH_SIZE = 20
# Débit moyen attendu en sortie, pour estimer le gain (CRF 22)
EXPECTED_KBPS = {'2160p': 4500, '1080p': 2000, '720p': 1100}
# Sous ce multiple du débit attendu, le réencodage ne vaut pas la perte de qualité
MIN_SOURCE_RATIO = 1.4
DEFAULT_AUDIO_KBPS = 448  # piste dont le débit n'est pas renseigné
# Codecs proposés : passage en x265 ou compression d'un x265
CODECS = ('h264', 'hevc')
EPISODE = r'^(.+?)[ ._-]+S(\d{1,2})[ ._-]?E(\d{1,4})'


def output_name(name, row):
    """Nom de la release produite, avec l'audio et la résolution réels du fichier."""
    return release_name(name, row['audio'], resolution_label(row['width'], row['height']), ten_bit=True,
                        hdr10plus='HDR10+' in (row['hdr'] or ''))


def _episode(name):
    """(titre, saison, épisode) d'après le nom du fichier, ou None."""
    match = re.match(EPISODE, name, re.IGNORECASE)
    if not match:
        return None
    title = re.sub(r'[._]+', ' ', match.group(1)).strip()
    return title, int(match.group(2)), int(match.group(3))


def _season_key(title, season):
    return f'{title.lower()}|{season}'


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
        columns = [c[1] for c in db.execute("PRAGMA table_info(media_scan)")]
        if columns and 'video_kbps' not in columns:
            db.execute("DROP TABLE media_scan")
        db.execute("""
            CREATE TABLE IF NOT EXISTS media_scan (
                path TEXT PRIMARY KEY,
                size INTEGER NOT NULL,
                mtime INTEGER NOT NULL,
                codec TEXT,
                width INTEGER,
                height INTEGER,
                duration REAL,
                has_settings INTEGER,
                audio TEXT,
                video_kbps INTEGER,
                hdr TEXT
            )
        """)
        if 'hdr' not in [c[1] for c in db.execute("PRAGMA table_info(media_scan)")]:
            # Les lignes restent (un encodage en cours les lit) mais seront relues au prochain scan
            db.execute("ALTER TABLE media_scan ADD COLUMN hdr TEXT")
            db.execute("UPDATE media_scan SET mtime = -1")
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


def _hdr_label(hdr_format, profile, compatibility, transfer):
    """Résumé HDR d'après mediainfo : 'DV P8 + HDR10+', 'HDR10', 'HLG', ou '' en SDR."""
    parts = []
    if 'Dolby Vision' in hdr_format:
        found = re.search(r'dv(?:he|h1|av)\.(\d\d)', profile)
        parts.append(f'DV P{int(found.group(1))}' if found else 'DV')
    if '2094' in hdr_format or 'HDR10+' in compatibility:
        parts.append('HDR10+')
    elif 'HDR10' in compatibility or transfer.startswith('PQ'):
        parts.append('HDR10')
    elif transfer.startswith('HLG'):
        parts.append('HLG')
    return ' + '.join(parts)


def _probe(path):
    """Lit codec, résolution, durée, premier flux audio, HDR et la présence d'Encoding settings."""
    info = {'codec': None, 'width': None, 'height': None, 'duration': None, 'has_settings': None, 'audio': None, 'video_kbps': None, 'hdr': None}
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries',
             'stream=codec_type,codec_name,profile,width,height,channels,bit_rate:stream_tags=BPS,language'
             ':stream_disposition=default:format=duration,size',
             '-of', 'json', path],
            capture_output=True, text=True, check=True, timeout=60)
        data = json.loads(result.stdout)
        stream = next(s for s in data['streams'] if s.get('codec_type') == 'video')
        info['audio'] = main_audio_tag(data['streams'])
        info.update(codec=stream.get('codec_name'), width=stream.get('width'), height=stream.get('height'))
        info['duration'] = float(data.get('format', {}).get('duration') or 0) or None
        info['video_kbps'] = _video_kbps(stream, data['streams'], int(data.get('format', {}).get('size') or 0),
                                         info['duration'])
    except Exception as e:
        write_log(f"Analyse ffprobe impossible pour {path}: {e}", "WARNING")
        return info

    if info['codec'] in CODECS:
        try:
            result = subprocess.run(
                ['mediainfo', '--Inform=Video;%HDR_Format%|%HDR_Format_Profile%|%HDR_Format_Compatibility%'
                              '|%transfer_characteristics%|%Encoded_Library_Settings%', path],
                capture_output=True, text=True, check=True, timeout=60)
            *hdr, settings = result.stdout.strip().split('|', 4)
            info['hdr'] = _hdr_label(*hdr)
            info['has_settings'] = 1 if settings.strip() else 0
        except Exception as e:
            write_log(f"Analyse mediainfo impossible pour {path}: {e}", "WARNING")
    return info


def _stream_kbps(stream):
    """Débit d'un flux en kb/s (champ ffprobe, sinon statistique mkvmerge), ou None."""
    value = stream.get('bit_rate') or (stream.get('tags') or {}).get('BPS')
    return int(value) // 1000 if str(value).isdigit() else None


def _video_kbps(video, streams, size, duration):
    """Débit de la vidéo seule : mesuré, sinon débit total moins les pistes audio."""
    measured = _stream_kbps(video)
    if not (size and duration):
        return measured
    total = int(size * 8 / duration / 1000)
    # Un réencodage ffmpeg peut recopier l'étiquette de débit de sa source : une vidéo
    # annoncée plus lourde que le fichier entier est donc ignorée
    if measured and measured <= total:
        return measured
    audio = sum(_stream_kbps(s) or DEFAULT_AUDIO_KBPS for s in streams if s.get('codec_type') == 'audio')
    return max(total - audio, 0)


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
                             info['duration'], info['has_settings'], info['audio'], info['video_kbps'],
                             info['hdr']))
            if index % BATCH_SIZE == 0 or index == len(paths):
                if rows:
                    with get_db() as db:
                        db.executemany("INSERT OR REPLACE INTO media_scan VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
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


def _below_threshold(row):
    """Débit trop bas pour que le réencodage vaille la perte de qualité."""
    expected = EXPECTED_KBPS.get(resolution_label(row['width'], row['height']))
    return bool(expected and row['video_kbps'] and row['video_kbps'] < expected * MIN_SOURCE_RATIO)


def _compressed(row, name):
    """Déjà encodé ou compressé : ces fichiers ne sont pas proposés."""
    if row['has_settings']:
        return True
    resolution = resolution_label(row['width'], row['height'])
    if re.search(COMPRESSED_NAME, name, re.IGNORECASE):
        return True
    # Les Blu-ray 1080p d'origine ne sont pas en HEVC : hors REMUX, c'est un réencodage
    return bool(row['codec'] == 'hevc' and resolution != '2160p'
                and re.search(r'blu-?ray', name, re.IGNORECASE) and not re.search(r'remux', name, re.IGNORECASE))


def _status(row, shared):
    """Classe un fichier candidat. L'ordre compte : la protection d'abord."""
    if shared is None:
        return 'inconnu'
    if os.path.realpath(row['path']) in shared:
        return 'partage'
    folder, name = os.path.split(row['path'])
    output = output_name(name, row)
    # Un x265 bien nommé a une sortie de même nom : ce n'est pas une autre version
    if output != name and os.path.exists(os.path.join(folder, output)):
        return 'sortie_presente'
    if row['has_settings'] is None or row['hdr'] is None:
        return 'inconnu'
    # Le script ne sait conserver que le profil 8 : les profils 5 et 7 seraient abîmés
    if 'DV' in row['hdr'] and 'DV P8' not in row['hdr']:
        return 'dv_bloque'
    return 'pret'


def _started_seasons(rows):
    """
    Saisons à proposer en entier : un épisode au moins dépasse le seuil, ou a déjà été
    réencodé par l'équipe. c411 demande des saisons complètes.
    """
    seasons = set()
    for row in rows:
        name = os.path.basename(row['path'])
        found = _episode(name)
        if found and (f'-{TEAM}.' in name or not (_compressed(row, name) or _below_threshold(row))):
            seasons.add(_season_key(found[0], found[1]))
    return seasons


def get_report():
    """Résultats du dernier scan : h264 et x265 non compressés, de 720p à la 4K."""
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
            "SELECT * FROM media_scan WHERE codec IN (?, ?) AND (width >= 1200 OR height >= 700) "
            "ORDER BY size DESC", CODECS).fetchall()
        all_paths = [r['path'] for r in db.execute("SELECT path FROM media_scan")]

    # Épisodes présents sur le disque par saison, tous codecs confondus
    seasons = {}
    for path in all_paths:
        found = _episode(os.path.basename(path))
        if found:
            seasons.setdefault(_season_key(found[0], found[1]), set()).add(found[2])

    started = _started_seasons(rows)
    files = []
    for row in rows:
        folder, name = os.path.split(row['path'])
        if _compressed(row, name):
            continue
        found = _episode(name)
        low = _below_threshold(row)
        if low and not (found and _season_key(found[0], found[1]) in started):
            continue
        mbps = row['size'] * 8 / row['duration'] / 1e6 if row['duration'] else None
        season = None
        if found:
            key = _season_key(found[0], found[1])
            season = {'key': key, 'title': found[0], 'number': found[1], 'episode': found[2],
                      'total': len(seasons[key])}
        expected = EXPECTED_KBPS.get(resolution_label(row['width'], row['height']))
        gain = None
        if expected and row['video_kbps'] and row['duration']:
            gain = max(int((row['video_kbps'] - expected) * 1000 / 8 * row['duration']), 0)
        files.append({
            'video_mbps': round(row['video_kbps'] / 1000, 1) if row['video_kbps'] else None,
            'gain': gain,
            'below_threshold': low,
            'season': season,
            'name': name,
            'folder': folder,
            'output': output_name(name, row),
            'size': row['size'],
            'resolution': f"{row['width']}x{row['height']}",
            'codec': 'x265' if row['codec'] == 'hevc' else 'h264',
            'hdr': row['hdr'] or '',
            'bitrate': round(mbps, 1) if mbps else None,
            'status': _status(row, shared),
            # Son sans perte : le convertir fait gagner de la place sans toucher à l'image
            'lossless': bool(re.match(r'LPCM|TrueHD|DTS\.HD\.MA|FLAC', row['audio'] or '')),
        })

    return {
        'scanning': scanning,
        'done': state['done'] if state else 0,
        'total': state['total'] if state else 0,
        'finished_at': state['finished_at'] if state else None,
        'error': state['error'] if state else None,
        'qbittorrent': shared is not None,
        # Sans lui, le Dolby Vision est perdu au réencodage
        'dovi_tool': shutil.which('dovi_tool') is not None,
        'files': files,
    }
