"""Dataset import & normalization.

Any source (upload, URL, Hugging Face, an existing dataset version) is read as a stream of raw
records, mapped onto the canonical sample format by a declarative *mapping recipe*, validated,
optionally sampled, and written as an immutable dataset version. Prompts, workers, evaluators and
leaderboards only ever see the canonical format.
"""
