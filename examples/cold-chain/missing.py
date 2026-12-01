def run(inputs, parameters):
    policy = inputs["policy"]
    expected = range(
        policy["first_tick"], policy["last_tick"] + 1, policy["recording_period_ticks"]
    )
    received = {row["tick"] for row in inputs["records"]}
    return {"missing": [tick for tick in expected if tick not in received]}
