"""Windows foreground-only training supervisor. No scheduled startup."""
import logging
import msvcrt
import os
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "shots"
STATE.mkdir(exist_ok=True)
STOP = STATE / "stop.flag"
RELOAD = STATE / "reload.flag"
PID = STATE / "training.pid"


def launch():
    # Opt-in (`train.cmd --launch`): bring the game forward once it has left the foreground.
    import macro
    try:
        if not macro.focused():
            macro.sh("shell","monkey","-p",macro.PKG,"-c","android.intent.category.LAUNCHER",1)
            logging.info("게임 실행 요청")
    except (OSError,subprocess.SubprocessError) as exc:
        logging.info("게임 실행 실패: %s",exc)


def main():
    lock = (STATE / "run.lock").open("a+b")
    try:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        raise SystemExit("이미 실행 중입니다.")
    STOP.unlink(missing_ok=True)
    PID.write_text(str(os.getpid()))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[RotatingFileHandler(STATE/"training.log",maxBytes=2000000,backupCount=2,encoding="utf8")])
    env = dict(os.environ,KNIFE_MANAGED="1",PYTHONUTF8="1")
    args = [sys.executable,"-u","macro.py"]      # macro.py keeps the shop schedule itself when KNIFE_MANAGED is set
    try:
        while not STOP.exists():
            RELOAD.unlink(missing_ok=True)
            if STOP.exists():
                break
            with subprocess.Popen(args,cwd=ROOT,env=env,stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT,text=True,encoding="utf8",errors="replace") as worker:
                logging.info("실행 PID %s",worker.pid)
                for line in worker.stdout:
                    logging.info("%s",line.rstrip())
            if not RELOAD.exists() and not STOP.exists():
                logging.info("전경과 화면 재확인 대기, 반환값 %s",worker.returncode)
                if "--launch" in sys.argv:
                    launch()
                for _ in range(15):
                    if STOP.exists() or RELOAD.exists():
                        break
                    time.sleep(1)
    finally:
        logging.info("훈련 종료")
        PID.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
