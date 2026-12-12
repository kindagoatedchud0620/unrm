# Demo

`demo.tape` is a [VHS](https://github.com/charmbracelet/vhs) script. From the repo root, run:

```sh
vhs demo/demo.tape
```

This writes `demo/demo.gif`, which the top-level README embeds.

This repo doesn't install VHS. Install it yourself first (it also needs `ttyd` and `ffmpeg`).

The tape uses synthetic data only. It builds the `bash_rm_r` fixture into `/tmp/unrm-demo`, points `--claude-dir` at it and deletes it at the end. It never reads your real `~/.claude`. On macOS, `/tmp` paths show up as `/tmp/...` because unrm folds `/private/tmp` into `/tmp`.
