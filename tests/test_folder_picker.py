import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cfn_drift import folder_picker
from cfn_drift.review import ReviewError


class FolderPickerTests(unittest.TestCase):
    def test_linux_native_command_preserves_path_as_argument(self):
        path = Path("/tmp/a folder; harmless")
        with patch.object(folder_picker.sys, "platform", "linux"), \
                patch.dict(os.environ, {"DISPLAY": ":1"}, clear=True), \
                patch.object(folder_picker.shutil, "which", side_effect=lambda name: "/usr/bin/zenity" if name == "zenity" else None):
            args = folder_picker.command(path, "es")
        self.assertEqual(args[0], "/usr/bin/zenity")
        self.assertIn("--directory", args)
        self.assertIn("--filename=" + str(path) + os.sep, args)

    def test_headless_manual_fallback(self):
        with patch.object(folder_picker.sys, "platform", "linux"), patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ReviewError, "No graphical desktop"):
                folder_picker.command(Path.home())

    def test_completed_selection_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = Mock(returncode=0)
            process.poll.return_value = 0
            process.communicate.return_value = (tmp + "\n", "")
            with patch.object(folder_picker, "command", return_value=["fake"]), \
                    patch.object(folder_picker.subprocess, "Popen", return_value=process) as popen:
                picker = folder_picker.FolderPicker(tmp)
                self.assertEqual(picker.poll(), {"running": False, "path": str(Path(tmp).resolve())})
                self.assertNotIn("shell", popen.call_args.kwargs)
                process.returncode = 1
                process.communicate.return_value = ("", "")
                self.assertEqual(picker.poll(), {"running": False, "cancelled": True})

    def test_running_dialog_does_not_block(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(folder_picker, "command", return_value=["fake"]), \
                patch.object(folder_picker.subprocess, "Popen", return_value=process):
            picker = folder_picker.FolderPicker()
            self.assertEqual(picker.poll(), {"running": True})
            process.communicate.assert_not_called()
            picker.close()
            process.terminate.assert_called_once()
