from pathlib import Path
import traceback

from pythonbackend.web_server import run_server


if __name__ == "__main__":
    try:
        run_server()
    except Exception:
        crash_path = Path(__file__).resolve().parent / "outputs" / "ui_crash.log"
        crash_path.parent.mkdir(parents=True, exist_ok=True)
        crash_path.write_text(traceback.format_exc(), encoding="utf-8")
        raise
