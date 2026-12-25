# Reproduce the comparison

These are local transport and evidence experiments. Model responses were scripted unless explicitly labeled as integrated agent observations. For a first check from the source checkout run

```sh
python3 -m unittest -q
./run demo --auto
python3 -B -m lab.compare --controls
python3 -B -m lab.races
python3 -B -m lab.subtargets
python3 -B -m lab.compaction --summary
```

All commands above use synthetic projects. The unit tests require Python 3.9+ only. Runtime probes require Codex CLI. The comparison prints one JSON record per trial. Use `--repeat 6` to cover all three timing offsets twice. See [measurements](../lab/results/), [TUI](../lab/independent/TUI_PROBE.md), [installed CLI](../lab/independent/PRODUCT_PTY.md), [Claude](../lab/independent/claude-experiment.md) and [compaction](compaction.md).
