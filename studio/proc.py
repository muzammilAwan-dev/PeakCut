"""Running a program (ffmpeg) so that the video's Stop button can end it.

Same as subprocess.run with the output collected, except that while it runs the program is known to the video's stop
scope (studio/ctx.py): pressing Stop kills it within a moment and the caller gets ctx.Stopped, instead of waiting
minutes for a long cut to end by itself."""
import subprocess

from . import ctx

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(cmd, cwd=None, timeout=None, text=True, check=False):
    """Returns a CompletedProcess with .returncode, .stdout, .stderr (text, or bytes with text=False).
    Raises subprocess.TimeoutExpired after `timeout` seconds (the program is killed first) and ctx.Stopped when stopped."""
    sc = ctx.scope()
    ctx.check()
    kw = {"encoding": "utf-8", "errors": "replace"} if text else {}
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=text,
                         creationflags=NO_WINDOW, **kw)
    if sc:
        sc.add(p)
    try:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise
    finally:
        if sc:
            sc.drop(p)
    ctx.check()                                     # killed by Stop: the half answer is not an error to report
    if check and p.returncode != 0:
        raise subprocess.CalledProcessError(p.returncode, cmd, out, err)
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)
