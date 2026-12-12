# Render from the repo root: vhs demo/demo.tape
# Uses only synthetic fixture data (tests/fixtures/build.py, scenario bash_rm_r).

Output demo/demo.gif

Require uv

Set Shell "bash"
Set FontSize 13
Set Width 1500
Set Height 640
Set Padding 16
Set TypingSpeed 35ms

Hide
Type `rm -rf /tmp/unrm-demo && export PATH="$PWD/.venv/bin:$PATH" && export REPO="$PWD" && uv sync -q && clear`
Enter
Sleep 3s
Show

# A fake ~/.claude where Claude wrote src/a.py and src/deep/b.py, then ran `rm -rf src/`
Type "uv run python -m tests.fixtures.build bash_rm_r /tmp/unrm-demo/tree && cd /tmp/unrm-demo"
Enter
Sleep 2s

Type "unrm --claude-dir /tmp/unrm-demo/tree/.claude missing"
Enter
Sleep 3s

Type "unrm --claude-dir /tmp/unrm-demo/tree/.claude show a.py"
Enter
Sleep 3s

Type "clear"
Enter
Type "unrm --claude-dir /tmp/unrm-demo/tree/.claude restore --dry-run /tmp/unrm-demo/tree/disk/proj/src"
Enter
Sleep 3s

Type "unrm --claude-dir /tmp/unrm-demo/tree/.claude restore /tmp/unrm-demo/tree/disk/proj/src"
Enter
Sleep 2s

Type "cat unrm-restored/*/tmp/unrm-demo/tree/disk/proj/src/a.py"
Enter
Sleep 3s

Hide
Type `cd "$REPO" && rm -rf /tmp/unrm-demo`
Enter
