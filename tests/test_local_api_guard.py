"""Only the application's own pages call the API, and a quantity named like a constant is never misread."""
import asyncio

import httpx
import pytest
import sympy as sp

from backend import main
from backend.origins import OriginGuard, allowed_hosts, allowed_pattern, host_admitted
from core.expresiones_motor import ErrorExpresion, analizar
from core.mathematics.dimensions import JournalError, parse_expression
from core.mathematics.expression_bounds import _tree


def call(method, path, app=main.app, **options):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8317") as client:
            return await client.request(method, path, **options)
    return asyncio.run(send())


OWN = ["http://localhost:3000", "http://127.0.0.1:3317", "http://127.0.0.1:3000", "http://[::1]:3000", "https://localhost"]
FOREIGN = ["https://example.com", "null", "http://localhost.example.com", "http://127.0.0.1.example.com", "http://evil-localhost:3000",
           "http://localhost:3000.example.com", "http://localhost:3000@example.com", "file://", "", "http://192.168.1.20:3000"]


@pytest.mark.parametrize("origin", OWN)
def test_the_application_pages_are_served(origin):
    answer = call("GET", "/salud", headers={"Origin": origin})
    assert answer.status_code == 200 and answer.headers["access-control-allow-origin"] == origin
    before = call("OPTIONS", "/modelo/resolver", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                                          "Access-Control-Request-Headers": "content-type"})
    assert before.status_code == 200 and before.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize("origin", FOREIGN)
@pytest.mark.parametrize("method,path", [("GET", "/salud"), ("POST", "/modelo/resolver"), ("OPTIONS", "/modelo/resolver")])
def test_another_page_is_refused_before_the_request_is_read(origin, method, path):
    read = []

    async def inner(scope, receive, send):
        read.append(scope["path"])

    answer = call(method, path, app=OriginGuard(inner, allowed_pattern("")), headers={"Origin": origin, "Content-Type": "text/plain"}, content=b"{}")
    assert answer.status_code == 403 and not read
    answer = call(method, path, headers={"Origin": origin, "Content-Type": "text/plain"}, content=b"{}")
    assert answer.status_code == 403 and "access-control-allow-origin" not in answer.headers


def test_a_request_without_origin_is_served():
    assert call("GET", "/salud").status_code == 200


@pytest.mark.parametrize("host", ["example.com", "evil.example:8317", "127.0.0.1.example.com:8317", "localhost.example.com", "example.com.", "a@b:1:2", "[::1].example.com",
                                  "evil%2eexample", "evil@x", "[abc]", "2130706433", "", ":80", "evil."])
def test_an_internet_name_pointed_at_this_computer_is_refused(host):
    for path in ("/salud", "/motor/catalogo"):
        assert call("GET", path, headers={"Host": host}).status_code == 403


@pytest.mark.parametrize("host", ["localhost:8004", "127.0.0.1:8317", "[::1]:8317", "192.168.1.20:8004", "backend:8000", "LOCALHOST", "localhost.", "localhost.:8317"])
def test_this_computer_and_its_addresses_are_served(host):
    assert call("GET", "/salud", headers={"Host": host}).status_code == 200


def test_listed_hosts_are_added():
    listed = allowed_hosts("API.example.com, ")
    assert host_admitted("api.example.com.:443", listed) and host_admitted("api.example.com:443", listed) and not host_admitted("other.example.com", listed)


def test_listed_origins_are_added():
    import re
    pattern = re.compile(allowed_pattern("https://engine.example.com/, http://192.168.1.20:3000"))
    assert pattern.fullmatch("https://engine.example.com") and pattern.fullmatch("http://192.168.1.20:3000")
    assert pattern.fullmatch("http://localhost:3000") and not pattern.fullmatch("https://engineXexample.com")


@pytest.mark.parametrize("name", ["pi", "e"])
def test_a_quantity_named_like_a_constant_is_refused_where_it_is_read(name):
    quantities = {"u": sp.Symbol("u"), name: sp.Symbol(name)}
    with pytest.raises(JournalError, match=f"The name {name} is ambiguous"):
        parse_expression(f"u-2*{name}", quantities)
    with pytest.raises(ErrorExpresion, match="Rename the quantity"):
        analizar(f"2*{name}", [name])
    assert parse_expression("2*u", quantities) == 2 * sp.Symbol("u")      # declared but not written by name
    assert float(parse_expression(f"2*{name}", {})) == pytest.approx(2 * float(sp.pi if name == "pi" else sp.E))
    assert _tree(f"2*{name}") is not None      # new expressions with the constant keep their size limits
