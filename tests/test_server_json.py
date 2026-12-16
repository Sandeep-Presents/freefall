"""server.json must stay a valid MCP registry manifest (offline structural check)."""
import json
from pathlib import Path

SERVER_JSON = Path(__file__).resolve().parent.parent / "server.json"


def test_server_json_is_a_registry_manifest():
    data = json.loads(SERVER_JSON.read_text())
    assert data["$schema"].startswith("https://static.modelcontextprotocol.io/schemas/")
    assert data["name"] == "io.github.walidboulanouar/freefall"
    assert data["repository"]["url"] == "https://github.com/walidboulanouar/freefall"
    (pkg,) = data["packages"]
    assert pkg["registryType"] == "pypi"
    assert pkg["transport"]["type"] == "stdio"
    assert [a["value"] for a in pkg["packageArguments"]] == ["mcp"]


def test_server_json_versions_are_exact():
    data = json.loads(SERVER_JSON.read_text())
    for value in [data["version"], *(p["version"] for p in data["packages"])]:
        assert value and value != "latest" and not value.startswith(("^", "~", ">", "<", "="))
