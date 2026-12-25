"""Presentation of verified results. No fitting and no changes to stored records."""

import re
from statistics import mean

from ballot.policy import KINDS, PROCEDURES, election
from ballot.tree_bank import blocks_for

from .compare_votes import TITLES
from .vote_results import VoteResults, research_details


def names_for(mask, names):
    blocks = blocks_for(mask, len(names))
    separate, combined = [], []
    for block in blocks:
        group = [name for i, name in enumerate(names) if block & (1 << i)]
        if len(group) == 1:
            separate.extend(group)
        else:
            combined.append(group)
    omitted = [name for i, name in enumerate(names) if not sum(blocks) & (1 << i)]
    return dict(separate=separate, combined=combined, omitted=omitted)


def brief(mask, names):
    if mask == "FULL":
        return "Все позиции сохранены отдельно"
    parts = names_for(mask, names)
    counts = [f"Отдельно — {len(parts['separate'])}"]
    if parts["combined"]:
        counts.append(f"объединённых блоков — {len(parts['combined'])}")
    if parts["omitted"]:
        counts.append(f"исключено — {len(parts['omitted'])}")
    return ", ".join(counts)


def result_card(job):
    try:
        v = VoteResults(job)
        c = v.data["campaign"]
        info = dict(
            job=job,
            region=c["region"],
            year=c["year"],
            title=KINDS[election(c)]
            + " · "
            + PROCEDURES[v.procedure]
            + (" · технический пример" if v.data.get("technical") else ""),
            message=TITLES[job.request_data["operation"]],
        )
        if v.active and job.state == "done":
            info.update(
                n=len(v.rows),
                k=len(v.active["sizes"]),
                original=len(v.positions) - 1,
                dim=v.dimension,
                message=brief(v.active["mask"], v.positions),
            )
        return info
    except ValueError:
        return dict(job=job, region="Требуется проверка целостности", title="Ошибка")


def short_names(names):
    labels = [
        re.sub(r"^(?:\d+\.\s*)?(?:(?:всероссийская )?политическая партия |партия )?", "", name, flags=re.I).strip('" ')
        or name
        for name in names
    ]
    return labels if len(set(labels)) == len(names) else names


def changes(singles):
    keys = ("delta_Q", "delta_C", "delta_sil")
    for item in singles:
        effects = []
        for key in keys:
            delta = item["scores"][key]
            high = max(abs(x["scores"][key]) for x in singles) or 1
            effects.append(
                dict(
                    value=delta if key == "delta_sil" else delta * 100,
                    width=round(49 * abs(delta) / high, 2),
                    good=delta < 0 if key == "delta_Q" else delta > 0,
                )
            )
        item["changes"] = effects


def ui_context(v, params):
    active = v.active
    m = len(v.positions)
    labels = short_names(v.positions)
    scores = active["chosen"]
    sizes = active["sizes"]
    working = active["mask"]
    _, proposal = v.comparison()
    tree = v.parts.get("tree")
    selection = proposal or tree
    selected = selection["mask"] if selection else working
    comparison = None
    alternatives = []
    if selection:
        comparison = research_details({"tree": tree} if tree else {"proposal": proposal}, v.positions)
        changes(comparison.get("singles", []))
        leaders = {x["mask"] for x in selection.get("decision", [])}
        for x in selection.get("candidates", selection.get("bank", [])):
            alternatives.append(dict(scores=x, leader=x["mask"] in leaders, parts=names_for(x["mask"], labels)))
    selected_group = params.get("group", "1")
    g = int(selected_group) - 1 if selected_group in {str(i + 1) for i in range(len(sizes))} else 0
    axes = [d for _, _, d in v.profiles if d is not None]
    regional = [mean(row["counts"][i] / sum(row["counts"]) for row in v.rows) for i in range(m)]
    profile = []
    if v.profiles:
        profile = [(name, p, ref, p - ref) for name, p, ref in zip(labels, v.profiles[g][1], regional, strict=True)]
    return dict(
        constant=v.constant,
        limitations=v.limitations,
        original=m - 1,
        dim=v.dimension,
        reduction=1 - v.dimension / (m - 1),
        k=len(sizes),
        scores=scores,
        message=brief(working, labels),
        working=names_for(working, labels),
        recommended=names_for(selected, labels),
        same=working == selected,
        selected_full=selected == "FULL",
        comparison=comparison,
        alternatives=alternatives,
        axes=sorted(set(axes)),
        group=g + 1,
        count=sizes[g],
        share=sizes[g] / len(v.rows),
        profile=profile,
        contrast=max(profile, key=lambda x: abs(x[3]), default=None),
        regional=list(zip(labels, regional, strict=True)),
        labels=labels,
        splits=[(i + 1, s) for i, s in enumerate(sizes)],
        selected_dim=selection["chosen"]["dim"] if selection else v.dimension,
    )
