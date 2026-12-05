"""Run the crew: Reader, Impact mapper, Story writer, Prioritizer, Critic."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import critic, llm, mapper, prioritizer, reader, writer
from .memos import load_corpus
from .models import Memo


@dataclass
class Result:
    memos: list
    obligations: list
    stories: list  # ranked, best first
    quarantined: list  # (memo_id, sid, text, patterns)
    as_of: str
    live: bool = False
    system_names: dict = field(default_factory=dict)

    @property
    def memos_by_id(self) -> dict:
        return {m.id: m for m in self.memos}


def run_memos(memos: list, system_map: dict, as_of: str, model=None) -> Result:
    obligations, quarantined = [], []
    for memo in memos:
        for sid, patterns in memo.flagged.items():
            quarantined.append((memo.id, sid, memo.sentence(sid).text, list(patterns)))
        obligations.extend(reader.extract(memo))
    stories = []
    for n, ob in enumerate(obligations, 1):
        systems, rules = mapper.map_impact(ob.kind, system_map)
        story = writer.write_story(f"S-{n:02d}", ob, systems, rules, system_map["systems"])
        if model is not None:
            names = ", ".join(system_map["systems"].get(s, s) for s in systems)
            try:
                text = model.complete(llm.reword_prompt(ob.quote, names)).strip()
                if text:
                    story.want = text[:300]
                    story.live_note = "want line reworded by a live model"
            except llm.ModelError:
                story.live_note = "live model failed, template kept"
        story.wsjf = prioritizer.score(story, as_of)
        stories.append(story)
    by_id = {m.id: m for m in memos}
    for story in stories:
        story.critic = critic.review(story, by_id)
    return Result(
        memos=memos,
        obligations=obligations,
        stories=prioritizer.rank(stories),
        quarantined=quarantined,
        as_of=as_of,
        live=model is not None,
        system_names=system_map["systems"],
    )


def run(memo_dir=None, map_path=None, as_of=None, model=None) -> Result:
    from . import DEFAULT_AS_OF

    folder = memo_dir or (mapper.ROOT / "memos")
    return run_memos(load_corpus(folder), mapper.load_map(map_path), as_of or DEFAULT_AS_OF, model)
