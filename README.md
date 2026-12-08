# raw-to-ads — Claude Code skill

Turns ONE raw talking-head recording (several hooks, bodies and CTAs, with repeated takes) into a batch of ad variations
in the simple-ad-edit style: clean cuts, captions with one yellow keyword, black hook card, warm grade.

Stages: prepare raw → pick takes → one long review video with "n/N HOOK 1" labels (feedback #1, Drive) →
Frame.io (feedback #2) → render every Hook × Body × CTA combo, auto-check captions vs script → Frame.io + Notion table.

Install: copy this folder to `~/.claude/skills/raw-to-ads/`. Needs ffmpeg, python3, `pip install faster-whisper pillow`.
Montserrat fonts (OFL) are included. Georgia Italic is NOT included (Microsoft license) — it is only needed for the
optional checklist callouts; put `georgiai.ttf` into `scripts/fonts/` if you use them.

See `SKILL.md` for the full workflow and `assets/spec.example.json` for a real project spec.
