"""What the Unsent letter editor can do, for the agents (get_editor_capabilities reads it from the
EditorCapabilities static resource). Since 12 Dec 2026 every video Reel is a letter (video/letters/).

  python -m video.editing   # print the capability manifest (JSON)
  python -m tools.export_capabilities   # write it into force-app/.../staticresources/EditorCapabilities.json
"""

from __future__ import annotations

import json
from typing import Any, Dict


def manifest() -> Dict[str, Any]:
    from video.letters.catalog import FORMS, INTRO, KINDS

    return {
        "editor": "Unsent letter Reels: one letter a character never sent, read aloud while it is written on screen, "
                  "over original stills of the moment; Kon the fox courier takes it at the end.",
        "how_to_request": "Steer a Reel through submit_plan: show, topic and notes (e.g. \"Yami to Julius, as a "
                          "typewriter letter\"). The Letter Writer picks the form and layout that fit the character "
                          "and the show unless your notes name one; the Critic checks every story fact.",
        "forms": [{"name": f["name"], "layouts": f["layouts"], "best_for": f["best_for"], "move": f["move"],
                   "intro_seconds": INTRO.get(f["name"])} for f in FORMS],
        "kinds": KINDS,
        "always": [
            "every word appears as it is said (one voice take, each word timed)",
            "original pictures only: cropped and slowly pushed in, never filtered, tinted, blurred or upscaled past 1.6x "
            "(a wide still is shown as a sharp band instead)",
            "no picture repeats across recent Reels; pictures ranked by story fit, then quality",
            "words stay inside the platforms' safe area and off faces; the page checks itself at several moments",
            "no two Reels in a row share the same form and layout",
            "each form has its own sound (pen, keys, typewriter, rain, sea, tape, chimes, stamps)",
            "Kon's ending: the letter is folded, sealed and carried off; UNSENT shows in his lantern light",
        ],
        "cannot": [
            "video clips (stills only)",
            "more than one letter in a Reel",
            "text over a face",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(manifest(), indent=1))
