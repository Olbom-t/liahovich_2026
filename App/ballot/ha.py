"""HA streams on one frozen primary result. No production model is changed."""

from hashlib import sha256

import numpy as np

from ballot.distance import aggregate, checked, rank, tv
from ballot.duma import select_tree
from ballot.metrics import describe
from ballot.protection import changes, ha, reliable
from ballot.selection import fixed_fit
from ballot.stability import chance, data_draw
from ballot.tree import tree
from ballot.tree_bank import blocks_for, expand

MODELS = ("hyper", "multi")


def original(parts):
    if "tree" in parts:
        current = parts["tree"]
        full, selected = current["full"], current
        variants = (3, 4, 5)
    else:
        full, selected = parts["full"], parts["proposal"]
        variants = (1, 2)
    return {
        v: ("FULL", np.asarray(full["labels"]))
        if v == variants[0]
        else (selected["mask"], np.asarray(selected["labels"]))
        for v in variants
    }


def stream(x, names, parts, seed_id, h, rep, progress=None):
    if h not in (0, 1) or rep not in range(4):
        raise ValueError("Нет такого повтора HA.")
    seed = 1786000000 + 10000 * seed_id + 10 * h + rep
    raw = data_draw(x, names, MODELS[h], seed)
    if "tree" in parts:
        fixed = parts["tree"]
        # Keep the original nominations, refresh only the dynamic additions.
        bank = expand(raw, fixed["source"]["sources"])
        index = 1 + 4 * h + rep
        inner = 1632000000 + 10000 * seed_id + 100 * index
        chosen = select_tree(raw, names, bank, inner, progress)
        y = tree(aggregate(raw, fixed["blocks"])[0])[0]
        variants = {
            3: ("FULL", np.asarray(chosen["full"]["labels"])),
            4: (fixed["mask"], y),
            5: (chosen["mask"], np.asarray(chosen["labels"])),
        }
    else:
        cfg = parts["full"]["chosen"]
        mask = parts["proposal"]["mask"]

        def fit(m):
            return fixed_fit(tv(raw, blocks_for(m, raw.shape[1])), (cfg["alg"], cfg["k"]))[0]

        variants = {1: ("FULL", fit("FULL")), 2: (mask, fit(mask))}
        inner = None
    return raw, variants, seed, inner


def trials(x, names, parts, seed_id, progress=None, *, technical=False):
    base = original(parts)
    for h, model in enumerate("HM"):
        for rep in range(4):

            def step(msg, model=model, rep=rep):
                if progress:
                    progress(f"HA · {model} {rep + 1}/4 · {msg}")

            step("Общий вход")
            raw, variants, seed, inner = stream(x, names, parts, seed_id, h, rep, step)
            distances = tv(raw)
            trace = {"draw_sha": sha256(raw.astype(">i8", copy=False).tobytes()).hexdigest()} if technical else {}
            for v, (mask, y) in variants.items():
                m0, y0 = base[v]
                match = chance(y0, y, 114500 + rep)
                yield dict(
                    **trace,
                    id=seed_id,
                    v=v,
                    model=model,
                    rep=rep,
                    seed=seed,
                    inner=inner,
                    mask=mask,
                    dim=rank(blocks_for(mask, len(names)), len(names)),
                    k=int(y.max() + 1),
                    same=mask == m0,
                    same_k=bool(y.max() == y0.max()),
                    ari=match.ari,
                    J=float(match.individual.mean()),
                    individual=match.individual,
                    labels=y.tolist(),
                    **describe(raw, y, distances).scores,
                )
            del distances


def clean(value):
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    return None if isinstance(value, float) and not np.isfinite(value) else value


def evaluate(x, names, parts, seed_id, progress=None, *, technical=False):
    x = checked(x, training=True)
    base = original(parts)
    if technical and x.shape[1] not in (5, 6, 7, 8):
        raise ValueError("Парный протокол HA только для 5–8 позиций.")
    args = (x, names, parts, seed_id, progress)
    rows = list(trials(*args, technical=True) if technical else trials(*args))
    expected = {(v, m, j) for v in base for m in "HM" for j in range(4)}
    if len(rows) != len(expected) or {(r["v"], r["model"], r["rep"]) for r in rows} != expected:
        raise ValueError("Требуются все 4+4 входа HA.")
    distances = tv(x)
    summaries = []
    ref = base[min(base)][1]
    for v, (mask, y) in base.items():
        g = describe(x, y, distances)
        k = len(g.groups)
        item = dict(
            id=seed_id,
            v=v,
            k=k,
            mask=mask,
            r0=len(names) - 1,
            r=rank(blocks_for(mask, len(names)), len(names)),
            **g.scores,
        )
        if technical:
            # At the original input HA4 and HA5 share the same fitted tree.
            item["loss"] = 0.0 if mask == "FULL" else parts["proposal" if v == 2 else "tree"]["chosen"]["loss"]
        js = []
        for m in "HM":
            batch = [r for r in rows if r["v"] == v and r["model"] == m]
            js.append(np.mean([r.pop("individual") for r in batch], axis=0))
            for field in ("ari", "J", "same", "same_k", "k", "dim"):
                item[field + m] = np.mean([r[field] for r in batch]) if k > 1 or field not in ("ari", "J") else None
        item.update(P1=None, harm=None, hard=None, isolates=None, concentration=None)
        if k > 1 and ref.max() > 0:
            item.update(changes(distances, ref, y))
        covered = np.asarray([u.upper <= 0.10 + 1e-12 for u in g.groups])[y]
        valid = reliable(covered, g.margins, *js)
        item.update(
            labels=y.tolist(),
            peerH=js[0].tolist(),
            peerM=js[1].tolist(),
            flags=valid.tolist(),
            reliable=valid.mean() if k > 1 else None,
        )
        if summaries:
            item.update(ha(item, summaries[0], rows))
        summaries.append(item)
    return clean(dict(summary=summaries, trials=rows))
