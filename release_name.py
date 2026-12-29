"""
Règles de nommage des releases BlazeOne après réencodage en x265 (règles c411).

Un encode x265 sous 6 000 kb/s en 1080p porte HDLight, sous 12 000 kb/s en 2160p 4KLight.
Nos plafonds d'encodage sont sous ces seuils : le marqueur est toujours ajouté.

Module autonome (aucune dépendance) : utilisé par le site, encode_series_v5.py
et blazeone_upload_v4.py.

Exemple : Film.2006.VOF.Bluray.1080p.REMUX.AVC.LPCM-Team.mkv
       -> Film.2006.VOF.1080p.BluRay.HDLight.LPCM.2.0.x265-BlazeOne.mkv
Tag audio : piste sans perte au plus de canaux, sinon piste française au plus de canaux.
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
_AUDIO = (r'(?:DDP|DD\+|DD|E-?AC-?3|AC-?3|AAC|DTS(?:[-.]?HD)?(?:\.MA)?|TrueHD|FLAC|LPCM|PCM|MP3|Opus)'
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
        name = 'DTS.HD.MA' if 'MA' in stream['profile'] else 'DTS.HD'
    else:
        name = AUDIO_CODECS.get(codec, codec.upper())
    channels = stream.get('channels') or 2
    return f"{name}.{CHANNELS.get(channels, f'{channels}.0')}"


def is_lossless(stream):
    codec = (stream.get('codec_name') or '').lower()
    return (codec in ('truehd', 'flac') or codec.startswith('pcm')
            or (codec == 'dts' and 'MA' in (stream.get('profile') or '')))


def is_french(stream):
    return (stream.get('tags') or {}).get('language', '').lower() in ('fre', 'fra', 'fr')


def main_audio_tag(streams):
    """Tag audio du titre d'après les flux ffprobe d'un fichier."""
    sounds = [s for s in streams if s.get('codec_type') == 'audio']
    if not sounds:
        return None
    pool = [s for s in sounds if is_lossless(s)] or [s for s in sounds if is_french(s)] or sounds
    best = max(pool, key=lambda s: (s.get('channels') or 0, (s.get('disposition') or {}).get('default', 0)))
    return audio_tag(best)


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


def release_name(name, audio=None, resolution=None, extension='.mkv', ten_bit=None, hdr10plus=False):
    """
    Nom de la release après réencodage.

    name       : nom de fichier ou de dossier d'origine
    audio      : tag audio réel ('AC3.5.1'). Sans lui, les mentions du nom sont gardées.
    resolution : '1080p', '720p'... Sinon lue dans le nom.
    extension  : ajoutée au résultat ('' pour un dossier)
    ten_bit    : ajoute '10bits' ; None garde la mention du nom d'origine
    hdr10plus  : le fichier porte du HDR10+, même si le nom d'origine ne le dit pas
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
    if ten_bit is None:
        ten_bit = bool(re.search(r'\.10-?bits?(?=\.|$)', tail, re.IGNORECASE))
    tail = _remove(tail, '10-?bits?')
    atmos = re.search(r'\.Atmos(?=\.|$)', tail, re.IGNORECASE)
    if audio:
        tail = _remove(_remove(tail, 'Atmos'), _AUDIO)
    tail = re.sub(r'\.MULTI(?=\.|$)', '.MULTi', tail, flags=re.IGNORECASE)

    if not resolution:
        found = re.search(r'\.(\d{3,4}p)(?=\.|$)', tail, re.IGNORECASE)
        resolution = found.group(1).lower() if found else None
    # La source suit la résolution, puis le marqueur HDLight / 4KLight
    source = re.search(r'\.((?:UHD\.)?BluRay|WEBRip|HDTV|DVDRip)(?=\.|$)', tail, re.IGNORECASE)
    light = {'1080p': '.HDLight', '2160p': '.4KLight'}.get(resolution, '')
    label = ''
    if source:
        label = '.' + re.sub('bluray', 'BluRay', source.group(1), flags=re.IGNORECASE)
        tail = tail[:source.start()] + tail[source.end():]
    label += light + ('.10bits' if ten_bit else '')
    if label:
        if re.search(r'\.\d{3,4}p(?=\.|$)', tail, re.IGNORECASE):
            tail = re.sub(r'(\.\d{3,4}p)(?=\.|$)', lambda m: m.group(1) + label, tail, count=1, flags=re.IGNORECASE)
        else:
            tail += label
    # HDR / DV toujours après la source et son marqueur
    tail = re.sub(r'\.HDR10(?:\+|Plus)(?=\.|$)', '.HDR10PLUS', tail, flags=re.IGNORECASE)
    if hdr10plus:
        tail = _remove(tail, 'HDR10PLUS|HDR10|HDR') + '.HDR10PLUS'
    hdr = re.findall(r'\.(DV|DoVi|HDR10PLUS|HDR10|HDR|HLG)(?=\.|$)', tail, re.IGNORECASE)
    if hdr:
        tail = _remove(tail, 'DV|DoVi|HDR10PLUS|HDR10|HDR|HLG|SDR')
        spelling = {'DOVI': 'DV', 'HDR10PLUS': 'HDR10Plus'}  # casse des exemples c411
        ordered = sorted((spelling.get(h.upper(), h.upper()) for h in hdr), key=lambda h: h != 'DV')
        position = tail.lower().find(label.lower()) if label else -1
        cut = position + len(label) if position >= 0 else len(tail)
        tail = tail[:cut] + ''.join(f'.{h}' for h in ordered) + tail[cut:]
    tail = _remove(tail, 'SDR')

    if audio:
        if atmos:
            audio = re.sub(r'\.(?=\d\.\d$)', '.Atmos.', audio)
        tail += f'.{audio}'
    return f"{(title + tail).strip('.')}.x265-{TEAM}{extension}"
