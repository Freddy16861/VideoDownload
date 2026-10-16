import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from app.services import download_manager as dm

class OrphanCleanupTests(unittest.TestCase):
    def tree(self,root,name='orbit-transcode-orphan'):
        folder=root/name;folder.mkdir();media=folder/'input.media';media.write_bytes(b'fixture')
        old=time.time()-7200
        os.utime(media,(old,old));os.utime(folder,(old,old));return folder

    def test_crashed_transcode_removed_but_active_and_unrelated_preserved(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(dm,'TEMP_DIR',Path(temp)),patch.object(dm,'_cache',{}),patch.object(dm,'_last_access',{}),patch.object(dm,'_storage_reservations',{}):
            root=Path(temp);orphan=self.tree(root);active=self.tree(root,'orbit-transcode-active');unrelated=self.tree(root,'user-data')
            dm._storage_reservations[active.name]=100
            dm.purge_expired_temp_files(max_age_seconds=1,max_dir_size_mb=0)
            self.assertFalse(orphan.exists());self.assertTrue((active/'input.media').exists());self.assertTrue(unrelated.exists())

    def test_recent_transcode_is_not_removed_before_ownership_is_registered(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(dm,'TEMP_DIR',Path(temp)),patch.object(dm,'_cache',{}),patch.object(dm,'_last_access',{}):
            folder=Path(temp)/'orbit-transcode-new';folder.mkdir();(folder/'input.media').write_bytes(b'new')
            dm.purge_expired_temp_files(max_age_seconds=600,max_dir_size_mb=0)
            self.assertTrue(folder.exists())

    def test_linked_tree_is_not_recursively_followed(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(dm,'TEMP_DIR',Path(temp)):
            folder=self.tree(Path(temp));original=Path.is_symlink
            with patch.object(Path,'is_symlink',lambda path: path.name=='input.media' or original(path)):
                self.assertIsNone(dm._owned_transcode_tree(folder))
            self.assertTrue((folder/'input.media').exists())
