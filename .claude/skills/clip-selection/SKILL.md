---
name: clip-selection
description: "Choose coherent, strong clips from the supplied footage."
---

# Clip selection
Look before you choose: `get_scene_frames {file}`, then `get_frames {file,start,end,count}`.

Keep a range when it has at least one of:
- [ ] action or a change you can see,
- [ ] a face, reaction or clear subject that survives a 9:16 crop,
- [ ] a complete sentence that carries the story (`get_transcript`, consent only),
- [ ] context the story cannot do without.

Reject: `black` or frozen spans, soft or shaky frames, repeats of the same information, waiting before and after the moment. Start on the first useful frame, end when it is done, on complete sentences or actions; never drop words that change meaning. Aim for 1.5-3 s per visual beat. Add with `add_clip`; verify with `get_project`.
