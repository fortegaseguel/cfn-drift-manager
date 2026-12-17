import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from cfn_drift import cli, settings
from cfn_drift.reporting import metadata
from cfn_drift.web_review import ReviewSession

class SettingsTests(unittest.TestCase):
    def test_directory_persisted_and_unlinked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"projects";root.mkdir()
            config=Path(tmp)/"config/settings.yaml"
            aws=Mock(profile="Dev",region="us-east-1")
            s=ReviewSession(aws,[],metadata("Dev","us-east-1","No audit yet"),tmp,cli,settings_path=config)
            s.dispatch("source-config",{"revision":s.revision,"root":str(root)})
            self.assertEqual(settings.load_directory(config),str(root))
            self.assertEqual(config.stat().st_mode & 0o777,0o600)
            s.dispatch("source-config",{"revision":s.revision,"root":""})
            self.assertIsNone(settings.load_directory(config))

    def test_missing_saved_directory_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            config=Path(tmp)/"settings.yaml"
            settings.save_directory(config,Path(tmp)/"missing")
            self.assertIsNone(settings.load_directory(config))
