# Pawgress companion assets

These are static files shipped with the application. The app does not call an image-generation service, download pet artwork, or require a paid image API at runtime.

The visuals were custom-generated using OpenAI's built-in image generation during the earlier Pawgress design exploration, guided by the project's proposal cover: a long-eared black-and-white dog and a progressively built architectural home. They were carried into this integration; they are **not described as hand-drawn team artwork**. The palette follows the selected white/mist-blue product direction, with warm ivory, pale wood and small colored accents.

Prompts and provenance are included in [`asset-prompts.json`](asset-prompts.json). The manifest records portable asset filenames and original generation IDs; the running app uses only the checked-in files in this folder. The logo comes from the team's provided proposal, rather than a new generated pet image.

## Pet state contract

| File | App state | Real trigger |
| --- | --- | --- |
| `idle.png` / `idle.webp` | `idle` | No active focus session; dog waits for the next task. |
| `focusing.png` / `focusing.webp` | `focusing` | A saved active-focus entry points to this project; dog holds a building block. |
| `session_finished.png` / `session_finished.webp` | `session_finished` | End focus successfully creates/recovers a real DB session; dog gives a small positive response. Also reused for treat/play feedback. |

The corresponding generation manifest names are `dog-idle`, `dog-building`, and `dog-happy`. The runtime filenames reflect the three required application states.

The UI changes the image according to app state. It does not animate an independent timer that could disagree with the stored focus session. Gentle CSS motion during focus respects the **Reduce motion** preference. Ending focus records elapsed time; it does not confirm task completion or unlock completion rewards.

## Rooms, construction and items

| Files | Purpose |
| --- | --- |
| `room.png` / `room.webp` | Open room shell with space for the dog and unlocked items. |
| `world-0` through `world-3` (`.png` / `.webp`) | Exterior home: foundation, first room, additional level, completed upper tower. |
| `item-treat.png` / `.webp` | Treat inventory shown in the room while at least one treat remains. |
| `item-ball.png` / `.webp` | Toy unlocked after two first-time task completions. |
| `item-bed.png` / `.webp` | Cozy bed unlocked after a completed milestone. |
| `logo.png` / `.webp` | Pawgress branding and assistant avatar. |
| `theme.css` | Task-first workspace, card layout, white/mist-blue styling, scene layers and responsive rules. |

The dog, room, house and items are layered separately by `app.py`; UI text and lock/reward controls remain real widgets. Exterior stage comes from persistent milestone claims, capped at the three available upgrades. Items and stages already earned remain when a task is reopened.

WebP files are optimized copies for page delivery. PNG sources remain available for editing and as a runtime fallback. Keep transparency and character identity consistent when replacing an asset. Update the prompt manifest and preview all three pet states on both room backgrounds before committing replacements.

Only the dog is implemented. Cat/raccoon selection and additional furnishing/animation systems are outside the current asset contract.
