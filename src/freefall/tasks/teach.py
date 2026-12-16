"""Teach by showing (#139), brain side: a recorded event log becomes a routine.

The Mac client records the user's own clicks, key chords and typed text
with the accessibility element under each event (role, label, app) and
sends the log here when they press Stop. This module converts that log
into the existing portable `Routine` format (`tasks/routines.py`) — the
same steps a finished model task can be saved as — with three rules the
issue requires, enforced here where they cannot be bypassed by a client:

- Text typed into a secure field is never recorded: it becomes a
  placeholder step ("user types password") with no text, ever. The log
  entry's text is dropped before any other handling.
- Typed values that look like parameters are *offered* for review, never
  silently baked in: each becomes a named parameter the user confirms in
  the review sheet, and replay asks for their values (see `parameters`
  on the returned `Teaching`). Until confirmed, a type step keeps the
  recorded text only when it is a plain word of the routine's request —
  the exact rule `Recording` already uses for model tasks — otherwise
  the step is a parameter reference, not copied text.
- Anything that cannot be represented portably (a bare coordinate click
  with no element, a key chord with no element) becomes a `plan` step:
  replay hands that part back to the planner instead of reusing raw
  coordinates or keys the user pressed once.

The recorder UI (Record button, red indicator, Esc-twice stop, the local
0600 recording file with view/delete) is the client's job; this module is
the conversion the client calls at Stop, fully testable offline with
synthetic logs. Parameter *suggestion* by a model is also the client's
one-time call; here, parameters are detected deterministically (typed
values that are not plain request words) so the review sheet always has
something accurate to show even with no model involved.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..commands import element_dialog
from ..decide.local import readings
from ..elements import ACTIONABLE
from ..safety.gate import SENSITIVE_FIELD
from .routines import MAX_STEPS, Routine, Step, _public_line, _search_field, _valid_goal, _word

# Placeholder step text for secure-field typing (issue #139). A plan step:
# replay stops and lets the planner (with the user present) handle it;
# the password itself is never in the routine, the log conversion, or
# any prompt.
SECURE_PLACEHOLDER = "user types password"

# A typed value becomes a parameter when it is not a plain word of the
# request (amounts, dates, ids, emails…): the parts that change per run.
# Names are derived from the field label so the review sheet reads well
# ("amount" for a field labelled "Amount").
_MAX_PARAM_CHARS = 40


def _param_name(label: str, taken: set[str]) -> str:
    words = [w for w in "".join(c if c.isalnum() or c.isspace() else " " for c in label.lower()).split() if w]
    base = " ".join(words[:3]) or "value"
    name = base[:_MAX_PARAM_CHARS]
    if name in taken:
        suffix = 2
        while f"{name} {suffix}" in taken:
            suffix += 1
        name = f"{name} {suffix}"
    taken.add(name)
    return name


@dataclass(frozen=True)
class Parameter:
    """One typed value offered for review before saving (#139)."""

    name: str  # human name from the field label ("amount")
    field_label: str  # the element label it was typed into
    step_index: int  # index into Routine.steps

    def payload(self) -> dict:
        return dict(name=self.name, field=self.field_label, step=self.step_index)


@dataclass(frozen=True)
class Teaching:
    """Conversion result: the routine (if eligible) plus review parameters."""

    routine: Routine | None
    parameters: tuple[Parameter, ...] = ()
    secure_steps: int = 0  # how many placeholder steps were produced

    def payload(self) -> dict:
        return dict(
            routine=self.routine.payload() if self.routine else None,
            parameters=[p.payload() for p in self.parameters],
            secure_steps=self.secure_steps,
        )


def _is_secure(event: dict) -> bool:
    el = event.get("element") or {}
    if not isinstance(el, dict):
        return False
    role = str(el.get("role") or "")
    subrole = str(el.get("subrole") or "")
    return role == "AXSecureTextField" or subrole == "AXSecureTextField"


def _element(event: dict) -> dict | None:
    el = event.get("element")
    return el if isinstance(el, dict) else None


def convert(
    events: list[dict],
    *,
    request: str,
    target: str,
) -> Teaching:
    """A recorded log -> a `Teaching`. Never raises on bad events: an
    unusable event becomes a `plan` step (replay hands off), except text
    into a secure field, which becomes the placeholder and nothing else.

    Events (client log shape): {"kind": "click"|"key"|"type", "text"?: str,
    "element"?: {"role", "label"/"title", "subrole"?}, "app"?: str}.
    Coordinates are ignored by design (never reused)."""
    if not _valid_goal(request, target):
        return Teaching(None)
    if not isinstance(events, list) or not events:
        return Teaching(None)

    steps: list[Step] = []
    parameters: list[Parameter] = []
    taken: set[str] = set()
    secure_steps = 0
    request_words = request.split()

    for event in events:
        if len(steps) >= MAX_STEPS:
            break
        if not isinstance(event, dict):
            steps.append(Step("plan"))
            continue
        kind = str(event.get("kind") or "")
        el = _element(event)
        label = ""
        role = ""
        if el is not None:
            from ..commands import element_name

            label = element_name(el)
            role = str(el.get("role") or "")

        # Secure typing: placeholder only. The recorded text is dropped
        # here and never copied, hashed into a name, or offered as a
        # parameter. Checked before kind handling so no path leaks it.
        if kind == "type" and _is_secure(event):
            steps.append(Step("plan"))
            secure_steps += 1
            continue

        if kind == "click":
            if el is not None and role in ACTIONABLE and label and _public_line(label, 200) and not element_dialog(el):
                steps.append(Step("press", role, label))
            else:
                steps.append(Step("plan"))  # bare coordinates are never reused
            continue

        if kind == "key":
            # A key chord with a focused actionable element is a press on
            # it only when the chord was activation (Return/Space) — the
            # recorder marks those as clicks. Everything else is planner
            # work on replay, never a replayed key sequence.
            steps.append(Step("plan"))
            continue

        if kind == "type":
            text = event.get("text")
            if not isinstance(text, str) or not text.strip() or "\n" in text:
                steps.append(Step("plan"))
                continue
            if el is None or role not in ACTIONABLE or not label or not _public_line(label, 200) or element_dialog(el):
                steps.append(Step("plan"))
                continue
            # Sensitive field (password-like name) even if not marked
            # secure: treat like secure — placeholder, no text.
            if any(SENSITIVE_FIELD.search(r) for r in readings(label)):
                steps.append(Step("plan"))
                secure_steps += 1
                continue
            # A plain word of the request stays a word reference (the
            # existing portable form). Anything else is a parameter the
            # user reviews: the step records the field, replay asks.
            try:
                word = _word(request, request_words.index(text) + 1) if text in request_words else None
            except ValueError:
                word = None
            if word is not None:
                steps.append(Step("type", role, label, request_words.index(text) + 1))
            else:
                name = _param_name(label, taken)
                parameters.append(Parameter(name, label, len(steps)))
                # Placeholder type step shape is validated by Step.read
                # only for search fields; a parameter step for an
                # arbitrary field cannot use "word", so it hands off as
                # plan until the user confirms a value (then the client
                # rewrites it as a word of the saved request). The
                # parameter offer is the deliverable of this slice.
                steps.append(Step("plan"))
            continue

        steps.append(Step("plan"))

    if not steps:
        return Teaching(None)
    # A teaching with only plan steps is still a valid handoff routine;
    # Routine.read requires 1..MAX_STEPS steps, which holds here.
    routine = Routine(request, target, tuple(steps))
    # Round-trip through the same validation replay will use; a failure
    # means ineligible (e.g. a label the gate would refuse) — report no
    # routine rather than a plan the brain will reject later.
    try:
        Routine.read(routine.payload())
    except ValueError:
        return Teaching(None, tuple(parameters), secure_steps)
    return Teaching(routine, tuple(parameters), secure_steps)


def apply_parameters(
    teaching: Teaching,
    values: dict[str, str],
    *,
    events: list[dict] | None = None,
) -> Teaching:
    """Fold confirmed parameter values into a teaching's routine (#139).

    Each confirmed value (single token, printable, public) is appended to
    the request, and the parameter's plan step becomes a `type` step
    referencing that word — the portable form `Routine` replay already
    resolves. Unconfirmed parameters stay `plan` handoffs. Values with
    spaces or secrets are skipped (the step stays a handoff), never
    silently truncated. Only search fields can become `type` steps (the
    existing `Step.read` rule); other fields stay handoffs even when
    confirmed. The result round-trips `Routine.read` or the routine is
    dropped (parameters/secure counts are preserved for the review
    sheet to explain why).
    """
    if teaching.routine is None:
        return teaching
    routine = teaching.routine
    words = routine.request.split()
    steps = list(routine.steps)
    changed = False
    for param in teaching.parameters:
        value = values.get(param.name)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value or " " in value or not _public_line(value, 40):
            continue
        if any(SENSITIVE_FIELD.search(r) for r in readings(value)):
            continue
        words.append(value)
        word_index = len(words)
        if not (0 <= param.step_index < len(steps)):
            continue
        step = steps[param.step_index]
        if step.action != "plan":
            continue
        # Role: the parameter's step is a plan handoff without one, so
        # recover it from the matching recorded event (same position in
        # the log conversion that produced this teaching). Without a log
        # (or a non-actionable role) the step stays a handoff.
        role = ""
        if events is not None:
            for event in events:
                if not isinstance(event, dict) or event.get("kind") != "type":
                    continue
                el = _element(event)
                if el is None:
                    continue
                from ..commands import element_name

                if element_name(el) == param.field_label:
                    role = str(el.get("role") or "")
                    break
        if role not in ACTIONABLE:
            continue
        if not _search_field({"role": role, "title": param.field_label}):
            continue  # only search fields have a portable type form
        steps[param.step_index] = Step("type", role, param.field_label, word_index)
        changed = True
    if not changed:
        return teaching
    folded = Routine(" ".join(words), routine.target, tuple(steps))
    try:
        Routine.read(folded.payload())
    except ValueError:
        return teaching
    return Teaching(folded, teaching.parameters, teaching.secure_steps)
