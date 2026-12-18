import csv
from io import BytesIO, StringIO
from random import Random

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET
from openpyxl import Workbook


def sample_rows():
    yield ["УИК", "Голоса | А", "Голоса | Б", "Голоса | В", "Голоса | Г", "Итого"]
    rng = Random(23)
    for i in range(1, 81):
        first = 200 if i <= 45 else 650
        votes = [rng.randint(first, first + 120), rng.randint(55, 190), rng.randint(5, 95), rng.randint(12, 125)]
        yield [f"{i:04d}", *votes, sum(votes)]


@login_required
@require_GET
def sample(request, extension):
    if extension == "csv":
        text = StringIO()
        csv.writer(text, delimiter=";").writerows(sample_rows())
        response = HttpResponse(text.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    elif extension == "xlsx":
        stream = BytesIO()
        book = Workbook()
        sheet = book.active
        sheet.title = "Голоса"
        for row in sample_rows():
            sheet.append(row)
        sheet.freeze_panes = "B2"
        for column in "ABCDEF":
            sheet.column_dimensions[column].width = 18
        book.save(stream)
        response = HttpResponse(
            stream.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        raise Http404
    response["Content-Disposition"] = f'attachment; filename="votes-v1.{extension}"'
    return response
