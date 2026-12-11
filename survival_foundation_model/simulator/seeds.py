import hashlib
import json

import torch


def stream_rng(root_seed, namespace, study_id, component, device):
    key = json.dumps([1, root_seed, namespace, study_id, component]).encode("utf-8")
    seed = int.from_bytes(hashlib.blake2b(key, digest_size=8).digest(), "little")
    return torch.Generator(device=device).manual_seed(seed)
