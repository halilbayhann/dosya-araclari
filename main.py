import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.main import run  # noqa: E402

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # paketlenmiş exe'de alt süreç başlatan kütüphaneler için
    sys.exit(run(sys.argv[1:]))
