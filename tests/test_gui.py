"""Desktop GUI, driven offscreen (skipped when PyQt5 is not installed)."""
import os

import pytest

pytest.importorskip("PyQt5")
pytest.importorskip("matplotlib")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QSettings          # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

import synth                                # noqa: E402
from gmid import api, pdk as pdkmod         # noqa: E402


@pytest.fixture
def win(synth_env, tmp_path, monkeypatch):
    """Main window on the synthetic PDK; settings kept out of $HOME."""
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      str(tmp_path / "qsettings"))
    app = QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda parent, title, text: shown.append(text))
    from gmid.qtgui.main import MainWindow
    w = MainWindow()
    w.shown = shown
    yield w
    w.close()
    app.processEvents()


def table(tab):
    return {tab.table.item(i, 0).text(): tab.table.item(i, 1).text()
            for i in range(tab.table.rowCount())}


def query(w, **fields):
    tab = w.tabs.widget(1)
    for name, text in fields.items():
        getattr(tab, name).setText(text)
    tab.query()
    return tab


def test_query_tab_uses_log_interpolation(win):
    tab = query(win, L="0.7", vds="0.9", val="15")        # L between lengths
    ref = api.query("NCH", 0.7e-6, gmid=15, vds=0.9)["point"]
    lin = api.query("NCH", 0.7e-6, gmid=15, vds=0.9,
                    interp="linear")["point"]
    assert abs(ref["id_w"] / lin["id_w"] - 1) > 0.01
    shown = table(tab)
    assert shown["VGS"] == "%.4g mV" % (ref["vgs"] * 1e3)
    assert shown["ID/W"] == "%.4g A/m" % ref["id_w"]
    assert "synth_NCH_tt_27C.npz" in tab.note.text()
    assert "log" in tab.note.text() and win.shown == []


@pytest.mark.parametrize("fields, word", [
    (dict(L="50"), "L=50 um is outside"),
    (dict(vds="9"), "vds=9 V is outside"),
    (dict(vsb="5"), "vsb=5 V is outside"),
    (dict(val="99"), "gm/ID=99 1/V is not reachable"),
])
def test_out_of_range_input_is_an_error(win, fields, word):
    """No silent clamping: the request is refused and nothing is shown."""
    tab = query(win, **fields)
    assert len(win.shown) == 1 and word in win.shown[0]
    assert tab.table.rowCount() == 0 and tab.note.text() == ""


def test_sizing_hits_the_target_gm(win):
    tab = win.tabs.widget(1)
    tab.smode.setCurrentIndex(tab.smode.findData("gm"))
    tab.sval.setText("1m")
    query(win, L="0.5", val="12")
    assert table(tab)["gm"] == "1 mS" and win.shown == []


def test_temperature_selector_switches_tables(win):
    assert [win.temp_sel.itemText(i)
            for i in range(win.temp_sel.count())] == ["27"]
    assert win.temp() == 27.0
    cold = table(query(win, L="0.5", val="12"))["ID"]
    synth.write_lut(pdkmod.get().lut_path("NCH", "tt", 85), 85.0,
                    ids_scale=2.0)
    win.refresh_temps()
    assert win.temp_sel.count() == 2 and win.temp() == 27.0
    win.temp_sel.setCurrentIndex(win.temp_sel.findData(85.0))
    tab = query(win, L="0.5", val="12")
    assert "synth_NCH_tt_85C.npz" in tab.note.text()
    assert table(tab)["ID"] != cold


def test_remembered_pdk_that_no_longer_exists(synth_env, tmp_path,
                                              monkeypatch):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      str(tmp_path / "qsettings"))
    app = QApplication.instance() or QApplication([])
    QSettings("gmid-tool", "gmid-tool").setValue("pdk", "removed_pdk")
    from gmid.qtgui.main import MainWindow
    w = MainWindow()                                    # must not raise
    assert w.pdk().name == "synth"
    w.close()
    app.processEvents()


def test_curves_tab_plots_the_selected_table(win):
    tab = win.tabs.widget(0)
    tab.plot()
    lines = tab.canvas.ax.get_lines()
    assert len(lines) == sum(c.isChecked() for c in tab.lchecks) > 0
    assert "27°C" in tab.canvas.ax.get_title() and win.shown == []


def test_first_start_without_a_pdk_opens_the_add_dialog(synth_env, tmp_path,
                                                        monkeypatch):
    """No descriptor yet: explain, offer the Add-PDK dialog, and leave
    cleanly if it is cancelled (instead of a traceback)."""
    import gmid.qtgui.main as gui
    from gmid import config
    from gmid.qtgui.pdk_dialog import AddPdkDialog
    QApplication.instance() or QApplication([])
    empty = tmp_path / "no_pdks"
    empty.mkdir()
    monkeypatch.setattr(config, "PDK_DIR", str(empty))
    monkeypatch.setattr(pdkmod, "_registry", None)
    monkeypatch.setattr(gui, "QApplication",
                        lambda argv: QApplication.instance())
    seen = []
    monkeypatch.setattr(QMessageBox, "information",
                        lambda parent, title, text: seen.append(text))
    monkeypatch.setattr(AddPdkDialog, "exec_", lambda self: 0)
    with pytest.raises(SystemExit) as e:
        gui.main()
    assert e.value.code == 1 and len(seen) == 1


def test_gui_entry_point_explains_a_missing_qt(monkeypatch, capsys):
    import builtins
    import sys
    from gmid import gui
    real = builtins.__import__

    def no_qt(name, *a, **k):
        if name.startswith("PyQt5") or "qtgui" in name:
            raise ImportError("No module named 'PyQt5'")
        return real(name, *a, **k)
    for m in [m for m in sys.modules if m.startswith("gmid.qtgui")]:
        monkeypatch.delitem(sys.modules, m)
    monkeypatch.setattr(builtins, "__import__", no_qt)
    with pytest.raises(SystemExit) as e:
        gui.main()
    assert "vlut[gui]" in str(e.value.code)
