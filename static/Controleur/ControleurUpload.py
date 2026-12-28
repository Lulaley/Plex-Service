"""
Préparation d'une release depuis le site : présentation BBCode, NFO et .torrent.

Réutilise BlazeUpload (blazeone_upload_v4.py). Les fichiers originaux ne sont jamais
renommés : la release est composée de liens physiques portant les noms de release,
dans un dossier ".releases" à côté du dossier média (même disque, aucune copie).
"""
import html
import json
import os
import re
import subprocess
import tempfile
import threading

from blazeone_upload_v4 import BlazeUpload, VIDEO_EXTENSIONS, probe, read_config, requests
from release_name import is_french, main_audio_tag, release_name, resolution_label
from static.Controleur.ControleurConf import ControleurConf
from static.Controleur.ControleurEncode import _video_kbps
from static.Controleur.ControleurLog import write_log

LOCK_PATH = os.path.join(tempfile.gettempdir(), 'plex-upload.lock')
RELEASES_DIR = '.releases'
TMDB_API = 'https://api.themoviedb.org/3'
# Planchers c411 du débit vidéo (kb/s) par (codec, résolution)
MIN_KBPS = {('hevc', '1080p'): 1200, ('h264', '1080p'): 2500, ('av1', '1080p'): 800,
            ('hevc', '2160p'): 2800, ('av1', '2160p'): 2200}
BANNED_TEAMS = ('AgoraQc', 'AgroaQc', 'Arkas', 'ByPlex', 'FUJiSAN', 'FYR3N', 'H4KIG', 'k0RE', 'kORE',
                'R3Z', 'TOXIC', 'Wawacity', 'WebVision')


class UploadError(Exception):
    """Erreur dont le message peut être affiché à l'utilisateur."""


def media_roots():
    conf = ControleurConf()
    sections = ['DLT']
    if str(conf.get_config('SAVE', 'use_save')).lower() == 'true':
        sections.append('SAVE')
    roots = []
    for section in sections:
        for key in ('movies', 'series'):
            path = conf.get_config(section, key)
            if path and os.path.isdir(path) and os.path.realpath(path) not in roots:
                roots.append(os.path.realpath(path))
    return roots


def _root_of(path):
    """Dossier média qui contient le chemin. Lève UploadError en dehors des dossiers autorisés."""
    real = os.path.realpath(path or '')
    for root in media_roots():
        if os.path.commonpath([real, root]) == root and os.path.exists(real):
            return root
    raise UploadError("Chemin non autorisé ou introuvable")


def _releases_dir(root):
    return os.path.join(os.path.dirname(root), RELEASES_DIR)


def _check_name(name):
    if not name or name.startswith('.') or re.search(r'[/\\<>:"|?*\x00-\x1f]', name) or len(name) > 200:
        raise UploadError("Nom de release invalide")
    return name


def browse(path=None):
    """Contenu d'un dossier média : sous-dossiers et vidéos."""
    if not path:
        return {'path': None, 'parent': None,
                'entries': [{'name': r, 'path': r, 'folder': True} for r in media_roots()]}
    root = _root_of(path)
    real = os.path.realpath(path)
    entries = []
    for entry in sorted(os.scandir(real), key=lambda e: (not e.is_dir(), e.name.lower())):
        if entry.name.startswith('.'):
            continue
        if entry.is_dir() or entry.name.lower().endswith(VIDEO_EXTENSIONS):
            entries.append({'name': entry.name, 'path': entry.path, 'folder': entry.is_dir()})
    return {'path': real, 'parent': os.path.dirname(real) if real != root else '', 'entries': entries}


class WebUpload(BlazeUpload):
    """BlazeUpload sans questions : les réponses viennent du formulaire."""

    def __init__(self, path, options):
        super().__init__(path)
        self.ask = lambda *args: ''  # aucune saisie possible depuis le site
        self.work_type = options.get('work_type') if options.get('work_type') in ('1', '2', '3') else '1'
        source = (options.get('source') or 'FORWARD').strip()[:60]
        self.source = 'UNKNOWN' if source.lower() in ('inconnue', 'unknown') else source
        self.hardcoded_subs = (options.get('hardcoded_subs') or '').strip()[:40] or False
        self.tmdb_id = re.sub(r'\D', '', str(options.get('tmdb_id') or ''))
        if self.work_type in ('1', '2'):
            self.origin = re.sub(r'[\r\n\[\]]', '', str(options.get('origin') or '')).strip()[:200]

    def set_release(self, name):
        self.folder_name = name
        self.is_integrale = 'INTEGRALE' in name.upper()

    def fetch_tmdb(self):
        if not read_config('TMDB', 'api_key'):
            raise UploadError("Clé TMDB absente de config.ini")
        if not self.tmdb_id:
            self.get_tmdb()
        else:
            params = {'api_key': read_config('TMDB', 'api_key'), 'language': 'fr-FR',
                      'append_to_response': 'credits'}
            kind = 'movie' if self.is_movie else 'tv'
            data = requests.get(f'{TMDB_API}/{kind}/{self.tmdb_id}', params=params, timeout=15).json()
            season = None
            if not (self.is_movie or self.is_integrale) and data.get('id'):
                found = re.search(r'[ ._-]S(\d{1,2})', self.folder_name, re.I)
                number = int(found.group(1)) if found else 1
                season = requests.get(f'{TMDB_API}/tv/{self.tmdb_id}/season/{number}',
                                      params=params, timeout=15).json()
            self.tmdb = {'season': season, 'tv': data} if data.get('id') else None
        if not self.tmdb:
            raise UploadError("Fiche TMDB introuvable : indique son identifiant")

    def load_tech_data(self, videos):
        self.video_files = videos
        self.tech_data = [probe(video, '-show_format') for video in videos]


def _streams(video):
    streams = probe(video)['streams']
    picture = next(s for s in streams if s['codec_type'] == 'video')
    return picture, main_audio_tag(streams)


def build_plan(path, options):
    """Noms de la release, sans rien écrire. Retourne (job, plan)."""
    root = _root_of(path)
    path = os.path.realpath(path)
    job = WebUpload(path, options)
    videos = job._list_videos()
    if not videos:
        raise UploadError("Aucune vidéo dans cette sélection")
    job.is_movie = job._detect_movie()
    reencoded = job.work_type in ('1', '2')

    infos = {}
    for video in videos:
        picture, audio = _streams(video)
        if reencoded and picture.get('codec_name') != 'hevc':
            raise UploadError(f"{os.path.basename(video)} n'est pas en HEVC : encode-le d'abord "
                              "ou choisis « Source directe »")
        infos[video] = (audio, resolution_label(picture.get('width'), picture.get('height')))

    audio, resolution = infos[videos[0]]
    base = os.path.basename(path)
    if job.is_file:
        stem = os.path.splitext(base)[0]
        default = release_name(base, audio, resolution, '') if reencoded else stem
    else:
        default = release_name(base, audio, resolution, '') if reencoded else base
    release = _check_name((options.get('release') or '').strip() or default)

    # Les dossiers qui n'enveloppent qu'une seule vidéo sont aplatis
    per_folder = {}
    for video in videos:
        per_folder[os.path.dirname(video)] = per_folder.get(os.path.dirname(video), 0) + 1

    files = []
    for video in videos:
        name = os.path.basename(video)
        extension = os.path.splitext(name)[1]
        if job.is_file:
            target = release + extension
        else:
            if reencoded:
                name = release_name(name, *infos[video])
            folder = os.path.dirname(video)
            relative = '' if folder == path else os.path.relpath(folder, path)
            if relative and per_folder[folder] == 1:
                relative = os.path.dirname(relative)
            target = os.path.join(release, relative, name)
        files.append((video, target))

    if len({target for _, target in files}) != len(files):
        raise UploadError("Deux fichiers auraient le même nom dans la release")
    job.set_release(release)
    releases = _releases_dir(root)
    return job, {
        'release': release,
        'files': files,
        'releases_dir': releases,
        'target': os.path.join(releases, files[0][1] if job.is_file else release),
        'size': sum(os.path.getsize(video) for video, _ in files),
    }


def rule_warnings(job, release):
    """Points des règles c411 qui feraient refuser l'upload."""
    warnings, formats, episodes = [], set(), {}
    french, other = False, False
    for video, data in zip(job.video_files, job.tech_data):
        streams = data['streams']
        picture = next(s for s in streams if s['codec_type'] == 'video')
        codec = picture.get('codec_name')
        resolution = resolution_label(picture.get('width'), picture.get('height'))
        formats.add((codec, resolution, main_audio_tag(streams)))
        kbps = _video_kbps(picture, streams, int(data['format'].get('size') or 0),
                           float(data['format'].get('duration') or 0))
        floor = MIN_KBPS.get((codec, resolution))
        if floor and kbps and kbps < floor and 'WEB.' not in release:
            warnings.append(f"{os.path.basename(video)} : vidéo à {kbps} kb/s, sous le minimum de {floor}")
        for sound in (s for s in streams if s['codec_type'] == 'audio'):
            french, other = french or is_french(sound), other or not is_french(sound)
        found = re.search(r'S(\d{1,2})E(\d{1,4})', os.path.basename(video), re.I)
        if found:
            episodes.setdefault(int(found.group(1)), set()).add(int(found.group(2)))
    if len(formats) > 1:
        warnings.append("Pack hétérogène : codec, résolution ou audio différents selon les fichiers")
    if not job.is_file:
        for season, numbers in sorted(episodes.items()):
            missing = sorted(set(range(1, max(numbers) + 1)) - numbers)
            if missing:
                warnings.append(f"Saison {season} incomplète : épisode(s) {', '.join(map(str, missing))} absent(s)")
    tags = release.upper()
    if not french and 'VOSTFR' not in tags:
        warnings.append("Aucune piste française : VOSTFR (avec sous-titres FR) doit figurer dans le nom")
    if french and other and 'MULTI' not in tags:
        warnings.append("Plusieurs langues : le tag MULTi est obligatoire")
    if 'MULTI' in tags and not re.search(r'\.(VFF|VFQ|VFI|VFB|VF2|VOF|TRUEFRENCH)\.', tags):
        warnings.append("MULTi sans précision de la VF (VFF, VFQ, VFI, VF2...)")
    if job.hardcoded_subs:
        warnings.append("Sous-titres incrustés : interdits sauf diffuseur d'origine ou anime")
    if job.work_type in ('1', '2'):
        if not job.origin:
            warnings.append("Indique la release utilisée pour l'encode (exigée dans le NFO)")
        team = job.origin.rsplit('-', 1)[-1].split('.')[0].lower()
        if team in (t.lower() for t in BANNED_TEAMS):
            warnings.append(f"La team de la release d'origine est bannie : {team}")
        if re.search(r'HDLight|4KLight|WEBRip|x26[45]', job.origin, re.I):
            warnings.append("La release d'origine est déjà un encode : c411 interdit de réencoder un encode")
    return warnings


def preview(path, options):
    """Aperçu : noms des fichiers et BBCode. N'écrit rien sur le disque."""
    job, plan = build_plan(path, options)
    job.load_tech_data([video for video, _ in plan['files']])
    job.fetch_tmdb()
    bbcode = job.generate_bbcode()
    return {
        'release': plan['release'],
        'files': [{'source': os.path.basename(v), 'target': t} for v, t in plan['files']],
        'size': plan['size'],
        'title': job.tmdb['tv'].get('title') or job.tmdb['tv'].get('name'),
        'bbcode': bbcode,
        'html': bbcode_to_html(bbcode),
        'warnings': rule_warnings(job, plan['release']),
    }


def bbcode_to_html(bbcode):
    """
    Même présentation en HTML. Tout le texte est échappé avant de recréer les seules
    balises utilisées par generate_bbcode ; les adresses doivent être en http(s).
    """
    text = html.escape(bbcode.strip(), quote=True)
    text = re.sub(r'\[img=(\d+)x(\d+)\](https?://[^\[\]\s]+)\[/img\]',
                  r'<img src="\3" width="\1" height="\2" alt="">', text)
    text = re.sub(r'\[img\](https?://[^\[\]\s]+)\[/img\]', r'<img src="\1" alt="">', text)
    text = re.sub(r'\[url=(https?://[^\[\]\s]+)\](.*?)\[/url\]', r'<a href="\1">\2</a>', text, flags=re.DOTALL)
    text = re.sub(r'\[(/?)(h1|h2|table|tr|th|td)\]', r'<\1\2>', text)
    text = re.sub(r'\[(/?)b\]', r'<\1strong>', text)
    text = re.sub(r'\[center\](.*?)\[/center\]', r'<div align="center">\1</div>', text, flags=re.DOTALL)
    # Les titres et les tableaux passent déjà à la ligne tout seuls
    text = re.sub(r'(</h1>|</h2>|</table>)\n+', r'\1', text)
    return text.replace('\n', '<br>\n')


def _write(path, text):
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def _piece_exponent(total_bytes):
    gigabytes = total_bytes / 1024 ** 3
    for limit, exponent in ((1, 20), (2, 21), (3, 22), (8, 23)):
        if gigabytes < limit:
            return exponent
    return 24


def _create(job, plan, announce, lock_file):
    releases, release = plan['releases_dir'], plan['release']
    base = os.path.join(releases, release)
    linked = []
    try:
        for video, relative in plan['files']:
            target = os.path.join(releases, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.link(video, target)
            linked.append(target)

        job.path = plan['target']
        job.load_tech_data(linked)
        job.fetch_tmdb()
        _write(base + '.bbcode.txt', job.generate_bbcode())
        _write(base + '.nfo', job.generate_nfo())
        subprocess.run(['mktorrent', '-l', str(_piece_exponent(plan['size'])), '-p', '-a', announce,
                        '-o', base + '.torrent', plan['target']], check=True, capture_output=True)
        _write(base + '.json', json.dumps({'status': 'ready', 'error': None}))
        write_log(f"Release préparée : {release}")
    except Exception as e:
        # Ne pas journaliser la commande : elle contient l'adresse d'annonce et sa passkey
        if isinstance(e, subprocess.CalledProcessError):
            message = f"mktorrent a échoué (code {e.returncode})"
        elif isinstance(e, OSError):
            message = f"Écriture impossible : {e.strerror}"
        elif isinstance(e, UploadError):
            message = str(e)
        else:
            message = f"Erreur inattendue ({type(e).__name__})"
        write_log(f"Préparation de la release {release} : {message}", "ERROR")
        for target in linked:  # uniquement les liens créés ici, les originaux restent
            os.remove(target)
        _write(base + '.json', json.dumps({'status': 'error', 'error': message}))
    finally:
        lock_file.close()


def _try_lock():
    import fcntl
    lock_file = open(LOCK_PATH, 'w')
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        return None
    return lock_file


def start_create(path, options):
    """Lance la création de la release en arrière-plan."""
    job, plan = build_plan(path, options)
    announce = read_config('TRACKER', 'announce_url')
    if not announce:
        raise UploadError("Ajoute [TRACKER] announce_url dans config.ini")
    lock_file = _try_lock()
    if lock_file is None:
        raise UploadError("Une release est déjà en cours de préparation")
    try:
        os.makedirs(plan['releases_dir'], exist_ok=True)
        if os.path.exists(plan['target']) or os.path.exists(os.path.join(plan['releases_dir'], plan['release'] + '.torrent')):
            raise UploadError("Cette release existe déjà")
        _write(os.path.join(plan['releases_dir'], plan['release'] + '.json'),
               json.dumps({'status': 'running', 'error': None}))
        threading.Thread(target=_create, args=(job, plan, announce, lock_file), daemon=True).start()
    except OSError as e:
        lock_file.close()
        raise UploadError(f"Écriture impossible dans {plan['releases_dir']} : {e.strerror}")
    except UploadError:
        lock_file.close()
        raise
    return plan['release']


def _release_folders():
    return sorted({_releases_dir(root) for root in media_roots()})


def list_releases():
    lock_file = _try_lock()
    idle = lock_file is not None
    if lock_file:
        lock_file.close()

    releases = []
    for folder in _release_folders():
        if not os.path.isdir(folder):
            continue
        for entry in os.scandir(folder):
            if not entry.name.endswith('.json'):
                continue
            name = entry.name[:-len('.json')]
            try:
                with open(entry.path, encoding='utf-8') as f:
                    state = json.load(f)
            except (OSError, ValueError):
                continue
            if state.get('status') == 'running' and idle:
                state = {'status': 'error', 'error': 'Préparation interrompue par un redémarrage'}
            bbcode = None
            bbcode_path = os.path.join(folder, name + '.bbcode.txt')
            if state.get('status') == 'ready' and os.path.exists(bbcode_path):
                with open(bbcode_path, encoding='utf-8') as f:
                    bbcode = f.read()
            releases.append({'name': name, 'status': state.get('status'), 'error': state.get('error'),
                             'bbcode': bbcode, 'html': bbcode_to_html(bbcode) if bbcode else None,
                             'folder': folder, 'date': entry.stat().st_mtime})
    return sorted(releases, key=lambda r: r['date'], reverse=True)


def release_file(name, kind):
    """Chemin du .torrent ou du .nfo d'une release prête, ou None."""
    _check_name(name)
    if kind not in ('torrent', 'nfo'):
        return None
    for folder in _release_folders():
        path = os.path.join(folder, f'{name}.{kind}')
        if os.path.isfile(path):
            return path
    return None
