import json

import pytest

from core import roku_account as account

DAY = 86400
DEVICE = "abcdef0123456789"
OTHER = "fedcba9876543210"


def checkin(tmp_path, device_id=DEVICE, now=0.0, address="10.0.0.5", lookup=None):
    return account.record_checkin(device_id, {"model": "4800X", "build": "20260101.000000"}, address, tmp_path, now=now, lookup=lookup)


def test_settings_default_to_open_access_and_validate_changes(tmp_path):
    assert account.load_settings(tmp_path) == {"subscription_mode": False, "trial_days": 999999, "guide_url": ""}

    saved = account.save_settings({"trial_days": " 30 ", "subscription_mode": True}, tmp_path)

    assert saved["trial_days"] == 30 and saved["subscription_mode"] is True
    assert account.save_settings({"guide_url": "http://epg.example/guide.xml"}, tmp_path)["trial_days"] == 30
    for bad in ({"trial_days": 0}, {"trial_days": 1000000}, {"trial_days": True}, {"subscription_mode": "yes"}, {"guide_url": "file:///etc/passwd"}):
        with pytest.raises(ValueError):
            account.save_settings(bad, tmp_path)


def test_keys_normalize_and_support_revoke_release_delete(tmp_path):
    key = account.create_keys(1, "Living room", tmp_path)[0]
    compact = key.replace("-", "").lower()

    assert account.normalize_key(compact) == key
    assert account.normalize_key(compact[4:]) == key
    assert account.normalize_key("MCTV-0000-1111-OOOO") == ""
    assert account.mask_key(key) == f"MCTV-****-****-{key[-4:]}"
    with pytest.raises(ValueError):
        account.create_keys(51, data_dir=tmp_path)

    checkin(tmp_path)
    account.register_device(DEVICE, compact, tmp_path)
    assert account.update_key(key, "revoke", tmp_path)["revoked"] is True
    assert account.update_key(key, "restore", tmp_path)["revoked"] is False
    assert account.update_key(key, "release", tmp_path)["device"] == ""
    assert account.load_devices(tmp_path)[DEVICE]["key"] == ""
    assert account.update_key(key, "delete", tmp_path) is None
    with pytest.raises(KeyError):
        account.update_key(key, "revoke", tmp_path)


def test_register_binds_one_key_per_device(tmp_path):
    first, second = account.create_keys(2, data_dir=tmp_path)
    with pytest.raises(ValueError, match="checked in"):
        account.register_device(DEVICE, first, tmp_path)
    checkin(tmp_path)
    checkin(tmp_path, OTHER)

    account.register_device(DEVICE, first, tmp_path)
    with pytest.raises(ValueError, match="another Roku"):
        account.register_device(OTHER, first, tmp_path)
    account.register_device(DEVICE, second, tmp_path)

    keys = account.load_keys(tmp_path)
    assert keys[first]["device"] == "" and keys[second]["device"] == DEVICE
    account.update_key(second, "revoke", tmp_path)
    with pytest.raises(ValueError, match="turned off"):
        account.register_device(OTHER, second, tmp_path)


def test_device_status_covers_open_trial_expired_and_registered(tmp_path):
    device = checkin(tmp_path, now=0)
    settings = {"subscription_mode": False, "trial_days": 7, "guide_url": ""}

    def status(now, keys=None):
        return account.device_status(DEVICE, device, settings, keys or {}, now=now)

    assert status(30 * DAY)["status"] == "open" and status(30 * DAY)["can_play"] is True
    settings["subscription_mode"] = True
    assert status(2 * DAY)["trial_days_left"] == 5 and status(2 * DAY)["status"] == "trial"
    assert status(7 * DAY)["status"] == "expired" and status(7 * DAY)["can_play"] is False

    key = account.create_keys(1, data_dir=tmp_path)[0]
    account.register_device(DEVICE, key, tmp_path)
    device = account.load_devices(tmp_path)[DEVICE]
    registered = status(30 * DAY, account.load_keys(tmp_path))
    assert registered["status"] == "registered" and registered["key"].endswith(key[-4:]) and "****" in registered["key"]
    account.update_key(key, "revoke", tmp_path)
    assert status(30 * DAY, account.load_keys(tmp_path))["status"] == "expired"


def test_parse_device_info_reads_macs_and_rejects_entities():
    info = account.parse_device_info(
        b"<device-info><wifi-mac>aa:bb:cc:dd:ee:ff</wifi-mac><serial-number>X1</serial-number>"
        b"<model-name>Roku TV</model-name></device-info>"
    )

    assert info == {"wifi_mac": "aa:bb:cc:dd:ee:ff", "serial": "X1", "model_name": "Roku TV"}
    with pytest.raises(ValueError):
        account.parse_device_info(b'<!DOCTYPE x [<!ENTITY a "b">]><device-info>&a;</device-info>')


def test_checkin_reads_hardware_only_when_needed(tmp_path):
    calls = []

    def lookup(address):
        calls.append(address)
        return {"wifi_mac": "aa:bb:cc:dd:ee:ff"}

    checkin(tmp_path, now=0, lookup=lookup)
    checkin(tmp_path, now=DAY - 1, lookup=lookup)
    checkin(tmp_path, now=DAY - 1, address="10.0.0.9", lookup=lookup)
    checkin(tmp_path, now=3 * DAY, address="10.0.0.9", lookup=lookup)
    checkin(tmp_path, now=4 * DAY, address="8.8.8.8", lookup=lookup)

    assert calls == ["10.0.0.5", "10.0.0.9", "10.0.0.9"]
    assert account.load_devices(tmp_path)[DEVICE]["hardware"]["wifi_mac"] == "aa:bb:cc:dd:ee:ff"

    def refused(address):
        raise PermissionError("Control by mobile apps")

    device = checkin(tmp_path, OTHER, lookup=refused)
    assert device["hardware_error"] == "Control by mobile apps" and "hardware" not in device


def test_record_build_keeps_newest_and_reports_updates(tmp_path):
    def build(name, build_id):
        project = tmp_path / name
        (project / "data").mkdir(parents=True)
        (project / "data" / "app_config.json").write_text(json.dumps({"build_id": build_id, "app_version": "1.1"}))
        return account.record_build(project, tmp_path / "account")

    build("new", "20260102.000000")
    build("old", "20260101.000000")

    assert account.latest_build(tmp_path / "account")["slug"] == "new"
    assert account.update_status("20260101.000000", tmp_path / "account")["available"] is True
    assert account.update_status("20260102.000000", tmp_path / "account")["available"] is False
    assert account.update_status("bogus", tmp_path / "account") == {"installed": "", "latest": "20260102.000000", "available": False}
