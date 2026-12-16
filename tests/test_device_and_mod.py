"""Mocked unit tests for DeviceController, ModManager, and StreamWorker safety invariants."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys
import types
import pytest

from openn3display.config import StreamConfig
from openn3display.device import DEVICE_LAUNCHER, DEVICE_SCRATCH, DeviceController, DeviceStatus
from openn3display.mod_manager import ModManager, PreflightResult
from openn3display.streamer import StreamWorker


def _cp(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["adb"], returncode=rc, stdout=stdout, stderr=stderr)


def test_stop_stock_ui_restores_on_rm_failure(monkeypatch):
    cfg = StreamConfig()
    dev = DeviceController(cfg)
    cmds: list[str] = []

    def fake_shell(cmd: str, timeout: float = 20.0):
        cmds.append(cmd)
        if cmd == "getprop init.svc.dji_glasses":
            return _cp(0, "stopped\n")
        if cmd.startswith("rm -f "):
            return _cp(1, "", "Permission denied")
        return _cp(0, "")

    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    ok, msg = dev.stop_stock_ui()
    assert ok is False
    assert "stock UI restored" in msg
    assert "setprop dji.glasses_service 1" in cmds


@pytest.mark.parametrize(
    "mount_line,expected_ro",
    [
        ("/dev/block/mmcblk0p15 on /vendor type ext4 (ro,seclabel,relatime)", True),
        ("/dev/block/mmcblk0p15 /vendor ext4 ro,seclabel,relatime 0 0", True),
        ("/dev/block/mmcblk0p15 /vendor ext4 ro,relatime 0 0", True),
        ("/dev/block/mmcblk0p15 on /vendor type ext4 (rw,seclabel,relatime)", False),
        ("/dev/block/mmcblk0p15 /vendor ext4 rw,seclabel,relatime 0 0", False),
    ],
)
def test_vendor_ro_detection_variants(monkeypatch, mount_line: str, expected_ro: bool):
    dev = DeviceController(StreamConfig())
    monkeypatch.setattr(dev, "ping_host", lambda host=None: True)
    monkeypatch.setattr(
        dev,
        "shell",
        lambda cmd, timeout=15.0: _cp(0, f"PROP=1\nSVC=running\nMB=1\nLISTEN=0\nVMOUNT={mount_line}\n"),
    )
    st = dev.query_status()
    assert st.vendor_is_ro is expected_ro


def test_sync_launcher_creates_dir_and_pushes_lf(monkeypatch, tmp_path: Path):
    crlf_sh = tmp_path / "run_pcd_exp.sh"
    crlf_sh.write_bytes(b"#!/system/bin/sh\r\necho hi\r\n")
    want_hash = hashlib.sha256(b"#!/system/bin/sh\necho hi\n").hexdigest()

    dev = DeviceController(StreamConfig())
    monkeypatch.setattr("openn3display.device.bundled_launcher_sh", lambda: crlf_sh)

    shell_cmds: list[str] = []
    pushed_bytes: list[bytes] = []

    def fake_shell(cmd: str, timeout: float = 20.0):
        shell_cmds.append(cmd)
        if cmd.startswith("sha256sum "):
            return _cp(0, "")
        if cmd.startswith("chmod 755 "):
            return _cp(0, f"{want_hash}  {DEVICE_LAUNCHER}\n")
        return _cp(0, "")

    def fake_adb(*args: str, timeout: float = 20.0):
        if args and args[0] == "push":
            pushed_bytes.append(Path(args[1]).read_bytes())
        return _cp(0, "1 file pushed")

    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr(dev, "adb", fake_adb)

    ok, msg = dev.sync_launcher_script()
    assert ok is True, msg
    assert f"mkdir -p {DEVICE_SCRATCH}" in shell_cmds
    assert len(pushed_bytes) == 1
    assert b"\r\n" not in pushed_bytes[0]
    assert hashlib.sha256(pushed_bytes[0]).hexdigest() == want_hash


def test_mod_manager_remounts_ro_on_unexpected_exception(monkeypatch, tmp_path: Path):
    # Create fake OpenDJI tools/root/vendor_push.py
    tools_root = tmp_path / "tools" / "root"
    tools_root.mkdir(parents=True)
    (tools_root / "vendor_push.py").write_text("# stub\n", encoding="utf-8")

    cfg = StreamConfig(opendji_root=str(tmp_path))
    mgr = ModManager(cfg)

    fake_pf = PreflightResult(
        ok=True,
        status=DeviceStatus(adb_ok=True, vendor_is_ro=True),
        local_mod_md5="deadbeef",
        local_mod_bytes=123,
        backups_ok=True,
        backup_details="vendor.img=OK",
        warnings=[],
        blockers=[],
    )
    monkeypatch.setattr(mgr, "preflight", lambda require_battery_known=True: fake_pf)

    remount_cmds: list[str] = []
    monkeypatch.setattr(mgr.dev, "shell", lambda cmd, timeout=20.0: (remount_cmds.append(cmd), _cp(0))[1])
    monkeypatch.setattr(mgr.dev, "adb", lambda *args, timeout=20.0: _cp(0))

    fake_vp = types.ModuleType("vendor_push")
    fake_vp.rce_cmd = lambda *a, **kw: (0, "", "")

    def exploding_push(*a, **kw):
        raise RuntimeError("USB disconnect mid-push")

    fake_vp.push = exploding_push
    monkeypatch.setitem(sys.modules, "vendor_push", fake_vp)

    ok, msg = mgr.install_experimental_mod()
    assert ok is False
    assert "USB disconnect mid-push" in msg
    assert "mount -o remount,ro /vendor" in remount_cmds


def test_stream_worker_cleans_up_on_bad_csv_path(tmp_path: Path):
    # Passing a directory as csv_log_path triggers IsADirectoryError/PermissionError before socket/Popen
    cfg = StreamConfig(encoder_mode="testsrc2", csv_log_path=str(tmp_path), duration_sec=1.0)
    worker = StreamWorker(cfg, dry_run_enc=True)
    with pytest.raises(OSError):
        worker.run()
    assert worker._proc is None
    assert worker._sock is None


def test_enable_adb_session_already_active(monkeypatch):
    dev = DeviceController(StreamConfig())
    called_rce: list[str] = []
    monkeypatch.setattr(dev, "shell", lambda cmd, timeout=5.0: _cp(0, "uid=0(root) gid=0(root)\n"))
    monkeypatch.setattr(dev, "run_in_dji_services", lambda cmd, timeout=30.0: (called_rce.append(cmd), (0, ""))[1])
    ok, msg = dev.enable_adb_session()
    assert ok is True
    assert "already active" in msg
    assert called_rce == []


def test_enable_adb_session_cold_boot_triggers_and_polls(monkeypatch):
    dev = DeviceController(StreamConfig())
    calls = {"id": 0}
    rce_cmds: list[str] = []

    def fake_shell(cmd: str, timeout: float = 5.0):
        calls["id"] += 1
        # 1st call: not connected; 2nd call: still booting; 3rd call: uid=0 ready
        if calls["id"] < 3:
            return _cp(1, "", "error: no devices/emulators found")
        return _cp(0, "uid=0(root) gid=0(root)\n")

    def fake_rce(cmd: str, timeout: float = 20.0):
        rce_cmds.append(cmd)
        # Simulate expected USB disconnect (Errno 32) when sys.usb.config toggles through `none`
        raise RuntimeError("bulk IN 0x85: [Errno 32] Pipe error")

    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr(dev, "run_in_dji_services", fake_rce)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    ok, msg = dev.enable_adb_session(timeout_sec=5.0)
    assert ok is True
    assert "session-only" in msg
    assert len(rce_cmds) == 1
    assert "sys.usb.config none" in rce_cmds[0]


def test_ping_host_swallows_timeout(monkeypatch):
    dev = DeviceController(StreamConfig())

    def raise_timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="ping", timeout=5)

    monkeypatch.setattr(dev, "_run", raise_timeout)
    assert dev.ping_host() is False


def test_restore_stock_ui_surfaces_setprop_failure(monkeypatch):
    dev = DeviceController(StreamConfig())
    monkeypatch.setattr(dev, "shell", lambda cmd, timeout=20.0: _cp(1, "", "adb offline"))
    ok, msg = dev.restore_stock_ui(timeout_sec=1.0, stability_sec=0.0)
    assert ok is False
    assert "setprop dji.glasses_service 1 failed" in msg


def test_cli_stream_validates_config():
    from openn3display.cli import main as cli_main

    rc = cli_main(["stream", "--port", "99999", "--dry-run-enc"])
    assert rc == 2


def test_elf_validate_bundled_mod_ok():
    from openn3display.elf_validate import EM_AARCH64, validate_library
    from openn3display.paths import bundled_mod_so

    rep = validate_library(bundled_mod_so(), require_entry=True)
    assert rep.machine == EM_AARCH64
    assert rep.entry_found is True
    assert rep.size_bytes > 0


def test_elf_validate_rejects_bad_inputs():
    import struct
    from openn3display.elf_validate import ElfValidationError, validate_bytes

    with pytest.raises(ElfValidationError, match="not an ELF"):
        validate_bytes(b"not an elf" + b"\x00" * 64)

    # ELF64 LE x86_64 (machine=62) ET_DYN should be rejected
    bad_arch = struct.pack(
        "<16sHHIQQQIHHHHHH",
        b"\x7fELF\x02\x01\x01" + b"\x00" * 9,
        3,
        62,
        1,
        0,
        0,
        0,
        0,
        64,
        56,
        0,
        64,
        0,
        0,
    )
    with pytest.raises(ElfValidationError, match="AArch64"):
        validate_bytes(bad_arch)


def test_mod_manager_preflight_blocks_bad_elf_and_active_mapping(monkeypatch, tmp_path: Path):
    bad_so = tmp_path / "bad.so"
    bad_so.write_bytes(b"not an elf" * 16)

    mgr = ModManager(StreamConfig(backup_dir=str(tmp_path), opendji_root=str(tmp_path)))
    monkeypatch.setattr("openn3display.mod_manager.bundled_mod_so", lambda: bad_so)
    monkeypatch.setattr(
        mgr.dev,
        "query_status",
        lambda: DeviceStatus(
            adb_ok=True,
            glasses_service_prop="1",
            init_svc_state="running",
            mailbox_0x1c00=True,
            vendor_is_ro=True,
            battery_percent=80,
        ),
    )
    monkeypatch.setattr(mgr.dev, "find_mapped_pids", lambda _p: (True, ["5236:dji_glasses"], ""))

    pf = mgr.preflight()
    assert pf.ok is False
    assert any("ELF validation failed" in b for b in pf.blockers)
    assert any("currently mapped by 5236:dji_glasses" in b for b in pf.blockers)


def test_mod_manager_remove_refuses_when_mapped(monkeypatch):
    mgr = ModManager(StreamConfig())
    shell_calls: list[str] = []
    monkeypatch.setattr(mgr.dev, "find_mapped_pids", lambda _p: (True, ["5236:odji_pcd"], ""))
    monkeypatch.setattr(mgr.dev, "shell", lambda cmd, timeout=20.0: (shell_calls.append(cmd), _cp(0))[1])

    ok, msg = mgr.remove_experimental_mod()
    assert ok is False
    assert "EBUSY" in msg
    assert shell_calls == []


def test_mod_manager_fails_closed_when_mapping_check_errors(monkeypatch, tmp_path: Path):
    mgr = ModManager(StreamConfig(backup_dir=str(tmp_path), opendji_root=str(tmp_path)))
    monkeypatch.setattr(mgr.dev, "find_mapped_pids", lambda _p: (False, [], "adb offline"))

    ok, msg = mgr.remove_experimental_mod()
    assert ok is False
    assert "could not verify active mappings" in msg


def test_config_rejects_nan_and_inf_durations():
    for bad in (float("nan"), float("inf"), -float("inf")):
        with pytest.raises(ValueError, match="finite"):
            StreamConfig(duration_sec=bad).validate()
        with pytest.raises(ValueError, match="finite"):
            StreamConfig(listen_timeout_sec=bad).validate()


def test_split_aus_bounds_junk_without_aud():
    from openn3display.streamer import AUD, split_aus

    buf = bytearray(b"junk" * 10000)
    assert split_aus(buf, flush=False) == []
    assert len(buf) == len(AUD) - 1
    assert split_aus(buf, flush=True) == []
    assert len(buf) == 0


def test_install_blocks_unknown_battery_by_default(monkeypatch, tmp_path: Path):
    mgr = ModManager(StreamConfig(backup_dir=str(tmp_path), opendji_root=str(tmp_path)))
    monkeypatch.setattr(
        mgr.dev,
        "query_status",
        lambda: DeviceStatus(
            adb_ok=True,
            glasses_service_prop="1",
            init_svc_state="running",
            mailbox_0x1c00=True,
            vendor_is_ro=True,
            battery_percent=None,
        ),
    )
    monkeypatch.setattr(mgr.dev, "find_mapped_pids", lambda _p: (True, [], ""))
    ok, msg = mgr.install_experimental_mod()
    assert ok is False
    assert "Battery %" in msg


def test_mod_manager_skips_push_when_already_installed_same_md5(monkeypatch):
    mgr = ModManager(StreamConfig())
    fake_pf = PreflightResult(
        ok=True,
        status=DeviceStatus(adb_ok=True, vendor_is_ro=True, exp_mod_md5="abc123"),
        local_mod_md5="abc123",
        local_mod_bytes=29304,
        backups_ok=True,
        backup_details="vendor.img=OK",
        warnings=[],
        blockers=[],
    )
    monkeypatch.setattr(mgr, "preflight", lambda require_battery_known=True: fake_pf)
    monkeypatch.setattr(mgr.dev, "sync_launcher_script", lambda: (True, "Synced"))

    ok, msg = mgr.install_experimental_mod()
    assert ok is True
    assert "skipped /vendor write" in msg


def test_mod_manager_refuses_overwrite_when_different_md5_without_force(monkeypatch):
    mgr = ModManager(StreamConfig())
    fake_pf = PreflightResult(
        ok=True,
        status=DeviceStatus(adb_ok=True, vendor_is_ro=True, exp_mod_md5="oldmd5"),
        local_mod_md5="newmd5",
        local_mod_bytes=29304,
        backups_ok=True,
        backup_details="vendor.img=OK",
        warnings=[],
        blockers=[],
    )
    monkeypatch.setattr(mgr, "preflight", lambda require_battery_known=True: fake_pf)

    ok, msg = mgr.install_experimental_mod(force=False)
    assert ok is False
    assert "already exists with a different MD5" in msg


def test_validate_executable_accepts_prebuilt_video0_rx_and_rejects_junk():
    from openn3display.elf_validate import ElfValidationError, validate_executable, validate_executable_bytes
    from openn3display.paths import bundled_video0_rx

    rep = validate_executable(bundled_video0_rx())
    assert rep.machine == 183
    assert rep.size_bytes > 4096

    with pytest.raises(ElfValidationError):
        validate_executable_bytes(b"not an elf binary" * 8)


def test_sync_video0_binary_rejects_manifest_sha_mismatch(monkeypatch, tmp_path):
    from openn3display import device as device_mod
    from openn3display.paths import bundled_video0_rx

    fake_bin = tmp_path / "n3_video0_rx"
    fake_bin.write_bytes(bundled_video0_rx().read_bytes())
    (tmp_path / "SHA256SUMS.txt").write_text("0" * 64 + "  n3_video0_rx\n", encoding="utf-8")

    monkeypatch.setattr(device_mod, "bundled_video0_rx", lambda: fake_bin)
    dev = DeviceController(StreamConfig())
    ok, msg = dev.sync_video0_binary()
    assert ok is False
    assert "manifest SHA-256 mismatch" in msg


def test_stop_video0_receiver_verifies_exit_after_sigkill(monkeypatch):
    dev = DeviceController(StreamConfig())
    calls: list[str] = []

    def fake_shell(cmd: str, timeout: float = 15.0):
        calls.append(cmd)
        if "pgrep -x n3_video0_rx" in cmd:
            return subprocess.CompletedProcess(["adb"], 0, "1234\n", "")
        return subprocess.CompletedProcess(["adb"], 0, "", "")

    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr("openn3display.device.time.sleep", lambda _s: None)
    # Advance monotonic clock fast so both 2s deadlines expire quickly
    t = [0.0]

    def fast_mono():
        t[0] += 0.7
        return t[0]

    monkeypatch.setattr("openn3display.device.time.monotonic", fast_mono)
    assert dev._stop_video0_receiver() is False
    assert any("pkill -9 -x n3_video0_rx" in c for c in calls)


def test_start_receiver_video0_detects_early_process_exit(monkeypatch):
    cfg = StreamConfig(receiver_backend="video0", auto_enable_adb=False, listen_timeout_sec=20.0)
    dev = DeviceController(cfg)
    monkeypatch.setattr(dev, "sync_video0_binary", lambda: (True, "ok"))
    monkeypatch.setattr(dev, "stop_stock_ui", lambda: (True, "stopped"))
    monkeypatch.setattr(dev, "_stop_video0_receiver", lambda: True)
    restored = []
    monkeypatch.setattr(dev, "restore_stock_ui", lambda stability_sec=0.0: (restored.append(True) or True, "up"))

    def fake_shell(cmd: str, timeout: float = 15.0):
        if "nohup" in cmd:
            return subprocess.CompletedProcess(["adb"], 0, "", "")
        if "/proc/net/tcp" in cmd:
            return subprocess.CompletedProcess(["adb"], 1, "", "")
        if "pgrep -x n3_video0_rx" in cmd:
            return subprocess.CompletedProcess(["adb"], 1, "", "")
        if "tail -n 20" in cmd:
            return subprocess.CompletedProcess(["adb"], 0, "vdec open failed", "")
        return subprocess.CompletedProcess(["adb"], 0, "", "")

    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr("openn3display.device.time.sleep", lambda _s: None)
    t = [0.0]

    def fast_mono():
        t[0] += 1.0
        return t[0]

    monkeypatch.setattr("openn3display.device.time.monotonic", fast_mono)
    ok, msg = dev.start_receiver()
    assert ok is False
    assert "exited before LISTEN" in msg
    assert "vdec open failed" in msg
    assert restored == [True]


def test_persistent_root_install_check_and_uninstall(monkeypatch, tmp_path):
    cfg = StreamConfig(auto_enable_adb=False)
    dev = DeviceController(cfg)
    armed_state = {"armed": False}
    dji_cmds: list[str] = []

    def fake_adb(*args: str, timeout: float = 15.0):
        return subprocess.CompletedProcess(["adb", *args], 0, "", "")

    def fake_shell(cmd: str, timeout: float = 15.0):
        if "ro.product.device" in cmd:
            return subprocess.CompletedProcess(["adb"], 0, "DEV=e3t_zv300\nFW1=01.00.0900\n", "")
        if "cat /data/local/tmp/odji/pchk" in cmd:
            txt = "ARMED\n" if armed_state["armed"] else "NO\n"
            return subprocess.CompletedProcess(["adb"], 0, txt, "")
        if "tail -n 3 /data/local/tmp/odji/persist.log" in cmd:
            return subprocess.CompletedProcess(["adb"], 0, "persist_ran_boot_225\n", "")
        return subprocess.CompletedProcess(["adb"], 0, "", "")

    def fake_dji(cmd: str, timeout: float = 15.0):
        dji_cmds.append(cmd)
        if "UP_INFO_BLK_UP_TEST_SAVED_CMD" in cmd and "cp " in cmd:
            armed_state["armed"] = True
        if "rm -f" in cmd:
            armed_state["armed"] = False
        return 0, ""

    monkeypatch.setattr(dev, "adb", fake_adb)
    monkeypatch.setattr(dev, "shell", fake_shell)
    monkeypatch.setattr(dev, "run_in_dji_services", fake_dji)
    monkeypatch.setattr(dev, "backup_persistent_root_state", lambda backup_root=None: tmp_path / "bkp")

    ok_i, msg_i = dev.install_persistent_root()
    assert ok_i is True
    assert "zero /vendor writes" in msg_i

    armed, detail = dev.check_persistent_root()
    assert armed is True
    assert "ARMED" in detail

    ok_u, msg_u = dev.uninstall_persistent_root()
    assert ok_u is True
    assert "100% stock" in msg_u
    armed2, _ = dev.check_persistent_root()
    assert armed2 is False


def test_read_telemetry_parses_battery_voltage_and_soc_temp(monkeypatch):
    dev = DeviceController(StreamConfig())
    out = (
        "BAT=12-09 18:33:28.246 1036 1036 I DUSS7F : cur_vol:8314,soc_warning:0,capacity:96,bat_charge:2\n"
        "TEMP=64333 62333 65100 63250 62000\n"
    )
    monkeypatch.setattr(dev, "shell", lambda _cmd, timeout=3.0: subprocess.CompletedProcess(["adb"], 0, out, ""))
    tel = dev.read_telemetry()
    assert tel.battery_percent == 96
    assert tel.battery_mv == 8314
    assert tel.soc_temp_c == pytest.approx(65.1, abs=0.05)



# --- MI_04 WinUSB: PID-agnostic detection + silent wdi-simple install ---------

import openn3display.device as device_mod  # noqa: E402

_REPO = Path(__file__).resolve().parents[1]
_WDI = _REPO / "host" / "tools" / "wdi-simple.exe"


@pytest.mark.parametrize(
    "out, state, pid",
    [
        ("DISCONNECTED", "disconnected", ""),
        ("", "disconnected", ""),
        (r"FOUND|USB\VID_2CA3&PID_0021&MI_04\7&1A&0&0004|WinUSB|Microsoft|OK", "ok", "0021"),
        (r"FOUND|USB\VID_2CA3&PID_0020&MI_04\7&1A&0&0004||(Standard)|Error", "needs_driver", "0020"),
        (r"FOUND|USB\VID_2CA3&PID_00AB&MI_04\x|usbccgp||OK", "needs_driver", "00ab"),
    ],
)
def test_parse_mi04_probe_is_pid_agnostic(out, state, pid):
    got_state, got_pid, _svc, _detail = DeviceController._parse_mi04_probe(out)
    assert (got_state, got_pid) == (state, pid)


def test_wdi_simple_params_name_dest_and_pid_validation():
    params = DeviceController._wdi_simple_params("0021", r"C:\Temp\x y")
    assert "--vid 0x2CA3 --pid 0x0021 --iid 4 --type 0" in params
    assert '--name "DJI Goggles N3 (MI_04)"' in params
    assert r'--dest "C:\Temp\x y"' in params
    for bad in ("", "21", "00211", "00g1", '0020" --type 2'):
        with pytest.raises(ValueError):
            DeviceController._wdi_simple_params(bad, "C:\\t")


def test_bundled_wdi_simple_sha_matches_pins():
    assert _WDI.is_file()
    got = hashlib.sha256(_WDI.read_bytes()).hexdigest()
    assert got == device_mod.WDI_SIMPLE_SHA256
    sums = (_REPO / "host" / "tools" / "SHA256SUMS.txt").read_text()
    assert f"{got}  wdi-simple.exe" in sums
    assert got.upper() in (_REPO / "build_exe.ps1").read_text()


def _patch_install(monkeypatch, dev, wdi_result, wdi_path="C:\\wdi-simple.exe"):
    zadig_calls: list[int] = []
    monkeypatch.setattr(dev, "_detect_mi04", lambda: ("needs_driver", "0021", "", "x"))
    monkeypatch.setattr(device_mod, "find_wdi_simple", lambda: wdi_path)
    seen: dict[str, str] = {}

    def fake_wdi(exe, pid):
        seen["pid"] = pid
        return wdi_result

    monkeypatch.setattr(dev, "_run_wdi_simple", fake_wdi)
    monkeypatch.setattr(
        dev, "launch_mi04_driver_installer", lambda: (zadig_calls.append(1), (True, "zadig"))[1]
    )
    return zadig_calls, seen


def test_install_mi04_winusb_silent_success_skips_zadig(monkeypatch):
    dev = DeviceController(StreamConfig())
    zadig, seen = _patch_install(monkeypatch, dev, (True, "WinUSB installed", False))
    assert dev.install_mi04_winusb() == (True, "WinUSB installed")
    assert seen["pid"] == "0021" and zadig == []


def test_install_mi04_winusb_uac_declined_does_not_fall_back(monkeypatch):
    dev = DeviceController(StreamConfig())
    zadig, _ = _patch_install(monkeypatch, dev, (False, "declined", True))
    ok, msg = dev.install_mi04_winusb()
    assert (ok, msg) == (False, "declined") and zadig == []


def test_install_mi04_winusb_failure_or_missing_falls_back_to_zadig(monkeypatch):
    dev = DeviceController(StreamConfig())
    zadig, _ = _patch_install(monkeypatch, dev, (False, "WDI_ERROR_IO", False))
    assert dev.install_mi04_winusb() == (True, "zadig") and zadig == [1]

    dev2 = DeviceController(StreamConfig())
    zadig2, _ = _patch_install(monkeypatch, dev2, (True, "unused", False), wdi_path="")
    assert dev2.install_mi04_winusb() == (True, "zadig") and zadig2 == [1]
    assert dev2.install_mi04_winusb(allow_zadig_fallback=False)[0] is False


def test_install_mi04_winusb_already_ok_or_disconnected(monkeypatch):
    dev = DeviceController(StreamConfig())
    monkeypatch.setattr(dev, "_detect_mi04", lambda: ("ok", "0020", "WinUSB", "ready"))
    assert dev.install_mi04_winusb() == (True, "Already configured: ready")
    monkeypatch.setattr(dev, "_detect_mi04", lambda: ("disconnected", "", "", "unplugged"))
    assert dev.install_mi04_winusb() == (False, "unplugged")


@pytest.mark.skipif(sys.platform != "win32", reason="runs the bundled Windows binary")
def test_bundled_wdi_simple_runs_on_windows():
    r = subprocess.run([str(_WDI), "--help"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
    for flag in ("--vid", "--pid", "--iid", "--type", "--name", "--dest"):
        assert flag in r.stdout
