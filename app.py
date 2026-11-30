# the dashboard, for PyInstaller (app.spec) to start from, gui/__main__.py's
# relative import doesn't work as a script
from gui import run

if __name__ == "__main__":
    run()
