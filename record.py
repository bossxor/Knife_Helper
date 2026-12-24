"""Record your own play: screenshots (~1.4/s) and raw touch events, for later analysis.
Passive only: it never touches the phone. Stop with Ctrl+C or shots/demo/stop.flag."""
import subprocess
import threading
import time
from pathlib import Path

from PIL import Image

import macro

STOP = macro.ROOT/"shots"/"demo"/"stop.flag"
DEVICE = "/dev/input/event8"  # sec_touchscreen, raw 0..4095 on both axes


def main():
    out = macro.ROOT/"shots"/"demo"/time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    STOP.unlink(missing_ok=True)
    log = (out/"touch.log").open("w", encoding="utf8", buffering=1)
    events = subprocess.Popen([macro.ADB,"shell","getevent","-lt",DEVICE],
                              stdout=subprocess.PIPE,text=True,errors="replace")

    def pump():
        for line in events.stdout:
            log.write(f"{time.time():.3f} {line.strip()}\n")
    threading.Thread(target=pump,daemon=True).start()
    macro.say("녹화 시작",out)
    n = 0
    try:
        while not STOP.exists():
            start = time.time()
            frame = macro.grab()
            Image.fromarray(frame).resize((720,1560)).save(out/f"{start:.3f}.jpg",quality=70)
            n += 1
            time.sleep(max(0,.7-(time.time()-start)))
    except KeyboardInterrupt:
        pass
    finally:
        events.terminate()
        macro.say("녹화 끝",n,"장",out)


if __name__ == "__main__":
    main()
