"""
Comparaison d'un encodage avec sa source, avant validation.

Vidéo : SSIM sur des extraits répartis (d'après ssim.sh), et une image de
chaque fichier à l'endroit le plus faible.
Audio : pistes copiées vérifiées à l'identique, pistes converties mesurées (SDR)
avec un extrait à écouter de chaque côté.
"""
import json
import os
import re
import subprocess

EXTRACTS = 70
EXTRACT_SECONDS = 10
AUDIO_EXTRACTS = 5
# L'encodeur (E)AC3 de ffmpeg retarde le son de 256 échantillons (5 ms) : sans recalage,
# la comparaison échantillon par échantillon donne un SDR négatif sur un son intact
AC3_DELAY = 256
# Fichiers d'aperçu écrits dans le dossier de travail
SAMPLES = ('source.png', 'encoded.png', 'source.flac', 'encoded.flac')


def _ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', *args], capture_output=True, text=True)


def _probe(path):
    command = ['ffprobe', '-v', 'error', '-show_entries',
               'stream=codec_type,codec_name,channels:stream_tags=language:format=duration', '-of', 'json', path]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


def _image_filter(path):
    """Force BT.709 sur une vidéo HD sans étiquette de couleur.

    Sinon ffmpeg la convertit en image avec BT.601, et les couleurs diffèrent de l'encodé.
    """
    command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'stream=color_space,height', '-of', 'json', path]
    streams = json.loads(subprocess.run(command, capture_output=True, text=True).stdout or '{}').get('streams')
    stream = streams[0] if streams else {}
    if stream.get('color_space', 'unknown') == 'unknown' and stream.get('height', 0) >= 720:
        return ['-vf', 'scale=in_color_matrix=bt709,format=rgb48be']
    return []


def _starts(duration, count, length):
    """Débuts d'extraits répartis sur toute la durée."""
    count = max(1, min(count, int(duration // length)))
    if count == 1:
        return [0]
    return [int((duration - length) * i / (count - 1)) for i in range(count)]


def video_quality(source, encoded, duration, progress=None):
    """SSIM moyen et minimal, ou None si aucun extrait n'est mesurable."""
    graph = ('[0:v:0]format=yuv420p10le,settb=AVTB,setpts=PTS-STARTPTS[a];'
             '[1:v:0]format=yuv420p10le,settb=AVTB,setpts=PTS-STARTPTS[b];[a][b]ssim')
    starts = _starts(duration, EXTRACTS, EXTRACT_SECONDS)
    scores = []
    for index, start in enumerate(starts, 1):
        if progress:
            progress(f'comparaison vidéo {index}/{len(starts)}')
        result = _ffmpeg('-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', source,
                         '-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', encoded,
                         '-lavfi', graph, '-f', 'null', '-')
        found = re.findall(r'All:([\d.]+)', result.stderr)
        if found:
            scores.append((float(found[-1]), start))
    if not scores:
        return None
    worst, at = min(scores)
    return {'mean': round(sum(s for s, _ in scores) / len(scores), 4), 'min': round(worst, 4),
            'min_at': at, 'extracts': len(scores)}


def _copied_identical(source, encoded, index):
    """Vrai si les paquets de la piste audio sont les mêmes des deux côtés."""
    hashes = [_ffmpeg('-v', 'error', '-i', path, '-map', f'0:a:{index}', '-c', 'copy',
                      '-f', 'hash', '-hash', 'md5', '-').stdout.strip() for path in (source, encoded)]
    return bool(hashes[0]) and hashes[0] == hashes[1]


def _audio_sdr(source, encoded, index, duration, channels, delay=0):
    """Rapport signal / distorsion moyen (dB) d'une piste convertie, ou None."""
    layout = 'stereo' if channels <= 2 else '5.1'
    graph = (f'[0:a:{index}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts={layout}[a];'
             f'[1:a:{index}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts={layout},'
             f'atrim=start_sample={delay},asetpts=PTS-STARTPTS[b];[a][b]asdr')
    values = []
    for start in _starts(duration, AUDIO_EXTRACTS, EXTRACT_SECONDS):
        result = _ffmpeg('-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', source,
                         '-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', encoded,
                         '-filter_complex', graph, '-f', 'null', '-')
        values += [float(v) for v in re.findall(r'SDR ch\d+: (-?\d+(?:\.\d+)?) dB', result.stderr)]
    return round(sum(values) / len(values), 1) if values else None


def audio_tracks(source, encoded, source_streams, encoded_streams, duration, work_dir):
    """Compare les pistes audio deux à deux (même ordre dans les deux fichiers)."""
    before = [s for s in source_streams if s['codec_type'] == 'audio']
    after = [s for s in encoded_streams if s['codec_type'] == 'audio']
    tracks, sample_written = [], False
    for index, (old, new) in enumerate(zip(before, after)):
        converted = old['codec_name'] != new['codec_name']
        track = {'language': (old.get('tags') or {}).get('language', '?'),
                 'source': f"{old['codec_name']} {old.get('channels')}ch",
                 'encoded': f"{new['codec_name']} {new.get('channels')}ch",
                 'converted': converted, 'identical': None, 'sdr': None}
        if converted:
            delay = AC3_DELAY if new['codec_name'] in ('ac3', 'eac3') else 0
            track['sdr'] = _audio_sdr(source, encoded, index, duration, new.get('channels') or 2, delay)
            if not sample_written:  # un extrait à écouter pour la première piste convertie
                for path, name in ((source, 'source.flac'), (encoded, 'encoded.flac')):
                    _ffmpeg('-y', '-ss', str(int(duration / 3)), '-t', '20', '-i', path,
                            '-map', f'0:a:{index}', '-c:a', 'flac', os.path.join(work_dir, name))
                sample_written = True
        else:
            track['identical'] = _copied_identical(source, encoded, index)
        tracks.append(track)
    return tracks


def compare(source, encoded, work_dir, progress=None):
    """Rapport complet : {'video': ..., 'audio': [...], 'samples': [...]}."""
    before, after = _probe(source), _probe(encoded)
    duration = float(before['format']['duration'])
    video = video_quality(source, encoded, duration, progress)
    if video:
        for path, name in ((source, 'source.png'), (encoded, 'encoded.png')):
            _ffmpeg('-y', '-ss', str(video['min_at'] + EXTRACT_SECONDS // 2), '-i', path,
                    *_image_filter(path), '-frames:v', '1', os.path.join(work_dir, name))
    if progress:
        progress('comparaison audio')
    audio = audio_tracks(source, encoded, before['streams'], after['streams'], duration, work_dir)
    return {'video': video, 'audio': audio,
            'samples': [n for n in SAMPLES if os.path.isfile(os.path.join(work_dir, n))]}
