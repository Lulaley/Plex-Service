import threading
import fcntl  # Pour le verrouillage de fichier
import time
import os
from .ControleurLog import write_log
from .ControleurConf import ControleurConf
from static.Controleur.qbittorrent_client import add_seed, remove_seed

def periodic_stats_update(interval=1):
    while True:
        try:
            write_log("[PERIODIC] Tick: mise à jour des stats seeds", "DEBUG")
            get_all_seeds()  # Met à jour la BDD avec les stats de l'API
        except Exception as e:
            write_log(f"[PERIODIC] Erreur update stats seeds: {e}", "WARNING")
        time.sleep(interval)

def start_periodic_stats_update_with_lock(interval=1):
    lockfile = '/tmp/plex_service_stats_update.lock'
    try:
        lock_fd = open(lockfile, 'w')
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            write_log('[PERIODIC] Ce worker lance la mise à jour périodique des stats.', 'INFO')
            def periodic_stats_update():
                tick = 0
                while True:
                    try:
                        write_log("[PERIODIC] Tick: mise à jour des stats seeds", "DEBUG")
                        get_all_seeds()
                        # Toutes les ~5 min (jamais au tout premier tick, pour laisser le restore_seeds initial se terminer) :
                        # réattache les seeds si qBittorrent a redémarré seul (ex: watchdog VPN)
                        if tick > 0 and tick % 300 == 0:
                            sync_seeds_with_api()
                    except Exception as e:
                        write_log(f"[PERIODIC] Erreur update stats seeds: {e}", "WARNING")
                    tick += 1
                    time.sleep(interval)
            threading.Thread(target=periodic_stats_update, daemon=True).start()
        except BlockingIOError:
            write_log('[PERIODIC] Un autre worker gère déjà la mise à jour périodique des stats.', 'DEBUG')
    except Exception as e:
        write_log(f'[PERIODIC] Erreur lors de la gestion du lock périodique : {e}', 'WARNING')

def sync_seeds_with_api():
    """Synchronise les seeds entre la BDD et qBittorrent : relance les seeds manquants côté qBittorrent."""
    from static.Controleur.qbittorrent_client import get_stats
    from static.Controleur.ControleurDatabase import get_all_seeds_from_sql
    stats_api = get_stats()
    seeds_in_api = set(stats_api.keys())
    seeds_in_db = get_all_seeds_from_sql()
    import os
    for seed in seeds_in_db:
        if seed['id'] not in seeds_in_api:
            data_path = seed.get('data_path', '')
            torrent_file_path = seed.get('torrent_path', '')
            # Vérifie l'existence du dossier/fichier avant de relancer
            if not (os.path.exists(data_path) and os.path.exists(torrent_file_path)):
                write_log(f"[SYNC] Fichier ou dossier manquant pour seed {seed['id']} : data_path='{data_path}', torrent_file_path='{torrent_file_path}'", "WARNING")
                continue
            try:
                # Passe par start_seed pour préserver l'offset uploadé enregistré en BDD
                start_seed(seed['id'], torrent_file_path, data_path)
                write_log(f"[SYNC] Relancé seed absent de l'API : {seed['id']}")
            except Exception as e:
                write_log(f"[SYNC] Erreur relance seed {seed['id']} : {e}", "WARNING")

# Les seeds sont stockés en SQLite uniquement (table seeds), quel que soit [BDD] sql.
# Fichier de lock pour éviter les restaurations multiples
SEEDS_RESTORE_LOCK_FILE = "/var/www/public/Plex-Service/tmp/seeds_restore.lock"

def find_torrent_file(data_path):
    """Recherche un fichier .torrent dans le répertoire ou crée-en un."""
    write_log(f"Recherche d'un fichier .torrent pour: {data_path}")
    
    # Vérifier si le chemin existe
    if not os.path.exists(data_path):
        write_log(f"Le chemin {data_path} n'existe pas", "ERROR")
        return None
    
    # Si c'est un répertoire, chercher un fichier .torrent dedans
    if os.path.isdir(data_path):
        for file in os.listdir(data_path):
            if file.endswith('.torrent'):
                torrent_path = os.path.join(data_path, file)
                write_log(f"Fichier .torrent trouvé: {torrent_path}")
                return torrent_path
    
    # Si c'est un fichier, chercher un .torrent avec le même nom
    if os.path.isfile(data_path):
        base_name = os.path.splitext(os.path.basename(data_path))[0]
        dir_path = os.path.dirname(data_path)
        torrent_path = os.path.join(dir_path, f"{base_name}.torrent")
        if os.path.exists(torrent_path):
            write_log(f"Fichier .torrent trouvé: {torrent_path}")
            return torrent_path
    
    write_log(f"Aucun fichier .torrent trouvé pour {data_path}", "WARNING")
    return None

def get_all_media_paths():
    """Retourne la liste de tous les fichiers/dossiers disponibles pour le seed."""
    conf = ControleurConf()
    media_paths = []
    
    try:
        # Récupérer les chemins des films et séries
        movies_path = conf.get_config('DLT', 'movies')
        series_path = conf.get_config('DLT', 'series')
        
        # Ajouter les films
        if os.path.exists(movies_path):
            for item in os.listdir(movies_path):
                item_path = os.path.join(movies_path, item)
                if os.path.isfile(item_path) and item.endswith(('.mp4', '.mkv', '.avi')):
                    media_paths.append({
                        'path': item_path,
                        'name': item,
                        'type': 'movie'
                    })
        
        # Ajouter les séries
        if os.path.exists(series_path):
            for series_folder in os.listdir(series_path):
                series_folder_path = os.path.join(series_path, series_folder)
                if os.path.isdir(series_folder_path):
                    media_paths.append({
                        'path': series_folder_path,
                        'name': series_folder,
                        'type': 'series'
                    })
        
        write_log(f"Chemins médias trouvés: {len(media_paths)}")
    except Exception as e:
        write_log(f"Erreur lors de la récupération des chemins médias: {str(e)}", "ERROR")
    
    return media_paths

def start_seed(seed_id, torrent_file_path, data_path):
    """Démarre un seed pour un fichier torrent donné."""
    write_log(f"[API] Démarrage du seed {seed_id} pour {torrent_file_path}")
    try:
        # Lire l'offset uploadé en BDD pour préserver le total entre redémarrages
        from static.Controleur.ControleurDatabase import save_seed_to_db, get_db
        from datetime import datetime
        uploaded_offset = 0
        try:
            with get_db() as db:
                row = db.execute("SELECT uploaded_size FROM seeds WHERE id = ?", (seed_id,)).fetchone()
                if row:
                    uploaded_offset = row['uploaded_size'] or 0
        except Exception as e:
            write_log(f"[API] Impossible de lire l'offset uploadé pour {seed_id}: {e}", "WARNING")
        result = add_seed(seed_id, torrent_file_path, data_path, uploaded_offset=uploaded_offset)
        if result.get('success'):
            write_log(f"[API] Seed {seed_id} ajouté via API (offset={uploaded_offset})")
            # Ajout en BDD (préserve l'offset lu, ne pas écraser avec 0)
            seed_data = {
                'name': os.path.basename(torrent_file_path),
                'torrent_file_path': torrent_file_path,
                'data_path': data_path,
                'username': 'unknown',
                'status': 'seeding',
                'uploaded_size': uploaded_offset,
                'upload_rate': 0,
                'peers': 0,
                'updated_at': datetime.now().isoformat()
            }
            save_seed_to_db(seed_id, seed_data)
            return True
        else:
            write_log(f"[API] Erreur API add_seed: {result.get('error')}", "ERROR")
            return False
    except Exception as e:
        write_log(f"[API] Exception lors du démarrage du seed {seed_id}: {str(e)}", "ERROR")
        return False

def stop_seed(seed_id):
    """Arrête un seed."""
    write_log(f"[API] Arrêt du seed {seed_id}")
    try:
        result = remove_seed(seed_id)
        if result.get('success'):
            write_log(f"[API] Seed {seed_id} supprimé via API")
            # Suppression en BDD
            from static.Controleur.ControleurDatabase import delete_seed_from_db
            delete_seed_from_db(seed_id)
            return True
        else:
            write_log(f"[API] Erreur API remove_seed: {result.get('error')}", "ERROR")
            return False
    except Exception as e:
        write_log(f"[API] Exception lors de l'arrêt du seed {seed_id}: {str(e)}", "ERROR")
        return False

def get_all_seeds():
    """Retourne la liste de tous les seeds actifs depuis qBittorrent (source de vérité)."""
    from static.Controleur.qbittorrent_client import get_stats
    from static.Controleur.ControleurDatabase import update_seed_stats_in_db
    stats_api = get_stats()
    seeds_list = []
    for seed_id, info in stats_api.items():
        # Met à jour la BDD avec les stats reçues
        try:
            update_seed_stats_in_db(seed_id, info)
        except Exception as e:
            write_log(f"Erreur update_seed_stats_in_db pour {seed_id}: {e}", "WARNING")
        seeds_list.append({
            'id': seed_id,
            'name': info.get('name', 'Unknown'),
            'data_path': '',  # Peut être complété depuis la BDD si besoin
            'is_active': True,
            'state': info.get('state', 'seeding'),
            'stats': info
        })
    return seeds_list

def restore_seeds():
    """Restaure les seeds persistés en SQLite au démarrage."""
    from static.Controleur.ControleurDatabase import init_database, load_seeds_from_db
    lock_file = None
    try:
        os.makedirs(os.path.dirname(SEEDS_RESTORE_LOCK_FILE), exist_ok=True)
        lock_file = open(SEEDS_RESTORE_LOCK_FILE, 'w')
        try:
            # Seul le worker qui obtient le lock exclusif restaure les seeds
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            write_log("Ce worker Gunicorn restaure les seeds (lock acquis)")
            init_database()  # Tables créées si besoin (idempotent)
            seeds_db = load_seeds_from_db()
            for seed_id, seed_info in seeds_db.items():
                try:
                    write_log(f"Restauration du seed SQL {seed_id}")
                    start_seed(
                        seed_id,
                        seed_info.get('torrent_path', ''),
                        seed_info.get('data_path', '')
                    )
                except Exception as e:
                    write_log(f"Erreur lors de la restauration du seed SQL {seed_id}: {str(e)}", "ERROR")
        except IOError:
            # Les autres workers ne restaurent pas les seeds
            write_log("Un autre worker Gunicorn est déjà en train de restaurer les seeds, skip")
            return
    except Exception as e:
        write_log(f"Erreur globale lors de la restauration des seeds: {str(e)}", "ERROR")
    finally:
        if lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                lock_file.close()
            except OSError as e:
                write_log(f"Erreur lors de la fermeture du fichier de verrouillage: {e}", "WARNING")

# Lancer la mise à jour périodique une fois toutes les fonctions du module définies (évite le NameError sur get_all_seeds)
start_periodic_stats_update_with_lock(1)

# Note : la synchronisation initiale des seeds est déjà assurée par restore_seeds_on_startup()
# (app.py), qui est protégée par verrou (un seul worker). Un appel non protégé ici dupliquerait
# les start_seed sur les 4 workers Gunicorn en simultané.

def _force_update_stats_after_sync():
    try:
        get_all_seeds()
    except Exception as e:
        write_log(f"[SYNC] Erreur lors de la mise à jour des stats après synchro : {e}", "WARNING")

threading.Timer(2.5, _force_update_stats_after_sync).start()
