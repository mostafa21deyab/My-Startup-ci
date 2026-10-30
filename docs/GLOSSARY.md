# Embodiq Edge

Vocabulary for observing industrial machines and investigating their behavior.

## Language

**Simulated conveyor**:
A fictional machine used in experiments, with running state, motor temperature, and fault code signals. Its scripted behavior is experimental input, not evidence about a real machine.

**Signal**:
A named property reported by a machine or its interface, such as running state or motor temperature.

**Observation**:
A recorded report of a signal, with its source identity, available timestamps, and reported quality. An observation records what was reported; it does not establish why the machine behaved that way.
_Avoid_: Explanation, diagnosis

**Signal quality**:
The source's reported assessment of a signal value's usability. A reported value and a usable value are not necessarily the same.

**Data-change notification**:
A source report that a monitored signal's value or quality has changed, or an initial report when monitoring starts. It is distinct from a structured alarm or an explanation of a machine failure.

**Collection gap**:
A period for which observation coverage is known to be interrupted or incomplete. It does not establish that the machine stopped or that no signal changed.
