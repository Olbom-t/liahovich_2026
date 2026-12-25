"""Server-owned snapshot, including the report and physical column addresses."""

import json
from dataclasses import asdict
from hashlib import sha256

from django.db import transaction

from ballot.policy import SCHEMA
from ballot.schema import VERSION, BallotCampaign

from .models import VoteVersion


def digest(data):
    return sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def verified(version):
    data = version.snapshot
    if (
        data.get("schema") not in (VERSION, SCHEMA)
        or digest(data) != version.input_sha
        or data["source_sha"] != version.source_sha
    ):
        raise ValueError("Нарушена целостность версии. Загрузите исходный файл повторно.")
    return data


@transaction.atomic
def save_version(ctx, raw, user):
    table = ctx["table"]
    if not ctx["report"].valid:
        raise ValueError("Сначала исправьте все ошибки.")
    source_sha = sha256(raw).hexdigest()
    schema = SCHEMA if isinstance(ctx["campaign"], BallotCampaign) else VERSION
    data = dict(
        schema=schema,
        source_sha=source_sha,
        headers=table.headers,
        header=table.header_line,
        encoding=table.encoding,
        separator=table.separator,
        sheet=table.sheet,
        mapping=asdict(ctx["mapping"]),
        campaign=asdict(ctx["campaign"]),
        report=asdict(ctx["report"]),
    )
    if schema == SCHEMA:
        data["technical"] = ctx["technical"]
        data["provenance"] = dict(
            levels=table.levels,
            merged=table.merged,
            columns=[
                dict(column=c["index"] + 1, proposed=c["proposed"], confirmed=c["role"], warning=c["warning"])
                for c in ctx["cols"]
            ],
            confirmation=ctx["mapping"].evidence,
            positions=ctx["mapping"].expected,
            total="computed" if ctx["mapping"].total is None else "confirmed",
            identifiers="internal" if ctx["mapping"].precinct is None else "source",
            counts="confirmed_except_recovered",
        )
    data["normalized_sha"] = digest(
        dict(
            schema=schema,
            campaign=data["campaign"],
            names=[name for _, name in data["mapping"]["votes"]],
            rows=data["report"]["accepted"],
        )
    )
    version = VoteVersion.objects.create(
        project=ctx["project"],
        created_by=user,
        filename=ctx["filename"],
        source_sha=source_sha,
        input_sha=digest(data),
        snapshot=data,
    )
    verified(version)
    return version
