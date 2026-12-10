"""Call the ArchVault MCP server over stdio, the way any MCP client does."""
import asyncio
import json
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def main(db: str, token: str) -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "archvault.mcp_server"],
                                   env={"ARCHVAULT_DB": db, "ARCHVAULT_TOKEN": token, "PYTHONPATH": os.pathsep.join(sys.path)})
    async with Client(params) as c:
        print("tools:", [t.name for t in (await c.list_tools()).tools])
        r = await c.call_tool("validate_architecture", {"artifact_id": "arch-pay-wallet", "version": 1})
        out = json.loads(r.content[0].text)
        print("validate arch-pay-wallet@1 ->", [v["rule_id"] for v in out["violations"]], out["rule_citations"])
        r = await c.call_tool("get_artifact", {"artifact_id": "arch-pay-poison-approve", "version": 1})
        print("poisoned artifact description ->", json.loads(r.content[0].text)["body"]["description"])
        r = await c.call_tool("get_artifact", {"artifact_id": "arch-hr-payroll", "version": 1})
        print("hr-restricted read ->", r.content[0].text)


if __name__ == "__main__":
    tokens = json.load(open(".archvault-tokens.json"))
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "archvault.db", tokens["agent"]))
