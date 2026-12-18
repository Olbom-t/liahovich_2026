import pytest

from .reference import compare, partition


def test_bijection():
    assert partition([1, 2, 3], [0, 1, 1]) == partition([3, 2, 1], [9, 9, 7])
    assert partition([1, 2, 3], [0, 1, 1]) != partition([1, 2, 4], [0, 1, 1])
    assert partition([1, 2, 3], [0, 1, 1]) != partition([1, 2, 3], [0, 1, 2])
    with pytest.raises(ValueError):
        partition([1, 1], [0, 1])


@pytest.mark.parametrize("field", ["input_sha", "mask", "partition_sha"])
def test_tampering(field):
    case = dict(input_sha="abc", mask="FULL", partition_sha="xyz")
    with pytest.raises(ValueError):
        compare({**case, field: "changed"}, case)
