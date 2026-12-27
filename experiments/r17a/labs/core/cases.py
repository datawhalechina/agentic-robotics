"""Only the experiment runner sees the setup, case ID and independent answer key."""
from dataclasses import dataclass, replace, asdict

YAW_OFFSETS_DEG = {"angle": {"A": -30, "B": 0}, "center": {"A": 0, "B": 0}}


@dataclass(frozen=True)
class Case:
    chapter: int
    name: str
    group: str
    instruction: str
    target: str = ""
    mode: str = "normal"


CASES = (
    Case(1, "A", "single", "把这支笔收进 9 号空位。", "blue"),
    Case(1, "B", "single", "把这支笔收进 9 号空位。", "blue"),
    Case(2, "open", "visual-home", "把桌上的笔收进空孔。"),
    Case(2, "mask", "visual-mask", "把桌上的笔收进空孔。"),
)


def display_instruction(lesson):
    # Keep the original instruction in replayable records.
    text = lesson["instruction"]
    return text.replace("空孔", "空位") if lesson["chapter"] == 2 else text


def prepare(case, seed, parameters, *, teaching=True, fixed_grid=True):
    from fixtures import fixture
    from parameters import setup
    from trials import scenario

    prior = setup(parameters)
    if fixed_grid and case.chapter in (2, 3, 6):
        # Anchor registration.rectify's 0.5 mm sampling lattice to the base frame.
        # The prior chooses the crop. Do not quantize the fitted box or motion targets.
        prior = replace(prior, box=tuple(round(x*2000)/2000 for x in prior.box))
    if case.chapter == 2:
        config, ticket = fixture(seed)
    elif case.chapter in (3, 6):
        config, ticket = fixture(seed, "visual-series")
    else:
        config, ticket = scenario(seed, case.group)
    if case.chapter == 1:
        config = replace(config, pens=(("62", "087daf"),))
        ticket["destination"] = 9
        if teaching:
            # Inject the same initial x error for A and B, never for calibration.
            prior = replace(prior, box=((prior.box[0]*1000+8)/1000, prior.box[1]))
    if case.target:
        ticket["colors"] = case.target.split()
    return config, ticket, prior


def recorded(program, record, clock):
    """Write the low-level action log before the policy receives its next reading."""
    motion = next(program)
    while True:
        obs = yield motion
        clock[0] = obs.time
        extra = {"control": motion.control} if hasattr(motion, "control") else {}
        record.add("action", name=motion.name, arguments=motion.target, **extra,
                   observation={"joints": obs.joints, "gap": obs.gap})
        try:
            motion = program.send(obs)
        except StopIteration as done:
            return done.value


def lesson_inputs(case, views, contrast):
    public = dict(chapter=case.chapter, instruction=case.instruction, mode=case.mode, delay=0)
    if case.chapter == 1:
        public.update(views=views, contrast=contrast, yaw_offset_deg=YAW_OFFSETS_DEG[contrast][case.name])
        if contrast == "center" and case.name == "A":
            public["mode"] = "prior"
    return public


def run_case(root, case, seed, views, parameters, route="compact", contrast="angle"):
    from controller import lesson
    from trials import simulate
    folder = root / str(case.chapter) / case.name
    folder.mkdir(parents=True, exist_ok=False)
    config, ticket, prior = prepare(case, seed, parameters)
    prior = replace(prior, compact=route == "compact")
    public = lesson_inputs(case, views, contrast)
    program = lesson(prior=prior, **public)
    from harness.record import Record
    clock = [0.]
    record = Record(folder/"record.jsonl", lambda: clock[0], **public)
    try:
        return simulate(folder, seed, case.group, config, ticket, recorded(program, record, clock),
                        lesson=public, prior=asdict(prior), capture=True, cast_shadows=case.chapter != 2)
    finally:
        record.file.close()
