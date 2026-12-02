"""Native draft consistency and non-destructive installer regression checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import capcut


class CapCutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'synced.mp4'
        self.source.write_bytes(b'test fixture media')
        self.probe = patch.object(capcut,'probe',return_value=(1920,1080,30,10))
        self.probe.start(); self.addCleanup(self.probe.stop)
        self.process = patch.object(capcut.subprocess,'run')
        self.mock_process = self.process.start(); self.addCleanup(self.process.stop)
        self.mock_process.return_value.returncode = 1  # Optional cover is unavailable in this fixture.
        self.mock_process.return_value.stdout = ''   # CapCut is closed for installer tests.

    def create(self, name='Test project'):
        return capcut.generate_project(self.source,[(1,3),(5,8)],name,
            output_root=self.root/'packages',target_root=self.root/'drafts')

    def test_editable_clips_manifest_paths_and_timeline_copies(self):
        folder, info = self.create()
        d=json.loads((folder/'draft_content.json').read_text())
        self.assertEqual(len(d['tracks']),1)
        self.assertEqual(d['tracks'][0]['type'],'video')
        segments=d['tracks'][0]['segments']
        self.assertEqual([s['source_timerange']['start'] for s in segments],[1_000_000,5_000_000])
        self.assertEqual([s['target_timerange']['start'] for s in segments],[0,2_000_000])
        self.assertEqual(d['duration'],5_000_000)
        ids={v['id'] for items in d['materials'].values() for v in items}
        for s in segments:
            self.assertIn(s['material_id'],ids)
            self.assertTrue(set(s['extra_material_refs']).issubset(ids))
            self.assertEqual(s['volume'],1)
        metadata=json.loads((folder/'draft_meta_info.json').read_text())
        imported=metadata['draft_materials'][0]['value'][0]
        for v in d['materials']['videos']:
            self.assertEqual(v['local_material_id'],imported['id'])
            self.assertEqual(v['path'],imported['file_Path'])
        self.assertEqual(d,json.loads((folder/f"Timelines/{d['id']}/draft_content.json").read_text()))
        self.assertEqual((folder/'Resources/synced.mp4').read_bytes(),self.source.read_bytes())
        self.assertFalse(Path(info['destination']).exists())

    def test_installer_preserves_existing_index_and_refuses_overwrite(self):
        folder,info=self.create()
        target=self.root/'drafts'; target.mkdir()
        index=target/'root_meta_info.json'
        old={'draft_ids':3,'all_draft_store':[{'draft_id':'existing','draft_name':'My work'}],'root_path':str(target)}
        index.write_text(json.dumps(old))
        capcut.install_project(folder,target)
        data=json.loads(index.read_text())
        self.assertEqual(data['all_draft_store'][1:],old['all_draft_store'])
        self.assertEqual(data['all_draft_store'][0]['draft_id'],info['draft_id'])
        backups=list(target.glob('root_meta_info.autocut-backup-*.json'))
        self.assertEqual(json.loads(backups[0].read_text()),old)
        with self.assertRaises(FileExistsError):capcut.install_project(folder,target)

    def test_invalid_ranges_and_existing_package_rejected(self):
        for ranges in [[(2,4),(3,5)],[(-1,2)],[(0,20)],[]]:
            with self.assertRaises(ValueError):capcut.frame_ranges(ranges,30,10)
        self.create()
        with self.assertRaises(FileExistsError):self.create()

    def test_registers_exact_pasted_package(self):
        folder, info = self.create()
        capcut.shutil.copytree(folder, Path(info['destination']))
        capcut.install_project(folder,self.root/'drafts')
        data=json.loads((self.root/'drafts/root_meta_info.json').read_text())
        self.assertEqual(len(data['all_draft_store']),1)

    def test_silence_detection_padding_and_no_speech(self):
        self.process.stop()
        with patch.object(capcut.subprocess,'run') as run:
            run.return_value.stderr='silence_start: 0\nsilence_end: 1\nsilence_start: 3\nsilence_end: 5\nsilence_start: 8\nsilence_end: 10'
            self.assertEqual(capcut.detect_ranges(self.source,10),[(.92,3.08),(4.92,8.08)])
            run.return_value.stderr='silence_start: 0\nsilence_end: 10'
            self.assertEqual(capcut.detect_ranges(self.source,10),[])


if __name__=='__main__':unittest.main()
