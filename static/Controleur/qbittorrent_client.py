import os
import time
import requests
import logging

from static.Controleur.ControleurConf import ControleurConf


# [QBT] de config.ini, facultatif : qBittorrent local par défaut, ou c411-seedbox
# qui imite son API et exige une clé
_conf = ControleurConf()
API_URL = _conf.get_config('QBT', 'url', fallback='http://127.0.0.1:8091')
API_KEY = _conf.get_config('QBT', 'api_key', fallback='')

# Le lien entre un id du site et un torrent qBittorrent passe par des tags
SEED_TAG = 'plex-seed-'
DOWNLOAD_TAG = 'plex-dl-'
OFFSET_TAG = 'plex-offset-'

# pausedUP = qBittorrent 4.x, stoppedUP = 5.x
COMPLETE_STATES = {'uploading', 'stalledUP', 'forcedUP', 'queuedUP', 'pausedUP', 'stoppedUP'}
SEEDING_STATES = {'uploading', 'stalledUP', 'forcedUP'}

_http = requests.Session()
if API_KEY:
    _http.headers['Authorization'] = f'Bearer {API_KEY}'


def _torrents(tag=None):
    # Le filtre tag est appliqué par qBittorrent : évite de rapatrier tous les torrents
    params = {'tag': tag} if tag else None
    resp = _http.get(f'{API_URL}/api/v2/torrents/info', params=params, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _tags(torrent):
    return [t.strip() for t in torrent.get('tags', '').split(',')]


def _tag_value(torrent, prefix):
    return next((t[len(prefix):] for t in _tags(torrent) if t.startswith(prefix)), None)


def _find(tag):
    # Double vérification côté site, au cas où le filtre serait ignoré
    return next((t for t in _torrents(tag) if tag in _tags(t)), None)


def _add(tag, torrent_path, save_path, category, extra_tags=(), skip_checking=False):
    if _find(tag):
        return {'success': True}
    data = {
        'savepath': save_path,
        'category': category,
        'tags': ','.join([tag, *extra_tags]),
        'autoTMM': 'false',
        'contentLayout': 'Original',
        'skip_checking': 'true' if skip_checking else 'false',
        # qBittorrent 4.x lit "paused", 5.x lit "stopped"
        'paused': 'false',
        'stopped': 'false',
    }
    with open(torrent_path, 'rb') as f:
        resp = _http.post(
            f'{API_URL}/api/v2/torrents/add',
            data=data,
            files={'torrents': (os.path.basename(torrent_path), f, 'application/x-bittorrent')},
            timeout=30,
        )
    if resp.status_code != 200 or resp.text.strip() == 'Fails.':
        return {
            'success': False,
            'error': f'qBittorrent a refusé le torrent (HTTP {resp.status_code}) : '
                     'déjà présent sans tag Plex-Service, ou fichier invalide',
        }
    # L'ajout est asynchrone côté qBittorrent
    for _ in range(20):
        if _find(tag):
            return {'success': True}
        time.sleep(0.5)
    return {'success': False, 'error': 'Torrent accepté par qBittorrent mais introuvable après 10s'}


def _remove(tag):
    torrent = _find(tag)
    if not torrent:
        return {'success': False, 'error': 'Torrent not found'}
    resp = _http.post(
        f'{API_URL}/api/v2/torrents/delete',
        data={'hashes': torrent['hash'], 'deleteFiles': 'false'},
        timeout=10,
    )
    resp.raise_for_status()
    return {'success': True}


def add_seed(seed_id, torrent_path, data_path, uploaded_offset=0):
    try:
        # qBittorrent repart de 0 en upload : le total déjà acquis est mémorisé dans un tag
        return _add(
            SEED_TAG + seed_id, torrent_path, data_path, 'plex-seed',
            extra_tags=[f'{OFFSET_TAG}{int(uploaded_offset)}'],
            skip_checking=True,
        )
    except Exception as e:
        return {'success': False, 'error': str(e)}


def remove_seed(seed_id):
    try:
        return _remove(SEED_TAG + seed_id)
    except Exception as e:
        return {'success': False, 'error': str(e)}


# c411-seedbox ne met que les pairs connectés dans la liste : les totaux du tracker se
# demandent torrent par torrent, donc on les garde en mémoire et on en rafraîchit peu à la fois
TRACKER_TTL = 300
TRACKER_RETRY = 30  # torrent pas encore annoncé
TRACKER_REFRESH_MAX = 10
_tracker_cache = {}  # hash -> (expiration, seeds, leechers)


def _tracker_totals(torrents):
    """Totaux annoncés par le tracker, par hash."""
    now = time.time()
    stale = [t['hash'] for t in torrents if _tracker_cache.get(t['hash'], (0,))[0] <= now]
    for torrent_hash in stale[:TRACKER_REFRESH_MAX]:
        try:
            resp = _http.get(f'{API_URL}/api/v2/torrents/trackers', params={'hash': torrent_hash}, timeout=5)
            resp.raise_for_status()
            # Les lignes "** [DHT] **" ne sont pas des trackers
            trackers = [t for t in resp.json() if not t.get('url', '').startswith('**')]
            seeds = max((t.get('num_seeds', -1) for t in trackers), default=-1)
            leechs = max((t.get('num_leeches', -1) for t in trackers), default=-1)
        except Exception as e:
            logging.warning(f"[qBittorrent] Erreur trackers: {e}")
            break
        ttl = TRACKER_TTL if seeds >= 0 else TRACKER_RETRY
        _tracker_cache[torrent_hash] = (now + ttl, max(seeds, 0), max(leechs, 0))
    return {h: entry[1:] for h, entry in list(_tracker_cache.items())}


def get_stats():
    try:
        stats = {}
        seeds = [t for t in _torrents() if _tag_value(t, SEED_TAG)]
        # qBittorrent local n'a pas de clé et donne déjà les totaux dans la liste
        totals = _tracker_totals(seeds) if API_KEY else {}
        for torrent in seeds:
            seed_id = _tag_value(torrent, SEED_TAG)

            raw_offset = _tag_value(torrent, OFFSET_TAG)
            try:
                offset = int(raw_offset) if raw_offset is not None else 0
            except (TypeError, ValueError):
                offset = 0

            state = torrent.get('state', 'unknown')
            uploaded = int(torrent.get('uploaded') or 0) + offset
            peers = int(torrent.get('num_leechs') or 0) + int(torrent.get('num_seeds') or 0)
            seeds_total, leechs_total = totals.get(torrent.get('hash'), (
                max(int(torrent.get('num_complete') or 0), 0),
                max(int(torrent.get('num_incomplete') or 0), 0),
            ))

            stats[seed_id] = {
                'name': torrent.get('name', ''),
                'uploaded': uploaded,
                'upload_rate': int(torrent.get('upspeed') or 0),
                'peers': peers,
                'seeds': int(torrent.get('num_seeds') or 0),
                # Totaux annoncés par le tracker, pairs non connectés compris (-1 si inconnus)
                'seeds_total': seeds_total,
                'leechs_total': leechs_total,
                'progress': float(torrent.get('progress') or 0) * 100,
                # La BDD du site filtre sur le statut 'seeding'
                'state': 'seeding' if state in SEEDING_STATES else state,
            }
        return stats
    except Exception as e:
        logging.warning(f"[qBittorrent] Erreur get_stats: {e}")
        return {}


def get_torrent_files():
    """Chemins de tous les fichiers des torrents. Lève une exception si l'API ne répond pas."""
    paths = []
    for torrent in _torrents():
        resp = _http.get(f'{API_URL}/api/v2/torrents/files', params={'hash': torrent['hash']}, timeout=10)
        resp.raise_for_status()
        paths.extend(os.path.join(torrent['save_path'], f['name']) for f in resp.json())
    return paths


def is_alive():
    """Retourne True si l'API Web de qBittorrent répond."""
    try:
        return _http.get(f'{API_URL}/api/v2/app/version', timeout=5).status_code == 200
    except Exception:
        return False


def add_download(download_id, torrent_path, save_path):
    # qBittorrent gère lui-même la reprise
    try:
        return _add(DOWNLOAD_TAG + download_id, torrent_path, save_path, 'plex-download')
    except Exception as e:
        return {'success': False, 'error': str(e)}


def remove_download(download_id):
    try:
        return _remove(DOWNLOAD_TAG + download_id)
    except Exception as e:
        return {'success': False, 'error': str(e)}


def get_download_stats(download_id):
    try:
        torrent = _find(DOWNLOAD_TAG + download_id)
        if not torrent:
            return {'success': False, 'error': 'Download not found'}
        return {'success': True, 'stats': {
            'name': torrent['name'],
            'progress': torrent['progress'] * 100,
            'download_rate': torrent['dlspeed'],
            'upload_rate': torrent['upspeed'],
            'peers': torrent['num_leechs'] + torrent['num_seeds'],
            'seeds': torrent['num_seeds'],
            'downloaded': torrent['downloaded'],
            'uploaded': torrent['uploaded'],
            'state': torrent['state'],
            'is_seeding': torrent['state'] in COMPLETE_STATES,
        }}
    except Exception as e:
        return {'success': False, 'error': str(e)}
