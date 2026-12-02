"""Create a CapCut 9.3 editable draft from synced footage; no final encode.

python editor/capcut.py export footage/video-synced.mp4
python editor/capcut.py install capcut_projects/AutoCut-name
"""
import argparse
import copy
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid

import render

HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = None   # default: the video's own build/capcut/ (see default_output_root)


def default_output_root(video):
    """videos/<folder>/build/edit/recording.mp4 -> videos/<folder>/build/capcut."""
    video = Path(video).resolve()
    for parent in video.parents:
        if (parent / "raw").is_dir() or (parent / "exports").is_dir():
            return parent / "build" / "capcut"
    return video.parent / "capcut"


def draft_root():
    return Path(os.environ["LOCALAPPDATA"]) / "CapCut/User Data/Projects/com.lveditor.draft"


def uid():
    return str(uuid.uuid4()).upper()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def probe(video):
    result = subprocess.run([render.find_ffprobe(), "-v", "error", "-show_streams",
                             "-show_format", "-of", "json", str(video)], capture_output=True, check=True)
    data = json.loads(result.stdout)
    stream = next(s for s in data['streams'] if s['codec_type'] == 'video')
    if not any(s['codec_type'] == 'audio' for s in data['streams']):
        raise ValueError("The synced video must contain the main audio.")
    num, den = stream['r_frame_rate'].split('/')
    return stream['width'], stream['height'], float(num)/float(den), float(data['format']['duration'])


def detect_ranges(video, duration, threshold=-35, min_pause=.5, padding=.08):
    """Keep sounds and short pauses, removing only sustained quiet intervals."""
    if not (-60 <= threshold <= -15 and .2 <= min_pause <= 3 and 0 <= padding <= .5):
        raise ValueError("Use threshold -60..-15 dB, pause .2..3s, padding 0...5s.")
    result = subprocess.run([render.find_ffmpeg(), "-hide_banner", "-nostdin", "-i", str(video),
        "-vn", "-af", f"apad=whole_dur={duration},silencedetect=n={threshold}dB:d={min_pause}",
        "-t", str(duration), "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    cuts, start = [], None
    for kind, value in re.findall(r"silence_(start|end):\s*([\d.]+)", result.stderr):
        value = min(duration, max(0, float(value)))
        if kind == 'start':
            start = value
        elif start is not None:
            cuts.append((start, value)); start = None
    if start is not None:
        cuts.append((start, duration))
    ranges, cursor = [], 0.0
    for start, end in cuts:
        # Keep breathing room next to speech, but not at the outside of the recording.
        left = min(duration, start + padding) if start > 0 else 0
        right = max(0, end - padding) if end < duration else duration
        if right <= left:
            continue
        if left > cursor:
            ranges.append((cursor, left))
        cursor = max(cursor, right)
    if cursor < duration:
        ranges.append((cursor, duration))
    return ranges


def frame_ranges(ranges, fps, duration):
    out, last = [], 0
    for start, end in ranges:
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= duration + .05):
            raise ValueError("Cut range falls outside the video.")
        a, b = round(start*fps), min(round(end*fps), math.floor(duration*fps + .01))
        if a < last:
            raise ValueError("Cut ranges must be sorted and non-overlapping.")
        if b > a:
            out.append((round(a*1_000_000/fps), round(b*1_000_000/fps)))
            last = b
    if not out:
        raise ValueError("No audio sections were kept. Lower the silence threshold or check the recording.")
    return out


def generate_project(video, ranges=None, name=None, output_root=OUTPUT_ROOT, target_root=None,
                     threshold=-35, min_pause=.5, padding=.08):
    video = Path(video).resolve()
    output_root = output_root or default_output_root(video)
    width, height, fps, duration = probe(video)
    if ranges is None:
        ranges = detect_ranges(video, duration, threshold, min_pause, padding)
    ranges = frame_ranges(ranges, fps, duration)
    name = name or ("AutoCut-" + video.stem.removesuffix('-synced') + time.strftime('-%Y%m%d-%H%M%S'))
    if not re.fullmatch(r"[^<>:\"/\\|?*\x00-\x1f]{1,100}", name) or name.endswith((' ', '.')) or name in ('.', '..'):
        raise ValueError("Use a plain project name without path separators or Windows reserved characters.")
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
        raise ValueError("That project name is reserved by Windows.")
    output_root, target_root = Path(output_root).resolve(), Path(target_root or draft_root()).resolve()
    folder, destination = output_root / name, target_root / name
    if folder.exists() or destination.exists():
        raise FileExistsError("That project folder already exists. Choose a new name.")
    output_root.mkdir(parents=True, exist_ok=True)
    base = json.loads((HERE / 'capcut_base.json').read_text(encoding='utf-8'))
    draft, project_id, timeline_id, local_id = base['draft'], uid(), uid(), uid()
    now = time.time_ns() // 1000
    media_path = (destination / 'Resources' / 'synced.mp4').as_posix()
    total = sum(e-s for s,e in ranges)
    draft.update(id=timeline_id, name=name, duration=total, fps=fps,
                 canvas_config={'ratio':'original','width':width,'height':height,'background':None})
    track = {'id':uid(),'type':'video','flag':0,'attribute':0,'name':'Synced video',
             'is_default_name':False,'segments':[]}
    cursor = 0
    for start,end in ranges:
        material = copy.deepcopy(base['video'])
        material.update(id=uid(),path=media_path,local_material_id=local_id,material_name='synced.mp4',
                        duration=round(duration*1_000_000),width=width,height=height,has_audio=True)
        draft['materials']['videos'].append(material)
        segment = copy.deepcopy(base['segment'])
        segment.update(id=uid(), material_id=material['id'], extra_material_refs=[],
            source_timerange={'start':start,'duration':end-start},
            target_timerange={'start':cursor,'duration':end-start})
        for kind, values in base['extras'].items():
            for value in values:
                extra = copy.deepcopy(value); extra['id'] = uid()
                draft['materials'][kind].append(extra)
                segment['extra_material_refs'].append(extra['id'])
        track['segments'].append(segment)
        cursor += end-start
    draft['tracks'] = [track]
    imported = {'id':local_id,'file_Path':media_path,'extra_info':'synced.mp4','metetype':'video',
                'duration':round(duration*1_000_000),'width':width,'height':height,'type':0,
                'create_time':now//1_000_000,'import_time':now//1_000_000,'import_time_ms':now,
                'roughcut_time_range':{'start':0,'duration':round(duration*1_000_000)},
                'sub_time_range':{'start':-1,'duration':-1},'item_source':1,'enter_from':0,
                'md5':'','ai_group_type':'','material_color_tag':''}
    meta = {'draft_id':project_id,'draft_name':name,'draft_fold_path':destination.as_posix(),
            'draft_root_path':target_root.as_posix(),'draft_cover':'draft_cover.jpg',
            'draft_is_invisible':False,'draft_is_cloud_temp_draft':False,'draft_need_rename_folder':False,
            'draft_new_version':'','draft_type':'','cloud_draft_cover':False,'cloud_draft_sync':False,
            'draft_materials':[{'type':t,'value':[imported] if t==0 else []} for t in [0,1,2,3,6,7,8,18]],
            'draft_materials_copied_info':[],'draft_segment_extra_info':[],
            'draft_timeline_materials_size_':video.stat().st_size,
            'tm_draft_create':now,'tm_draft_modified':now,'tm_draft_removed':0,'tm_duration':total}
    manifest = {'name':name,'capcut_version':'9.3.0','draft_id':project_id,'destination':str(destination),
                'source_duration_seconds':duration,'edited_duration_seconds':total/1_000_000,
                'clip_count':len(ranges),'kept_ranges_seconds':[[s/1_000_000,e/1_000_000] for s,e in ranges],
                'silence_threshold_db':threshold,'minimum_pause_seconds':min_pause,'padding_seconds':padding}
    sync_file = video.with_suffix('.sync.json')
    if sync_file.exists(): manifest['sync'] = json.loads(sync_file.read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='.building-',dir=output_root) as temp:
        staging = Path(temp) / name
        (staging / 'Resources').mkdir(parents=True)
        shutil.copy2(video, staging / 'Resources/synced.mp4')
        write_json(staging/'draft_content.json', draft)
        write_json(staging/'draft_meta_info.json', meta)
        write_json(staging/f'Timelines/{timeline_id}/draft_content.json', draft)
        write_json(staging/'Timelines/project.json', {'id':uid(),'version':0,'create_time':now,'update_time':now,
            'main_timeline_id':timeline_id,'config':{'color_space':-1,'mixed_track_mode_on':False,
            'render_index_track_mode_on':False,'use_float_render':False},
            'timelines':[{'id':timeline_id,'name':'Timeline 01','create_time':now,'update_time':now,'is_marked_delete':False}]})
        write_json(staging/'timeline_layout.json', {'dockItems':[{'dockIndex':0,'ratio':1,
            'timelineIds':[timeline_id],'timelineNames':['Timeline 01']}],'layoutOrientation':1})
        write_json(staging/'draft_virtual_store.json', {'draft_materials':[], 'draft_virtual_store':[
            {'type':0,'value':[]},{'type':1,'value':[{'child_id':local_id,'parent_id':''}]},{'type':2,'value':[]}]})
        write_json(staging/'draft_agency_config.json', {'is_auto_agency_enabled':False,'is_auto_agency_popup':False,
            'is_single_agency_mode':False,'marterials':None,'use_converter':False,'video_resolution':720})
        write_json(staging/'autocut_manifest.json', manifest)
        (staging/'draft_settings').write_text(f'[General]\ndraft_create_time={now//1_000_000}\ndraft_last_edit_time={now//1_000_000}\nreal_edit_seconds=0\nreal_edit_keys=0\n')
        cover = subprocess.run([render.find_ffmpeg(),'-y','-v','error','-ss',str(ranges[0][0]/1_000_000),
            '-i',str(video),'-frames:v','1','-vf','scale=480:-2',str(staging/'draft_cover.jpg')],capture_output=True)
        if cover.returncode: meta['draft_cover']=''; write_json(staging/'draft_meta_info.json',meta)
        (staging/'READ ME.txt').write_text(
            f'CAPCUT EDITABLE AUTO-CUT PROJECT\n\n{len(ranges)} clips / {total/1_000_000:.2f} seconds\n'
            f'Copy this entire folder, keeping its name, to:\n{target_root}\n\n'
            'Close and reopen CapCut. Open the project from its home screen (not Media Import).\n'
            'If it is not listed, run the adjacent Install in CapCut command with CapCut closed.\n'
            'The package includes its synced video. Keep Resources inside the project.\n'
            'Cut edges remain editable; extend them to restore footage.\n'
            'Generated for CapCut 9.3.0. Native draft compatibility is version-dependent.\n',encoding='utf-8')
        os.replace(staging, folder)
    launcher = output_root / (name + ' - Install in CapCut.cmd')
    launcher.write_text('@echo off\r\npython "' + str(HERE/'capcut.py') + '" install "' + str(folder) + '"\r\npause\r\n',encoding='utf-8')
    return folder, manifest


def install_project(folder, target_root=None):
    """Explicit opt-in installer. Adds one new draft; backs up the home index."""
    folder = Path(folder).resolve()
    meta = json.loads((folder/'draft_meta_info.json').read_text(encoding='utf-8'))
    root = Path(target_root or draft_root()).resolve()
    destination = root / folder.name
    if Path(meta['draft_fold_path']).resolve() != destination:
        raise ValueError('This package targets a different CapCut folder. Regenerate it with --target-root.')
    if os.name == 'nt':
        tasks = subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,check=True)
        if any(row and row[0].lower() == 'capcut.exe' for row in csv.reader(tasks.stdout.splitlines())):
            raise RuntimeError('Close CapCut before installing, then run this command again.')
    index = root/'root_meta_info.json'
    data = json.loads(index.read_text(encoding='utf-8')) if index.exists() else {'all_draft_store':[],'draft_ids':0,'root_path':root.as_posix()}
    if not isinstance(data.get('all_draft_store'),list): raise ValueError('Unrecognized CapCut home index format.')
    if any(item.get('draft_id') == meta['draft_id'] for item in data['all_draft_store']):
        raise FileExistsError('This draft is already registered.')
    if destination.exists():
        # Support the user having pasted this exact package already.
        for relative in ['draft_content.json','draft_meta_info.json','autocut_manifest.json','Resources/synced.mp4']:
            if not (destination/relative).is_file() or file_hash(folder/relative) != file_hash(destination/relative):
                raise FileExistsError('A different project already uses this folder name; nothing was changed.')
    else:
        root.mkdir(parents=True,exist_ok=True)
        shutil.copytree(folder,destination)
    entry = {k:v for k,v in meta.items() if k not in ['draft_materials','draft_materials_copied_info','draft_segment_extra_info']}
    entry.update(draft_cover=(destination/'draft_cover.jpg').as_posix(),draft_json_file=(destination/'draft_content.json').as_posix(),
                 draft_timeline_materials_size=meta['draft_timeline_materials_size_'],streaming_edit_draft_ready=True)
    data['all_draft_store'].insert(0,entry)
    if index.exists(): shutil.copy2(index,root/('root_meta_info.autocut-backup-'+str(time.time_ns())+'.json'))
    pending = root/('root_meta_info.'+uuid.uuid4().hex+'.tmp')
    write_json(pending,data); os.replace(pending,index)
    return destination


def file_hash(path):
    with open(path,'rb') as handle:
        return hashlib.file_digest(handle,'sha256').digest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    export = commands.add_parser('export')
    export.add_argument('video',help='Video already synchronized with the main mic audio')
    export.add_argument('--name'); export.add_argument('--output-root',default=None,help="default: the video's build/capcut/")
    export.add_argument('--target-root'); export.add_argument('--threshold',type=float,default=-35)
    export.add_argument('--min-pause',type=float,default=.5); export.add_argument('--padding',type=float,default=.08)
    install = commands.add_parser('install'); install.add_argument('folder')
    args = parser.parse_args()
    try:
        if args.command == 'install': print('Installed:',install_project(args.folder)); return
        folder, info = generate_project(args.video,name=args.name,output_root=args.output_root,target_root=args.target_root,
            threshold=args.threshold,min_pause=args.min_pause,padding=args.padding)
        print(f"Created {info['clip_count']} editable clips / {info['edited_duration_seconds']:.2f}s\n{folder}\nCopy folder to: {Path(info['destination']).parent}")
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as exc:
        parser.exit(1,f'CapCut export failed: {exc}\n')


if __name__ == '__main__': main()
