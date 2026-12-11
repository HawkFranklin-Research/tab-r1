from collections.abc import Iterable, Iterator

from .config import StudyConfig
from .episode import Episode, generate


def episodes(cfg: StudyConfig, study_ids: Iterable[int], *, seed: int,
             namespace="pilot", device="cpu") -> Iterator[Episode]:
    """Stream independent tasks. Shard study IDs upstream, not the RNG."""
    for study_id in study_ids:
        yield generate(cfg, seed=seed, study_id=study_id, namespace=namespace, device=device)
