import os, sys, json, subprocess, requests, re, argparse, configparser
from datetime import datetime
from release_name import main_audio_tag, release_name

# === CONFIGURATION ===
MY_NAME = "BlazeOne"
# Clé TMDB et adresse du tracker : static/Conf/config.ini (le même fichier que le site)
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'Conf', 'config.ini')

# Langues étendues (code ISO ou nom courant -> nom français)
LANG_MAP = {
    'fra': 'Français', 'fre': 'Français', 'fr': 'Français', 'french': 'Français',
    'eng': 'Anglais', 'en': 'Anglais', 'english': 'Anglais',
    'spa': 'Espagnol', 'es': 'Espagnol', 'spanish': 'Espagnol',
    'ger': 'Allemand', 'de': 'Allemand', 'german': 'Allemand',
    'ita': 'Italien', 'it': 'Italien', 'italian': 'Italien',
    'jpn': 'Japonais', 'jap': 'Japonais', 'ja': 'Japonais', 'japanese': 'Japonais',
    'kor': 'Coréen', 'ko': 'Coréen', 'korean': 'Coréen',
    'dan': 'Danois', 'da': 'Danois', 'danish': 'Danois',
    'dut': 'Néerlandais', 'nl': 'Néerlandais', 'dutch': 'Néerlandais',
    'fin': 'Finnois', 'fi': 'Finnois', 'finnish': 'Finnois',
    'zho': 'Chinois', 'chi': 'Chinois', 'zh': 'Chinois', 'chinese': 'Chinois',
    'yue': 'Cantonais', 'cantonese': 'Cantonais',
    'cmn': 'Chinois (Mandarin)', 'mandarin': 'Chinois (Mandarin)',
    'por': 'Portugais', 'pt': 'Portugais', 'portuguese': 'Portugais',
    'pob': 'Portugais (Brésil)', 'pt-br': 'Portugais (Brésil)', 'brazilian portuguese': 'Portugais (Brésil)',
    'swe': 'Suédois', 'sv': 'Suédois', 'swedish': 'Suédois',
    'nor': 'Norvégien', 'no': 'Norvégien', 'norwegian': 'Norvégien',
    'pol': 'Polonais', 'pl': 'Polonais', 'polish': 'Polonais',
    'tur': 'Turc', 'tr': 'Turc', 'turkish': 'Turc',
    'gre': 'Grec', 'el': 'Grec', 'greek': 'Grec',
    'rus': 'Russe', 'ru': 'Russe', 'russian': 'Russe',
    'hun': 'Hongrois', 'hu': 'Hongrois', 'hungarian': 'Hongrois',
    'ces': 'Tchèque', 'cze': 'Tchèque', 'cs': 'Tchèque', 'czech': 'Tchèque',
    'ron': 'Roumain', 'rum': 'Roumain', 'ro': 'Roumain', 'romanian': 'Roumain',
    'ukr': 'Ukrainien', 'uk': 'Ukrainien', 'ukrainian': 'Ukrainien',
    'ara': 'Arabe', 'ar': 'Arabe', 'arabic': 'Arabe',
    'heb': 'Hébreu', 'he': 'Hébreu', 'hebrew': 'Hébreu',
    'tha': 'Thaï', 'th': 'Thaï', 'thai': 'Thaï',
    'vie': 'Vietnamien', 'vi': 'Vietnamien', 'vietnamese': 'Vietnamien',
    'hin': 'Hindi', 'hi': 'Hindi', 'hindi': 'Hindi',
    'tam': 'Tamoul', 'ta': 'Tamoul', 'tamil': 'Tamoul',
    'ind': 'Indonésien', 'id': 'Indonésien', 'indonesian': 'Indonésien',
    'fil': 'Filipino', 'tl': 'Filipino', 'filipino': 'Filipino',
    'isl': 'Islandais', 'is': 'Islandais', 'icelandic': 'Islandais',
    'srp': 'Serbe', 'sr': 'Serbe', 'serbian': 'Serbe',
    'slk': 'Slovaque', 'slo': 'Slovaque', 'sk': 'Slovaque', 'slovak': 'Slovaque',
    'slv': 'Slovène', 'sl': 'Slovène', 'slovenian': 'Slovène',
    'hrv': 'Croate', 'hr': 'Croate', 'croatian': 'Croate',
    'bul': 'Bulgare', 'bg': 'Bulgare', 'bulgarian': 'Bulgare',
    'lit': 'Lituanien', 'lt': 'Lituanien', 'lithuanian': 'Lituanien',
    'lav': 'Letton', 'lv': 'Letton', 'latvian': 'Letton',
    'est': 'Estonien', 'et': 'Estonien', 'estonian': 'Estonien',
    'cat': 'Catalan', 'ca': 'Catalan', 'catalan': 'Catalan',
    'msa': 'Malais', 'ms': 'Malais', 'malay': 'Malais',
}

# Associe nom anglais ou code ISO à code pays pour flagcdn
FLAG_MAP = {
    'fr': 'fr', 'fra': 'fr', 'fre': 'fr', 'french': 'fr',
    'en': 'gb', 'eng': 'gb', 'english': 'gb',
    'es': 'es', 'spa': 'es', 'spanish': 'es',
    'de': 'de', 'ger': 'de', 'german': 'de',
    'it': 'it', 'ita': 'it', 'italian': 'it',
    'ja': 'jp', 'jap': 'jp', 'jpn': 'jp', 'japanese': 'jp',
    'ko': 'kr', 'kor': 'kr', 'korean': 'kr',
    'da': 'dk', 'dan': 'dk', 'danish': 'dk',
    'nl': 'nl', 'dut': 'nl', 'dutch': 'nl',
    'fi': 'fi', 'fin': 'fi', 'finnish': 'fi',
    'zh': 'cn', 'zho': 'cn', 'chi': 'cn', 'chinese': 'cn',
    'yue': 'hk', 'cantonese': 'hk',
    'cmn': 'cn', 'mandarin': 'cn',
    'pt': 'pt', 'por': 'pt', 'portuguese': 'pt',
    'pt-br': 'br', 'pob': 'br', 'brazilian portuguese': 'br',
    'sv': 'se', 'swe': 'se', 'swedish': 'se',
    'no': 'no', 'nor': 'no', 'norwegian': 'no',
    'pl': 'pl', 'pol': 'pl', 'polish': 'pl',
    'tr': 'tr', 'tur': 'tr', 'turkish': 'tr',
    'el': 'gr', 'gre': 'gr', 'greek': 'gr',
    'ru': 'ru', 'rus': 'ru', 'russian': 'ru',
    'hu': 'hu', 'hun': 'hu', 'hungarian': 'hu',
    'cs': 'cz', 'ces': 'cz', 'cze': 'cz', 'czech': 'cz',
    'ro': 'ro', 'ron': 'ro', 'rum': 'ro', 'romanian': 'ro',
    'uk': 'ua', 'ukr': 'ua', 'ukrainian': 'ua',
    'ar': 'sa', 'ara': 'sa', 'arabic': 'sa',
    'he': 'il', 'heb': 'il', 'hebrew': 'il',
    'th': 'th', 'tha': 'th', 'thai': 'th',
    'vi': 'vn', 'vie': 'vn', 'vietnamese': 'vn',
    'hi': 'in', 'hin': 'in', 'hindi': 'in',
    'ta': 'in', 'tam': 'in', 'tamil': 'in',
    'id': 'id', 'ind': 'id', 'indonesian': 'id',
    'tl': 'ph', 'fil': 'ph', 'filipino': 'ph',
    'is': 'is', 'isl': 'is', 'icelandic': 'is',
    'sr': 'rs', 'srp': 'rs', 'serbian': 'rs',
    'sk': 'sk', 'slk': 'sk', 'slo': 'sk', 'slovak': 'sk',
    'sl': 'si', 'slv': 'si', 'slovenian': 'si',
    'hr': 'hr', 'hrv': 'hr', 'croatian': 'hr',
    'bg': 'bg', 'bul': 'bg', 'bulgarian': 'bg',
    'lt': 'lt', 'lit': 'lt', 'lithuanian': 'lt',
    'lv': 'lv', 'lav': 'lv', 'latvian': 'lv',
    'et': 'ee', 'est': 'ee', 'estonian': 'ee',
    'ca': 'es', 'cat': 'es', 'catalan': 'es',
    'ms': 'my', 'msa': 'my', 'malay': 'my',
}

COUNTRY_NAMES = {
    'US': 'États-Unis', 'GB': 'Royaume-Uni', 'FR': 'France',
    'CA': 'Canada', 'JP': 'Japon', 'KR': 'Corée du Sud',
    'ES': 'Espagne', 'DE': 'Allemagne', 'IT': 'Italie',
    'AU': 'Australie', 'BR': 'Brésil', 'MX': 'Mexique'
}

# Patterns de remplacement pour le nettoyage des noms (ordre important !)
RENAME_PATTERNS = [
     # 1. Suppression des plateformes de streaming
    (".DSNP.", "."),
    (".AMZN.", "."),
    (".NF.", "."),
    (".ATVP.", "."),
    (".HMAX.", "."),
    (".HULU.", "."),
    (".PCOK.", "."),

    # 2. Normalisation des codecs audio (obligatoires dans le nom)
    (".DDP5.1.", ".EAC3."),
    (".DDP2.0.", ".EAC3."),
    (".DD5.1.",  ".AC3."),
    (".DD2.0.",  ".AC3."),
    (".AAC2.0.", ".AAC."),
    # EAC3, AC3, AAC, DTS, TrueHD, FLAC → gardés tels quels

    # 3. Normalisation de la casse MULTi
    (".MULTI.", ".MULTi."),

    # 4. HDR/SDR toujours APRÈS la résolution
    (".DV.HDR.2160p.", ".2160p.HDR.DV."),
    (".HDR.DV.2160p.", ".2160p.HDR.DV."),
    (".DV.2160p.",     ".2160p.DV."),
    (".HDR10.2160p.",  ".2160p.HDR10."),
    (".SDR.2160p.",    ".2160p.SDR."),
    (".DV.HDR.1080p.", ".1080p.HDR.DV."),
    (".HDR.DV.1080p.", ".1080p.HDR.DV."),
    (".DV.1080p.",     ".1080p.DV."),
    (".HDR10.1080p.",  ".1080p.HDR10."),
    (".SDR.1080p.",    ".1080p.SDR."),

    # 5. Remplacements standards des formats
    (".WEB-DL.", ".WEBRip."),
    (".WEB.", ".WEBRip."),
    #(".BluRay.", ".BluRay.HDLight."),

]

# === FONCTIONS UTILITAIRES ===

# Mention du codec dans un nom de release
CODEC_TOKEN = r'(?<=[.\s_\-\[(])(H\.?26[45]|x26[45]|AVC|HEVC)(?=$|[.\s_\-\])])'
VIDEO_EXTENSIONS = ('.mkv', '.mp4', '.avi', '.m4v')

def read_config(section, key):
    """Valeur de config.ini, ou chaîne vide si le fichier ou la clé manque."""
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(CONFIG_PATH, encoding='utf-8')
    return conf.get(section, key, fallback='').strip()

def probe(file_path, *options):
    """ffprobe sans shell : un nom de fichier ne peut pas être interprété comme une commande."""
    cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', *options, '-show_streams', file_path]
    return json.loads(subprocess.check_output(cmd))

def resolution_label(stream):
    """La largeur prime : un film 1920x800 est du 1080p."""
    width, height = stream.get('width') or 0, stream.get('height') or 0
    if width >= 3200 or height >= 2000: return '2160p'
    if width >= 1800 or height >= 1000: return '1080p'
    if width >= 1200 or height >= 700: return '720p'
    return 'SD'

def words_of(title):
    return re.findall(r'[\w-]+', title.lower())

def guess_subtitle_lang(lang_code, title):
    """Devine la langue d'un sous-titre. Compare des mots entiers : 'SubRip' n'est pas 'br'."""
    words = words_of(title)
    guess = lang_code
    if not guess or guess in ('und', 'mul', 'multi', 'other'):
        guess = next((w for w in words if w in LANG_MAP), guess)
    if any(w in ('br', 'pt-br', 'brazil', 'brazilian', 'brésil', 'brésilien') for w in words): guess = 'pt-br'
    if 'simplified' in words or 'traditional' in words: guess = 'zh'
    if 'cantonese' in words: guess = 'yue'
    if 'mandarin' in words: guess = 'cmn'
    return guess


def apply_rename_patterns(name):
    """Applique tous les patterns de remplacement sur un nom de fichier ou dossier."""
    new_name = name
    for old_pattern, new_pattern in RENAME_PATTERNS:
        new_name = new_name.replace(old_pattern, new_pattern)
    # HDR/DV/SDR toujours APRÈS le format source (WEBRip / BluRay / WEB-DL / UHD.BluRay)
    new_name = re.sub(
        r'\.(HDR\.DV|DV\.HDR|DV|HDR10\+|HDR10|HLG|HDR|SDR)\.(WEBRip|BluRay|WEB-DL|UHD\.BluRay)',
        lambda m: f'.{m.group(2)}.{m.group(1)}',
        new_name,
        flags=re.IGNORECASE
    )
    return new_name

JOURS = ('lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche')
MOIS = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
        'septembre', 'octobre', 'novembre', 'décembre')


def french_date(value):
    """'2004-11-03' -> 'mercredi 3 novembre 2004'."""
    try:
        date = datetime.strptime(value, '%Y-%m-%d')
    except (TypeError, ValueError):
        return 'N/A'
    day = '1er' if date.day == 1 else date.day
    return f"{JOURS[date.weekday()]} {day} {MOIS[date.month - 1]} {date.year}"


def stream_kbps(stream):
    """Débit d'un flux en kb/s (champ ffprobe, sinon statistique mkvmerge), ou None."""
    value = stream.get('bit_rate') or (stream.get('tags') or {}).get('BPS')
    return int(value) // 1000 if str(value).isdigit() else None


def french_version(title, release):
    """VFF, VFQ, VFI ou VF2 d'après le titre de la piste, sinon le nom de la release."""
    for text in (title or '', release):
        found = re.search(r'(?<![A-Za-z0-9])(VFF|VFQ|VFI|VF2)(?![A-Za-z0-9])', text, re.IGNORECASE)
        if found:
            return found.group(1).upper()
    return 'Français'


def names(people, limit=None):
    """Noms sans doublon, séparés par des virgules."""
    found = list(dict.fromkeys(p['name'] for p in people if p.get('name')))
    return ', '.join(found[:limit]) or 'N/A'


def get_duration_str(seconds):
    try:
        sec = float(seconds)
        hours = int(sec // 3600)
        minutes = int((sec % 3600) // 60)
        return f"{hours}h {minutes}min" if hours > 0 else f"{minutes} min"
    except: return "N/A"

def align_line(text, total_width=77):
    """Calcule manuellement les espaces pour un alignement parfait au caractère près."""
    clean_text = text.replace('\xa0', ' ')
    padding = total_width - len(clean_text)
    return f"Û {clean_text}{' ' * padding} Û"

class BlazeUpload:
    def __init__(self, path, is_test=False, nfo_only=False, dry_run=False):
        self.path = os.path.abspath(path).rstrip('/')
        self.is_test = is_test
        self.dry_run = dry_run
        self.nfo_only = nfo_only
        self.is_file = os.path.isfile(self.path)
        self.folder_name = os.path.basename(self.path)
        if self.is_file:
            self.folder_name = os.path.splitext(self.folder_name)[0]  # nom de la release
        self.is_movie = False
        self.ask = input
        self.origin = ''   # nom de la release utilisée pour l'encode (exigé par c411)
        self.added_from = ''   # release d'où viennent des pistes ajoutées (audio, sous-titres)
        self.video_files = []
        self.tech_data = []
        self.tmdb = None
        self.work_type = "3"
        self.source = "FORWARD"
        self.vf_type = None
        self.is_integrale = 'INTEGRALE' in self.folder_name.upper()
        self.skip_rename = False
        self.smart_rename = False
        self.hardcoded_subs = None   # None = pas encore demandé, False = non, str = langue incrustée
        self._unknown_lang_cache = {}  # {stream_index: (flag_code, lang_name)}

    def ask_work_type(self):
        print(f"\n--- Travail effectué par {MY_NAME} ---")
        print("1. Réencodage H264/XviD -> H265 + Compression (Gain de place)")
        print("2. Compression uniquement (Déjà en H265 mais réduit)")
        print("3. Source Directe (Pas de modification)")
        self.work_type = input("Choisis une option (1, 2 ou 3) : ")
        print("\nSource de la release :")
        print("  1. FORWARD (par défaut)")
        print("  2. Inconnue (aucune team/source)")
        print("  3. Autre (saisir manuellement)")
        src_choice = input("Choix [1=FORWARD, 2=Inconnue, 3=Autre] : ").strip()
        if src_choice == "2":
            self.source = "UNKNOWN"
        elif src_choice == "3":
            source_input = input("Saisir la source/team : ").strip()
            self.source = source_input if source_input else "UNKNOWN"
        else:
            self.source = "FORWARD"
        if self.work_type in ('1', '2'):
            self.origin = input("Nom de la release utilisée pour l'encode : ").strip()
        # Demander si on renomme les fichiers/dossiers
        print("\nRenommer les fichiers et dossiers ?")
        print("  1. Oui – règles BlazeOne (défaut)")
        print("  2. Non – conserver les noms originaux")
        print("  3. Renommage intelligent – reconstruit un nom conforme depuis une release tierce")
        rename_choice = input("Choix [1] : ").strip() or "1"
        self.skip_rename  = (rename_choice == "2")
        self.smart_rename = (rename_choice == "3")
        # Type de VF pour les releases MULTI (seulement si renommage actif)
        if not self.skip_rename and ('MULTI' in self.folder_name.upper() or 'MULTi' in self.folder_name):
            print("\nType de VF détecté dans le nom :")
            print("  1. VFF  – Version Française France")
            print("  2. VFQ  – Version Française Québec")
            print("  3. VFI  – Version Française Internationale")
            print("  4. VF2  – VFF + VFQ (double version)")
            print("  5. Déjà présent dans le nom, ne pas modifier")
            vf_choice = input("Choix [5] : ").strip() or "5"
            vf_map = {"1": "VFF", "2": "VFQ", "3": "VFI", "4": "VF2"}
            self.vf_type = vf_map.get(vf_choice, None)
        else:
            self.vf_type = None

    def get_full_mediainfo(self, file_path):
        """Récupère le rapport MediaInfo complet via l'outil système."""
        try:
            return subprocess.check_output(["mediainfo", file_path]).decode("utf-8")
        except:
            return "Erreur : MediaInfo non trouvé sur le système. Installe-le avec 'sudo apt install mediainfo'."

    def _video_extensions(self):
        return VIDEO_EXTENSIONS

    def _list_videos(self, path=None):
        """Fichiers vidéo triés : le fichier lui-même, ou tout le dossier."""
        path = path or self.path
        if os.path.isfile(path):
            return [path] if path.lower().endswith(VIDEO_EXTENSIONS) else []
        return sorted(os.path.join(root, f) for root, _, files in os.walk(path)
                      for f in files if f.lower().endswith(VIDEO_EXTENSIONS))

    def _detect_movie(self):
        """Un seul fichier vidéo sans numéro d'épisode ni de saison est un film."""
        videos = self._list_videos()
        series = r'(?:^|[ ._-])S\d{1,2}(?:E\d+)?(?:$|[ ._-])|Saison|Season|INTEGRALE'
        return len(videos) == 1 and not re.search(series, self.folder_name, re.I)

    def _video_codec_of(self, path):
        """Codec réel commun à tous les fichiers vidéo du chemin, sinon None."""
        codecs = set()
        for video in self._list_videos(path):
            try:
                streams = probe(video, '-select_streams', 'v:0')['streams']
                codecs.add(streams[0]['codec_name'])
            except Exception:
                codecs.add(None)
        return codecs.pop() if len(codecs) == 1 else None

    def _extract_episode_number(self, filename):
        """Extrait le numéro d'épisode depuis des formats comme S01E02, S1x02, EP02, etc."""
        m = re.search(r'[Ss]\d{1,2}[ ._-]*[Ee](\d{1,4})(?!\d)', filename)
        if m:
            return int(m.group(1))
        m = re.search(r'[Ss]\d{1,2}[ ._-]*[Xx](\d{1,4})(?!\d)', filename)
        if m:
            return int(m.group(1))
        m = re.search(r'[Ee][Pp]?(\d{1,4})(?!\d)', filename)
        if m:
            return int(m.group(1))

        cleaned = re.sub(r'[Ss]\d{1,2}[ ._-]*[EeXx]', ' ', filename)
        for m in re.finditer(r'(?<!\d)(\d{1,4})(?!\d)', cleaned):
            n = int(m.group(1))
            if not (1800 <= n <= 2100):
                return n
        return None

    def _guess_source_tag(self):
        name_upper = self.folder_name.upper()
        if 'DVDRIP' in name_upper:
            return 'DVDRip'
        if 'WEBRIP' in name_upper:
            return 'WEBRip'
        if 'WEB-DL' in name_upper or 'WEBDL' in name_upper:
            return 'WEB-DL'
        if 'BLURAY' in name_upper:
            return 'BluRay'
        if 'HDTV' in name_upper:
            return 'HDTV'
        return 'WEBRip'

    def _format_video_codec(self, codec_name):
        codec = (codec_name or '').lower()
        codec_map = {
            'hevc': 'HEVC (x265)',
            'h265': 'HEVC (x265)',
            'h264': 'AVC (x264)',
            'avc': 'AVC (x264)',
            'mpeg4': 'MPEG-4 Visual (DivX/XviD)',
            'mpeg2video': 'MPEG-2',
            'vp9': 'VP9',
            'av1': 'AV1',
        }
        return codec_map.get(codec, codec_name.upper() if codec_name else 'N/A')

    def _detect_audio_tag(self):
        """Tag audio du titre, depuis le premier fichier vidéo lisible."""
        for video in self._list_videos():
            try:
                return main_audio_tag(probe(video)['streams'])
            except Exception as e:
                print(f"   ⚠️  Erreur détection audio sur {os.path.basename(video)} : {e}")
        return None

    def _smart_rename(self):
        """Renommage intelligent : reconstruit un nom conforme depuis une release tierce."""
        print("\n\U0001f527 Renommage intelligent (release tierce)...")

        # 1. Auto-d\u00e9tection groupe depuis [GroupName] dans les noms de fichiers
        group_detected = None
        for root, _, files in os.walk(self.path):
            for f in sorted(files):
                m = re.match(r'^\[([^\]]+)\]', f)
                if m:
                    group_detected = re.sub(r'\s+', '', m.group(1))  # "Team Synchro" \u2192 "TeamSynchro"
                    break
            if group_detected:
                break

        # 2. Suggestion de titre depuis le nom du dossier courant
        # Extraction du numéro de saison (Sxx, Saison xx, Season xx, etc.)
        folder_clean = re.sub(r'[\(\[].*', '', self.folder_name).strip()
        saison_match = re.search(r'(?:[ ._-]|^)(S(\d{1,2}))(?:[ ._-]|$)|(?:Saison|Season)[ ._-]?(\d{1,2})', folder_clean, re.I)
        saison_tag = ''
        saison_num = ''
        if saison_match:
            if saison_match.group(2):
                saison_num = saison_match.group(2)
            elif saison_match.group(3):
                saison_num = saison_match.group(3)
            if saison_num:
                saison_tag = f"S{int(saison_num):02d}"
                # Retirer la saison du titre
                folder_clean = re.sub(r'(?:[ ._-]|^)(S(\d{1,2}))(?:[ ._-]|$)|(?:Saison|Season)[ ._-]?(\d{1,2})', '', folder_clean, flags=re.I)
        folder_clean = re.sub(r'[^\w\s.-]', '', folder_clean)  # retire !, ?, etc.
        folder_clean = folder_clean.replace(' ', '.').replace('_', '.')
        folder_clean = re.sub(r'\.+', '.', folder_clean).strip('.')

        # Auto-détection de l'année depuis TMDB ou le nom du dossier
        year_detected = None
        if self.tmdb and self.tmdb.get('tv'):
            fd = self.tmdb['tv'].get('first_air_date', '')
            if fd and len(fd) >= 4:
                year_detected = fd[:4]
        if not year_detected:
            m_year = re.search(r'(19|20)\d{2}', self.folder_name)
            if m_year:
                year_detected = m_year.group(0)

        print("\n\U0001f4dd Configuration du renommage intelligent :")

        title_input = input(f"   Titre propre (ex: Yu-Gi-Oh.Duel.Monsters) [{folder_clean}] : ").strip()
        # Nettoie le titre propre pour retirer toute mention de saison
        if title_input:
            title_clean = re.sub(r'(?:[ ._-]|^)(S(\d{1,2}))(?:[ ._-]|$)|(?:Saison|Season)[ ._-]?(\d{1,2})', '', title_input, flags=re.I)
            title_clean = re.sub(r'\.+', '.', title_clean).strip('.')
            title = title_clean
        else:
            title = folder_clean

        # Ajout du tag saison dans le nom final si détecté
        year_prompt = input(f"   Année de la série [{year_detected or ''}] : ").strip()
        year = year_prompt if year_prompt else (year_detected or '')

        lang_input = input("   Langue (VOSTFR/FRENCH/MULTI/VFF...) [VOSTFR] : ").strip()
        lang = lang_input if lang_input else "VOSTFR"

        print("   Type de source :")
        print("     1. DVDRip    2. WEBRip    3. BluRay    4. WEB-DL    5. HDTV    6. Autre")
        src_map = {"1": "DVDRip", "2": "WEBRip", "3": "BluRay", "4": "WEB-DL", "5": "HDTV"}
        src_choice = input("   Choix [1] : ").strip() or "1"
        source_type = input("   Entrez le type de source : ").strip() if src_choice == "6" else src_map.get(src_choice, "DVDRip")

        group_input = input(f"   Nom du groupe [{group_detected or MY_NAME}] : ").strip()
        group = group_input if group_input else (group_detected or MY_NAME)

        # 3. Auto-d\u00e9tection technique depuis le premier fichier vid\u00e9o
        VCODEC_MAP  = {'h264': 'x264', 'hevc': 'x265', 'h265': 'x265', 'mpeg4': 'XviD', 'divx': 'DivX'}
        ACODEC_MAP  = {'eac3': 'EAC3', 'ac3': 'AC3', 'aac': 'AAC', 'dts': 'DTS',
                       'truehd': 'TrueHD', 'flac': 'FLAC', 'mp3': 'MP3', 'opus': 'OPUS'}
        CHANNEL_MAP = {1: '1.0', 2: '2.0', 6: '5.1', 8: '7.1'}
        res_tag = vcodec_tag = audio_tag = hdr_tags = None
        for root, _, files in os.walk(self.path):
            for f in sorted(files):
                if not f.endswith(('.mkv', '.mp4', '.avi', '.m4v')): continue
                try:
                    data  = probe(os.path.join(root, f))
                    v = next((s for s in data['streams'] if s['codec_type'] == 'video'), None)
                    a = next((s for s in data['streams'] if s['codec_type'] == 'audio'), None)
                    if v:
                        res_tag = resolution_label(v)
                        vcodec_tag = VCODEC_MAP.get(v['codec_name'].lower(), v['codec_name'].lower())
                        # Détection HDR/DV
                        color_transfer = v.get('color_transfer', '')
                        side_data = v.get('side_data_list', [])
                        hdr_list = []
                        is_dv     = any('dovi' in str(sd.get('side_data_type', '')).lower() for sd in side_data)
                        is_hdr10p = any('2094' in str(sd.get('side_data_type', '')) for sd in side_data)
                        is_hdr10  = color_transfer == 'smpte2084'
                        is_hlg    = color_transfer == 'arib-std-b67'
                        if is_dv:     hdr_list.append('DV')
                        if is_hdr10p: hdr_list.append('HDR10+')
                        elif is_hdr10:hdr_list.append('HDR')
                        if is_hlg:    hdr_list.append('HLG')
                        hdr_tags = '.'.join(hdr_list) if hdr_list else None
                    if a:
                        codec    = ACODEC_MAP.get(a['codec_name'].lower(), a['codec_name'].upper())
                        ch_str   = CHANNEL_MAP.get(a.get('channels', 2), f"{a.get('channels', 2)}.0")
                        audio_tag = f'{codec}.{ch_str}'
                    break
                except Exception as e:
                    print(f"   \u26a0\ufe0f  Erreur d\u00e9tection sur {f} : {e}")
            if res_tag: break

        hdr_display = f" + {hdr_tags}" if hdr_tags else ""
        print(f"\n   \U0001f3ac D\u00e9tect\u00e9 : r\u00e9solution={res_tag}{hdr_display}, vid\u00e9o={vcodec_tag}, audio={audio_tag}")
        res_input = input(f"   R\u00e9solution [{res_tag}] : ").strip()
        if res_input: res_tag = res_input
        hdr_input = input(f"   HDR/DV [{hdr_tags or 'Aucun'}] : ").strip()
        if hdr_input and hdr_input.lower() not in ('aucun', 'non', 'n'):
            hdr_tags = hdr_input
        elif hdr_input and hdr_input.lower() in ('aucun', 'non', 'n'):
            hdr_tags = None
        audio_input = input(f"   Audio [{audio_tag}] : ").strip()
        if audio_input: audio_tag = audio_input

        integrale_input = input("   Int\u00e9grale (s\u00e9rie compl\u00e8te) ? [o/N] : ").strip().lower()
        self.is_integrale = integrale_input in ('o', 'oui', 'y', 'yes')

        # 4. Construction du nouveau nom de dossier
        parts = [title]
        if year:
            parts.append(year)
        if saison_tag:
            parts.append(saison_tag)
        if self.is_integrale:
            parts.append('INTEGRALE')
        parts += [lang, res_tag, source_type]
        if hdr_tags:
            parts.append(hdr_tags)
        if audio_tag:
            parts.append(audio_tag)
        parts.append(f'{vcodec_tag or "x264"}-{group}')
        new_folder_name = '.'.join(parts)

        # 5. Renommage des fichiers vidéo : extraction du numéro d'épisode
        print("\n   📄 Prévisualisation du renommage des fichiers...")
        VIDEO_EXTS = self._video_extensions()
        def _ep_sort_key(fn):
            ep = self._extract_episode_number(fn)
            return ep if ep is not None else 0

        # 1. Construire la liste des renommages (depuis le chemin original)
        rename_plan = []  # [(old_name, new_name), ...]
        warned = []
        ep_numbers = []  # Collecte tous les numéros pour calculer le padding
        for root, _, files in os.walk(self.path):
            for f in sorted(files, key=_ep_sort_key):
                ext = os.path.splitext(f)[1].lower()
                if ext not in VIDEO_EXTS:
                    continue
                ep_num = self._extract_episode_number(f)
                if ep_num:
                    ep_numbers.append(ep_num)

        # Calcul du padding dynamique : 2 chiffres si <100, 3 si <1000, etc.
        max_ep = max(ep_numbers) if ep_numbers else 0
        padding = 2 if max_ep < 100 else 3 if max_ep < 1000 else 4

        # Génération des noms avec le bon padding
        for root, _, files in os.walk(self.path):
            for f in sorted(files, key=_ep_sort_key):
                ext = os.path.splitext(f)[1].lower()
                if ext not in VIDEO_EXTS:
                    continue
                ep_num = self._extract_episode_number(f)
                if ep_num:
                    ep_tag = f'E{str(ep_num).zfill(padding)}'
                    file_parts = [title]
                    if year:
                        file_parts.append(year)
                    if saison_tag:
                        file_parts.append(saison_tag)
                    file_parts += [ep_tag, lang, res_tag, source_type]
                    if hdr_tags:
                        file_parts.append(hdr_tags)
                    # Ajout auto du tag audio JAP si fichier issu d'un mp4 ou pas de langue détectée
                    audio_tag_final = audio_tag
                    if (f.endswith('.mp4') or (audio_tag is None and ('vostfr' in f.lower() or 'jap' in f.lower()))):
                        audio_tag_final = 'JAP.2.0'
                    if audio_tag_final:
                        file_parts.append(audio_tag_final)
                    file_parts.append(f'{vcodec_tag or "x264"}-{group}')
                    new_f = '.'.join(file_parts) + ext
                    rename_plan.append((root, f, new_f))
                else:
                    warned.append(f)

        # 2. Afficher le plan complet
        print(f"\n   {'─'*70}")
        for _, old_f, new_f in rename_plan:
            print(f"   {old_f}")
            print(f"   → \033[92m{new_f}\033[0m")
            print()
        if warned:
            for w in warned:
                print(f"   ⚠️  Numéro d'épisode introuvable : {w}")
        print(f"   {'─'*70}")
        print(f"   📁 Dossier  : {self.folder_name}")
        print(f"   → \033[92m{new_folder_name}\033[0m")
        print(f"   📄 Fichiers : {len(rename_plan)} fichier(s) à renommer")
        if warned:
            print(f"   ⚠️  {len(warned)} fichier(s) ignoré(s) (numéro introuvable)")

        # 3. Demander confirmation unique
        # Vérification anti-doublon avant exécution
        destinations = [new_f for _, _, new_f in rename_plan]
        doublons = [d for d in set(destinations) if destinations.count(d) > 1]
        if doublons:
            print(f"\n   ❌ ERREUR : {len(doublons)} nom(s) de destination en doublon !")
            for d in sorted(doublons):
                print(f"      → {d}")
            print("   Renommage annulé automatiquement pour éviter une perte de données.")
            return

        if self.dry_run:
            print("\n   🧪 Mode dry-run : aucun fichier modifié.")
            return
        confirm = input("\n   ✅ Confirmer le renommage ? [O/n] : ").strip().lower()
        if confirm not in ('', 'o', 'oui', 'y', 'yes'):
            print("   ❌ Renommage annulé.")
            return

        # 4. Exécuter : fichiers d'abord, puis dossier
        for root, old_f, new_f in rename_plan:
            if old_f != new_f:
                os.rename(os.path.join(root, old_f), os.path.join(root, new_f))
        print(f"   ✅ {len(rename_plan)} fichier(s) renommé(s).")

        new_path = os.path.join(os.path.dirname(self.path), new_folder_name)
        if new_folder_name != self.folder_name:
            os.rename(self.path, new_path)
            print(f"   ✅ Dossier renommé → {new_folder_name}")
        self.path = new_path
        self.folder_name = new_folder_name
        # Mise à jour is_integrale au cas où
        self.is_integrale = 'INTEGRALE' in self.folder_name.upper()

    def rename_process(self):
        """Renomme le dossier et les fichiers avec les bons tags"""
        if self.is_test: return
        if self.skip_rename:
            print("ℹ️  Renommage ignoré (noms originaux conservés).")
            return
        if self.smart_rename and not (self.is_file or self.is_movie):
            self._smart_rename()
            return
        if self.smart_rename:
            print("ℹ️  Renommage intelligent réservé aux séries : règles BlazeOne appliquées.")
        print(f"🔄 Nettoyage et Renommage en cours...")

        # Détection du codec audio depuis les fichiers
        detected_audio = self._detect_audio_tag()
        if detected_audio:
            print(f"   🎵 Codec audio détecté : {detected_audio}")

        # Tags audio déjà connus dans les noms (pour éviter la duplication)
        KNOWN_AUDIO_TAGS = ['EAC3', 'AC3', 'AAC', 'DTS', 'TrueHD', 'FLAC', 'MP3', 'OPUS', 'ATMOS']

        def fix_name(name, codec):
            stem, ext = os.path.splitext(name)
            if ext.lower() not in VIDEO_EXTENSIONS + ('.nfo', '.torrent', '.srt', '.ass'):
                stem, ext = name, ''
            # Fichiers et dossiers réencodés : mêmes règles que l'encodage
            if self.work_type in ('1', '2') and codec == 'hevc':
                tag = detected_audio
                suffix = '' if not ext else ('.mkv' if ext.lower() in VIDEO_EXTENSIONS else ext)
                new_name = release_name(stem, tag, None, suffix)
                if self.vf_type:
                    new_name = re.sub(r'\.MULTi(?:\.(?:VFF|VFQ|VFI|VF2))?(?=\.)', f'.MULTi.{self.vf_type}', new_name, flags=re.I)
                return new_name
            new_name = apply_rename_patterns(stem + ext)
            # Le codec affiché suit le codec réel : x265 seulement si le fichier est en HEVC
            if codec == 'hevc':
                new_name = re.sub(CODEC_TOKEN, 'x265', new_name, flags=re.IGNORECASE)
            # Injection du VF type après MULTI si demandé
            if self.vf_type:
                # Supprimer tout type VF existant après MULTI (VFF, VFQ, VFI, VF2)
                new_name = re.sub(r'\.MULTi\.(VFF|VFQ|VFI|VF2)\.', r'.MULTi.', new_name, flags=re.I)
                # Puis injecter le nouveau type choisi
                new_name = re.sub(r'\.MULTi\.', f'.MULTi.{self.vf_type}.', new_name, flags=re.I)
            # Injection/correction du codec audio + canaux
            if detected_audio:
                codec_base = detected_audio.split('.')[0]  # ex: "EAC3" depuis "EAC3.5.1"
                # Cas 1 : tag complet déjà présent (ex: EAC3.5.1) → ne rien faire
                if detected_audio in new_name.upper().replace(' ', '.'):
                    pass
                # Cas 2 : tag sans canaux déjà présent (ex: EAC3 seul) → remplacer par tag complet
                elif any(re.search(rf'\.{t}[\.-]', new_name, re.IGNORECASE) for t in KNOWN_AUDIO_TAGS):
                    new_name = re.sub(
                        rf'\.({codec_base})([\.-])',
                        f'.{detected_audio}\\2',
                        new_name,
                        flags=re.IGNORECASE
                    )
                # Cas 3 : aucun tag audio → injecter avant .x265-
                else:
                    new_name = re.sub(r'\.(x265|x264|HEVC|H265|H264)(?=-)', lambda m: f'.{detected_audio}.{m.group(1)}', new_name, flags=re.IGNORECASE)
            # La team d'origine n'est remplacée que si le fichier a été réencodé ou compressé par nous
            if self.work_type in ('1', '2'):
                base, end = os.path.splitext(new_name) if ext else (new_name, '')
                if re.search(CODEC_TOKEN, base, re.IGNORECASE):
                    base = re.sub(r'-[^-.\s]+$', f'-{MY_NAME}', base)
                new_name = base + end
            return new_name

        # 1. Construire le plan : contenu d'abord, dossier racine en dernier
        plan = []
        if not self.is_file:
            for root, dirs, files in os.walk(self.path, topdown=False):
                for f in files:
                    path = os.path.join(root, f)
                    codec = self._video_codec_of(path if f.lower().endswith(VIDEO_EXTENSIONS) else root)
                    plan.append((path, os.path.join(root, fix_name(f, codec))))
                for d in dirs:
                    plan.append((os.path.join(root, d), os.path.join(root, fix_name(d, self._video_codec_of(os.path.join(root, d))))))
        new_root = os.path.join(os.path.dirname(self.path), fix_name(os.path.basename(self.path), self._video_codec_of(self.path)))
        plan.append((self.path, new_root))
        plan = [(old, new) for old, new in plan if old != new]
        if not plan:
            print("   ℹ️  Aucun nom à changer.")
            return

        # 2. Afficher, vérifier, confirmer
        for old, new in plan:
            print(f"   {os.path.basename(old)}\n      → {os.path.basename(new)}")
        destinations = [new for _, new in plan]
        if len(set(destinations)) != len(destinations) or any(os.path.exists(n) for n in destinations):
            print("   ❌ Un nom de destination existe déjà ou est en double : renommage annulé.")
            return
        if self.dry_run:
            print("\n   🧪 Mode dry-run : aucun fichier modifié.")
            return
        print("\n   ⚠️  Renommer un fichier en cours de seed casse le seed.")
        if input(f"   Confirmer les {len(plan)} renommage(s) ? [o/N] : ").strip().lower() not in ('o', 'oui', 'y', 'yes'):
            print("   ❌ Renommage annulé.")
            return
        for old, new in plan:
            os.rename(old, new)

        self.path = new_root
        self.folder_name = os.path.basename(new_root)
        if self.is_file:
            self.folder_name = os.path.splitext(self.folder_name)[0]

    def get_subtitle_count(self, file_path, stream_index):
        """Compte le 'Count of Elements' (blocs de texte réels)."""
        try:
            cmd = ['ffprobe', '-v', 'error', '-select_streams', str(stream_index), '-show_packets',
                   '-show_entries', 'packet=size', '-of', 'csv=p=0', file_path]
            output = subprocess.check_output(cmd).decode().splitlines()
            count = len([line for line in output if line.strip() and int(line) > 0])
            return str(count) if count > 0 else "0"
        except: return "0"

    def get_tmdb_movie(self):
        name = self.folder_name.replace('.', ' ').replace('_', ' ')
        match = re.match(r'(.+?)[\s(\[]+((?:19|20)\d{2})\b', name)
        title, year = (match.group(1), match.group(2)) if match else (name, None)
        api = 'https://api.themoviedb.org/3'
        key = read_config('TMDB', 'api_key')
        try:
            while True:
                params = {'api_key': key, 'query': title.strip(), 'language': 'fr-FR'}
                if year: params['year'] = year
                results = requests.get(f'{api}/search/movie', params=params, timeout=15).json().get('results')
                if results:
                    movie = requests.get(f"{api}/movie/{results[0]['id']}", timeout=15,
                                         params={'api_key': key, 'append_to_response': 'credits', 'language': 'fr-FR'}).json()
                    self.tmdb = {'season': None, 'tv': movie}
                    break
                print(f"⚠️  Aucun résultat TMDB pour « {title} ».")
                title = self.ask("🔍 Titre à rechercher sur TMDB (Entrée pour ignorer) : ").strip()
                year = None
                if not title:
                    break
        except Exception as e:
            print(f"⚠️ Erreur TMDB : {type(e).__name__}")

    def get_tmdb(self):
        if self.is_movie:
            return self.get_tmdb_movie()
        key = read_config('TMDB', 'api_key')
        if self.is_integrale:
            match = re.search(r"(.+?)\.INTEGRALE", self.folder_name, re.I)
            title = match.group(1).replace('.', ' ') if match else self.folder_name.replace('.', ' ')
            # Supprimer l'année en fin de titre si présente (ex: "Star Wars Rebels 2014" → "Star Wars Rebels")
            title = re.sub(r'\s+\d{4}\s*$', '', title).strip()
            season = "1"
        else:
            normalized = self.folder_name.replace('.', ' ').replace('_', ' ')
            match = re.search(r"(.+?)(?:\s+[Ss](\d{1,2})|\s+(?:Saison|Season)\s*(\d{1,2}))(?:\b|$)", normalized, re.I)
            title = match.group(1).strip() if match else normalized.strip()
            season = (match.group(2) or match.group(3)) if match else "1"

        title = re.sub(r"\b(VOSTFR|FRENCH|TRUEFRENCH|MULTI|VFQ|VFF|VFI|DVDRIP|WEBRIP|WEB-DL|BLURAY|HDTV)\b", " ", title, flags=re.I)
        title = re.sub(r'\s+', ' ', title).strip()

        try:
            while True:
                r = requests.get("https://api.themoviedb.org/3/search/tv", params={'api_key': key, 'query': title, 'language': 'fr-FR'}).json()
                if r.get('results'):
                    tv_id = r['results'][0]['id']
                    tv_data = requests.get(f"https://api.themoviedb.org/3/tv/{tv_id}?api_key={key}&append_to_response=credits&language=fr-FR").json()
                    if self.is_integrale:
                        self.tmdb = {"season": None, "tv": tv_data}
                    else:
                        self.tmdb = {
                            "season": requests.get(f"https://api.themoviedb.org/3/tv/{tv_id}/season/{season}?api_key={key}&append_to_response=credits&language=fr-FR").json(),
                            "tv": tv_data
                        }
                    break
                else:
                    print(f"⚠️  Aucun résultat TMDB pour « {title} ».")
                    manual = self.ask("🔍 Titre à rechercher sur TMDB (Entrée pour ignorer) : ").strip()
                    if not manual:
                        break
                    title = manual
        except Exception as e:
            print(f"⚠️ Erreur TMDB : {type(e).__name__}")  # le détail contiendrait la clé

    def scan_files(self):
        """Scanne les fichiers vidéo récursivement dans le dossier et ses sous-dossiers"""
        # Fichier seul, ou recherche récursive dans le dossier
        self.video_files = self._list_videos()

        if not self.video_files:
            print("❌ Aucun fichier vidéo trouvé."); sys.exit()

        # Tri des fichiers par nom
        self.video_files.sort()

        # Analyse de chaque fichier avec ffprobe
        for file_path in self.video_files:
            self.tech_data.append(probe(file_path, '-show_format'))

    def generate_nfo(self):
        # Infos générales
        all_v_bitrates = []
        for data in self.tech_data:
            v_bit = next((s for s in data['streams'] if s['codec_type'] == 'video'), {})
            br = v_bit.get('bit_rate') or data['format'].get('bit_rate')
            if br:
                all_v_bitrates.append(int(br))
        avg_v_br = sum(all_v_bitrates) // len(all_v_bitrates) // 1000 if all_v_bitrates else "N/A"
        total_size = sum(int(ep['format']['size']) for ep in self.tech_data) / (1024**3)
        v_ref = next((s for s in self.tech_data[0]['streams'] if s['codec_type'] == 'video'), {}) if self.tech_data else {}
        video_codec_str = self._format_video_codec(v_ref.get('codec_name'))
        src_tag = self._guess_source_tag()
        note_txt = "SOURCE DIRECTE : Aucune modification."
        if self.work_type == "1":
            note_txt = "RE-ENCODE : Passage de H264/XviD vers H265 (HEVC) + Compression."
        elif self.work_type == "2":
            note_txt = "COMPRESSION : Optimisation du poids (Gain de place)."

        # Affichage source :
        if self.source == "UNKNOWN":
            src_display = "Inconnue"
        else:
            src_display = f"{src_tag} {self.source} (Thanks!)"

        nfo = f"""
    Nom du dossier : {self.folder_name}
    Taille totale : {total_size:.2f} GiB
    Date release  : {datetime.now().strftime('%Y-%m-%d')}
    Source        : {src_display}
    Codec vidéo   : {video_codec_str}
    Bitrate moyen : ~{avg_v_br} kb/s
    Note          : {note_txt}
    """
        if self.origin:
            nfo += f"Release source : {self.origin}\n"
        if self.added_from:
            nfo += f"Pistes ajoutées depuis : {self.added_from}\n"
        # Ajout MediaInfo pour chaque fichier vidéo (récursif, fonctionne aussi pour intégrale)
        NFO_MAXLEN = 65000
        EP_MAX = 10
        nfo_len = len(nfo)
        ep_count = 0
        truncated = False
        for file_path in self.video_files:
            if ep_count >= EP_MAX:
                truncated = True
                break
            mediainfo = self.get_full_mediainfo(file_path)
            parent = os.path.basename(os.path.dirname(file_path))
            filename = os.path.basename(file_path)
            # Remplace toute la ligne Complete name par le format voulu, peu importe le chemin d'origine
            mediainfo = re.sub(r'^Complete name\s*:\s*.*$', f'Complete name                            : {filename if self.is_file else parent + "/" + filename}', mediainfo, flags=re.MULTILINE)
            block = f"\n================== MediaInfo : {filename} ==================\n" + mediainfo + "\n"
            if nfo_len + len(block) > NFO_MAXLEN:
                truncated = True
                break
            nfo += block
            nfo_len += len(block)
            ep_count += 1
        if truncated:
            nfo += "\n================== Limite atteinte : certains épisodes ne sont pas listés ==================\n"
        return nfo

    def _resolve_hc_lang(self, lang_str):
        """Retourne (flag_code, lang_name) depuis une chaîne saisie par l'utilisateur."""
        SPECIAL = {
            'vostfr': ('fr', 'Français'), 'vff': ('fr', 'Français'),
            'vfq':    ('fr', 'Français'), 'vfi': ('fr', 'Français'),
            'vf2':    ('fr', 'Français'), 'french': ('fr', 'Français'),
            'français': ('fr', 'Français'), 'francais': ('fr', 'Français'),
            'english': ('en', 'Anglais'), 'anglais': ('en', 'Anglais'),
            'japanese': ('ja', 'Japonais'), 'japonais': ('ja', 'Japonais'),
            'spanish': ('es', 'Espagnol'), 'espagnol': ('es', 'Espagnol'),
            'german':  ('de', 'Allemand'), 'allemand': ('de', 'Allemand'),
            'italian': ('it', 'Italien'), 'italien': ('it', 'Italien'),
            'portuguese': ('pt', 'Portugais'), 'portugais': ('pt', 'Portugais'),
        }
        s = lang_str.strip().lower()
        if s in SPECIAL:
            return SPECIAL[s]
        # Clé directe dans FLAG_MAP
        if s in FLAG_MAP:
            return FLAG_MAP[s], LANG_MAP.get(s, lang_str.title())
        # Reverse lookup dans LANG_MAP (valeur → code)
        for code, name in LANG_MAP.items():
            if name.lower() == s:
                return FLAG_MAP.get(code, 'un'), name
        return 'un', lang_str.title()  # fallback

    def generate_bbcode(self):
        """Présentation BBCode, sur le modèle de celle générée par c411 (ni bannières ni HTML)."""
        if not self.tmdb: return "[center]Erreur TMDB[/center]"
        season, t = self.tmdb['season'] or {}, self.tmdb['tv']
        v_ref = next(st for st in self.tech_data[0]['streams'] if st['codec_type'] == 'video')

        credits = t.get('credits', {})
        crew = credits.get('crew', [])
        cast = names(credits.get('cast', []), 5)
        countries = names(t.get('production_countries', []))
        if countries == 'N/A':
            countries = ', '.join(t.get('origin_country', [])) or 'N/A'
        note = f"{t.get('vote_average', 0):.1f}/10"
        durations = [float(d['format'].get('duration', 0)) for d in self.tech_data if d['format'].get('duration')]
        minutes = int(sum(durations) / len(durations) // 60) if durations else 0
        duration = f"{minutes // 60}h{minutes % 60:02d}min" if minutes >= 60 else f"{minutes}min"

        if self.is_movie:
            title = t.get('title', '')
            year = (t.get('release_date') or 'N/A')[:4]
            heading = []
            poster = t.get('poster_path') or ''
            overview = t.get('overview')
            infos = [('Titre original', t.get('original_title') or title),
                     ('Pays', countries),
                     ('Genres', names(t.get('genres', []))),
                     ('Date de sortie', french_date(t.get('release_date'))),
                     ('Durée', duration),
                     None,
                     ('Réalisateur(s)', names(c for c in crew if c.get('job') == 'Director')),
                     ('Scénariste(s)', names((c for c in crew if c.get('department') == 'Writing'), 3)),
                     ('Acteurs', cast),
                     ('Note des spectateurs', note),
                     ('TMDB', f"[url=https://www.themoviedb.org/movie/{t.get('id')}]Fiche du Film[/url]")]
        else:
            title = t.get('name', '')
            first_air = t.get('first_air_date') or ''
            poster = season.get('poster_path') or t.get('poster_path') or ''
            overview = season.get('overview') or t.get('overview')
            infos = [('Titre original', t.get('original_name') or title),
                     ('Pays', countries),
                     ('Genres', names(t.get('genres', [])))]
            if self.is_integrale:
                year = first_air[:4] or 'N/A'
                last_year = (t.get('last_air_date') or first_air)[:4]
                if last_year and last_year != year:
                    year = f"{year} – {last_year}"
                heading = ['Intégrale']
                infos += [('Nombre de saisons', t.get('number_of_seasons', '?')),
                          ('Nombre d\'épisodes', t.get('number_of_episodes', len(self.tech_data)))]
            else:
                year = (season.get('air_date') or first_air)[:4] or 'N/A'
                heading = [f"Saison {season.get('season_number', 1)}"]
                infos += [('Date de sortie', french_date(season.get('air_date') or first_air))]
            infos += [('Durée par épisode', duration),
                      None,
                      ('Créateur(s)', names(t.get('created_by', []))),
                      ('Acteurs', cast),
                      ('Note des spectateurs', note),
                      ('TMDB', f"[url=https://www.themoviedb.org/tv/{t.get('id')}]Fiche de la Série TV[/url]")]

        def lines(pairs):
            return '\n'.join('' if pair is None else f"{pair[0]} : [i]{pair[1]}[/i]" for pair in pairs)

        # --- TECHNIQUE (moyennes sur tous les fichiers) ---
        video_rates, sizes = [], [os.path.getsize(f) for f in self.video_files]
        for data in self.tech_data:
            video = next((st for st in data['streams'] if st['codec_type'] == 'video'), {})
            rate = stream_kbps(video)
            if not rate and data['format'].get('bit_rate'):
                # Débit vidéo absent : débit total moins les pistes audio
                sounds = sum(stream_kbps(a) or 224 for a in data['streams'] if a['codec_type'] == 'audio')
                rate = int(data['format']['bit_rate']) // 1000 - sounds
            if rate:
                video_rates.append(rate)

        hdr_tags = []
        side_data = v_ref.get('side_data_list', [])
        if any('dovi' in str(sd.get('side_data_type', '')).lower() for sd in side_data): hdr_tags.append('Dolby Vision')
        if any('2094' in str(sd.get('side_data_type', '')) for sd in side_data): hdr_tags.append('HDR10+')
        if v_ref.get('color_transfer') == 'smpte2084': hdr_tags.append('HDR10')
        if v_ref.get('color_transfer') == 'arib-std-b67': hdr_tags.append('HLG')

        total_rates = [int(d['format']['bit_rate']) // 1000 for d in self.tech_data if d['format'].get('bit_rate')]

        technique = [('Source', 'Inconnue' if self.source == 'UNKNOWN' else self._guess_source_tag()),
                     ('Résolution', resolution_label(v_ref))]
        if hdr_tags:
            technique.append(('HDR', ' / '.join(hdr_tags)))
        technique += [('Codec vidéo', self._format_video_codec(v_ref.get('codec_name'))),
                      ('Débit vidéo', f"{sum(video_rates) // len(video_rates)} kb/s" if video_rates else 'N/A'),
                      ('Débit global', f"{sum(total_rates) // len(total_rates)} kb/s" if total_rates else 'N/A'),
                      ('Conteneur', os.path.splitext(self.video_files[0])[1].lstrip('.').upper())]
        technique += getattr(self, 'scores', [])  # notes de qualité d'un encodage fait par le site

        def table(header, rows):
            head = ''.join(f"[th]{cell}[/th]" for cell in header)
            body = ''.join('[tr]' + ''.join(f"[td]{cell}[/td]" for cell in row) + '[/tr]' for row in rows)
            return f"[table][tr]{head}[/tr]{body}[/table]"

        def flag(code):
            return f"[img=20x15]https://flagcdn.com/20x15/{code}.png[/img] " if code else ''

        streams = self.tech_data[0]['streams']
        audio_rows = []
        for i, a in enumerate((st for st in streams if st['codec_type'] == 'audio'), start=1):
            track_id = a.get('index', i)
            if track_id in self._unknown_lang_cache:
                flag_code, lang_name = self._unknown_lang_cache[track_id]
            else:
                lang_code = (a.get('tags') or {}).get('language', '').lower()
                lang_code = '' if lang_code in ('und', 'mul', 'other') else lang_code
                lang_name = LANG_MAP.get(lang_code, 'Inconnu') if lang_code else 'Inconnu'
                flag_code = (FLAG_MAP.get(lang_code) or FLAG_MAP.get(lang_code[:2])) if lang_code else None
            if lang_name == 'Français':
                lang_name = french_version((a.get('tags') or {}).get('title'), self.folder_name)
            channels = a.get('channels', 2)
            rate = stream_kbps(a)
            sample = a.get('sample_rate')
            audio_rows.append((i, flag(flag_code) + lang_name,
                               '5.1' if channels == 6 else '7.1' if channels == 8 else f"{channels}.0",
                               a['codec_name'].upper().replace('E-AC3', 'EAC3'),
                               f"{rate} kb/s" if rate else 'N/A',
                               f"{int(sample) / 1000:.1f} kHz" if sample else 'N/A'))

        sub_rows = []
        for i, sub in enumerate((st for st in streams if st['codec_type'] == 'subtitle'), start=1):
            lang_code = sub.get('tags', {}).get('language', '').lower()
            sub_title = sub.get('tags', {}).get('title', '').lower()
            guess = guess_subtitle_lang(lang_code, sub_title)
            lang_name = LANG_MAP.get(guess, LANG_MAP.get(lang_code, sub_title.title() or 'Inconnu'))
            flag_code = FLAG_MAP.get(guess, FLAG_MAP.get(lang_code, 'fr'))
            kind = ('Forcé' if sub.get('disposition', {}).get('forced') == 1 or 'forced' in sub_title
                    else 'SDH' if 'sdh' in sub_title else 'FULL')
            sub_format = {'hdmv_pgs_subtitle': 'PGS', 'ass': 'ASS', 'dvd_subtitle': 'VOBSUB'}.get(sub.get('codec_name'), 'SRT')
            sub_rows.append((i, flag(flag_code) + lang_name, sub_format, kind))
        if not sub_rows:
            if self.hardcoded_subs is None:
                ans = input("\n⚠️  Aucun sous-titre détecté. Sous-titres incrustés (hardcoded) ? [o/N] : ").strip().lower()
                if ans in ('o', 'oui', 'y', 'yes'):
                    self.hardcoded_subs = input("   Langue des sous-titres incrustés (ex: VOSTFR, Français, Anglais) [VOSTFR] : ").strip() or "VOSTFR"
                else:
                    self.hardcoded_subs = False
            if self.hardcoded_subs:
                code, name = self._resolve_hc_lang(self.hardcoded_subs)
                sub_rows.append((1, flag(code) + name, 'Incrustés', 'Incrustés'))

        # --- RELEASE ---
        if self.work_type in ('1', '2'):
            team = MY_NAME
        else:
            found = re.search(r'-([^-.\s]+)$', self.folder_name)
            team = found.group(1) if found else 'N/A'
        release = [('Release', self.folder_name), ('Team', team),
                   ('Source / Release', 'Inconnue' if self.source == 'UNKNOWN' else self.source)]
        if self.origin:
            release.append(('Release d\'origine', self.origin))  # exigée par c411
        if self.added_from:
            release.append(('Pistes audio / sous-titres', self.added_from))
        if self.work_type in ('1', '2'):
            release.append(('Réencodage par', MY_NAME))
        release += [('Poids total', f"{sum(sizes) / 1024**3:.2f} GiB"),
                    ('Nombre de fichier(s)', len(self.video_files))]

        synopsis = overview or 'Aucun résumé disponible.'
        photos = ' '.join(f"[img]https://image.tmdb.org/t/p/w138_and_h175_face{a['profile_path']}[/img]"
                          for a in credits.get('cast', [])[:4] if a.get('profile_path'))
        if photos:
            synopsis += '\n\n' + photos

        sections = [
            ('Informations', lines(infos)),
            ('Synopsis', synopsis),
            ('Informations techniques', lines(technique)),
            ('Langue(s)', table(('#', 'Langue', 'Canaux', 'Codec', 'Bitrate', 'Sample Rate'), audio_rows)),
        ]
        if sub_rows:
            sections.append(('Sous-titre(s)', table(('#', 'Langue', 'Format', 'Type'), sub_rows)))
        sections.append(('Release', lines(release)))

        head = '\n\n\n\n'.join([f"[h1]{title}[/h1]", f"[h3]({year})[/h3]" + ''.join(f"\n\n[h3]{h}[/h3]" for h in heading)])
        parts = [f"{head}\n\n[img]https://image.tmdb.org/t/p/w500{poster}[/img]"]
        parts += [f"[h3]{name}[/h3]\n\n{content}" for name, content in sections]
        return '[center]\n\n' + '\n\n[hr]\n\n\n\n'.join(parts) + '[/center]'

    def _resolve_unknown_audio_langs(self):
        """Avant la génération du BBCode, vérifie et confirme la langue de chaque piste audio."""
        seen_tracks = set()
        for data in self.tech_data:
            for a in [s for s in data['streams'] if s['codec_type'] == 'audio']:
                track_id  = a.get('index', '?')
                if track_id in seen_tracks or track_id in self._unknown_lang_cache:
                    continue
                seen_tracks.add(track_id)
                lang_code = (a.get('tags') or {}).get('language', '').lower()
                lang_code = '' if lang_code in ('und', 'mul', 'other') else lang_code
                if lang_code:
                    detected_name = LANG_MAP.get(lang_code, lang_code.upper())
                    detected_fc   = FLAG_MAP.get(lang_code) or FLAG_MAP.get(lang_code[:2])
                    saisie = input(f"\n🎵 Piste audio #{track_id} – langue détectée : {detected_name} ({lang_code}). Corriger ? (laisser vide pour confirmer) : ").strip()
                    if saisie:
                        lang_code = saisie.lower()
                else:
                    print(f"\n❓ Piste audio #{track_id} : aucune langue détectée dans le fichier.")
                    saisie = input("   Langue ? (ex: fre, jpn, eng, Français) [Inconnu] : ").strip()
                    lang_code = saisie.lower() if saisie else ''
                # Résolution finale
                if lang_code:
                    fc = FLAG_MAP.get(lang_code) or FLAG_MAP.get(lang_code[:2])
                    ln = LANG_MAP.get(lang_code)
                    if not ln:
                        for code, name in LANG_MAP.items():
                            if name.lower() == lang_code:
                                fc = fc or FLAG_MAP.get(code)
                                ln = name
                                break
                    if not ln:
                        fc2, ln = self._resolve_hc_lang(lang_code)
                        fc = fc or fc2
                    self._unknown_lang_cache[track_id] = (fc, ln or lang_code.upper())
                else:
                    self._unknown_lang_cache[track_id] = (None, 'Inconnu')

    def run(self):
        # Vérifier la configuration avant toute question ou modification
        needed = [('TMDB', 'api_key')]
        if not (self.is_test or self.dry_run or self.nfo_only):
            needed.append(('TRACKER', 'announce_url'))
        missing = [f'[{section}] {key}' for section, key in needed if not read_config(section, key)]
        if missing:
            sys.exit(f"❌ À renseigner dans {CONFIG_PATH} : {', '.join(missing)}")

        self.ask_work_type()
        self.is_movie = self._detect_movie()

        if not self.is_test:
            self.rename_process()

        print("🔍 Analyse TMDB et Fichiers...")
        self.get_tmdb()
        self.scan_files() # Scanne tous les MKV (même dans les sous-dossiers)
        self._resolve_unknown_audio_langs()  # Demande la langue des pistes inconnues

        # 1. Générer le BBCode (Global pour la prez)
        bb = self.generate_bbcode()

        if self.is_test or self.dry_run:
            print(bb)
        else:
            # 2. GÉNÉRATION DES NFO (Racine + Sous-dossiers)
            print("🧹 Nettoyage des anciens NFO et génération des nouveaux...")

            # NFO Global à la racine (basé sur le premier épisode pour la forme)
            nfo_root = self.generate_nfo()
            parent_dir = os.path.dirname(self.path)
            root_nfo_path = os.path.join(parent_dir, f"{self.folder_name}.nfo")

            # Nettoyage des vieux NFO -FW à la racine
            for item in ([] if self.is_file else os.listdir(self.path)):
                if item.endswith('.nfo'):
                    os.remove(os.path.join(self.path, item))

            with open(root_nfo_path, "w", encoding="utf-8") as f:
                f.write(nfo_root)
            print(f"✅ NFO Global généré : {root_nfo_path}")


            # (Suppression de la génération des NFO par épisode, seul le NFO global est conservé)

            if not self.nfo_only:
                # Affichage console du BBCode pour copie
                print("\n" + "="*30)
                print("📋 COPIE LE BBCODE CI-DESSOUS :")
                print("="*30 + "\n")
                print(bb)
                print("\n" + "="*60)
                input("⚠️ Appuie sur ENTREE pour créer le .torrent (ou CTRL+C pour annuler)...")
                # Calcul automatique de la taille des pièces selon la taille totale
                total_bytes = sum(int(ep['format']['size']) for ep in self.tech_data)
                total_gb = total_bytes / (1024**3)
                if total_gb < 1:
                    piece_exp = 20   # 1 Mo
                elif total_gb < 2:
                    piece_exp = 21   # 2 Mo
                elif total_gb < 3:
                    piece_exp = 22   # 4 Mo
                elif total_gb < 8:
                    piece_exp = 23   # 8 Mo
                else:
                    piece_exp = 24   # 16 Mo
                piece_mb = 2 ** (piece_exp - 20)
                print(f"📐 Taille des pièces : {piece_mb} Mo (taille totale : {total_gb:.2f} Go)")
                # Création du Torrent
                torrent_path = os.path.join(os.path.dirname(self.path), f"{self.folder_name}.torrent")
                subprocess.run(["mktorrent", "-l", str(piece_exp), "-p", "-a", read_config('TRACKER', 'announce_url'), "-o", torrent_path, self.path])
                print(f"\n🌟 Terminé ! Torrent créé : {torrent_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Prévisualise le renommage et le BBCode, sans rien modifier ni créer")
    parser.add_argument("--nfo-only", action="store_true", help="Générer uniquement le NFO, pas de .torrent")
    args = parser.parse_args()
    BlazeUpload(args.path, is_test=args.test, nfo_only=args.nfo_only, dry_run=args.dry_run).run()
