"""Tree candidates are complete partitions, independent of any upstream cluster count."""

from itertools import combinations

import numpy as np

from ballot.control import evaluate
from ballot.distance import canonical, rank, shares
from ballot.selection import effects, encode, mask_key, nominate

VERSION = "tree-bank/1"


def blocks_for(mask, width):
    return tuple(1 << j for j in range(width)) if mask == "FULL" else mask_key(mask)


def complete(blocks, width):
    rank(blocks, width)
    remainder = ((1 << width) - 1) ^ sum(blocks)
    return tuple(sorted([*blocks, *([remainder] if remainder else [])]))


def expand(x, sources):
    p = shares(x)
    width = p.shape[1]
    if width != 14:
        raise ValueError("Для дерева проверены 14 партий.")
    atoms = blocks_for("FULL", width)
    bank = {}

    def add(blocks, source):
        closed = complete(blocks, width)
        key = "FULL" if closed == atoms else encode(closed)
        bank.setdefault(key, set()).add(source)

    add(atoms, "full")
    for row in sources:
        add(blocks_for(row["mask"], width), row["methods"])
    mass = np.argsort(-p.mean(0), kind="stable")
    variance = np.argsort(-p.var(0), kind="stable")
    for r in (3, 6, 9, 12):
        for order, method in ((mass, "mass_now"), (variance, "variance_now")):
            add(tuple(atoms[j] for j in order[:r]), method)
    for a, b in combinations(mass[-4:], 2):
        add(tuple(v for j, v in enumerate(atoms) if j not in (a, b)), "pair_now")
    return {key: sorted(methods) for key, methods in bank.items()}


def build(x, names, progress=None):
    canonical_x, order = canonical(x, names)
    if canonical_x.shape[1] != 14:
        raise ValueError("Ожидается бюллетень из 14 позиций.")
    # Only the list of nominations is passed to the tree. The upstream winner is unused.
    ref = evaluate(x, canonical_x, order, None, progress)
    config = (ref.chosen["alg"], ref.chosen["k"])
    ops = effects(x, config, progress)
    proposed = nominate(x, ops)
    source = [dict(mask=m, methods="|".join(tags)) for m, tags in proposed.items()]
    return dict(version=VERSION, origin="new", reference=config, sources=source, bank=expand(x, source))
