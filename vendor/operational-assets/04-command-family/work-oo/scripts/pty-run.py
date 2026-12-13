#!/usr/bin/env python3
"""Run a command on a pseudo terminal and answer its prompt, to exercise `oo plan apply` in tests and proofs.

usage: pty-run.py ANSWER -- CMD [ARGS...]
  ANSWER is the text typed at the prompt (e.g. yes or no). Prints the terminal transcript and
  exits with the command's exit code.
"""
import os
import pty
import select
import sys


def main() -> int:
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        print(__doc__)
        return 2
    answer, cmd = sys.argv[1], sys.argv[3:]
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(cmd[0], cmd)
    out = b""
    sent = False
    while True:
        r, _, _ = select.select([fd], [], [], 20)
        if not r:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if not sent and b"Type 'yes' to approve" in out:
            os.write(fd, (answer + "\n").encode())
            sent = True
    _, status = os.waitpid(pid, 0)
    sys.stdout.write(out.decode(errors="replace").replace("\r\n", "\n"))
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    sys.exit(main())
