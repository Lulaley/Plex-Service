import logging
import os
import sys
from .ControleurConf import ControleurConf
from logging.handlers import WatchedFileHandler

# Récupérer le chemin du fichier de log via ControleurConf
conf = ControleurConf()
log_file_path = conf.get_config('LOG', 'file')
log_level_limit = conf.get_config('LOG', 'level').upper()
if not log_file_path:
    log_file_path = "/var/log/plex-service/plex-service.log"
log_file_path = os.path.abspath(log_file_path)
log_dir = os.path.dirname(log_file_path)

if not os.path.exists(log_dir):
    os.makedirs(log_dir)

LOG_LEVELS = {
    'DEBUG': logging.DEBUG,
    'INFO': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
    'CRITICAL': logging.CRITICAL
}
LOG_LEVEL_LIMIT = LOG_LEVELS[log_level_limit]

def _get_logger():
    """Retourne le logger, configuré une seule fois par processus."""
    logger = logging.getLogger("PlexServiceLogger")
    if not logger.handlers:
        logger.setLevel(LOG_LEVEL_LIMIT)
        fh = WatchedFileHandler(log_file_path)
        fh.setLevel(LOG_LEVEL_LIMIT)
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    return logger

def write_log(message, log_level=None, username=None):
    level = LOG_LEVELS.get(log_level.upper(), logging.INFO) if log_level else logging.INFO

    # Message sous le niveau configuré : rien à faire, on évite tout le travail de formatage
    if level < LOG_LEVEL_LIMIT:
        return

    # Nom de la fonction appelante (sys._getframe est bien plus léger que inspect.stack)
    caller_function = sys._getframe(1).f_code.co_name

    if username:
        message = f"{username} - {message}"

    # Ajoute le nom de la fonction appelante au message
    message = f"[{caller_function}] {message}"

    try:
        _get_logger().log(level, message)
    except Exception as e:
        print(f"Failed to write log: {e}")
        with open("/var/log/plex-service/error.log", "a") as error_log:
            error_log.write(f"Failed to write log: {e}\n")
