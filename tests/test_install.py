import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install.sh"


def test_service_keeps_user_data_inaccessible_to_daemon():
    service = (ROOT / "padmousinger.service").read_text(encoding="utf-8")
    settings = [
        line.strip()
        for line in service.splitlines()
        if not line.lstrip().startswith("#")
    ]

    assert "ProtectHome=true" in settings


def test_install_runtime_stages_package_and_working_launcher(tmp_path):
    runtime_dir = tmp_path / "lib" / "padmousinger"
    launcher = tmp_path / "bin" / "padmousinger.py"
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"\ninstall_runtime "$2" "$3" "$4"',
            "bash",
            str(INSTALLER),
            str(ROOT),
            str(runtime_dir),
            str(launcher),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stdout
    assert launcher.is_symlink()
    assert launcher.resolve() == runtime_dir / "padmousinger.py"
    assert {path.name for path in (runtime_dir / "padmousinger").glob("*.py")} == {
        path.name for path in (ROOT / "padmousinger").glob("*.py")
    }

    help_result = subprocess.run(
        [sys.executable, str(launcher), "--help"],
        cwd=tmp_path,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=5,
        check=False,
    )
    assert help_result.returncode == 0, help_result.stdout
    assert "usage:" in help_result.stdout


def run_install_config(tmp_path, existing, replacement="new\n", answer=""):
    source = tmp_path / "project.ini"
    target = tmp_path / "padmousinger.ini"
    source.write_text(replacement, encoding="utf-8")
    if existing is not None:
        target.write_text(existing, encoding="utf-8")

    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"\ninstall_config "$2" "$3"',
            "bash",
            str(INSTALLER),
            str(source),
            str(target),
        ],
        input=answer,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stdout
    return target, result.stdout


def test_installs_config_when_none_exists(tmp_path):
    target, output = run_install_config(tmp_path, existing=None)

    assert target.read_text(encoding="utf-8") == "new\n"
    assert "Installed" in output


def test_identical_config_is_left_unchanged_without_prompt(tmp_path):
    target, output = run_install_config(
        tmp_path, existing="same\n", replacement="same\n"
    )

    assert target.read_text(encoding="utf-8") == "same\n"
    assert "Configuration unchanged" in output
    assert "Overwrite" not in output


def test_different_config_is_preserved_when_user_declines(tmp_path):
    target, output = run_install_config(
        tmp_path, existing="old\n", answer="n\n"
    )

    assert target.read_text(encoding="utf-8") == "old\n"
    assert "Overwrite" in output
    assert "Preserved existing" in output
    assert list(tmp_path.glob("*.bak.*")) == []


def test_different_config_is_preserved_on_eof(tmp_path):
    target, output = run_install_config(tmp_path, existing="old\n", answer="")

    assert target.read_text(encoding="utf-8") == "old\n"
    assert "Preserved existing" in output


def test_different_config_is_replaced_with_backup_after_confirmation(tmp_path):
    target, output = run_install_config(
        tmp_path, existing="old\n", answer="y\n"
    )

    assert target.read_text(encoding="utf-8") == "new\n"
    assert "Overwrite" in output
    assert "-old" in output
    assert "+new" in output
    backups = list(tmp_path.glob("padmousinger.ini.bak.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "old\n"
    assert "previous version saved" in output
