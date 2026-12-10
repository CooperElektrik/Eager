# Import Conventions

Direct submodule imports are preferred: import primitives from their defining submodule. This is a preference, not an existence claim — some package-level names do exist and are importable (verified: `eager.script.compile_expr` / `ExprError`, `eager.backends.Frame`, `eager.ui.UIOverlay`, `eager.stage.CharacterConfig`). Only the top-level `eager` and `eager.core` packages are bare. Use the submodule spelling for new code so the defining layer stays obvious.

## Correct: direct submodule imports

```python
# eager.core
from eager.core.events import DialogueEvent, ChoicePromptEvent, ChoiceOption
from eager.core.types import Color, Vec2
from eager.core.audio import AudioMixer, NullAudioBackend
from eager.core.text import parse_text_tags, TextReveal
from eager.core.events import EventDispatcher
from eager.core.saves import SaveManager

# eager.script
from eager.script.expr import compile_expr
from eager.core.hooks import parse_hook_args

# eager.vm & eager.session
from eager.vm.runtime import StoryVM
from eager.session import GameSession

# eager.stage & eager.ui
from eager.stage.compositor import StageCompositor
from eager.stage.director import StageDirector
from eager.ui.pyglet_player import PygletPlayer

# Avoid: legacy package names
from eager_core.events import DialogueEvent  # Fails: removed in 0.9+
from eager_runtime.session import GameSession  # Fails: removed in 0.9+
```
