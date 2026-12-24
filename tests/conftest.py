"""Keep the tests away from the repo you are pushing from.

Git sets GIT_DIR for hooks when you push from a worktree. Without this, the tests' own git
commands would run against that repo instead of their temp folders. Your own git settings stay out too.
"""

import os

for name in [n for n in os.environ if n.startswith("GIT_")]:
    del os.environ[name]
os.environ |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
