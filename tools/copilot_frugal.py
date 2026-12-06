#!/usr/bin/env python3
"""Copilot CLI on the low-cost model.

  --model <low-cost>   On a work account the organization sets the default model (GPT-6.1 Sol, later Claude Sonnet
                       5.5, at 10 to 20 times the credits of GPT-6 Luna for the same prompt). A `model` in
                       .github/copilot/settings.json or ~/.copilot/settings.json did not change it; only the
                       --model flag did. The model is not fixed here: frugal_models.py picks it from the live model
                       list (price category low, ranked by measured results; a newer version of the same line, such
                       as GPT-6.1 Luna after GPT-6 Luna, is taken up when it costs no more per token).

MCP servers stay as you configured them. Copilot CLI loads an MCP tool's full description only when the model uses
it, so 11 servers added about 1,700 tokens a request on CLI 1.0.101, and a docs server can make the work more correct.

Usage: copilot-frugal [copilot options] [-p "<task>"]
  Your own --model wins.
  FRUGAL_MODEL (or COPILOT_FRUGAL_MODEL) fixes the model; `python3 tools/frugal_models.py list` shows the ranking.
  COPILOT_BIN names the copilot executable (default: copilot).
Runs the same on Linux, macOS and Windows.
"""
import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import frugal_models  # noqa: E402


def choose_model(env):
    model, _, notes = frugal_models.pick(env)
    for note in notes:
        print("copilot-frugal: " + note, file=sys.stderr)
    return model


def build_args(args, env=None, choose=choose_model):
    """The options placed before the user's own: the low-cost model, unless the user names one."""
    env = os.environ if env is None else env
    own_model = any(a == "--model" or a.startswith("--model=") for a in args)
    model = [] if own_model else ["--model", env.get("COPILOT_FRUGAL_MODEL") or choose(env)]
    return model + list(args)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    wanted = os.environ.get("COPILOT_BIN") or "copilot"
    binary = frugal_models.find_program(wanted)
    if not binary:
        print("copilot-frugal: cannot find %r. Install Copilot CLI or set COPILOT_BIN." % wanted, file=sys.stderr)
        return 127
    try:
        command = [binary] + build_args(argv)
    except RuntimeError as error:
        print("copilot-frugal: %s" % error, file=sys.stderr)
        return 2
    if os.name == "nt":
        return subprocess.call(command)  # no exec on Windows; keep the exit code
    sys.stdout.flush()
    sys.stderr.flush()  # exec drops what Python still buffers: on Python 3.8 a note to a piped stderr
    os.execv(binary, command)


if __name__ == "__main__":
    sys.exit(main())
