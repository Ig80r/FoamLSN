"""FoamLSN desktop Qt."""


def select_frontend():
    """One desktop per process. Merely importing this package has no side effects."""
    import sys
    import foamstudio

    loaded = sys.modules.get("foamstudio.frontend")
    if loaded is not None and not loaded.QT:
        raise RuntimeError("Abra a edição Qt em um processo separado com main_qt.py.")
    foamstudio._qt_frontend = True
