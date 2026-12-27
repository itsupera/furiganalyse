from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from furiganalyse.app import app


@pytest.mark.parametrize("path", ["/", f"/jobs/{uuid4()}"])
def test_pages_render(path):
    response = TestClient(app).get(path)
    assert response.status_code == 200
    assert response.text.lower().startswith("<!doctype html>")


def test_too_many_form_fields_are_rejected():
    response = TestClient(app).post(
        "/submit",
        content=b"a=1&" * 2000,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 400
