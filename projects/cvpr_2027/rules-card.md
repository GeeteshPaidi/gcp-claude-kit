RULES (full text: CLAUDE.md)
- Ambiguity in interpretation, constant, scope or deletion → AskUserQuestion, recommended option first.
- Read a file fully before editing it; flag unrelated bugs, never fix them silently.
- Formula/metric/loss/stats/port change → theory-reviewer. Multi-file edit → regression-guard. GPU launch → /gcp-research:preflight. Commit → code-cleaner.
- Strict FP32. Python: envs/bench_env/bin/python (nnU-Net: nnunet_env). Packages: uv pip install --python envs/<env>/bin/python. Run from cvpr_2027/.
- GPU: check headroom, never OOM; borrow from the 45 GiB hold via logs/gpu_hold_target_gib, restore 45.
- tmux: exact targets btp_train:=name; sentinel twice; kill by exact pid.
- Frozen: data/ splits/. Never delete results*/ or trained models without approval.
- Say what you know vs don't. TRACKER entries terse.
