"""Testy running_browsers: rozpoznawanie procesow przegladarek."""

from core.registry import tools


def test_maps_windows_and_linux_process_names():
    out = tools.call("running_browsers", process_names=[
        "System", "chrome.exe", "chrome.exe", "msedge.exe", "explorer.exe", "firefox-bin", "python",
    ])
    assert out.running == ["Firefox", "Google Chrome", "Microsoft Edge"]
    assert out.checked


def test_nothing_running():
    out = tools.call("running_browsers", process_names=["bash", "python3"])
    assert out.running == []


def test_reads_real_process_list():
    out = tools.call("running_browsers")
    assert out.checked or out.note
