"""Phone link: a live H.264 view coming in, one persistent shell for the finger going out."""
import atexit
import math
import subprocess
import threading
import time

import numpy as np

W, H = 720, 1560                     # half of the 1440x3120 display
STICK, REACH = (730, 2340), 220      # joystick centre and full deflection, display pixels


class Phone:
    def __init__(self, adb):
        self.adb = adb
        self.frame, self.at, self.count = None, 0.0, 0
        self.held, self.fed = None, 0.0      # stick position, and when the controller last confirmed it
        self.lock = threading.Lock()
        self.alive = True
        self.video, self.touches = [], None
        self.shell = subprocess.Popen([adb, "shell"], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
        atexit.register(self.close)
        self.user_at = -1e9                  # last real finger on the glass; injected input does not show up here
        for job in (self._stream, self._watchdog, self._owner):
            threading.Thread(target=job, daemon=True).start()

    def _stream(self):
        size = W*H*3
        while self.alive:
            rec = subprocess.Popen([self.adb, "exec-out", "screenrecord", "--output-format=h264",
                                    "--size", f"{W}x{H}", "--bit-rate", "20000000", "--time-limit", "0", "-"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            dec = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay",
                                    "-probesize", "32", "-analyzeduration", "0", "-f", "h264", "-i", "pipe:0",
                                    "-vf", "select=not(mod(n\\,2))", "-fps_mode", "passthrough",
                                    "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                                   stdin=rec.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            rec.stdout.close()       # ffmpeg owns the pipe now; screenrecord sees it break when ffmpeg ends
            self.video = [rec, dec]
            while self.alive:
                buf = bytearray(size)
                view, got = memoryview(buf), 0
                while got < size:
                    n = dec.stdout.readinto(view[got:])
                    if not n:
                        break
                    got += n
                if got < size:
                    break
                self.frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                self.at = time.monotonic()
                self.count += 1
            for p in self.video:
                p.kill()
            time.sleep(.5)

    def _watchdog(self):
        # A stalled controller must never leave the character running.
        while self.alive:
            time.sleep(.1)
            if self.held and time.monotonic()-self.fed > .7:
                self.release()

    def _owner(self):
        while self.alive:
            self.touches = subprocess.Popen([self.adb, "shell", "-tt", "getevent", "-l"], stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            for line in self.touches.stdout:
                if b"ABS_MT_POSITION" in line:
                    self.user_at = time.monotonic()
            self.touches.kill()
            time.sleep(1)

    def _send(self, *words):
        try:
            self.shell.stdin.write((" ".join(map(str, words))+"\n").encode())
        except (OSError, ValueError) as exc:
            raise RuntimeError("ADB 입력 연결 끊김") from exc

    def stick(self, dx, dy):
        """Hold the joystick towards (dx,dy); a changed direction only moves the finger."""
        d = math.hypot(dx, dy)
        if d < 1e-6:
            return self.release()
        spot = round(STICK[0]+REACH*dx/d), round(STICK[1]+REACH*dy/d)
        with self.lock:
            self.fed = time.monotonic()
            if self.held is None:
                self._send("cmd input motionevent DOWN", *STICK)
            elif math.dist(spot, self.held) < 12:
                return
            self._send("cmd input motionevent MOVE", *spot)
            self.held = spot

    def release(self):
        with self.lock:
            if self.held:
                self._send("cmd input motionevent UP", *self.held)
                self.held = None

    def lift(self):
        """Let go whatever we believe we hold, so that the next push puts the joystick's middle anew."""
        with self.lock:
            self._send("cmd input motionevent UP", *(self.held or STICK))
            self.held = None

    def tap(self, x, y):
        self.release()
        with self.lock:
            self._send("cmd input tap", int(x), int(y))

    def fresh(self, after=0.0, timeout=2.0):
        """The newest frame captured after the given monotonic time, or None."""
        end = time.monotonic()+timeout
        while time.monotonic() < end:
            if self.frame is not None and self.at > after:
                return self.frame
            time.sleep(.004)
        return None

    def wait(self, test, timeout):
        """The first truthy result of a test on frames from now on, or None."""
        end = time.monotonic()+timeout
        last = time.monotonic()
        while time.monotonic() < end:
            h = self.fresh(last, end-time.monotonic())
            if h is None:
                break
            last = self.at
            got = test(h)
            if got:
                return got
        return None

    def close(self):
        if not self.alive:
            return
        self.alive = False
        try:
            self.release()
            self.shell.stdin.close()
            self.shell.wait(2)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            pass
        for p in [self.shell, self.touches, *self.video]:
            if p:
                p.kill()
