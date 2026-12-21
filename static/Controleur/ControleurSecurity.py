import os
import re

def sanitize_filename(filename):
    """
    Nettoie un nom de fichier pour éviter les injections et caractères dangereux.
    """
    # Supprimer les caractères spéciaux dangereux
    filename = re.sub(r'[<>:"|?*\x00-\x1f]', '', filename)
    
    # Supprimer les séquences de traversée de répertoire
    filename = filename.replace('..', '')
    filename = filename.replace('/', '_')
    filename = filename.replace('\\', '_')
    
    # Limiter la longueur
    if len(filename) > 255:
        name, ext = os.path.splitext(filename)
        filename = name[:255-len(ext)] + ext
    
    return filename.strip()

def validate_path(path, allowed_base_paths):
    """
    Vérifie qu'un chemin est dans les répertoires autorisés.
    
    Args:
        path: Le chemin à valider
        allowed_base_paths: Liste des chemins de base autorisés
    
    Returns:
        True si le chemin est valide, False sinon
    """
    try:
        # Résoudre le chemin absolu (liens symboliques compris)
        abs_path = os.path.realpath(path)

        # Vérifier qu'il est dans un des répertoires autorisés
        # commonpath compare dossier par dossier : /tmpX n'est pas dans /tmp
        for base_path in allowed_base_paths:
            abs_base = os.path.realpath(base_path)
            if os.path.commonpath([abs_path, abs_base]) == abs_base:
                return True
        
        return False
    except Exception:
        return False
