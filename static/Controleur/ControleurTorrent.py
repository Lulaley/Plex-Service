from .ControleurLog import write_log
from .ControleurConf import ControleurConf
from .ControleurTMDB import ControleurTMDB
from .ControleurDatabase import (
    use_sql_mode, save_download_to_db, load_downloads_from_db, sync_on_mode_change,
    delete_download_from_db, cancel_download_in_db
)
from .qbittorrent_client import add_download, remove_download, get_download_stats
import time
import re
import os
import sys
import threading
import json
import fcntl

# Dictionnaire global pour stocker les informations des téléchargements en cours
downloads = {}
downloads_lock = threading.Lock()

# Fichier de persistance
DOWNLOADS_PERSISTENCE_FILE = "/var/www/public/Plex-Service/tmp/active_downloads.json"
DOWNLOADS_RESTORE_LOCK_FILE = "/var/www/public/Plex-Service/tmp/downloads_restore.lock"

# Synchro JSON/SQL faite une seule fois par processus
_mode_synced = False
_mode_sync_lock = threading.Lock()

# Fréquence des logs de progression dans la boucle de téléchargement (en secondes)
PROGRESS_LOG_INTERVAL = 30

# Coupure de qBittorrent tolérée avant de suspendre le suivi d'un download (secondes)
QBT_OUTAGE_TOLERANCE = 15 * 60
# Délai entre deux tentatives pendant une coupure (secondes)
QBT_RETRY_DELAY = 10

def _bdecode(data, i=0):
    """Décode une valeur bencode à partir de l'index i. Retourne (valeur, index suivant)."""
    c = data[i:i + 1]
    if c == b'i':
        end = data.index(b'e', i)
        return int(data[i + 1:end]), end + 1
    if c == b'l':
        i += 1
        items = []
        while data[i:i + 1] != b'e':
            value, i = _bdecode(data, i)
            items.append(value)
        return items, i + 1
    if c == b'd':
        i += 1
        result = {}
        while data[i:i + 1] != b'e':
            key, i = _bdecode(data, i)
            result[key], i = _bdecode(data, i)
        return result, i + 1
    if c.isdigit():
        colon = data.index(b':', i)
        start = colon + 1
        end = start + int(data[i:colon])
        return data[start:end], end
    raise ValueError("Fichier .torrent invalide (bencode)")

def read_torrent_metadata(torrent_file_path):
    """
    Lit le nom et la liste des fichiers d'un .torrent, sans client torrent.
    Les chemins sont préfixés par le nom du torrent pour les torrents multi-fichiers.
    """
    with open(torrent_file_path, 'rb') as f:
        meta, _ = _bdecode(f.read())
    info = meta[b'info']

    def to_str(raw):
        return raw.decode('utf-8', errors='replace')

    name = to_str(info.get(b'name.utf-8', info[b'name']))
    files = []
    if b'files' in info:
        # Torrent v1 multi-fichiers
        for entry in info[b'files']:
            parts = entry.get(b'path.utf-8', entry[b'path'])
            files.append('/'.join([name] + [to_str(p) for p in parts]))
    elif b'file tree' in info:
        # Torrent v2 : arbre de fichiers, une feuille porte la clé vide
        def walk(tree, parts):
            for key, sub in tree.items():
                if key == b'':
                    files.append('/'.join(parts))
                else:
                    walk(sub, parts + [to_str(key)])
        walk(info[b'file tree'], [name])
    else:
        # Torrent v1 mono-fichier
        files.append(name)
    return name, files

def is_movie_or_series(file_paths):
    """
    Détermine si le contenu du torrent est un film ou une série.
    """
    movie_extensions = ['.mp4', '.mkv', '.avi']
    episode_pattern = re.compile(r'(S\D{2}E\d{5})|(Episode\s\d+)', re.IGNORECASE)
    series_pattern = re.compile(r'(S\d{2})|(Season\s\d+)|(Integral)', re.IGNORECASE)

    for file_path in file_paths:
        if any(ext in file_path for ext in movie_extensions):
            if episode_pattern.search(file_path):
                return 'episode'
            elif series_pattern.search(file_path):
                return 'series'
            else:
                return 'movie'
    return 'unknown'

def extract_title_prefix(filename):
    # Liste des motifs à rechercher
    patterns = [
        r'S\d{2}', r'S\d{2}E\d{5}', r'Integral', r'Complete', r'season', r'episode', r'Saison',
        r'S\.\d{2}', r'S\.\d{2}E\.\d{5}', r'S\.\d{2}\.E\.\d{5}'
    ]
    
    # Rechercher le premier motif correspondant
    for pattern in patterns:
        match = re.search(pattern, filename, re.IGNORECASE)
        if match:
            # Extraire la sous-chaîne jusqu'au motif trouvé
            return filename[:match.start()].strip()
    
    # Si aucun motif n'est trouvé, retourner la chaîne entière
    return filename

def _sync_mode_once():
    """Lance sync_on_mode_change une seule fois par processus (le mode ne change qu'au redémarrage)."""
    global _mode_synced
    if _mode_synced:
        return
    with _mode_sync_lock:
        if not _mode_synced:
            sync_on_mode_change()
            _mode_synced = True

def load_persisted_downloads():
    """Charge les downloads persistés depuis JSON ou SQL selon la config."""
    # Synchroniser au premier appel si changement de mode
    _sync_mode_once()

    # Mode SQL activé
    if use_sql_mode():
        write_log("Chargement downloads depuis SQLite")
        return load_downloads_from_db()
    
    # Mode JSON (par défaut)
    try:
        if os.path.exists(DOWNLOADS_PERSISTENCE_FILE):
            with open(DOWNLOADS_PERSISTENCE_FILE, 'r') as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_SH)  # Verrou partagé (lecture)
                try:
                    return json.load(f)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        write_log(f"Erreur lors du chargement des downloads JSON: {str(e)}", "ERROR")
    return {}

def save_persisted_downloads():
    """Sauvegarde les downloads actifs dans JSON ou SQL selon la config."""
    try:
        serializable_downloads = {}
        with downloads_lock:
            for download_id, download_data in downloads.items():
                serializable_downloads[download_id] = {
                    'download_id': download_data.get('id', download_id),
                    'name': download_data.get('name', 'Unknown'),
                    'save_path': download_data.get('save_path', ''),
                    'torrent_path': download_data.get('torrent_file_path', ''),
                    'username': download_data.get('username', 'unknown'),
                    'is_active': download_data.get('is_active', True),
                    'started_at': download_data.get('started_at', time.time()),
                    'stats': download_data.get('stats', {'progress': 0, 'download_rate': 0, 'upload_rate': 0, 'peers': 0, 'state': 'downloading'})
                }
        
        # Mode SQL activé
        if use_sql_mode():
            write_log("Sauvegarde downloads dans SQLite")
            for download_id, data in serializable_downloads.items():
                save_download_to_db(download_id, data)
            return
        
        # Mode JSON (par défaut)
        os.makedirs(os.path.dirname(DOWNLOADS_PERSISTENCE_FILE), exist_ok=True)
        with open(DOWNLOADS_PERSISTENCE_FILE, 'r+' if os.path.exists(DOWNLOADS_PERSISTENCE_FILE) else 'w') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # Verrou exclusif (écriture)
            try:
                f.seek(0)
                f.truncate()
                json.dump(serializable_downloads, f, indent=4)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        write_log(f"Erreur lors de la sauvegarde des downloads: {str(e)}", "ERROR")

def mark_download_cancelled(download_id):
    """
    Marque un download comme annulé dans la persistance (JSON ou SQL selon la config).
    Le worker qui gère ce download voit is_active=False et l'arrête.
    Retourne True si le download existait.
    """
    if use_sql_mode():
        return cancel_download_in_db(download_id)
    try:
        if not os.path.exists(DOWNLOADS_PERSISTENCE_FILE):
            return False
        with open(DOWNLOADS_PERSISTENCE_FILE, 'r+') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # Verrou exclusif
            try:
                content = f.read()
                persisted = json.loads(content) if content.strip() else {}
                if download_id not in persisted:
                    return False
                persisted[download_id]['is_active'] = False
                f.seek(0)
                f.truncate()
                json.dump(persisted, f, indent=4)
                return True
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        write_log(f"Erreur lors de l'annulation du download {download_id}: {str(e)}", "ERROR")
        return False

def remove_download_from_persistence(download_id):
    """Retire un download spécifique de la persistance (JSON ou SQL selon la config)."""
    if use_sql_mode():
        delete_download_from_db(download_id)
        return
    try:
        os.makedirs(os.path.dirname(DOWNLOADS_PERSISTENCE_FILE), exist_ok=True)
        with open(DOWNLOADS_PERSISTENCE_FILE, 'r+' if os.path.exists(DOWNLOADS_PERSISTENCE_FILE) else 'w') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # Verrou exclusif
            try:
                if f.tell() == 0 and os.path.getsize(DOWNLOADS_PERSISTENCE_FILE) > 0:
                    persisted = json.load(f)
                else:
                    persisted = {}
                
                if download_id in persisted:
                    del persisted[download_id]
                    f.seek(0)
                    f.truncate()
                    json.dump(persisted, f, indent=4)
                    write_log(f"Download {download_id} retiré de la persistance")
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        write_log(f"Erreur lors du retrait du download de la persistance: {str(e)}", "ERROR")

def get_all_downloads():
    """Retourne la liste de tous les downloads actifs depuis le fichier de persistance (partagé entre workers)."""
    persisted_downloads = load_persisted_downloads()
    
    downloads_list = []
    for download_id, download_info in persisted_downloads.items():
        # Par défaut, utiliser les stats depuis le fichier JSON (partagées entre workers)
        stats = download_info.get('stats', {'progress': 0, 'download_rate': 0, 'upload_rate': 0, 'peers': 0, 'state': 'downloading'})
        is_active = download_info.get('is_active', True)
        started_at = download_info.get('started_at', time.time())
        
        # Si ce worker gère ce download, utiliser les stats en mémoire (plus récentes)
        with downloads_lock:
            if download_id in downloads:
                stats = downloads[download_id].get('stats', stats)
                is_active = downloads[download_id].get('is_active', is_active)
                started_at = downloads[download_id].get('started_at', started_at)
        
        # Calculer le temps écoulé depuis le démarrage
        elapsed_seconds = int(time.time() - started_at)
        
        downloads_list.append({
            'download_id': download_id,
            'name': download_info.get('name', 'Unknown'),
            'save_path': download_info.get('save_path', ''),
            'is_active': is_active,
            'elapsed_seconds': elapsed_seconds,  # Ajouter le temps écoulé
            'progress': stats.get('progress', 0),
            'stats': stats
        })
    
    return downloads_list

def ensure_directory_exists(base_path, series_name):
    # Créer le chemin complet du dossier
    directory_path = os.path.join(base_path, series_name)
    
    # Vérifier si le dossier existe, sinon le créer
    if not os.path.exists(directory_path):
        os.makedirs(directory_path)
        write_log(f"Dossier créé: {directory_path}")
    else:
        write_log(f"Dossier déjà existant: {directory_path}")
    return directory_path

def get_free_space_gb(directory):
    """Retourne l'espace libre en Go pour le répertoire donné."""
    statvfs = os.statvfs(directory)
    # Calculer l'espace libre en Go
    free_space_gb = (statvfs.f_frsize * statvfs.f_bavail) / (1024 ** 3)
    return free_space_gb

def get_total_space_gb(directory):
    """Retourne l'espace total en Go pour le répertoire donné."""
    statvfs = os.statvfs(directory)
    # Calculer l'espace total en Go
    total_space_gb = (statvfs.f_frsize * statvfs.f_blocks) / (1024 ** 3)
    return total_space_gb

def get_directory_size_gb(directory):
    """Retourne la taille totale en Go des fichiers dans le répertoire donné."""
    total_size = 0
    for dirpath, dirnames, filenames in os.walk(directory):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            total_size += os.path.getsize(fp)
    return total_size / (1024 ** 3)

def stop_download(handle):
    """
    Demande l'annulation d'un téléchargement géré par ce worker.
    La boucle de download_torrent voit le flag et retire le torrent de qBittorrent.
    """
    write_log("Appel de la fonction stop_download")
    write_log(f"handle: {handle}")
    if handle['is_downloading']:
        handle['is_downloading'] = False
        handle['is_active'] = False
        write_log("Téléchargement annulé par l'utilisateur.")

        # Supprimer le fichier .torrent (qBittorrent en garde sa propre copie)
        if handle['torrent_file_path'] and os.path.exists(handle['torrent_file_path']):
            try:
                os.remove(handle['torrent_file_path'])
                write_log(f"Fichier .torrent supprimé : {handle['torrent_file_path']}")
            except Exception as e:
                write_log(f"Erreur suppression .torrent : {e}", "WARNING")

        handle['downloaded_files'] = []
        return True
    return False

def download_torrent(torrent_file_path, save_path, handle):
    """
    Télécharge un torrent via l'API qBittorrent (VPN, sécurisé)
    """
    try:
        write_log(f"[DOWNLOAD_TORRENT] Début avec chemin: {torrent_file_path}")
        conf = ControleurConf()

        # Charger les infos du torrent en local pour choisir le dossier de destination
        write_log(f"[DOWNLOAD_TORRENT] Chargement du fichier .torrent pour {torrent_file_path}")
        torrent_name, torrent_files = read_torrent_metadata(torrent_file_path)
        write_log(f"[DOWNLOAD_TORRENT] Torrent info chargé: {torrent_name}")
        content_type = is_movie_or_series(torrent_files)
    except Exception as e:
        write_log(f"[DOWNLOAD_TORRENT] ERREUR CRITIQUE lors du chargement du torrent: {str(e)}", "ERROR")
        import traceback
        write_log(f"[DOWNLOAD_TORRENT] Traceback: {traceback.format_exc()}", "ERROR")
        yield "data: error\n\n"
        return
    
    # Vérifier l'espace disque disponible
    min_free_space_gb = 50
    if content_type == 'series' or content_type == 'episode':
        save_path = conf.get_config('DLT', 'series')
        write_log("Le contenu du torrent est identifié comme une série")
        search = ControleurTMDB()
        write_log(f"Recherche de la série {torrent_name} dans la base de données TMDB")
        search_name = extract_title_prefix(torrent_name)
        search_name = search_name.replace('.', ' ')
        write_log(f"Nom de la série extrait: {search_name}")
        try:
            series_info = search.search_serie(search_name)
            name = series_info['name']
            write_log(f"Nom de la série: {name}")
            name = name.replace(' ', '.')
        except (ValueError, KeyError, IndexError) as e:
            write_log(f"Impossible de trouver la série sur TMDB: {str(e)}", "WARNING")
            write_log(f"Utilisation du nom du torrent comme nom de dossier", "WARNING")
            name = extract_title_prefix(torrent_name)
            name = name.replace(' ', '.')
    else:
        save_path = conf.get_config('DLT', 'movies')
        write_log("Le contenu du torrent est identifié comme un film")
    
    write_log(f"Le contenu du torrent est identifié comme: {content_type}")
    
    free_space_gb = get_free_space_gb(save_path)
    write_log(f"Espace libre sur le disque: {free_space_gb:.2f} Go")
    
    if free_space_gb < min_free_space_gb:
        write_log(f"Pas assez d'espace libre sur le disque. Espace requis: {min_free_space_gb} Go")
        write_log(f"Vérification de l'option de sauvegarde: {conf.get_config('SAVE', 'use_save')}")
        if conf.get_config('SAVE', 'use_save') == 'true':
            if content_type == 'series' or content_type == 'episode':
                save_path = conf.get_config('SAVE', 'series')
            else:
                save_path = conf.get_config('SAVE', 'movies')
            
            total_space_gb = get_total_space_gb(save_path)
            free_space_gb = get_free_space_gb(save_path)
            used_space_gb = get_directory_size_gb(save_path)
            write_log(f"Espace libre: {free_space_gb:.2f} Go")
            write_log(f"Espace utilisé par le dossier: {used_space_gb:.2f} Go")
            
            # Lire les pourcentages d'utilisation de l'espace disque depuis la configuration
            series_max_usage = int(conf.get_config('SAVE', 'series_max_usage'))
            movies_max_usage = int(conf.get_config('SAVE', 'movies_max_usage'))

            # Vérifier que le répertoire de sauvegarde ne dépasse pas le pourcentage d'utilisation de l'espace disque
            if content_type == 'series' or content_type == 'episode':
                max_usage_gb = total_space_gb * (series_max_usage / 100)
            else:
                max_usage_gb = total_space_gb * (movies_max_usage / 100)
                
            if used_space_gb > max_usage_gb:
                write_log(f"Le répertoire de sauvegarde dépasse le pourcentage d'utilisation de l'espace disque. Espace requis: {max_usage_gb} Go . Annulation du téléchargement.", "ERROR")
                yield "data: not enough space\n\n"
                return
            write_log(f"Redirection du téléchargement vers: {save_path}")

        else:
            write_log("Pas assez d'espace libre et l'option de sauvegarde est désactivée. Annulation du téléchargement.", "ERROR")
            yield "data: not enough space\n\n"
            return
    
    if content_type == 'series' or content_type == 'episode':
        save_path = ensure_directory_exists(save_path, name)
        write_log(f"Chemin de sauvegarde: {save_path}")
    
    # Démarrer le téléchargement via l'API qBittorrent (VPN)
    response = add_download(
        download_id=handle['id'],
        torrent_path=torrent_file_path,
        save_path=save_path
    )

    if not response.get('success'):
        write_log(f"[DOWNLOAD_TORRENT] Erreur API: {response.get('error', 'Unknown error')}", "ERROR")
        yield "data: error\n\n"
        return

    handle['is_downloading'] = True
    handle['save_path'] = save_path
    handle['torrent_file_path'] = torrent_file_path
    handle['downloaded_files'] = []
    handle['started_at'] = time.time()
    handle['name'] = torrent_name

    with downloads_lock:
        downloads[handle['id']] = handle

    save_persisted_downloads()
    write_log(f"Téléchargement de {torrent_name} démarré via API (VPN)")

    # Boucle de monitoring via l'API
    stats_fail_count = 0
    outage_started_at = None
    last_progress_log = 0
    while True:
        if not handle['is_downloading']:
            write_log("Téléchargement annulé localement.")
            remove_download(handle['id'])
            with downloads_lock:
                if handle['id'] in downloads:
                    del downloads[handle['id']]
            remove_download_from_persistence(handle['id'])
            yield "data: cancelled\n\n"
            return

        persisted = load_persisted_downloads()
        if handle['id'] in persisted and not persisted[handle['id']].get('is_active', True):
            write_log("Téléchargement annulé via le fichier de persistance (autre worker).")
            handle['is_downloading'] = False
            handle['is_active'] = False
            remove_download(handle['id'])
            with downloads_lock:
                if handle['id'] in downloads:
                    del downloads[handle['id']]
            remove_download_from_persistence(handle['id'])
            yield "data: cancelled\n\n"
            return

        stats_response = get_download_stats(handle['id'])
        if not stats_response.get('success'):
            # qBittorrent peut être injoignable un moment (reconnexion VPN, redémarrage, watchdog)
            if outage_started_at is None:
                outage_started_at = time.time()
            stats_fail_count += 1
            write_log(f"[DOWNLOAD_TORRENT] Erreur stats: {stats_response.get('error', 'Unknown error')} (tentative {stats_fail_count})", "WARNING")
            if time.time() - outage_started_at < QBT_OUTAGE_TOLERANCE:
                time.sleep(QBT_RETRY_DELAY)
                # Ré-ajout si qBittorrent a perdu le torrent (sans effet s'il l'a toujours)
                retry = add_download(
                    download_id=handle['id'],
                    torrent_path=torrent_file_path,
                    save_path=save_path
                )
                if retry.get('success'):
                    write_log(f"[DOWNLOAD_TORRENT] Download {handle['id']} ré-ajouté après coupure de l'API")
                continue

            # Abandon du suivi seulement : le torrent reste dans qBittorrent, le .torrent et
            # l'entrée en base sont conservés pour que le download soit repris au prochain démarrage
            write_log(f"[DOWNLOAD_TORRENT] qBittorrent injoignable depuis {QBT_OUTAGE_TOLERANCE // 60} min, "
                      f"suivi de {handle['id']} suspendu (repris au prochain démarrage)", "ERROR")
            with downloads_lock:
                downloads.pop(handle['id'], None)
            handle['is_downloading'] = False
            yield "data: error\n\n"
            return

        outage_started_at = None
        stats_fail_count = 0
        stats = stats_response['stats']
        progress = stats['progress']
        download_rate = stats['download_rate'] / 1000
        upload_rate = stats['upload_rate'] / 1000
        peers = stats['peers']
        is_seeding = stats['is_seeding']

        log_message = '%.2f%% complete (down: %.1f kB/s up: %.1f kB/s peers: %d)' % (
            progress, download_rate, upload_rate, peers)
        # Le client reçoit la progression chaque seconde, le fichier de log toutes les 30s seulement
        now = time.time()
        if now - last_progress_log >= PROGRESS_LOG_INTERVAL:
            write_log(f"{torrent_name} : {log_message}")
            last_progress_log = now

        handle['is_active'] = True
        handle['stats'] = {
            'progress': progress,
            'download_rate': download_rate,
            'upload_rate': upload_rate,
            'peers': peers,
            'state': 'seeding' if is_seeding else 'downloading'
        }
        save_persisted_downloads()
        yield f"data: {log_message}\n\n"
        sys.stdout.flush()

        if is_seeding:
            write_log(f"Téléchargement de {torrent_name} terminé (seeding)")
            break

        time.sleep(1)

    # Nettoyage
    write_log(f"Téléchargement de {torrent_name} Fini")
    remove_download(handle['id'])

    with downloads_lock:
        if handle['id'] in downloads:
            del downloads[handle['id']]

    handle['is_active'] = False
    handle['handle'] = None
    if 'stats' in handle:
        handle['stats']['state'] = 'completed'
    save_persisted_downloads()
    remove_download_from_persistence(handle['id'])

    yield "data: done\n\n"
    sys.stdout.flush()

    if os.path.exists(torrent_file_path):
        os.remove(torrent_file_path)
        write_log(f"Fichier .torrent supprimé : {torrent_file_path}")

    handle['is_downloading'] = False
    handle['save_path'] = None
    handle['torrent_file_path'] = None
    handle['downloaded_files'] = []
