"""Entry point of the packaged desktop app (贴吧时光机.exe).

Double-click opens the app window. The same executable also runs one pipeline
stage when started as `贴吧时光机.exe _stage <name> ...` (see tieba_time_machine/stages.py),
because a frozen app has no separate Python interpreter to launch the scripts with.
"""

import multiprocessing
import sys

from tieba_time_machine.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main(sys.argv[1:], default_command="gui")
