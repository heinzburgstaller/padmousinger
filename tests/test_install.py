import os
import stat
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
    target, output = run_install_config(tmp_path, existing="old\n", answer="n\n")

    assert target.read_text(encoding="utf-8") == "old\n"
    assert "Overwrite" in output
    assert "Preserved existing" in output
    assert list(tmp_path.glob("*.bak.*")) == []


def test_different_config_is_preserved_on_eof(tmp_path):
    target, output = run_install_config(tmp_path, existing="old\n", answer="")

    assert target.read_text(encoding="utf-8") == "old\n"
    assert "Preserved existing" in output


def test_different_config_is_replaced_with_backup_after_confirmation(tmp_path):
    target, output = run_install_config(tmp_path, existing="old\n", answer="y\n")

    assert target.read_text(encoding="utf-8") == "new\n"
    assert "Overwrite" in output
    assert "-old" in output
    assert "+new" in output
    backups = list(tmp_path.glob("padmousinger.ini.bak.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "old\n"
    assert "previous version saved" in output


def test_ds4_rule_restricts_supported_ds4_hidraw_access():
    lines = [
        line.strip()
        for line in (ROOT / "61-padmousinger-ds4.rules")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.startswith("#")
    ]

    assert len(lines) == 4
    for product in ("05c4", "09cc"):
        assert any(
            'ATTRS{idVendor}=="054c"' in line
            and f'ATTRS{{idProduct}}=="{product}"' in line
            for line in lines
        )
        assert any(f'KERNELS=="*054C:{product.upper()}*"' in line for line in lines)
    for line in lines:
        assert line.startswith('ACTION!="remove", SUBSYSTEM=="hidraw"')
        assert 'TAG-="uaccess"' in line
        assert 'MODE="0600"' in line
        assert 'SUBSYSTEM=="input"' not in line


def test_install_ds4_udev_rule_stages_managed_rule(tmp_path):
    rules_dir = tmp_path / "udev" / "rules.d"
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"\ninstall_ds4_udev_rule "$2" "$3"',
            "bash",
            str(INSTALLER),
            str(ROOT),
            str(rules_dir),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stdout
    installed = rules_dir / "61-padmousinger-ds4.rules"
    assert installed.read_bytes() == (ROOT / installed.name).read_bytes()
    assert stat.S_IMODE(installed.stat().st_mode) == 0o644


def test_remove_ds4_udev_rule_removes_before_reloading(tmp_path):
    rules_dir = tmp_path / "rules.d"
    rules_dir.mkdir()
    managed_rule = rules_dir / "61-padmousinger-ds4.rules"
    managed_rule.write_text("managed rule\n", encoding="utf-8")
    log = tmp_path / "udevadm.log"
    mock_bin = tmp_path / "bin"
    mock_bin.mkdir()
    mock_udevadm = mock_bin / "udevadm"
    mock_udevadm.write_text(
        """#!/usr/bin/env bash
if [[ -e "$PADMOUSINGER_TEST_RULE" ]]; then
    status=present
else
    status=removed
fi
printf '%s:%s\\n' "$status" "$*" >> "$PADMOUSINGER_TEST_LOG"
""",
        encoding="utf-8",
    )
    mock_udevadm.chmod(0o755)

    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"\nremove_ds4_udev_rule "$2"',
            "bash",
            str(ROOT / "uninstall.sh"),
            str(rules_dir),
        ],
        env=os.environ
        | {
            "PATH": f"{mock_bin}:{os.environ['PATH']}",
            "PADMOUSINGER_TEST_LOG": str(log),
            "PADMOUSINGER_TEST_RULE": str(managed_rule),
        },
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stdout
    assert not managed_rule.exists()
    assert log.read_text(encoding="utf-8").splitlines() == [
        "removed:control --reload-rules",
        "removed:trigger --action=change --subsystem-match=hidraw --settle",
    ]


def test_install_reloads_and_settles_hidraw_rules():
    installer = INSTALLER.read_text(encoding="utf-8")

    assert "udevadm control --reload-rules" in installer
    assert (
        "udevadm trigger --action=change --subsystem-match=hidraw --settle" in installer
    )
