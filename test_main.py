import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import main


class SandboxEngineTests(unittest.TestCase):
    def test_copy_full_directory_preserves_file(self):
        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as target_dir:
            source = Path(source_dir)
            target = Path(target_dir) / "App"
            (source / "nested").mkdir()
            (source / "nested" / "config.txt").write_text("test", encoding="utf-8")

            errors = main.copy_full_directory(source, target)

            self.assertEqual(errors, [])
            self.assertEqual((target / "nested" / "config.txt").read_text(encoding="utf-8"), "test")

    def test_copy_can_be_cancelled(self):
        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as target_dir:
            source = Path(source_dir)
            (source / "file.txt").write_text("test", encoding="utf-8")
            cancel = threading.Event()
            cancel.set()

            with self.assertRaises(main.CopyCancelled):
                main.copy_full_directory(source, Path(target_dir) / "App", cancel_event=cancel)

    def test_copy_skips_size_error_without_aborting_account_creation(self):
        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as target_dir:
            source = Path(source_dir)
            source_file = source / "locked-at-size-check.txt"
            source_file.write_text("test", encoding="utf-8")
            target = Path(target_dir) / "App"
            original_stat = Path.stat
            failed = False

            def stat_with_one_failure(path, *args, **kwargs):
                nonlocal failed
                if path == source_file and not failed:
                    failed = True
                    raise PermissionError("test access denied")
                return original_stat(path, *args, **kwargs)

            with mock.patch.object(Path, "stat", stat_with_one_failure):
                errors = main.copy_full_directory(source, target)

            self.assertTrue(any("could not read file size" in error for error in errors))
            self.assertEqual((target / source_file.name).read_text(encoding="utf-8"), "test")

    def test_virtual_profile_creates_isolated_folders(self):
        with tempfile.TemporaryDirectory() as profile_dir:
            profile = Path(profile_dir)
            env = main.build_virtual_profile(profile)

            self.assertEqual(env["__SBX_ROOT"], str(profile))
            self.assertEqual(env["APPDATA"], str(profile / "AppData" / "Roaming"))
            self.assertTrue((profile / "AppData" / "Local").is_dir())

    def test_sandboxie_box_names_are_valid_and_account_specific(self):
        executable = Path("C:/Program Files/Example/app.exe")

        first = main.sandboxie_box_name(executable, 1)
        second = main.sandboxie_box_name(executable, 2)

        self.assertRegex(first, r"^[A-Za-z0-9]{1,32}$")
        self.assertNotEqual(first, second)

    def test_sandboxie_border_color_preserves_requested_rgb_appearance(self):
        self.assertEqual(
            main.sandboxie_border_setting("#00AEEF"),
            "#EFAE00,all,6,192,in,6",
        )

    def test_sandboxie_command_targets_the_account_box(self):
        command = main.build_sandboxie_command(
            Path("C:/Sandboxie/Start.exe"),
            "MAB123A1",
            Path("C:/Sandboxes/App/Account/App.exe"),
            ["--profile", "C:/Sandboxes/App/Account/Profile"],
        )

        self.assertEqual(command[1:4], [
            "/box:MAB123A1",
            "/wait",
            str(Path("C:/Sandboxes/App/Account/App.exe")),
        ])
        self.assertEqual(
            command[-2:],
            ["--profile", "C:/Sandboxes/App/Account/Profile"],
        )

    def test_sandboxie_box_is_configured_once_when_missing(self):
        with tempfile.TemporaryDirectory() as install_dir, tempfile.TemporaryDirectory() as root:
            start_exe = Path(install_dir) / "Start.exe"
            sbie_ini = Path(install_dir) / "SbieIni.exe"
            start_exe.touch()
            sbie_ini.touch()
            box_root = Path(root) / "SandboxieData"

            def successful_command(args, **kwargs):
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

            with mock.patch.object(main.subprocess, "run", side_effect=successful_command) as run:
                main.ensure_sandboxie_box(
                    start_exe, "MAB123A1", box_root, "Sandbox Account 1"
                )

            self.assertTrue(box_root.is_dir())
            self.assertEqual(run.call_count, 8)
            self.assertEqual(
                run.call_args_list[4].args[0],
                [str(sbie_ini), "set", "MAB123A1", "BoxAlias", "Sandbox Account 1"],
            )
            self.assertEqual(run.call_args_list[-1].args[0], [str(start_exe), "/reload"])

    def test_sandboxie_launcher_targets_cloned_executable(self):
        with tempfile.TemporaryDirectory() as sandbox_dir:
            launcher = main.write_sandboxie_launcher(
                Path(sandbox_dir), "MAB123A1", "Sandbox Account 1", "Example.exe", True
            )
            content = launcher.read_text(encoding="utf-8")

            self.assertIn("/box:MAB123A1 /wait", content)
            self.assertIn('set MAB123A1 BoxAlias "Sandbox Account 1"', content)
            self.assertIn(
                "set MAB123A1 BorderColor #EFAE00,all,6,192,in,6",
                content,
            )
            self.assertIn(r"%~dp0App\Example.exe", content)
            self.assertIn(r"%~dp0VirtualFS\ChromiumData", content)
            self.assertIn(r"%~dp0SandboxieData", content)

    def test_windows_arguments_preserve_quoted_paths(self):
        parsed = main.split_launch_arguments(
            '--profile "C:\\Users\\Me\\App Data" --private'
        )

        self.assertEqual(parsed, ["--profile", "C:\\Users\\Me\\App Data", "--private"])


if __name__ == "__main__":
    unittest.main()
