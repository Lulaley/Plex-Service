"""
Règles de nommage des releases BlazeOne après réencodage en x265.

Module autonome (aucune dépendance) : utilisé par le site, encode_series_v5.py
et blazeone_upload_v4.py.

Exemple : Film.2006.VOF.Bluray.1080p.REMUX.AVC.LPCM-Team.mkv
       -> Film.2006.VOF.1080p.BluRay.HDLight.LPCM.2.0.x265-BlazeOne.mkv
"""
import re

TEAM = 'BlazeOne'
MEDIA_EXTENSIONS = ('.mkv', '.mp4', '.avi', '.m4v')

AUDIO_CODECS = {'eac3': 'EAC3', 'ac3': 'AC3', 'aac': 'AAC', 'dts': 'DTS', 'truehd': 'TrueHD',
                'flac': 'FLAC', 'mp3': 'MP3', 'opus': 'Opus'}
CHANNELS = {1: '1.0', 2: '2.0', 6: '5.1', 8: '7.1'}

# Mentions à retirer de la partie technique d'un nom (entre deux points)
_PLATFORMS = r'AMZN|NF|DSNP|ATVP|HMAX|HULU|PCOK'
_VIDEO = r'H\.?26[45]|x26[45]|AVC|HEVC|REMUX'
_AUDIO = (r'(?:DDP|DD\+|DD|E-?AC-?3|AC-?3|AAC|DTS(?:-?HD)?(?:\.MA)?|TrueHD|FLAC|LPCM|PCM|MP3|Opus)'
          r'(?:\.?[1-8]\.[01])?')
# Début de la partie technique : année, épisode/saison ou résolution. Le titre reste intact.
_MARKER = r'\.(?:(?:19|20)\d{2}|S\d{1,2}(?:E\d{1,4})?|\d{3,4}p)(?=\.|$)'


def audio_tag(stream):
    """'AC3.5.1' d'après un flux audio ffprobe, ou None."""
    if not stream or not stream.get('codec_name'):
        return None
    codec = stream['codec_name'].lower()
    if codec.startswith('pcm'):
        name = 'LPCM'
    elif codec == 'dts' and 'HD' in (stream.get('profile') or ''):
        name = 'DTS-HD.MA' if 'MA' in stream['profile'] else 'DTS-HD'
    else:
        name = AUDIO_CODECS.get(codec, codec.upper())
    channels = stream.get('channels') or 2
    return f"{name}.{CHANNELS.get(channels, f'{channels}.0')}"


def resolution_label(width, height):
    """La largeur prime : un film 1920x800 est du 1080p."""
    width, height = width or 0, height or 0
    if width >= 3200 or height >= 2000:
        return '2160p'
    if width >= 1800 or height >= 1000:
        return '1080p'
    if width >= 1200 or height >= 700:
        return '720p'
    return 'SD'


def _remove(text, pattern):
    """Retire une mention délimitée par des points."""
    return re.sub(rf'\.(?:{pattern})(?=\.|$)', '', text, flags=re.IGNORECASE)


def release_name(name, audio=None, resolution=None, extension='.mkv'):
    """
    Nom de la release après réencodage.

    name       : nom de fichier ou de dossier d'origine
    audio      : tag audio réel ('AC3.5.1'). Sans lui, les mentions du nom sont gardées.
    resolution : '1080p', '720p'... Sinon lue dans le nom.
    extension  : ajoutée au résultat ('' pour un dossier)
    """
    stem = name
    for ext in MEDIA_EXTENSIONS:
        if stem.lower().endswith(ext):
            stem = stem[:-len(ext)]
            break
    # Les noms à espaces deviennent des noms de release à points
    stem = re.sub(r'[()\[\]]', '', stem)
    stem = re.sub(r'\.{2,}', '.', re.sub(r'[\s_]+', '.', stem)).strip('.')

    marker = re.search(_MARKER, stem, re.IGNORECASE)
    start = marker.start() if marker else 0
    title, tail = stem[:start], stem[start:]
    if not marker:
        title, tail = stem, ''
        codec = re.search(rf'[.\-](?:{_VIDEO})(?=[.\-]|$)', stem, re.IGNORECASE)
        if codec:
            title, tail = stem[:codec.start()], stem[codec.start():]

    tail = re.sub(r'\.WEB-?DL(?=[.\-]|$)|\.WEB(?=[.\-]|$)', '.WEBRip', tail, flags=re.IGNORECASE)
    # La team d'origine : le dernier "-xxx" collé à la fin
    if re.search(rf'(?:{_VIDEO}|{_AUDIO}|WEBRip|BluRay|HDTV|HDLight|\d{{3,4}}p)', tail, re.IGNORECASE):
        tail = re.sub(r'-(?!HD(?:\.|$))[^-.]+$', '', tail)

    tail = _remove(tail, _PLATFORMS)
    tail = _remove(tail, _VIDEO)
    tail = _remove(tail, 'HDLight|4KLight')
    atmos = re.search(r'\.Atmos(?=\.|$)', tail, re.IGNORECASE)
    if audio:
        tail = _remove(_remove(tail, _AUDIO), 'Atmos')
    tail = re.sub(r'\.MULTI(?=\.|$)', '.MULTi', tail, flags=re.IGNORECASE)

    if not resolution:
        found = re.search(r'\.(\d{3,4}p)(?=\.|$)', tail, re.IGNORECASE)
        resolution = found.group(1).lower() if found else None
    # Un BluRay réencodé en 1080p est annoncé HDLight, après la résolution
    if re.search(r'\.BluRay(?=\.|$)', tail, re.IGNORECASE):
        source = '.BluRay.HDLight' if resolution == '1080p' else '.BluRay'
        tail = _remove(tail, 'BluRay')
        if re.search(r'\.\d{3,4}p(?=\.|$)', tail, re.IGNORECASE):
            tail = re.sub(r'(\.\d{3,4}p)(?=\.|$)', lambda m: m.group(1) + source, tail, count=1, flags=re.IGNORECASE)
        else:
            tail += source
    # HDR / DV toujours après la source
    tail = re.sub(r'\.(HDR\.DV|DV\.HDR|DV|HDR10\+|HDR10|HLG|HDR|SDR)(\.\d{3,4}p)?\.(WEBRip|BluRay\.HDLight|BluRay)(?=\.|$)',
                  lambda m: f"{m.group(2) or ''}.{m.group(3)}.{m.group(1)}", tail, flags=re.IGNORECASE)

    if audio:
        tail += f'.{audio}' + ('.Atmos' if atmos else '')
    return f"{(title + tail).strip('.')}.x265-{TEAM}{extension}"
