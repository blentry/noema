"""Keep the typed and paraphrased discovery results as separate research observations."""

from .runner import read_scenario

PARAPHRASES = {
    "water": "评估水浴升温、能耗以及终态矿物饱和度",
    "scale": "检查弹性称重装置输出的重量读数",
}


async def probe(client, scenario_id):
    scenario = read_scenario(scenario_id)
    result = {"expected_component": scenario["root"]}
    for name, params in (
        ("typed", {"output": scenario["output"]}),
        ("text", {"query": PARAPHRASES[scenario_id]}),
    ):
        matches = await client.request("discover", **params)
        rank = next(
            (
                i
                for i, c in enumerate(matches["candidates"], 1)
                if c["component"] == scenario["root"]
            ),
            None,
        )
        result[name] = {**matches, "rank": rank, "query": params}
    return result
