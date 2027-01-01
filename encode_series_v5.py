import os
import subprocess
import argparse
import re
import json
import sys
import shutil
from release_name import is_lossless, main_audio_tag, release_name, resolution_label


# --- Paramètres de base pour x265 CPU ---
X265_PRESET = 'slow'  # 'slow' ou 'medium' recommandé pour la scène
X265_TUNE = 'ssim'    # 'ssim' ou 'grain' selon le contenu
X265_RC_MODE = 'crf'  # Mode CRF recommandé
# CRF 22 : 24 à 30 % plus léger que 20 sans différence visible en 720p, 1080p et 4K
# (essai_reglages.py)
X265_CRF = 22
X265_PASSLOG = 'x265_2pass.log'

# Test sur extraits avant l'encodage : si le débit attendu approche le plancher c411
# (1200 kb/s en 1080p, 2800 en 4K), le CRF descend. Pas de plancher en 720p ni en SD
SAMPLE_POSITIONS = (0.2, 0.5, 0.75)
SAMPLE_SECONDS = 10
SAMPLE_MIN_KBPS = {'1080p': 1400, '4K': 3200}
X265_CRF_LOW = 20


# Mention du codec dans un nom de fichier (le codec réel est lu avec ffprobe)
CODEC_TOKEN = r'(?<=[.\s_\-\[(])(H\.?264|x264|AVC|XviD|DivX)(?=$|[.\s_\-\])])'

# --- PARAMÈTRES DE DÉBIT PAR RÉSOLUTION (kb/s, Débit Vidéo) ---
PLAFONDS_H265 = {
    '4K_HDR': 6500,
    '4K': 5000,
    '1080p': 2200,
    '720p': 1200,
    'SD': 800,
    'default': 500
}

HARMONY_BITRATE_TARGETS = {
    '4K_HDR': 6500,
    '4K': 5000,
    '1080p': 2200,
    '720p': 1500,
    'SD': 800,
    'default': 500
}

MIN_BITRATE_SAFETY = {
    '4K_HDR': 5000,
    '4K': 4000,
    '1080p': 1800,
    '720p': 1200,
    'SD': 600,
    'default': 400
}

# --- FIN PARAMÈTRES DE DÉBIT ---

# --- Reprise ---
# Un encodage s'écrit dans un fichier .part.mkv, renommé seulement s'il réussit.
# Une sortie finale présente est donc complète : elle est ignorée à la relance.
PART_SUFFIX = '.part.mkv'
MIN_FILE_SIZE_FOR_SUCCESS_MB = 10

def probe_streams(source):
    """Flux ffprobe d'un fichier, liste vide s'il est illisible."""
    try:
        command = ['ffprobe', '-v', 'error', '-show_entries',
                   'stream=codec_type,codec_name,profile,width,height,channels:stream_tags=language'
                   ':stream_disposition=default', '-of', 'json', source]
        return json.loads(subprocess.run(command, capture_output=True, check=True, text=True).stdout)['streams']
    except Exception:
        return []

def converted_streams(streams):
    """Flux tels qu'ils seront après conversion des pistes sans perte en EAC3 (5.1 au plus)."""
    return [{**s, 'codec_name': 'eac3', 'profile': None, 'channels': min(s.get('channels') or 2, 6)}
            if s.get('codec_type') == 'audio' and is_lossless(s) else s for s in streams]

def output_name(filename, source=None, convert_audio=False):
    """Nom de la release produite (règles de release_name.py). `source` : fichier à analyser."""
    audio = resolution = None
    streams = probe_streams(source) if source else []
    if streams:
        if convert_audio and any(s.get('codec_type') == 'audio' and is_lossless(s) for s in streams):
            streams = converted_streams(streams)
            filename = re.sub(r'\.Atmos(?=[.\-])', '', filename, flags=re.IGNORECASE)  # perdu à la conversion
        audio = main_audio_tag(streams)
        video = next((s for s in streams if s.get('codec_type') == 'video'), {})
        resolution = resolution_label(video.get('width'), video.get('height'))
    return release_name(filename, audio, resolution, ten_bit=True,
                        hdr10plus=bool(streams) and has_hdr10plus(source))

def convert_lossless_audio(source, target):
    """
    Écrit les pistes audio dans `target` : sans perte converties en EAC3, les autres copiées.
    Retourne False s'il n'y a rien à convertir.
    """
    sounds = [s for s in probe_streams(source) if s.get('codec_type') == 'audio']
    if not any(is_lossless(s) for s in sounds):
        return False
    command = ['ffmpeg', '-y', '-i', source, '-map', '0:a', '-map_chapters', '-1', '-c:a', 'copy']
    for index, stream in enumerate(sounds):
        if not is_lossless(stream):
            continue
        channels = stream.get('channels') or 2
        command += [f'-c:a:{index}', 'eac3', f'-b:a:{index}', '640k' if channels > 2 else '224k',
                    f'-ar:a:{index}', '48000', f'-ac:a:{index}', str(min(channels, 6)),
                    f'-metadata:s:a:{index}', 'title=']  # l'ancien titre annonçait l'ancien codec
    subprocess.run(command + [target], check=True)
    return True

def list_files(path):
    """Liste les fichiers à examiner : un fichier seul ou un dossier (récursif)."""
    if os.path.isfile(path):
        return [os.path.abspath(path)]
    return sorted(os.path.join(root, f) for root, _, files in os.walk(path) for f in files)

# --- FFmpeg/ffprobe ---

def check_dovi_tool():
    """Vérifie si dovi_tool est disponible."""
    try:
        subprocess.run(['dovi_tool', '--help'], capture_output=True, check=True)
        return True
    except:
        return False

DOVI_TOOL_AVAILABLE = check_dovi_tool()

def has_hdr10plus(input_path):
    """Vrai si les premières images portent des métadonnées HDR10+ (SMPTE 2094-40)."""
    command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-read_intervals', '%+#5',
               '-show_frames', '-show_entries', 'frame=side_data_list', '-of', 'json', input_path]
    result = subprocess.run(command, capture_output=True, check=True, text=True)
    return any('2094' in str(side.get('side_data_type', ''))
               for frame in json.loads(result.stdout).get('frames', [])
               for side in frame.get('side_data_list', []))

def extract_hdr10plus(input_path, json_path):
    """Extrait les métadonnées HDR10+ sans écrire la vidéo brute sur le disque."""
    ffmpeg = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', input_path, '-map', '0:v:0', '-c', 'copy',
                               '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'], stdout=subprocess.PIPE)
    tool = subprocess.run(['hdr10plus_tool', 'extract', '-o', json_path, '-'], stdin=ffmpeg.stdout)
    ffmpeg.stdout.close()
    if ffmpeg.wait() != 0 or tool.returncode != 0 or not os.path.isfile(json_path):
        raise Exception("Extraction des métadonnées HDR10+ impossible")

def inject_hdr10plus(video, json_path, target):
    """Réinjecte les métadonnées HDR10+ dans le flux HEVC encodé."""
    result = subprocess.run(['hdr10plus_tool', 'inject', '-i', video, '-j', json_path, '-o', target])
    if result.returncode != 0 or not os.path.isfile(target):
        raise Exception("Réinjection des métadonnées HDR10+ impossible")

def get_video_bitrate(input_path):
    try:
        command = [
            'ffprobe',
            '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=bit_rate',
            '-of', 'json',
            input_path
        ]

        result = subprocess.run(command, capture_output=True, check=True, text=True)
        data = json.loads(result.stdout)

        if 'streams' in data and data['streams'] and 'bit_rate' in data['streams'][0]:
            bit_rate_bps = int(data['streams'][0]['bit_rate'])
            return bit_rate_bps // 1000

        command_global = [
            'ffprobe',
            '-v', 'error',
            '-show_entries', 'format=bit_rate',
            '-of', 'json',
            input_path
        ]
        result_global = subprocess.run(command_global, capture_output=True, check=True, text=True)
        data_global = json.loads(result_global.stdout)
        if 'format' in data_global and 'bit_rate' in data_global['format']:
             return int(data_global['format']['bit_rate']) // 1000

        return None
    except Exception:
        return None

def get_video_codec(input_path):
    """Codec réel de la piste vidéo ('h264', 'hevc', 'mpeg4'...), None si illisible."""
    try:
        command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                   '-show_entries', 'stream=codec_name', '-of', 'json', input_path]
        result = subprocess.run(command, capture_output=True, check=True, text=True)
        return json.loads(result.stdout)['streams'][0]['codec_name']
    except Exception:
        return None

def get_video_resolution(input_path):
    try:
        command = [
            'ffprobe',
            '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=width,height',
            '-of', 'json',
            input_path
        ]

        result = subprocess.run(command, capture_output=True, check=True, text=True)
        data = json.loads(result.stdout)

        if 'streams' in data and data['streams']:
            width = data['streams'][0]['width']
            height = data['streams'][0]['height']

            # La largeur prime : un film cinémascope 1920x800 reste du 1080p.
            # La hauteur couvre les formats étroits (1440x1080 en 4:3).
            if width >= 3200 or height >= 2000:
                return '4K', f"{width}x{height}"
            elif width >= 1800 or height >= 1000:
                return '1080p', f"{width}x{height}"
            elif width >= 1200 or height >= 700:
                return '720p', f"{width}x{height}"
            elif height >= 400 or width >= 640:
                return 'SD', f"{width}x{height}"

        return 'default', 'Inconnu'
    except Exception:
        return 'default', 'Inconnu'

def get_hdr_metadata(input_path):
    """Extrait les métadonnées HDR/DV de la vidéo source."""
    try:
        # Commande complète pour extraire toutes les infos HDR (y compris side_data)
        command = [
            'ffprobe', '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=color_transfer,color_primaries,color_space,color_range,codec_tag_string',
            '-of', 'json',
            input_path
        ]
        result = subprocess.run(command, capture_output=True, check=True, text=True)
        data = json.loads(result.stdout)

        # Détection DV via la sortie texte brute (plus fiable pour MKV)
        dv_check_cmd = [
            'ffprobe', '-v', 'quiet',
            '-select_streams', 'v:0',
            '-show_streams',
            input_path
        ]
        dv_result = subprocess.run(dv_check_cmd, capture_output=True, text=True)
        raw_output = dv_result.stdout.lower()

        if 'streams' in data and data['streams']:
            stream = data['streams'][0]
            hdr_info = {
                'color_transfer': stream.get('color_transfer', ''),
                'color_primaries': stream.get('color_primaries', ''),
                'color_space': stream.get('color_space', ''),
                'color_range': stream.get('color_range', 'tv'),
                'codec_tag': stream.get('codec_tag_string', ''),
            }

            # Détection HDR
            is_hdr = hdr_info['color_transfer'] in ['smpte2084', 'arib-std-b67']  # HDR10/HLG

            # Détection DV (via sortie texte brute)
            is_dv = False
            dv_profile = None

            if 'dovi configuration record' in raw_output or 'dolby vision' in raw_output:
                is_dv = True
                # Extraction du profil (cherche "profile: X" dans la sortie)
                if 'profile: 8' in raw_output or 'profile=8' in raw_output:
                    dv_profile = 8
                elif 'profile: 7' in raw_output or 'profile=7' in raw_output:
                    dv_profile = 7
                elif 'profile: 5' in raw_output or 'profile=5' in raw_output:
                    dv_profile = 5
                else:
                    dv_profile = 8  # Défaut le plus compatible

            hdr_info['dv_profile'] = dv_profile
            return hdr_info, is_hdr, is_dv

        return None, False, False
    except Exception as e:
        print(f"⚠️  Erreur lors de la détection HDR : {e}")
        return None, False, False

def validate_encoded_file(source_path, encoded_path):
    def get_info(path):
        cmd = [
            'ffprobe', '-v', 'error', '-show_entries',
            'format=duration:stream=codec_type', '-of', 'json', path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        return json.loads(res.stdout)

    try:
        src_info = get_info(source_path)
        enc_info = get_info(encoded_path)
        src_dur = float(src_info.get('format', {}).get('duration', 0))
        enc_dur = float(enc_info.get('format', {}).get('duration', 0))

        if src_dur > 0:
            diff = abs(src_dur - enc_dur)
            if diff > (src_dur * 0.01):
                return False, f"Durée incohérente (Source: {src_dur}s vs Enc: {enc_dur}s)"

        src_streams = [s['codec_type'] for s in src_info.get('streams', [])]
        enc_streams = [s['codec_type'] for s in enc_info.get('streams', [])]
        if get_video_codec(encoded_path) != 'hevc':
            return False, "Le fichier encodé n'a pas de flux vidéo HEVC"
        for kind in ('audio', 'subtitle'):
            if enc_streams.count(kind) < src_streams.count(kind):
                return False, f"Pistes {kind} manquantes dans le fichier encodé"

        return True, ""
    except Exception as e:
        return False, f"Erreur lors de la validation : {e}"

def build_ffmpeg_command(input_file, output_file, bitrate_kbps, hdr_metadata=None, extract_dv_rpu=False, force_audio_fr=False, uhd=False):
    maxrate_kbps = int(bitrate_kbps * 1.5)
    temp_video = output_file.replace('.mkv', '.temp.hevc')

    # --- LOGIQUE INTELLIGENTE 4K vs 1080p ---
    # On détecte si c'est de la 4K pour ajuster les réglages fins
    is_4k = bitrate_kbps >= 5000
    aq_mode = 2 if is_4k else 3  # Mode 2 plus stable pour UHD, Mode 3 top pour le grain 1080p

    # Paramètres x265 optimisés
    x265_params = (
        f"log-level=error:aq-mode={aq_mode}:strong-intra-smoothing=0:psy-rd=2.0:"
        f"psy-rdoq=1.0:bframes=8:rc-lookahead=60:vbv-maxrate={maxrate_kbps}:vbv-bufsize={maxrate_kbps*2}:"
        f"limit-sao=1:repeat-headers=1" # Options sécurisées pour tous
    )

    # 4K : preset medium sans retouche, 19 % plus léger que slow sans différence visible
    # et trois fois plus rapide (essai_reglages.py, réglage F_medium_crf22)
    if uhd:
        x265_params = "log-level=error:vbv-maxrate=130000:vbv-bufsize=130000:repeat-headers=1"

    # Ajout du flag HDR10 si métadonnées HDR présentes
    if hdr_metadata and hdr_metadata.get('color_transfer') == 'smpte2084':
        # hdr10-opt : moins de la moitié du débit sur Digger, ColorVideoVDP inchangé (1 extrait mesuré)
        x265_params += ":hdr10=1:hdr10-opt=1"
    elif not (hdr_metadata and hdr_metadata.get('color_transfer') == 'smpte2084'):
        # SDR : forcer BT.709 directement dans le bitstream x265
        cp = (hdr_metadata or {}).get('color_primaries', '')
        tr = (hdr_metadata or {}).get('color_transfer', '')
        cm = (hdr_metadata or {}).get('color_space', '')
        cp = cp if cp and cp != 'unspecified' else 'bt709'
        tr = tr if tr and tr != 'unspecified' else 'bt709'
        cm = cm if cm and cm != 'unspecified' else 'bt709'
        x265_params += f":colorprim={cp}:transfer={tr}:colormatrix={cm}"

    cmd = [
        'ffmpeg', '-y',
        '-i', input_file,
        '-c:v', 'libx265',
        '-preset', 'medium' if force_audio_fr or uhd else 'slow',
        '-crf', '19' if force_audio_fr else str(X265_CRF),
        '-x265-params', x265_params,
    ]

    # --- PRÉSERVATION DES COULEURS ---
    if hdr_metadata or extract_dv_rpu:
        mapping = {
            'color_primaries': '-color_primaries',
            'color_transfer': '-color_trc',
            'color_space': '-colorspace',
            'color_range': '-color_range'
        }
        for key, flag in mapping.items():
            if hdr_metadata.get(key):
                cmd.extend([flag, hdr_metadata[key]])
    else:
        # SDR : forcer BT.709 si les métadonnées couleur sont absentes ou "unspecified"
        color_primaries = hdr_metadata.get('color_primaries', '') if hdr_metadata else ''
        color_transfer  = hdr_metadata.get('color_transfer', '')  if hdr_metadata else ''
        color_space     = hdr_metadata.get('color_space', '')     if hdr_metadata else ''

        cmd.extend(['-color_primaries', color_primaries if color_primaries and color_primaries != 'unspecified' else 'bt709'])
        cmd.extend(['-color_trc',       color_transfer  if color_transfer  and color_transfer  != 'unspecified' else 'bt709'])
        cmd.extend(['-colorspace',      color_space     if color_space     and color_space     != 'unspecified' else 'bt709'])
        cmd.extend(['-color_range', 'tv'])

    # Toujours en 10 bits : moins de bandes dans les aplats, compression un peu meilleure
    cmd.extend(['-profile:v', 'main10', '-pix_fmt', 'yuv420p10le'])

    # Le fichier de sortie est un HEVC brut : pas d'audio possible, toujours -an
    cmd.extend(['-an', '-sn', '-dn'])

    cmd.extend([
        '-map_metadata', '-1',
        '-map_chapters', '-1',
        temp_video
    ])
    return cmd, temp_video

def sample_bitrate(command, sample_path, progress=None):
    """Débit vidéo (kb/s) d'extraits encodés avec la commande prévue, None si la source est trop courte."""
    command = list(command)
    if '-progress' in command:  # la barre de progression ne suit que l'encodage complet
        index = command.index('-progress')
        del command[index:index + 2]
    index = command.index('-i')
    source = command[index + 1]
    probe = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', source]
    duration = float(json.loads(subprocess.run(probe, capture_output=True, check=True, text=True).stdout)
                     ['format']['duration'])
    if duration < 120:
        return None

    size = 0
    for number, position in enumerate(SAMPLE_POSITIONS, 1):
        if progress:
            progress(f"test des extraits {number}/{len(SAMPLE_POSITIONS)}")
        sample = command[:index] + ['-ss', str(int(duration * position)), '-t', str(SAMPLE_SECONDS)] + command[index:]
        sample[-1] = sample_path
        subprocess.run(sample, check=True)
        size += os.path.getsize(sample_path)
        os.remove(sample_path)
    return int(size * 8 / (SAMPLE_SECONDS * len(SAMPLE_POSITIONS)) / 1000)

def adjust_crf(item, command, sample_path):
    """Baisse le CRF dans `command` si les extraits passent sous le seuil de la résolution.

    Un CRF choisi à la main est appliqué tel quel, sans test des extraits.
    """
    if item.get('crf_choisi'):
        command[command.index('-crf') + 1] = str(item['crf_choisi'])
        item['crf'] = item['crf_choisi']
        print(f"   -> CRF {item['crf']} choisi à la main")
        return
    resolution, _ = get_video_resolution(item['input'])
    minimum = SAMPLE_MIN_KBPS.get(resolution)
    if not minimum or item.get('force_audio_fr'):
        return
    progress = item.get('progress')
    try:
        kbps = sample_bitrate(command, sample_path, progress)
        if kbps is None:
            return
        index = command.index('-crf') + 1
        if kbps < minimum:
            print(f"   -> Extraits à {kbps} kb/s, sous {minimum} : CRF {X265_CRF_LOW}")
            command[index] = str(X265_CRF_LOW)
        else:
            print(f"   -> Extraits à {kbps} kb/s : CRF {command[index]} conservé")
        item['crf'] = int(command[index])
        item['sample_kbps'] = kbps  # mesuré avec le CRF par défaut
    except Exception as e:
        print(f"   ⚠️  Test des extraits impossible, CRF par défaut : {e}")
    finally:
        if progress:
            progress(None)

def encode_file(item):
    input_path = item['input']
    output_path = item['output']
    ffmpeg_command, temp_video = item['command']
    target_bitrate = item.get('target_bitrate', 0)
    is_dv = item.get('is_dv', False)

    print(f"\n🚀 Démarrage de l'encodage pour : {os.path.basename(input_path)}")
    for i, arg in enumerate(ffmpeg_command):
        if arg == '-b:v':
            print(f"   -> Débit cible : {ffmpeg_command[i+1]} | Maxrate : {ffmpeg_command[i+3]}")
            break
    print("   -> Encodage CPU x265 (libx265)")
    if item.get('is_hdr'):
        print("   -> ✨ HDR détecté : Métadonnées de couleur préservées")
    if is_dv:
        if DOVI_TOOL_AVAILABLE:
            print("   -> 🎬 Dolby Vision détecté : Extraction et réinjection des métadonnées DV")
        else:
            print("   -> ⚠️  Dolby Vision détecté : Encodage HDR10 uniquement (dovi_tool manquant)")

    # Fichiers temporaires
    rpu_file = temp_video.replace('.hevc', '.rpu.bin')
    temp_video_with_dv = temp_video.replace('.hevc', '.dv.hevc')
    temp_mp4 = output_path.replace('.mkv', '.temp.mp4')
    part_path = output_path[:-len('.mkv')] + PART_SUFFIX
    audio_file = temp_video.replace('.hevc', '.audio.mka')
    hdr10p_file = temp_video.replace('.hevc', '.hdr10p.json')
    temp_video_with_hdr10p = temp_video.replace('.hevc', '.hdr10p.hevc')
    sample_video = temp_video.replace('.hevc', '.sample.hevc')

    # Nettoyage
    temporaires = [temp_video, rpu_file, temp_video_with_dv, temp_mp4, audio_file,
                   hdr10p_file, temp_video_with_hdr10p, sample_video]
    for path in [part_path] + temporaires:
        if os.path.exists(path):
            os.remove(path)

    try:
        # Avant l'encodage : mieux vaut échouer tout de suite que perdre le HDR10+ après des heures
        is_hdr10p = item.get('is_hdr') and has_hdr10plus(input_path)
        if is_hdr10p:
            if not shutil.which('hdr10plus_tool'):
                raise Exception("Source HDR10+ mais hdr10plus_tool n'est pas installé")
            print("📦 Extraction des métadonnées HDR10+...")
            extract_hdr10plus(input_path, hdr10p_file)

        adjust_crf(item, ffmpeg_command, sample_video)

        # ÉTAPE 0 : Extraction RPU DV (si DV détecté et dovi_tool disponible)
        if is_dv and DOVI_TOOL_AVAILABLE:
            print("📦 Extraction des métadonnées Dolby Vision...")
            # Extraction du stream vidéo brut
            extract_cmd = [
                'ffmpeg', '-y', '-i', input_path,
                '-c:v', 'copy', '-an', '-sn', '-dn',
                '-f', 'hevc', '-bsf:v', 'hevc_mp4toannexb',
                temp_video.replace('.hevc', '.source.hevc')
            ]
            subprocess.run(extract_cmd, check=True, capture_output=True)

            # Extraction RPU avec dovi_tool
            dovi_extract_cmd = [
                'dovi_tool', 'extract-rpu',
                temp_video.replace('.hevc', '.source.hevc'),
                '-o', rpu_file
            ]
            result = subprocess.run(dovi_extract_cmd, capture_output=True, text=True)
            if result.returncode != 0:
                print(f"   ⚠️  Extraction RPU échouée, encodage HDR10 uniquement")
                is_dv = False  # Fallback HDR10
            else:
                print(f"   ✅ RPU extrait : {os.path.getsize(rpu_file)} bytes")

            # Nettoyage fichier source
            os.remove(temp_video.replace('.hevc', '.source.hevc'))

        # ÉTAPE 1 : Encodage vidéo avec FFmpeg
        print("🎥 Encodage du flux vidéo (CPU x265)...")
        subprocess.run(ffmpeg_command, check=True)

        # ÉTAPE 1.5 : Réinjection RPU DV (si extrait)
        final_video = temp_video
        if is_dv and DOVI_TOOL_AVAILABLE and os.path.exists(rpu_file):
            print("💉 Réinjection des métadonnées Dolby Vision...")
            dovi_inject_cmd = [
                'dovi_tool', 'inject-rpu',
                '-i', temp_video,
                '--rpu-in', rpu_file,
                '-o', temp_video_with_dv
            ]
            result = subprocess.run(dovi_inject_cmd, capture_output=True, text=True)
            if result.returncode == 0:
                print("   ✅ DV réinjecté avec succès")
                final_video = temp_video_with_dv
                os.remove(temp_video)  # Nettoyage version sans DV
            else:
                print(f"   ⚠️  Réinjection échouée : {result.stderr[:200]}")

        if is_hdr10p:
            print("💉 Réinjection des métadonnées HDR10+...")
            inject_hdr10plus(final_video, hdr10p_file, temp_video_with_hdr10p)
            os.remove(final_video)
            final_video = temp_video_with_hdr10p

        # ÉTAPE 2 : Fusion avec mkvmerge (utilise directement le HEVC pour préserver DV)
        print("🔗 Fusion avec les pistes originales (mkvmerge)...")

        mkvmerge_cmd = ['mkvmerge', '-o', part_path, final_video]
        if item.get('force_audio_fr'):
            # TID 1 = piste audio dans l'AVI source (TID 0 = vidéo)
            mkvmerge_cmd += ['--language', '1:fre']
        if (item.get('convert_audio') and not item.get('force_audio_fr')
                and convert_lossless_audio(input_path, audio_file)):
            print("🔊 Pistes sans perte converties en EAC3")
            # Audio converti, puis sous-titres et chapitres de l'original
            mkvmerge_cmd += [audio_file, '--no-video', '--no-audio', input_path]
        else:
            mkvmerge_cmd += ['--no-video', input_path]
        # mkvmerge : 0 = succès, 1 = avertissements (fichier produit), 2 = erreur
        mux = subprocess.run(mkvmerge_cmd)
        if mux.returncode == 1:
            print("   ⚠️  mkvmerge a signalé des avertissements, fichier conservé")
        elif mux.returncode != 0:
            raise Exception(f"mkvmerge a échoué (code {mux.returncode})")

        # ÉTAPE 3 : Validation
        if os.path.getsize(part_path) < MIN_FILE_SIZE_FOR_SUCCESS_MB * 1024 * 1024:
             raise Exception(f"Fichier final trop petit (< {MIN_FILE_SIZE_FOR_SUCCESS_MB}MB).")
        if is_hdr10p and not has_hdr10plus(part_path):
            raise Exception("Le HDR10+ de la source est absent de la sortie")
        os.replace(part_path, output_path)

        print(f"✅ Succès : {os.path.basename(output_path)}")

        # Nettoyage des fichiers temporaires
        for path in temporaires:
            if os.path.exists(path):
                os.remove(path)

        return True

    except Exception as e:
        print(f"❌ ERREUR : {e}")
        # En cas d'erreur, on nettoie tout
        for path in [part_path] + temporaires:
            if os.path.exists(path):
                os.remove(path)
        return False

def cleanup_and_rename_files(files_to_clean, top_level_directory, delete_reduced_instead=False, is_dry_run=False):
    if is_dry_run:
        print("\n\n⚠️ --- DÉMARRAGE DU NETTOYAGE (MODE SIMULATION/DRY-RUN) --- ⚠️")
        log_prefix = "[DRY-RUN] "
    else:
        print("\n\n🧹 --- DÉMARRAGE DU NETTOYAGE ET DU RENOMMAGE FINAL (MODE RÉEL) --- 🧹")
        log_prefix = ""

    valid_items = []
    for item in sorted(files_to_clean, key=lambda x: extract_sxxexx_key(os.path.basename(x['input'])) or ""):
        is_valid, error_msg = validate_encoded_file(item['input'], item['output'])
        if is_valid:
            if item['mode'] == 'h265_compress':
                print(f"{log_prefix}🔄 [VALIDE] {os.path.basename(item['output'])} va remplacer {os.path.basename(item['input'])}")
            else:
                print(f"{log_prefix}🗑️ [VALIDE] {os.path.basename(item['input'])} sera supprimé (H265 conservé)")
            valid_items.append(item)
        else:
            print(f"{log_prefix}❌ [ÉCHEC] {os.path.basename(item['output'])} : {error_msg}")

    if not valid_items:
        print("\n🤷 Aucun fichier valide à traiter.")
        return

    # AJOUT DE LA VALIDATION
    if not is_dry_run:
        confirm = input(f"\n❓ Voulez-vous procéder au nettoyage de ces {len(valid_items)} fichiers ? (o/n) [o]: ").strip().lower()
        if confirm not in ['', 'o']:
            print("🛑 Opération annulée par l'utilisateur.")
            return

    for item in valid_items:
        if is_dry_run: continue
        try:
            if item['mode'] == 'h265_compress' and not delete_reduced_instead:
                os.replace(item['output'], item['input'])
                print(f"✅ Traité : {os.path.basename(item['input'])}")
            elif item['mode'] in ('h264_to_h265', 'h263_to_h265') and not delete_reduced_instead:
                os.remove(item['input'])
                print(f"✅ Traité : {os.path.basename(item['input'])}")
        except Exception as e:
            print(f"❌ Erreur sur {os.path.basename(item['input'])} : {e}")

def extract_sxxexx_key(filename):
    match = re.search(r'(S\d+E\d+)', filename, re.IGNORECASE)
    return match.group(1).upper() if match else None

def prepare_files_for_encoding(path, mode, reduction_percentage, convert_audio=False):
    all_files_to_process = []
    bitrate_summary = {}
    extension = '.avi' if mode == 'h263_to_h265' else '.mkv'
    sorted_files_with_path = [f for f in list_files(path)
                              if f.lower().endswith(extension) and not f.endswith(PART_SUFFIX)]

    for input_path in sorted_files_with_path:
        filename = os.path.basename(input_path)
        if mode == 'h263_to_h265':
            if not filename.lower().endswith('.avi'):
                continue
            initial_bitrate_kbps = get_video_bitrate(input_path)
            if initial_bitrate_kbps is None:
                continue
            resolution_tag, resolution_text = get_video_resolution(input_path)
            hdr_metadata, is_hdr, is_dv = get_hdr_metadata(input_path)
            display_tag = resolution_tag
            new_bitrate_kbps = min(initial_bitrate_kbps, PLAFONDS_H265.get(display_tag, 1200))
            output_filename = output_name(filename, input_path)
            output_path = os.path.join(os.path.dirname(input_path), output_filename)
            if os.path.exists(output_path) and os.path.getsize(output_path) > MIN_FILE_SIZE_FOR_SUCCESS_MB * 1024 * 1024:
                continue
            item = {
                'input': input_path, 'output': output_path,
                'command': build_ffmpeg_command(input_path, output_path, new_bitrate_kbps, hdr_metadata, is_dv and DOVI_TOOL_AVAILABLE, force_audio_fr=True),
                'mode': mode, 'resolution_tag': display_tag, 'resolution_text': resolution_text,
                'target_bitrate': new_bitrate_kbps, 'is_hdr': is_hdr, 'is_dv': is_dv,
                'force_audio_fr': True
            }
            all_files_to_process.append(item)
            if display_tag not in bitrate_summary:
                bitrate_summary[display_tag] = {'count': 0, 'resolution_text': resolution_text, 'target_bitrate': new_bitrate_kbps}
            bitrate_summary[display_tag]['count'] += 1
            continue

        if re.search(r'-REDUCED-|-HARMONY-', filename, re.IGNORECASE): continue
        codec = get_video_codec(input_path)
        if codec != {'h265_compress': 'hevc', 'h264_to_h265': 'h264'}[mode]: continue

        initial_bitrate_kbps = get_video_bitrate(input_path)
        if initial_bitrate_kbps is None: continue

        resolution_tag, resolution_text = get_video_resolution(input_path)

        # Détection HDR/DV
        hdr_metadata, is_hdr, is_dv = get_hdr_metadata(input_path)

        # Attribution du tag spécifique pour le débit et le résumé
        if resolution_tag == '4K' and (is_hdr or is_dv):
            display_tag = '4K_HDR'
        else:
            display_tag = resolution_tag

        new_bitrate_kbps = 0
        output_filename = ""

        if mode == 'h265_compress':
            if reduction_percentage is not None:
                new_bitrate_kbps = max(int(initial_bitrate_kbps * (100 - reduction_percentage) / 100), MIN_BITRATE_SAFETY.get(display_tag, 400))
                output_filename = filename.replace('.mkv', f'-REDUCED-{reduction_percentage}P-{new_bitrate_kbps}K.mkv')
            else:
                harmony_target = HARMONY_BITRATE_TARGETS.get(display_tag, 500)
                new_bitrate_kbps = harmony_target
                if initial_bitrate_kbps <= new_bitrate_kbps + 100: continue
                output_filename = filename.replace('.mkv', f'-REDUCED-HARMONY-{new_bitrate_kbps}K.mkv')

        elif mode == 'h264_to_h265':
             new_bitrate_kbps = min(initial_bitrate_kbps, PLAFONDS_H265.get(display_tag, 1200))
             output_filename = output_name(filename, input_path, convert_audio)

        if new_bitrate_kbps <= 500: continue
        output_path = os.path.join(os.path.dirname(input_path), output_filename)
        if os.path.exists(output_path) and os.path.getsize(output_path) > MIN_FILE_SIZE_FOR_SUCCESS_MB * 1024 * 1024: continue

        item = {
            'input': input_path, 'output': output_path,
            'command': build_ffmpeg_command(input_path, output_path, new_bitrate_kbps, hdr_metadata,
                                            is_dv and DOVI_TOOL_AVAILABLE, uhd=resolution_tag == '4K'),
            'mode': mode, 'resolution_tag': display_tag, 'resolution_text': resolution_text,
            'target_bitrate': new_bitrate_kbps, 'is_hdr': is_hdr, 'is_dv': is_dv,
            'convert_audio': convert_audio
        }
        all_files_to_process.append(item)
        if display_tag not in bitrate_summary:
            bitrate_summary[display_tag] = {'count': 0, 'resolution_text': resolution_text, 'target_bitrate': new_bitrate_kbps}
        bitrate_summary[display_tag]['count'] += 1

    return all_files_to_process, bitrate_summary

def ask_for_confirmation(files_to_process, bitrate_summary, mode, reduction_percentage):
    total_files = len(files_to_process)
    if total_files == 0: return False

    print("\n\n---------------------------------------------------------")
    print(f"🚨 CONFIRMATION D'ENCODAGE ({mode.upper()}) - V{len(bitrate_summary)} RESOLUTION(S) DÉTECTÉE(S) 🚨")
    print(f"Total de fichiers à encoder : {total_files}")
    print("---------------------------------------------------------")
    print("\n📦 RÉSUMÉ PAR CATÉGORIE DE RÉSOLUTION :")
    # Ajout de '4K_HDR' en tête de liste pour le résumé
    for tag in ['4K_HDR', '4K', '1080p', '720p', 'SD', 'default']:
        if tag in bitrate_summary:
            s = bitrate_summary[tag]
            print(f"  - **{tag}** ({s['resolution_text']}) : {s['count']} fichier(s) | Débit Cible : **{s['target_bitrate']} kb/s**")
    print("---------------------------------------------------------")
    return input("Voulez-vous lancer l'encodage avec ces paramètres ? (o/n) [o]: ").strip().lower() in ['', 'o']

def find_cleanup_pairs(path):
    """Associe chaque source à SA sortie : même dossier et nom attendu, jamais par seul SxxExx."""
    pairs = []
    for source in list_files(path):
        folder, filename = os.path.split(source)
        lower = filename.lower()
        if not lower.endswith(('.mkv', '.avi')) or lower.endswith(PART_SUFFIX):
            continue
        if re.search(r'-REDUCED-|-HARMONY-', filename, re.IGNORECASE):
            continue
        if lower.endswith('.avi'):
            mode = 'h263_to_h265'
            candidates = sorted({output_name(filename, source), output_name(filename, source, True)})
        else:
            codec = get_video_codec(source)
            if codec == 'h264':
                mode = 'h264_to_h265'
                candidates = sorted({output_name(filename, source), output_name(filename, source, True)})
            elif codec == 'hevc':
                mode = 'h265_compress'
                prefix = filename[:-len('.mkv')] + '-REDUCED-'
                candidates = sorted(f for f in os.listdir(folder)
                                    if f.startswith(prefix) and f.endswith('.mkv')
                                    and not f.endswith(PART_SUFFIX))
            else:
                continue
        outputs = [c for c in candidates if os.path.isfile(os.path.join(folder, c))]
        if len(outputs) == 1:
            pairs.append({'input': source, 'output': os.path.join(folder, outputs[0]), 'mode': mode})
        elif len(outputs) > 1:
            print(f"⚠️  Plusieurs sorties pour {filename}, ignoré : {', '.join(outputs)}")
    return pairs

def process_directory(directory_path, mode, reduction_percentage=None, delete_reduced=False, dry_run=False,
                      convert_audio=False):
    print(f"🔍 Début du scan : {directory_path} (Mode: {mode})")
    if mode == 'cleanup_only':
        cand = find_cleanup_pairs(directory_path)
        if cand: cleanup_and_rename_files(cand, directory_path, delete_reduced, dry_run)
        else: print("🤷 Aucun fichier à nettoyer.")
    else:
        files, summary = prepare_files_for_encoding(directory_path, mode, reduction_percentage, convert_audio)
        if ask_for_confirmation(files, summary, mode, reduction_percentage):
            results = [encode_file(item) for item in files]
            print(f"\n\n🎉 TERMINÉ : {sum(results)} réussi(s), {len(results) - sum(results)} échec(s).")
        elif not files:
            print("🤷 Aucun fichier à encoder.")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Script d'encodage x265 CPU (libx265, conforme YGG).", formatter_class=argparse.RawTextHelpFormatter)

    parser.add_argument("dossier", type=str, help="Chemin d'un fichier (film) ou d'un dossier à traiter (ex: /plex/Series/MaSerie/S01).")

    parser.add_argument("--mode", required=True, choices=['h264_to_h265', 'h265_compress', 'cleanup_only', 'h263_to_h265'],
                     help=("Mode d'opération :\n"
                         "   h264_to_h265 : Encode H.264 en H.265 avec un débit plafonné.\n"
                         "   h265_compress : Compresse des fichiers H265 existants (Harmonisation ou Réduction par %%).\n"
                         "   cleanup_only : Supprime/remplace les sources par les fichiers encodés.\n"
                         "   h263_to_h265 : Encode UNIQUEMENT les .avi (DivX/XviD) en H.265 MKV, tag audio forcé français."))

    parser.add_argument("--reduction", type=int, default=None,
                         help=("[MODE h265_compress UNIQUEMENT] Pourcentage de réduction à appliquer au DÉBIT BINAIRE source."))

    parser.add_argument("--delete-reduced", action="store_true",
                         help=("[MODE cleanup_only UNIQUEMENT] Supprime les fichiers nouveaux/réduits (au lieu des sources) en cas d'échec."))

    parser.add_argument("--dry-run", action="store_true",
                         help=("[MODE cleanup_only UNIQUEMENT] Simule les actions de suppression/renommage."))

    parser.add_argument("--convert-audio", action="store_true",
                        help=("Convertit les pistes sans perte (LPCM, DTS-HD MA, TrueHD, FLAC) en EAC3, "
                              "5.1 au plus. L'Atmos et le 7.1 sont perdus."))

    args = parser.parse_args()

    if args.mode == 'h265_compress' and args.reduction is not None and not (0 < args.reduction < 100):
        parser.error("L'argument --reduction doit être compris entre 1 et 99 en mode 'h265_compress' (si spécifié).")

    if not os.path.exists(args.dossier):
        parser.error(f"Chemin introuvable : {args.dossier}")
    process_directory(args.dossier, args.mode, args.reduction, args.delete_reduced, args.dry_run, args.convert_audio)
