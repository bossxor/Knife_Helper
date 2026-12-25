"""Cursor hook: ask before the phone, history, installs or deletes; do not let a task end on a red check."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SWITCH = "shots/phone_ok"       # the user makes this file: phone commands then run without asking
PHONE = "폰에 입력이 가거나 폰을 읽습니다"
PY = r"\bpy(thon)?[\d.]*(\.exe)?['\"]?\s"
# shortcut: reads the command text only, so a script that calls adb inside gets past; AGENTS.md covers that.
RISKY = {
    PHONE: (
        r"(^|[;&|(]\s*|[\\/])(adb|scrcpy)(\.exe)?(?![\w.-])",
        r"\badb(\.exe)?['\"]?\s+(-\S+\s+(\S+\s+)?)?(devices|shell|exec-out|push|pull|install|uninstall|connect"
        r"|reboot|logcat|forward|tcpip|start-server)\b",
        PY + r"[^;&|]*\b(run_forever|record)\.py\b",
        PY + r"(?![^;&|]*--(check|stats|help)\b)[^;&|]*\bmacro\.py\b",
        r"\b(train|run|record)\.cmd\b",
        r"\bmacro\.(sh|main)\s*\(|\bfrom\s+(macro|phone)\s+import\b|\bPhone\s*\(",     # the project's own way in
    ),
    "커밋 안 된 작업이나 쌓인 기록이 바뀌거나 지워질 수 있습니다": (
        r"\bgit\b[^;&|]*\s(commit|push|reset|clean|checkout|restore|rm|stash)\b",
        r"\brm\b[^;&|]*\s-\w*r|\brmdir\b|\bRemove-Item\b[^;&|]*-Recurse",
        r"(\brm|\bdel|\bRemove-Item)\b[^;&|]*\bshots\b",
    ),
    "설치나 다운로드입니다": (
        r"\bpip3?\b[^;&|]*\sinstall\b|\bnpm\s+(i|install)\b|\bwinget\b|\bcurl\b|\bwget\b|\bInvoke-WebRequest\b|\biwr\b",
    ),
    "폰 허용 스위치는 사용자가 직접 만듭니다": (r"phone_ok",),
}


def why(command, phone_ok=False):
    return next((reason for reason, patterns in RISKY.items()
                 if not (phone_ok and reason == PHONE) and any(re.search(p, command, re.I) for p in patterns)), None)


def reply(**out):
    print(json.dumps(out))                  # ASCII escapes: a cp949 console cannot garble the Korean


def main(event, data):
    if event == "stop":
        if data.get("status") == "completed":
            run = subprocess.run([sys.executable, "macro.py", "--check"], cwd=ROOT, capture_output=True,
                                 timeout=110, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            if run.returncode:
                reply(followup_message="python macro.py --check 가 실패해. 테스트를 지우거나 약하게 만들지 말고 "
                      "원인을 고쳐.\n" + (run.stdout+run.stderr).decode("utf-8", "replace")[-3000:])
        return
    if event == "write":                    # an agent must not switch the phone on for itself
        args = data.get("tool_input")
        paths = args.values() if isinstance(args, dict) else [args]
        if any(str(v).replace("\\", "/").endswith(SWITCH) for v in paths):
            reply(permission="deny", user_message="폰 허용 스위치는 직접 만드세요.",
                  agent_message="shots/phone_ok 는 사용자만 만든다. 기다려.")
        else:
            reply(permission="allow")
        return
    phone_ok = (ROOT/SWITCH).exists()
    if event == "mcp":
        call = f"{data.get('tool_name', '')} {data.get('tool_input', '')}"
        reason = "폰을 다루는 도구입니다" if not phone_ok and re.search("adb", call, re.I) else None
    else:
        reason = why(data.get("command", ""), phone_ok)
    if reason:
        reply(permission="ask", user_message=f"{reason}. 실행할까요?",
              agent_message="사용자 승인이 필요한 명령이야. AGENTS.md의 '반드시 지킬 것'을 확인해.")
    else:
        reply(permission="allow")


if __name__ == "__main__":
    main(sys.argv[1], json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}"))
