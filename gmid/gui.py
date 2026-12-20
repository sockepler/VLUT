"""Entry point of the `vlut` desktop GUI.

Kept outside gmid.qtgui so that a command-line-only install (no PyQt5 /
matplotlib) gets an instruction instead of an ImportError traceback.
"""
import sys


def main():
    try:
        from .qtgui.main import main as run
    except ImportError as e:
        sys.exit("vlut: the desktop GUI needs PyQt5 and matplotlib (%s).\n"
                 "Install them into this environment with:\n"
                 "  pip install 'vlut[gui]'      (from a checkout: "
                 "pip install -e '.[gui]')\n"
                 "The lookups work without them: vlut-cli list" % e)
    run()


if __name__ == "__main__":
    main()
