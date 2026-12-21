"""Server-owned snapshot, including the report and physical column addresses."""

import json
from dataclasses import asdict
from hashlib import sha256

from django.db import transaction

from ballot.schema import VERSION

from .models import VoteVersion


def digest(data):
    return sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def verified(version):
    data = version.snapshot
    if data.get("schema") != VERSION or digest(data) != version.input_sha or data["source_sha"] != version.source_sha:
        raise ValueError("Нарушена целостность версии. Загрузите исходный файл повторно.")
    return data


@transaction.atomic
def save_version(ctx, raw, user):
    table = ctx["table"]
    if not ctx["report"].valid:
        raise ValueError("Сначала исправьте все ошибки.")
    source_sha = sha256(raw).hexdigest()
    data = dict(
        schema=VERSION,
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
    data["normalized_sha"] = digest(
        dict(
            schema=VERSION,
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
