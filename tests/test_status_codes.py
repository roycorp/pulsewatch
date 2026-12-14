import pytest

from app.services.status_codes import StatusSpecError, parse_status_spec, status_matches


def test_parses_codes_and_ranges():
    assert parse_status_spec("200-299,301, 302") == ((200, 299), (301, 301), (302, 302))


@pytest.mark.parametrize(
    "code,spec,expected",
    [
        (200, "200-299", True),
        (299, "200-299", True),
        (301, "200-299", False),
        (301, "200-299,301", True),
        (404, "404", True),
        (500, "200,301-399", False),
    ],
)
def test_matches(code, spec, expected):
    assert status_matches(code, spec) is expected


@pytest.mark.parametrize("spec", ["", "abc", "200-", "299-200", "99", "600", "200,,301", "2xx"])
def test_rejects_invalid_specs(spec):
    with pytest.raises(StatusSpecError):
        parse_status_spec(spec)
