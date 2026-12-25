"""One immutable view of an analysis for the page, plots and full export."""

from collections import Counter

from apps.analytics.vote_jobs import State, read_results
from apps.datasets.versions import verified
from ballot.distance import rank
from ballot.policy import notice, procedure
from ballot.tree_bank import blocks_for


class VoteResults:
    def __init__(self, job):
        self.job = job
        self.data = verified(job.version)
        self.rows = self.data["report"]["accepted"]
        self.positions = [name for _, name in self.data["mapping"]["votes"]]
        self.parts = read_results(job)
        self.active = self.parts.get("strict") or self.parts.get("tree") or self.parts.get("full")
        self.procedure = procedure(self.data, job.request_data)
        self.notice = notice(self.data, self.procedure)
        self.experimental = bool(self.notice)
        if self.job.request_data["operation"] == "holdout" and "holdout" in self.parts:
            self.active, _ = self.comparison()
        self.profiles = []
        if "apply" in self.parts:
            self.blocks = blocks_for(self.parts["apply"]["mask"], len(self.positions))
            self.dimension = rank(self.blocks, len(self.positions))
        if not self.active:
            return
        result = self.active
        self.blocks = blocks_for(result["mask"], len(self.positions))
        self.dimension = rank(self.blocks, len(self.positions))
        models = self.parts.get("coordinates", {}).get("models", [])
        self.coords = self.parts.get("coordinates", {}).get("coordinates", [None] * len(self.rows))
        self.margins = result.get("margins", [None] * len(self.rows))
        self.widths = result.get("widths", [{} for _ in result["sizes"]])
        means = [m["mu"] for m in models] if models else result.get("means", [])
        dims = [len(m["eig"]) for m in models] if models else [None] * len(means)
        if means:
            self.profiles = list(zip(result["sizes"], means, dims, strict=True))
        n = len(self.rows)
        k = result["chosen"]["k"]
        if (
            len(result["labels"]) != n
            or len(self.coords) != n
            or len(self.margins) != n
            or len(result["sizes"]) != k
            or len(self.widths) != k
            or Counter(result["labels"]) != dict(enumerate(result["sizes"]))
            or any(len(m) != len(self.positions) for m in means)
            or (job.state == State.DONE and not self.profiles)
        ):
            raise ValueError("Нарушена размерность результата.")
        if models and any(len(z) != dims[y] for z, y in zip(self.coords, result["labels"], strict=True)):
            raise ValueError("Координаты не соответствуют группам.")

    @property
    def constant(self):
        # Exact fractions, including equal profiles with different turnout.
        first = self.rows[0]["counts"]
        n = sum(first)
        for row in self.rows[1:]:
            counts = row["counts"]
            total = sum(counts)
            if any(a * total != b * n for a, b in zip(first, counts, strict=True)):
                return False
        return True

    @property
    def limitations(self):
        notes = []
        if self.constant:
            notes.append(
                "Доли голосов одинаковы во всех УИК. Формальное разбиение не свидетельствует "
                "о различиях профилей. Силуэт не интерпретируется."
            )
        if self.active:
            k = len(self.active["sizes"])
            if k == 1:
                notes.append("Один лист. Силуэт и межгрупповая устойчивость не определены.")
            if "tree" in self.parts and k > 80:
                notes.append("Более 80 листьев. FULL показан вне диапазона ранжирования дерева.")
            if any(dim == 0 for _, _, dim in self.profiles):
                notes.append("В группах без осей G3 профиль восстанавливается по среднему группы.")
            if self.active.get("reason", "").startswith("unsupported_"):
                notes.append("Ни одна настройка не прошла фильтр поддержки. Показано резервное разбиение.")
        return notes

    @property
    def chart(self):
        return dict(sizes=self.active["sizes"], means=[mean for _, mean, _ in self.profiles])

    def comparison(self):
        """For a separate decision use only the parent explicitly recorded in this job."""
        if "strict" in self.parts or self.job.request_data["operation"] == "holdout":
            spec = self.job.request_data
            parent = self.job.version.jobs.filter(uuid=spec["parent"], state=State.DONE).first()
            if (
                not parent
                or parent.request_data["operation"] != "president"
                or parent.request_data["seed_id"] != spec["seed_id"]
            ):
                raise ValueError("Нет первичной версии результата.")
            parts = read_results(parent)
            if any(parts["proposal"][k] != self.parts["holdout"][k] for k in ("mask", "labels", "centers", "chosen")):
                raise ValueError("Изменилось исходное предложение.")
            return parts["full"], parts["proposal"]
        if "tree" in self.parts:
            return self.parts["tree"]["full"], None
        return self.parts["full"], self.parts.get("proposal")


def research_details(parts, positions):
    """Use like-for-like original scores. Never mix panel H/M and selection H/M."""
    from ballot.protection import epsilon

    if "proposal" in parts:
        current = parts["proposal"]
        original = next(row for row in current["candidates"] if row["mask"] == "FULL")
        limits = (epsilon(original["q"]), 0.02, 0.02)
        singles = []
        for row in current["operations"]:
            if row["operation"] != "omit_one":
                continue
            (j,) = row["indices"]
            sensitive = [
                metric
                for metric, harm, limit in zip(("Q95", "C10", "силуэту"), row["harm"], limits, strict=True)
                if harm > limit + 1e-12
            ]
            if sensitive:
                role = "Информативна по " + ", ".join(sensitive)
            elif row["weak"]:
                role = "Кандидат на избыточность по форме"
            else:
                role = "Исключение улучшает отдельные метрики"
            singles.append(dict(name=positions[j], role=role, scores=row))
        return dict(original=original, selected=current["chosen"], singles=singles)
    current = parts["tree"]
    # Older saved trees store the FULL scores in the candidate bank only.
    original = next(row for row in current["bank"] if row["mask"] == "FULL")
    return dict(original={**original, **current["full"].get("scores", {})}, selected=current["chosen"])
