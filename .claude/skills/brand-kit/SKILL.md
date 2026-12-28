---
name: brand-kit
description: "Apply a stored brand kit (colors, fonts, logo, safe placement) by id."
---

- Kits live in library/brands/<id>/ and are managed by the operator; agents cannot read or create them.
- `set_project {"brand":"the-id-from-the-brief"}`; `{"brand":null}` removes it. The renderer applies the kit.
- Use `lower-third` for names and `end-card` for the closing CTA via `add_text` / `edit_text`.
- The id is only checked for format, so report that the applied look needs a preview. Never guess an id.
